data "aws_iam_policy_document" "litellm_bedrock_assume" {
  statement {
    effect = "Allow"

    principals {
      type        = "Service"
      identifiers = ["pods.eks.amazonaws.com"]
    }

    actions = [
      "sts:AssumeRole",
      "sts:TagSession",
    ]
  }
}

data "aws_iam_policy_document" "litellm_bedrock_invoke" {
  statement {
    sid    = "InvokeSingleBedrockModel"
    effect = "Allow"
    actions = [
      "bedrock:InvokeModel",
      "bedrock:InvokeModelWithResponseStream",
    ]
    resources = [
      "arn:aws:bedrock:${var.aws_region}::foundation-model/${var.bedrock_model_id}",
    ]
  }
}

resource "aws_iam_role" "litellm_bedrock" {
  name               = "${var.cluster_name}-litellm-bedrock"
  assume_role_policy = data.aws_iam_policy_document.litellm_bedrock_assume.json
  tags               = local.common_tags
}

resource "aws_iam_role_policy" "litellm_bedrock" {
  name   = "invoke-single-bedrock-model"
  role   = aws_iam_role.litellm_bedrock.id
  policy = data.aws_iam_policy_document.litellm_bedrock_invoke.json
}

resource "aws_eks_pod_identity_association" "litellm_bedrock" {
  cluster_name    = module.eks.cluster_name
  namespace       = var.gateway_namespace
  service_account = var.gateway_service_account
  role_arn        = aws_iam_role.litellm_bedrock.arn
  tags            = local.common_tags
}
