module "karpenter" {
  source  = "terraform-aws-modules/eks/aws//modules/karpenter"
  version = "21.30.2"

  cluster_name = module.eks.cluster_name

  namespace                       = var.karpenter_namespace
  service_account                 = var.karpenter_service_account
  create_pod_identity_association = true

  # Managed IAM policies cap at 6,144 chars; inline role policy allows 10,240 chars.
  enable_inline_policy = true

  enable_spot_termination = true

  # Deterministic role name matching EC2NodeClass spec.role in platform/karpenter/ec2nodeclass-gpu.yaml.
  node_iam_role_use_name_prefix = false
  node_iam_role_name            = local.karpenter_node_role_name

  node_iam_role_additional_policies = {
    AmazonSSMManagedInstanceCore = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
  }

  tags = local.common_tags
}
