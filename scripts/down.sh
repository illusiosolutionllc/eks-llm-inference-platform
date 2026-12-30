#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="$ROOT_DIR/platform/terraform"
PROJECT_TAG="eks-llm-inference-platform"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_REGION

if ! aws sts get-caller-identity >/dev/null 2>&1; then
  echo "ERROR: AWS CLI authentication failed. Configure AWS_PROFILE/credentials and retry." >&2
  exit 1
fi

CLUSTER_NAME="${CLUSTER_NAME:-$(terraform -chdir="$TF_DIR" output -raw cluster_name 2>/dev/null || echo eks-llm-inference)}"
KARPENTER_NAMESPACE="${KARPENTER_NAMESPACE:-$(terraform -chdir="$TF_DIR" output -raw karpenter_namespace 2>/dev/null || echo kube-system)}"

cat <<EOF
=== Teardown order (prevents orphaned Karpenter GPU instances) ===
Region:  ${AWS_REGION}
Cluster: ${CLUSTER_NAME}

1. Uninstall workload Helm releases, smoke-test pods, and non-system PVCs
2. Delete all Karpenter NodePools and wait until 0 NodeClaims & 0 Karpenter EC2 instances remain
3. Delete all Karpenter EC2NodeClasses
4. Uninstall NVIDIA device plugin and Karpenter Helm releases
5. Run terraform plan -destroy and wait for confirmation before destroying AWS infrastructure
6. Run leftover check (must print nothing)
==================================================================
EOF

read -r -p "Proceed with Kubernetes workload & Karpenter GPU node teardown? [y/N] " confirm_k8s
if [[ ! "$confirm_k8s" =~ ^[Yy]$ ]]; then
  echo "Aborted. Nothing was modified."
  exit 1
fi

helm_uninstall_if_present() {
  local release="$1"
  local ns="$2"
  if helm status "$release" -n "$ns" >/dev/null 2>&1; then
    echo "--> Uninstalling Helm release '${release}' from namespace '${ns}'..."
    helm uninstall "$release" -n "$ns" --wait --timeout 5m || true
  fi
}

if aws eks describe-cluster --region "$AWS_REGION" --name "$CLUSTER_NAME" >/dev/null 2>&1; then
  echo "--> Updating kubeconfig for cluster '${CLUSTER_NAME}'..."
  aws eks update-kubeconfig --region "$AWS_REGION" --name "$CLUSTER_NAME" >/dev/null

  echo "--> Removing workload releases, gateway, monitoring, and test pods..."
  kubectl delete pod gpu-smoke-test -n default --ignore-not-found --wait=false >/dev/null 2>&1 || true
  helm_uninstall_if_present vllm default
  helm_uninstall_if_present vllm inference
  helm_uninstall_if_present litellm gateway
  kubectl delete -f "$ROOT_DIR/platform/addons/gateway/litellm.yaml" --ignore-not-found --timeout=2m >/dev/null 2>&1 || true
  kubectl delete -f "$ROOT_DIR/platform/addons/gateway/postgres.yaml" --ignore-not-found --timeout=2m >/dev/null 2>&1 || true
  kubectl delete -f "$ROOT_DIR/platform/addons/monitoring/servicemonitors.yaml" --ignore-not-found >/dev/null 2>&1 || true
  if kubectl get crd prometheuses.monitoring.coreos.com >/dev/null 2>&1; then
    kubectl delete prometheus --all -n monitoring --ignore-not-found --timeout=2m >/dev/null 2>&1 || true
  fi
  helm_uninstall_if_present dcgm-exporter monitoring
  helm_uninstall_if_present kube-prometheus-stack monitoring

  echo "--> Removing PersistentVolumeClaims in non-system namespaces and waiting for EBS volume cleanup..."
  for ns in $(kubectl get ns -o jsonpath='{.items[*].metadata.name}' 2>/dev/null || true); do
    case "$ns" in
      kube-system|kube-public|kube-node-lease) continue ;;
      *) kubectl delete pvc --all -n "$ns" --ignore-not-found --timeout=3m >/dev/null 2>&1 || true ;;
    esac
  done
  pv_deadline=$((SECONDS + 180))
  while true; do
    pv_left="$(kubectl get pv --no-headers 2>/dev/null | wc -l | tr -d ' ')"
    if [ "$pv_left" = "0" ]; then
      break
    fi
    if [ "$SECONDS" -ge "$pv_deadline" ]; then
      echo "WARNING: ${pv_left} PersistentVolume(s) still releasing after 3 minutes." >&2
      kubectl get pv >&2 || true
      break
    fi
    echo "    Waiting for ${pv_left} PersistentVolume(s) / EBS volume(s) to delete..."
    sleep 5
  done

  if kubectl get crd nodepools.karpenter.sh >/dev/null 2>&1; then
    echo "--> Deleting all Karpenter NodePools (terminating Karpenter GPU nodes first)..."
    kubectl delete nodepools --all --ignore-not-found --wait=true --timeout=10m

    echo "--> Waiting until 0 Karpenter NodeClaims remain..."
    deadline=$((SECONDS + 600))
    while true; do
      remaining="$(kubectl get nodeclaims --no-headers 2>/dev/null | wc -l | tr -d ' ')"
      if [ "$remaining" = "0" ]; then
        break
      fi
      if [ "$SECONDS" -ge "$deadline" ]; then
        echo "ERROR: ${remaining} Karpenter NodeClaim(s) still exist after 10 minutes. Aborting before removing Karpenter/Terraform so instances are not orphaned!" >&2
        kubectl get nodeclaims >&2 || true
        exit 1
      fi
      echo "    Waiting for ${remaining} NodeClaim(s) to terminate..."
      sleep 5
    done
  fi

  echo "--> Verifying 0 Karpenter-managed EC2 instances remain in AWS..."
  deadline=$((SECONDS + 300))
  while true; do
    active_karpenter_ec2="$(aws ec2 describe-instances \
      --region "$AWS_REGION" \
      --filters \
        "Name=tag:Project,Values=${PROJECT_TAG}" \
        "Name=tag-key,Values=karpenter.sh/nodepool" \
        "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped" \
      --query 'Reservations[].Instances[].InstanceId' \
      --output text)"
    if [ -z "$active_karpenter_ec2" ]; then
      break
    fi
    if [ "$SECONDS" -ge "$deadline" ]; then
      echo "ERROR: Karpenter EC2 instances still active (${active_karpenter_ec2}). Aborting before terraform destroy!" >&2
      exit 1
    fi
    echo "    Waiting for EC2 instance(s) to terminate: ${active_karpenter_ec2}"
    sleep 5
  done

  if kubectl get crd ec2nodeclasses.karpenter.k8s.aws >/dev/null 2>&1; then
    echo "--> Deleting all Karpenter EC2NodeClasses..."
    kubectl delete ec2nodeclasses --all --ignore-not-found --wait=true --timeout=5m
  fi

  helm_uninstall_if_present nvidia-device-plugin nvidia-device-plugin
  helm_uninstall_if_present karpenter "$KARPENTER_NAMESPACE"
else
  echo "--> EKS cluster '${CLUSTER_NAME}' not found in '${AWS_REGION}'; skipping Kubernetes teardown."
fi

DESTROY_PLAN="$(mktemp "${TMPDIR:-/tmp}/eks-down-XXXXXX.tfplan")"
cleanup() {
  rm -f "$DESTROY_PLAN"
}
trap cleanup EXIT

echo ""
echo "--> Running terraform plan -destroy..."
terraform -chdir="$TF_DIR" init -input=false
terraform -chdir="$TF_DIR" plan -destroy -input=false -var="aws_region=${AWS_REGION}" -out="$DESTROY_PLAN"

echo ""
read -r -p "Approve terraform destroy of all AWS infrastructure? [y/N] " confirm_tf
if [[ ! "$confirm_tf" =~ ^[Yy]$ ]]; then
  echo "Aborted before terraform destroy."
  exit 1
fi

echo "--> Running terraform destroy..."
terraform -chdir="$TF_DIR" apply -input=false "$DESTROY_PLAN"

echo "--> Running leftover check..."
if "$ROOT_DIR/scripts/leftovers.sh"; then
  echo "Teardown complete: zero billable leftovers detected."
else
  echo "WARNING: Leftover billable resources were found above! Clean them up before ending the session." >&2
  exit 1
fi
