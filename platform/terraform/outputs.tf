output "aws_region" {
  description = "AWS region where the cluster is deployed."
  value       = var.aws_region
}

output "cluster_name" {
  description = "Amazon EKS cluster name."
  value       = module.eks.cluster_name
}

output "cluster_endpoint" {
  description = "Amazon EKS API server endpoint."
  value       = module.eks.cluster_endpoint
}

output "kubernetes_version" {
  description = "Amazon EKS Kubernetes minor version."
  value       = module.eks.cluster_version
}

output "vpc_id" {
  description = "ID of the VPC hosting the cluster."
  value       = module.vpc.vpc_id
}

output "availability_zones" {
  description = "Availability zones configured for the VPC subnets."
  value       = local.azs
}

output "karpenter_namespace" {
  description = "Namespace configured for the Karpenter Pod Identity association."
  value       = module.karpenter.namespace
}

output "karpenter_service_account" {
  description = "ServiceAccount configured for the Karpenter Pod Identity association."
  value       = module.karpenter.service_account
}

output "karpenter_queue_name" {
  description = "SQS queue name for Karpenter spot interruption handling."
  value       = module.karpenter.queue_name
}

output "karpenter_node_iam_role_name" {
  description = "IAM role name assigned to Karpenter-launched EC2 nodes (referenced by EC2NodeClass spec.role)."
  value       = module.karpenter.node_iam_role_name
}

output "gateway_namespace" {
  description = "Kubernetes namespace bound to the LiteLLM Bedrock Pod Identity role."
  value       = var.gateway_namespace
}

output "gateway_service_account" {
  description = "Kubernetes ServiceAccount bound to the LiteLLM Bedrock Pod Identity role."
  value       = var.gateway_service_account
}

output "bedrock_model_id" {
  description = "Amazon Bedrock foundation model ID permitted for the LiteLLM gateway."
  value       = var.bedrock_model_id
}

output "gateway_bedrock_iam_role_name" {
  description = "IAM role name bound to the LiteLLM gateway ServiceAccount via EKS Pod Identity."
  value       = aws_iam_role.litellm_bedrock.name
}
