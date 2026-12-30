#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TF_DIR="$ROOT_DIR/platform/terraform"

# Load local .env if present (never echo secret values).
if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

AWS_REGION="${AWS_REGION:-us-east-1}"
export AWS_REGION
KARPENTER_CHART_VERSION="1.15.4"
NVIDIA_DEVICE_PLUGIN_VERSION="0.20.2"

if ! aws sts get-caller-identity >/dev/null 2>&1; then
  echo "ERROR: AWS CLI authentication failed. Configure AWS_PROFILE/credentials and retry." >&2
  exit 1
fi

cat <<EOF
=== Billable AWS resources to be created / managed ===
Region: ${AWS_REGION}
Profile: ${AWS_PROFILE:-default}
Tags: Project=eks-llm-inference-platform, Owner=illusio, ManagedBy=terraform (karpenter for GPU nodes)

1. VPC (3 AZs) with 1 NAT Gateway + 1 Elastic IP
2. Amazon EKS control plane (Kubernetes 1.36) + CloudWatch log group (7-day retention)
3. EKS managed node group 'system': 2x t3.medium (ON_DEMAND, 50 GiB gp3 root volumes) + aws-ebs-csi-driver addon
4. Karpenter SQS interruption queue + EventBridge rules + IAM roles + Pod Identity associations (Karpenter, EBS CSI, LiteLLM Bedrock single-model)
5. Karpenter controller (Helm oci://public.ecr.aws/karpenter/karpenter:${KARPENTER_CHART_VERSION}) on system nodes
6. Karpenter EC2NodeClass 'gpu' + NodePool 'gpu-spot' (spot-first with on-demand fallback, limits.cpu=8; 0 GPU nodes until a GPU pod schedules)
7. NVIDIA Kubernetes Device Plugin (Helm nvdp/nvidia-device-plugin:${NVIDIA_DEVICE_PLUGIN_VERSION}) targeting GPU nodes
======================================================
EOF

PLAN_FILE="$(mktemp "${TMPDIR:-/tmp}/eks-up-XXXXXX.tfplan")"
cleanup() {
  rm -f "$PLAN_FILE"
}
trap cleanup EXIT

echo ""
echo "--> Running terraform init & plan..."
terraform -chdir="$TF_DIR" init -input=false
terraform -chdir="$TF_DIR" plan -input=false -var="aws_region=${AWS_REGION}" -out="$PLAN_FILE"

echo ""
read -r -p "Approve terraform apply and Helm addon installs? [y/N] " confirm
if [[ ! "$confirm" =~ ^[Yy]$ ]]; then
  echo "Aborted. No resources were created."
  exit 1
fi

echo "--> Running terraform apply..."
terraform -chdir="$TF_DIR" apply -input=false "$PLAN_FILE"

CLUSTER_NAME="$(terraform -chdir="$TF_DIR" output -raw cluster_name)"
CLUSTER_ENDPOINT="$(terraform -chdir="$TF_DIR" output -raw cluster_endpoint)"
KARPENTER_NAMESPACE="$(terraform -chdir="$TF_DIR" output -raw karpenter_namespace)"
KARPENTER_QUEUE_NAME="$(terraform -chdir="$TF_DIR" output -raw karpenter_queue_name)"
KARPENTER_NODE_ROLE_NAME="$(terraform -chdir="$TF_DIR" output -raw karpenter_node_iam_role_name)"

echo "--> Ensuring EC2 Spot service-linked role exists..."
if ! aws iam get-role --role-name AWSServiceRoleForEC2Spot >/dev/null 2>&1; then
  aws iam create-service-linked-role --aws-service-name spot.amazonaws.com >/dev/null
fi

echo "--> Updating kubeconfig for cluster '${CLUSTER_NAME}' in '${AWS_REGION}'..."
aws eks update-kubeconfig --region "$AWS_REGION" --name "$CLUSTER_NAME"

echo "--> Waiting for system nodes to be Ready..."
kubectl wait --for=condition=Ready nodes -l workload=system --timeout=5m

echo "--> Installing Karpenter ${KARPENTER_CHART_VERSION} into namespace '${KARPENTER_NAMESPACE}'..."
helm upgrade --install karpenter oci://public.ecr.aws/karpenter/karpenter \
  --version "$KARPENTER_CHART_VERSION" \
  --namespace "$KARPENTER_NAMESPACE" \
  --create-namespace \
  --values "$ROOT_DIR/platform/karpenter/values.yaml" \
  --set "settings.clusterName=${CLUSTER_NAME}" \
  --set "settings.clusterEndpoint=${CLUSTER_ENDPOINT}" \
  --set "settings.interruptionQueue=${KARPENTER_QUEUE_NAME}" \
  --wait \
  --timeout 5m

echo "--> Applying Karpenter EC2NodeClass 'gpu' and NodePool 'gpu-spot'..."
sed \
  -e "s|KarpenterNodeRole-eks-llm-inference|${KARPENTER_NODE_ROLE_NAME}|g" \
  -e "s|karpenter.sh/discovery: eks-llm-inference|karpenter.sh/discovery: ${CLUSTER_NAME}|g" \
  "$ROOT_DIR/platform/karpenter/ec2nodeclass-gpu.yaml" | kubectl apply -f -
kubectl apply -f "$ROOT_DIR/platform/karpenter/nodepool-gpu-spot.yaml"

echo "--> Waiting for EC2NodeClass 'gpu' and NodePool 'gpu-spot' to report Ready..."
kubectl wait --for=condition=Ready ec2nodeclass/gpu --timeout=3m
kubectl wait --for=condition=Ready nodepool/gpu-spot --timeout=3m

echo "--> Installing NVIDIA k8s device plugin ${NVIDIA_DEVICE_PLUGIN_VERSION}..."
helm repo add nvdp https://nvidia.github.io/k8s-device-plugin >/dev/null 2>&1 || true
helm repo update nvdp >/dev/null
helm upgrade --install nvidia-device-plugin nvdp/nvidia-device-plugin \
  --version "$NVIDIA_DEVICE_PLUGIN_VERSION" \
  --namespace nvidia-device-plugin \
  --create-namespace \
  --values "$ROOT_DIR/platform/addons/nvidia-device-plugin/values.yaml" \
  --wait \
  --timeout 5m

echo ""
echo "=== Cluster ready ==="
kubectl get nodes -L workload,karpenter.sh/capacity-type,node.kubernetes.io/instance-type
kubectl get ec2nodeclass,nodepool
echo "Reminder: always finish your session with 'make down && make leftovers'."
