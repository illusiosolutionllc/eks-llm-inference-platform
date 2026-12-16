data "aws_availability_zones" "available" {
  state         = "available"
  exclude_names = var.aws_region == "us-east-1" ? ["us-east-1e"] : []

  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

locals {
  azs = length(var.availability_zones) > 0 ? var.availability_zones : slice(data.aws_availability_zones.available.names, 0, 3)

  common_tags = {
    Project   = "eks-llm-inference-platform"
    Owner     = "illusio"
    ManagedBy = "terraform"
  }

  karpenter_node_role_name = "KarpenterNodeRole-${var.cluster_name}"
}
