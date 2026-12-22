#!/usr/bin/env bash
set -euo pipefail

# Milestone 2.2 chart matrix verification:
# Installs platform/charts/vllm with two models (Qwen/Qwen2.5-1.5B-Instruct and
# Qwen/Qwen2.5-3B-Instruct) on both instance types (g5.xlarge via values-g5xl.yaml
# and g6.xlarge via values-g6xl.yaml), verifying /health, /v1/models, and
# /v1/chat/completions in-cluster.
#
# Reuses each GPU node across the two models (via karpenter.sh/do-not-disrupt=true)
# so the 9.31 GiB image is only pulled once per instance type, then cleans up
# annotations and uninstalls vLLM in a trap.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CHART_DIR="$ROOT_DIR/platform/charts/vllm"
NAMESPACE="inference"
MODELS=("Qwen/Qwen2.5-1.5B-Instruct" "Qwen/Qwen2.5-3B-Instruct")
INSTANCES=("g5.xlarge" "g6.xlarge")
CURL_IMAGE="curlimages/curl:8.11.1@sha256:c1fe1679c34d9784c1b0d1e5f62ac0a79fca01fb6377cdd33e90473c6f9f9a69"
RUN_DATE="${RUN_DATE:-$(date -u +%Y-%m-%d)}"
REPORT_PATH="$ROOT_DIR/docs/runs/${RUN_DATE}-m22-chart-matrix.md"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_REGION

PINNED_NODE=""

cleanup() {
  echo "--> Cleanup: uninstalling vllm and removing any do-not-disrupt annotation..."
  helm uninstall vllm -n "$NAMESPACE" --wait --timeout 3m >/dev/null 2>&1 || true
  kubectl delete namespace "$NAMESPACE" --ignore-not-found --wait=false >/dev/null 2>&1 || true
  if [ -n "$PINNED_NODE" ]; then
    kubectl annotate node "$PINNED_NODE" karpenter.sh/do-not-disrupt- >/dev/null 2>&1 || true
  fi
}
trap cleanup EXIT

wait_for_zero_gpu_nodes() {
  local prev_inst_id="${1:-}"
  local deadline=$((SECONDS + 900))
  while [ "$SECONDS" -lt "$deadline" ]; do
    local nc_count node_count ec2_state
    nc_count="$(kubectl get nodeclaims -l karpenter.sh/nodepool=gpu-spot --no-headers 2>/dev/null | wc -l | tr -d ' ')"
    node_count="$(kubectl get nodes -l workload=gpu-inference --no-headers 2>/dev/null | wc -l | tr -d ' ')"
    ec2_state="terminated"
    if [ -n "$prev_inst_id" ]; then
      ec2_state="$(aws ec2 describe-instances --region "$AWS_REGION" --instance-ids "$prev_inst_id" \
        --query 'Reservations[0].Instances[0].State.Name' --output text 2>/dev/null || echo terminated)"
    fi
    if [ "$nc_count" = "0" ] && [ "$node_count" = "0" ] && [ "$ec2_state" = "terminated" ]; then
      return 0
    fi
    echo "    Waiting for previous GPU node cleanup (nodeclaims=${nc_count}, nodes=${node_count}, ec2=${ec2_state})..."
    sleep 10
  done
  echo "ERROR: Timed out waiting for previous GPU node termination." >&2
  return 1
}

mkdir -p "$(dirname "$REPORT_PATH")"
cat > "$REPORT_PATH" <<EOF
# Milestone 2.2 Run Log — vLLM Chart Matrix Verification (${RUN_DATE})

Verified \`platform/charts/vllm\` (\`v0.1.0\`, \`vllm/vllm-openai:v0.35.0@sha256:626d4b152473e627bf5e90e91e4e37a654e9e3701c27926e89acec55a6cc3c56\`) installs cleanly across two models (\`Qwen/Qwen2.5-1.5B-Instruct\` and \`Qwen/Qwen2.5-3B-Instruct\`) and both instance-type values files (\`values-g5xl.yaml\` and \`values-g6xl.yaml\`).

| Instance Type | Values File | Model | Capacity & AZ | GPU & Driver | KV Cache Capacity | \`/health\` | \`/v1/chat/completions\` | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
EOF

echo "--> Ensuring cluster starts with 0 GPU nodes..."
wait_for_zero_gpu_nodes ""

for inst in "${INSTANCES[@]}"; do
  if [ "$inst" = "g5.xlarge" ]; then
    values_file="$CHART_DIR/values-g5xl.yaml"
    values_name="values-g5xl.yaml"
  else
    values_file="$CHART_DIR/values-g6xl.yaml"
    values_name="values-g6xl.yaml"
  fi

  PINNED_NODE=""
  LAST_INSTANCE_ID=""

  for idx in "${!MODELS[@]}"; do
    model="${MODELS[$idx]}"
    echo ""
    echo "=== Installing vllm: instance=${inst} (${values_name}) model=${model} ==="

    helm upgrade --install vllm "$CHART_DIR" \
      --namespace "$NAMESPACE" \
      --create-namespace \
      -f "$values_file" \
      --set "model.id=${model}" \
      --wait \
      --timeout 18m

    pod="$(kubectl get pod -n "$NAMESPACE" -l app.kubernetes.io/name=vllm -o jsonpath='{.items[0].metadata.name}')"
    node="$(kubectl get pod -n "$NAMESPACE" "$pod" -o jsonpath='{.spec.nodeName}')"
    actual_inst="$(kubectl get node "$node" -o jsonpath='{.metadata.labels.node\.kubernetes\.io/instance-type}')"
    actual_cap="$(kubectl get node "$node" -o jsonpath='{.metadata.labels.karpenter\.sh/capacity-type}')"
    actual_az="$(kubectl get node "$node" -o jsonpath='{.metadata.labels.topology\.kubernetes\.io/zone}')"
    provider_id="$(kubectl get node "$node" -o jsonpath='{.spec.providerID}')"
    LAST_INSTANCE_ID="${provider_id##*/}"

    if [ "$actual_inst" != "$inst" ]; then
      echo "ERROR: Expected node instance-type '${inst}', got '${actual_inst}'!" >&2
      exit 1
    fi

    # Keep the GPU node warm for the second model on the same instance type.
    if [ "$idx" -eq 0 ]; then
      PINNED_NODE="$node"
      kubectl annotate node "$PINNED_NODE" karpenter.sh/do-not-disrupt=true --overwrite >/dev/null
    fi

    gpu_info="$(kubectl exec -n "$NAMESPACE" "$pod" -- nvidia-smi --query-gpu=name,driver_version --format=csv,noheader | head -n 1 | tr -d '\r')"
    kv_line="$(kubectl logs -n "$NAMESPACE" "$pod" --tail=250 | grep -E 'GPU KV cache size:' | tail -n 1 | sed -E 's/^.*GPU KV cache size: //')"
    [ -z "$kv_line" ] && kv_line="(not found in tail)"

    echo "--> Testing /health, /v1/models, and /v1/chat/completions from system node..."
    client_pod="m22-client-${inst%%.*}-${idx}"
    kubectl delete pod "$client_pod" -n "$NAMESPACE" --ignore-not-found >/dev/null 2>&1 || true
    probe_out="$(kubectl run "$client_pod" \
      --namespace "$NAMESPACE" \
      --rm -i --restart=Never \
      --image="$CURL_IMAGE" \
      --overrides='{"spec":{"nodeSelector":{"workload":"system"}}}' \
      -- sh -c "
        set -eu
        h_code=\$(curl -sS -o /dev/null -w '%{http_code}' http://vllm.inference.svc.cluster.local:8000/health)
        models_json=\$(curl -sS http://vllm.inference.svc.cluster.local:8000/v1/models)
        chat_out=\$(curl -sS -w '\nHTTP_CODE=%{http_code} TIME_S=%{time_total}' \
          -X POST http://vllm.inference.svc.cluster.local:8000/v1/chat/completions \
          -H 'Content-Type: application/json' \
          -d '{\"model\":\"${model}\",\"messages\":[{\"role\":\"user\",\"content\":\"Reply with OK.\"}],\"max_tokens\":16,\"temperature\":0}')
        echo \"HEALTH_CODE=\${h_code}\"
        echo \"MODELS_JSON=\${models_json}\"
        echo \"\$chat_out\"
      ")"

    echo "$probe_out"
    health_code="$(echo "$probe_out" | awk -F= '/^HEALTH_CODE=/{print $2; exit}')"
    chat_meta="$(echo "$probe_out" | grep '^HTTP_CODE=' | tail -n 1)"
    chat_code="$(echo "$chat_meta" | sed -E 's/^HTTP_CODE=([0-9]+).*/\1/')"
    chat_time="$(echo "$chat_meta" | sed -E 's/.*TIME_S=([0-9.]+).*/\1/')"

    if [ "$health_code" != "200" ] || [ "$chat_code" != "200" ]; then
      echo "ERROR: Verification failed for ${inst} + ${model} (health=${health_code}, chat=${chat_code})" >&2
      exit 1
    fi

    if ! echo "$probe_out" | grep -q "\"id\":\"${model}\""; then
      echo "ERROR: /v1/models did not advertise expected model '${model}'" >&2
      exit 1
    fi

    echo "| \`${inst}\` | \`${values_name}\` | \`${model}\` | \`${actual_cap}\` / \`${actual_az}\` | ${gpu_info} | ${kv_line} | HTTP ${health_code} | HTTP ${chat_code} (${chat_time}s) | PASS |" >> "$REPORT_PATH"

    # Scale to 0 cleanly before upgrading to second model on same node (Recreate strategy)
    if [ "$idx" -eq 0 ]; then
      kubectl scale deployment/vllm -n "$NAMESPACE" --replicas=0
      kubectl wait --for=delete pod -n "$NAMESPACE" -l app.kubernetes.io/name=vllm --timeout=3m >/dev/null 2>&1 || true
    fi
  done

  echo "--> Finished both models on ${inst}; releasing node ${PINNED_NODE} (${LAST_INSTANCE_ID})..."
  helm uninstall vllm -n "$NAMESPACE" --wait --timeout 3m
  if [ -n "$PINNED_NODE" ]; then
    kubectl annotate node "$PINNED_NODE" karpenter.sh/do-not-disrupt- >/dev/null 2>&1 || true
    PINNED_NODE=""
  fi
  if [ "$inst" = "g5.xlarge" ]; then
    wait_for_zero_gpu_nodes "$LAST_INSTANCE_ID"
  fi
done

echo ""
echo "=== Milestone 2.2 matrix verification PASSED (4/4) ==="
cat "$REPORT_PATH"
