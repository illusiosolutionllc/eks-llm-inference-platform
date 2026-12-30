#!/usr/bin/env bash
set -euo pipefail

# Installs pinned kube-prometheus-stack (96.13.1), DCGM exporter (4.10.0) with custom
# profiling counters CSV, vLLM & LiteLLM ServiceMonitors, and provisions the Git-tracked
# Grafana dashboard into namespace 'monitoring'.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
MON_DIR="$ROOT_DIR/platform/addons/monitoring"
KPS_VERSION="96.13.1"
DCGM_VERSION="4.10.0"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

cat <<EOF
=== Resources deployed by make monitoring-up ===
1. Namespace 'monitoring' + ephemeral Grafana admin Secret (no secrets committed)
2. kube-prometheus-stack ${KPS_VERSION} (Prometheus + Grafana + kube-state-metrics, all digest-pinned, on system nodes)
3. NVIDIA DCGM exporter ${DCGM_VERSION} (digest-pinned, GPU nodes only) with profiling counters CSV (SM/Tensor/DRAM active + power/VRAM)
4. ServiceMonitors for inference/vllm (/metrics) and gateway/litellm (/metrics)
5. Provisioned Grafana dashboard ConfigMap from platform/addons/monitoring/dashboards/eks-llm-platform-overview.json
================================================
EOF

kubectl apply -f "$MON_DIR/namespace.yaml"

# Create Grafana admin secret if absent (never prints password).
if ! kubectl get secret grafana-admin -n monitoring >/dev/null 2>&1; then
  GRAFANA_PASS="${GRAFANA_ADMIN_PASSWORD:-$(openssl rand -hex 16)}"
  kubectl create secret generic grafana-admin \
    --namespace monitoring \
    --from-literal="admin-user=admin" \
    --from-literal="admin-password=${GRAFANA_PASS}" >/dev/null
  echo "--> Created Secret 'monitoring/grafana-admin'."
fi

# Mirror LiteLLM Postgres password & metrics bearer token into monitoring namespace.
if kubectl get secret litellm-secrets -n gateway >/dev/null 2>&1; then
  PG_PASS="$(kubectl get secret litellm-secrets -n gateway -o jsonpath='{.data.postgres_password}' | base64 -d)"
  MASTER_KEY="$(kubectl get secret litellm-secrets -n gateway -o jsonpath='{.data.master_key}' | base64 -d)"
  kubectl create secret generic grafana-litellm-db \
    --namespace monitoring \
    --from-literal="postgres_password=${PG_PASS}" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  kubectl create secret generic litellm-metrics-auth \
    --namespace monitoring \
    --from-literal="master_key=${MASTER_KEY}" \
    --dry-run=client -o yaml | kubectl apply -f - >/dev/null
  echo "--> Synced LiteLLM Postgres and /metrics Bearer credentials into namespace 'monitoring'."
fi

echo "--> Provisioning Grafana dashboard ConfigMap from Git JSON..."
kubectl create configmap eks-llm-platform-dashboard \
  --namespace monitoring \
  --from-file="eks-llm-platform-overview.json=${MON_DIR}/dashboards/eks-llm-platform-overview.json" \
  --dry-run=client -o yaml \
  | kubectl label --local -f - grafana_dashboard=1 -o yaml \
  | kubectl apply -f -

echo "--> Installing kube-prometheus-stack ${KPS_VERSION}..."
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
helm repo update prometheus-community >/dev/null
helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  --version "$KPS_VERSION" \
  --namespace monitoring \
  --values "$MON_DIR/kube-prometheus-stack-values.yaml" \
  --wait \
  --timeout 10m

echo "--> Installing NVIDIA DCGM exporter ${DCGM_VERSION} (profiling counters CSV)..."
helm repo add gpu-helm-charts https://nvidia.github.io/dcgm-exporter/helm-charts >/dev/null 2>&1 || true
helm repo update gpu-helm-charts >/dev/null
helm upgrade --install dcgm-exporter gpu-helm-charts/dcgm-exporter \
  --version "$DCGM_VERSION" \
  --namespace monitoring \
  --values "$MON_DIR/dcgm-exporter-values.yaml" \
  --wait \
  --timeout 5m

echo "--> Applying vLLM and LiteLLM ServiceMonitors..."
kubectl apply -f "$MON_DIR/servicemonitors.yaml"

echo ""
echo "=== Monitoring stack ready ==="
echo "Grafana port-forward:    kubectl port-forward -n monitoring svc/kube-prometheus-stack-grafana 3000:80"
echo "Prometheus port-forward: kubectl port-forward -n monitoring svc/kube-prometheus-stack-prometheus 9090:9090"
echo "Dashboard UID:           eks-llm-platform-overview"
