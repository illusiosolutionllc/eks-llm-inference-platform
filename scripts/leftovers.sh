#!/usr/bin/env bash
set -euo pipefail

# Checks for any billable AWS resources carrying Project=eks-llm-inference-platform
# (or associated with the cluster/VPC). Prints NOTHING and exits 0 when clean;
# prints each leftover resource and exits 1 if any are found.

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT_TAG="eks-llm-inference-platform"

if [ -f "$ROOT_DIR/.env" ]; then
  set -a
  # shellcheck disable=SC1091
  source "$ROOT_DIR/.env"
  set +a
fi

AWS_REGION="${AWS_REGION:-us-east-1}"
CLUSTER_NAME="${CLUSTER_NAME:-eks-llm-inference}"
export AWS_REGION

if ! aws sts get-caller-identity >/dev/null 2>&1; then
  echo "ERROR: AWS CLI authentication failed; cannot verify leftovers." >&2
  exit 2
fi

findings=()

add_finding() {
  local line="$1"
  local existing
  for existing in "${findings[@]+"${findings[@]}"}"; do
    if [ "$existing" = "$line" ]; then
      return 0
    fi
  done
  findings+=("$line")
}

# 1. EKS cluster
if eks_status="$(aws eks describe-cluster --region "$AWS_REGION" --name "$CLUSTER_NAME" --query 'cluster.status' --output text 2>/dev/null)"; then
  add_finding "eks-cluster	${CLUSTER_NAME}	status=${eks_status}"
fi

# 2. EC2 instances (Project tag or cluster/Karpenter tags)
while IFS=$'\t' read -r iid itype state; do
  [ -n "${iid:-}" ] && add_finding "ec2-instance	${iid}	type=${itype} state=${state}"
done < <(
  {
    aws ec2 describe-instances --region "$AWS_REGION" \
      --filters "Name=tag:Project,Values=${PROJECT_TAG}" "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped" \
      --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]' --output text
    aws ec2 describe-instances --region "$AWS_REGION" \
      --filters "Name=tag:eks:cluster-name,Values=${CLUSTER_NAME}" "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped" \
      --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]' --output text
    aws ec2 describe-instances --region "$AWS_REGION" \
      --filters "Name=tag:karpenter.sh/discovery,Values=${CLUSTER_NAME}" "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped" \
      --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]' --output text
  } | sed '/^$/d' | sort -u
)

# 3. EBS volumes (Project tag or Kubernetes cluster owned tag)
while IFS=$'\t' read -r vid size state; do
  [ -n "${vid:-}" ] && add_finding "ebs-volume	${vid}	size=${size}GiB state=${state}"
done < <(
  {
    aws ec2 describe-volumes --region "$AWS_REGION" \
      --filters "Name=tag:Project,Values=${PROJECT_TAG}" \
      --query 'Volumes[].[VolumeId,Size,State]' --output text
    aws ec2 describe-volumes --region "$AWS_REGION" \
      --filters "Name=tag:kubernetes.io/cluster/${CLUSTER_NAME},Values=owned" \
      --query 'Volumes[].[VolumeId,Size,State]' --output text
  } | sed '/^$/d' | sort -u
)

# 4. NAT gateways (non-deleted)
while IFS=$'\t' read -r natid state; do
  [ -n "${natid:-}" ] && add_finding "nat-gateway	${natid}	state=${state}"
done < <(
  aws ec2 describe-nat-gateways --region "$AWS_REGION" \
    --filter "Name=tag:Project,Values=${PROJECT_TAG}" "Name=state,Values=pending,available,deleting,failed" \
    --query 'NatGateways[].[NatGatewayId,State]' --output text | sed '/^$/d' | sort -u
)

# 5. Load balancers (ELBv2 ALB/NLB/GWLB) — never print raw ARNs (contain account ID)
while IFS=$'\t' read -r lb_arn lb_name lb_type lb_state; do
  [ -z "${lb_arn:-}" ] && continue
  if aws elbv2 describe-tags --region "$AWS_REGION" --resource-arns "$lb_arn" --output text \
    | grep -Eq "(^|[[:space:]])(Project[[:space:]]+${PROJECT_TAG}|kubernetes\.io/cluster/${CLUSTER_NAME}|elbv2\.k8s\.aws/cluster[[:space:]]+${CLUSTER_NAME})($|[[:space:]])"; then
    add_finding "elbv2	${lb_name}	type=${lb_type} state=${lb_state}"
  fi
done < <(
  aws elbv2 describe-load-balancers --region "$AWS_REGION" \
    --query 'LoadBalancers[].[LoadBalancerArn,LoadBalancerName,Type,State.Code]' --output text | sed '/^$/d'
)

# 5b. Classic ELBs
while IFS= read -r clb_name; do
  [ -z "${clb_name:-}" ] && continue
  if aws elb describe-tags --region "$AWS_REGION" --load-balancer-names "$clb_name" --output text \
    | grep -Eq "(^|[[:space:]])(Project[[:space:]]+${PROJECT_TAG}|kubernetes\.io/cluster/${CLUSTER_NAME})($|[[:space:]])"; then
    add_finding "classic-elb	${clb_name}	state=active"
  fi
done < <(
  aws elb describe-load-balancers --region "$AWS_REGION" \
    --query 'LoadBalancerDescriptions[].LoadBalancerName' --output text | tr '\t' '\n' | sed '/^$/d'
)

# 6. Elastic IPs
while IFS=$'\t' read -r alloc_id pub_ip; do
  [ -n "${alloc_id:-}" ] && add_finding "elastic-ip	${alloc_id}	ip=${pub_ip}"
done < <(
  aws ec2 describe-addresses --region "$AWS_REGION" \
    --filters "Name=tag:Project,Values=${PROJECT_TAG}" \
    --query 'Addresses[].[AllocationId,PublicIp]' --output text | sed '/^$/d' | sort -u
)

# 7. EBS snapshots owned by self
while IFS=$'\t' read -r snap_id size state; do
  [ -n "${snap_id:-}" ] && add_finding "ebs-snapshot	${snap_id}	size=${size}GiB state=${state}"
done < <(
  aws ec2 describe-snapshots --region "$AWS_REGION" --owner-ids self \
    --filters "Name=tag:Project,Values=${PROJECT_TAG}" \
    --query 'Snapshots[].[SnapshotId,VolumeSize,State]' --output text | sed '/^$/d' | sort -u
)

# 8. Cluster VPC and anything still inside it
while IFS= read -r vpc_id; do
  [ -z "${vpc_id:-}" ] && continue
  add_finding "vpc	${vpc_id}	project=${PROJECT_TAG}"

  while IFS=$'\t' read -r iid itype state; do
    [ -n "${iid:-}" ] && add_finding "ec2-instance	${iid}	type=${itype} state=${state} vpc=${vpc_id}"
  done < <(
    aws ec2 describe-instances --region "$AWS_REGION" \
      --filters "Name=vpc-id,Values=${vpc_id}" "Name=instance-state-name,Values=pending,running,shutting-down,stopping,stopped" \
      --query 'Reservations[].Instances[].[InstanceId,InstanceType,State.Name]' --output text | sed '/^$/d'
  )

  while IFS=$'\t' read -r natid state; do
    [ -n "${natid:-}" ] && add_finding "nat-gateway	${natid}	state=${state} vpc=${vpc_id}"
  done < <(
    aws ec2 describe-nat-gateways --region "$AWS_REGION" \
      --filter "Name=vpc-id,Values=${vpc_id}" "Name=state,Values=pending,available,deleting,failed" \
      --query 'NatGateways[].[NatGatewayId,State]' --output text | sed '/^$/d'
  )

  while IFS=$'\t' read -r eni_id status; do
    [ -n "${eni_id:-}" ] && add_finding "vpc-eni	${eni_id}	status=${status} vpc=${vpc_id}"
  done < <(
    aws ec2 describe-network-interfaces --region "$AWS_REGION" \
      --filters "Name=vpc-id,Values=${vpc_id}" \
      --query 'NetworkInterfaces[].[NetworkInterfaceId,Status]' --output text | sed '/^$/d'
  )

  while IFS=$'\t' read -r lb_name lb_type lb_state; do
    [ -n "${lb_name:-}" ] && add_finding "elbv2	${lb_name}	type=${lb_type} state=${lb_state} vpc=${vpc_id}"
  done < <(
    aws elbv2 describe-load-balancers --region "$AWS_REGION" \
      --query "LoadBalancers[?VpcId=='${vpc_id}'].[LoadBalancerName,Type,State.Code]" --output text | sed '/^$/d'
  )
done < <(
  {
    aws ec2 describe-vpcs --region "$AWS_REGION" \
      --filters "Name=tag:Project,Values=${PROJECT_TAG}" \
      --query 'Vpcs[].VpcId' --output text
    aws ec2 describe-vpcs --region "$AWS_REGION" \
      --filters "Name=tag:Name,Values=${CLUSTER_NAME}" \
      --query 'Vpcs[].VpcId' --output text
  } | tr '\t' '\n' | sed '/^$/d' | sort -u
)

if [ "${#findings[@]}" -gt 0 ]; then
  printf '%s\n' "${findings[@]}"
  exit 1
fi

exit 0
