variable "aws_region" {
  description = "AWS region for the VPC, EKS cluster, and Karpenter resources."
  type        = string
  default     = "us-east-1"
}

variable "aws_profile" {
  description = "Optional AWS CLI profile name. Leave null to inherit AWS_PROFILE or default credentials."
  type        = string
  default     = null
}

variable "cluster_name" {
  description = "Name of the EKS cluster and karpenter.sh/discovery tag value."
  type        = string
  default     = "eks-llm-inference"
}

variable "kubernetes_version" {
  description = "Amazon EKS Kubernetes minor version (must be in AWS standard support)."
  type        = string
  default     = "1.36"
}

variable "vpc_cidr" {
  description = "CIDR block for the cluster VPC."
  type        = string
  default     = "10.0.0.0/16"
}

variable "availability_zones" {
  description = "Optional explicit list of 3 availability zones. Defaults to the first 3 available AZs in the region (excluding us-east-1e in us-east-1)."
  type        = list(string)
  default     = []
}

variable "system_node_instance_types" {
  description = "Instance types for the non-GPU EKS managed node group hosting system pods and Karpenter."
  type        = list(string)
  default     = ["t3.medium"]
}

variable "system_node_min_size" {
  description = "Minimum number of system nodes."
  type        = number
  default     = 2
}

variable "system_node_desired_size" {
  description = "Desired number of system nodes."
  type        = number
  default     = 2
}

variable "system_node_max_size" {
  description = "Maximum number of system nodes."
  type        = number
  default     = 3
}

variable "endpoint_public_access_cidrs" {
  description = "CIDR blocks allowed to reach the public EKS API server endpoint."
  type        = list(string)
  default     = ["0.0.0.0/0"]
}

variable "additional_admin_principal_arns" {
  description = "Optional map of label => IAM principal ARN granted AmazonEKSClusterAdminPolicy via EKS Access Entries (in addition to the Terraform caller)."
  type        = map(string)
  default     = {}
}

variable "karpenter_namespace" {
  description = "Kubernetes namespace where the Karpenter controller is installed (must match the Pod Identity association)."
  type        = string
  default     = "kube-system"
}

variable "karpenter_service_account" {
  description = "Kubernetes ServiceAccount used by the Karpenter controller."
  type        = string
  default     = "karpenter"
}

variable "enable_kms_encryption" {
  description = "Create a customer-managed KMS key for EKS secrets envelope encryption. Disabled by default during Milestone 1 to keep teardown zero-cost and instant."
  type        = bool
  default     = false
}

variable "gateway_namespace" {
  description = "Kubernetes namespace hosting the LiteLLM gateway (must match the Pod Identity association)."
  type        = string
  default     = "gateway"
}

variable "gateway_service_account" {
  description = "Kubernetes ServiceAccount used by the LiteLLM gateway pod."
  type        = string
  default     = "litellm"
}

variable "bedrock_model_id" {
  description = "Single small Amazon Bedrock foundation model ID the LiteLLM gateway IAM role is permitted to invoke."
  type        = string
  default     = "amazon.nova-micro-v1:0"
}
