# Group-satisfaction model served with Amazon SageMaker Serverless Inference (owner: Silvia).
#
# Optional: everything here is created only when enable_satisfaction_model = true.
#
#   ml/train_model.py -> ml/model/model.tar.gz (committed, ~100 KB)
#        -> S3 data lake  models/satisfaction/<hash>/model.tar.gz
#        -> SageMaker Model (built-in XGBoost 1.7-1 container)
#        -> Endpoint config with serverless_config (no instance running 24 h:
#           pay per request, scales to zero, cold start of a few seconds)
#        -> Endpoint, invoked by the API Lambda (backend/forecast.py)
#
# The hash of the artifact is part of the names: retraining the model creates a
# new model + endpoint config and updates the endpoint in place (no downtime).

locals {
  satisfaction_model_file = "${path.module}/../ml/model/model.tar.gz"
  satisfaction_endpoint   = "${var.prefix}-satisfaction"
  satisfaction_hash       = var.enable_satisfaction_model ? substr(try(filemd5(local.satisfaction_model_file), "nomodel0"), 0, 8) : "disabled"
  satisfaction_model_key  = "models/satisfaction/${local.satisfaction_hash}/model.tar.gz"

  satisfaction_endpoint_arn = "arn:aws:sagemaker:${var.region}:${local.account_id}:endpoint/${local.satisfaction_endpoint}"
  sagemaker_role_arn        = var.create_iam_roles ? one(aws_iam_role.sagemaker[*].arn) : local.lab_role_arn

  # The SageMaker role is shared by every model we serve (satisfaction, traveller profiles)
  any_sagemaker_model = var.enable_satisfaction_model || var.enable_traveller_profiles
}

# Official image of the built-in algorithm for the current region
data "aws_sagemaker_prebuilt_ecr_image" "xgboost" {
  count = var.enable_satisfaction_model ? 1 : 0

  repository_name = "sagemaker-xgboost"
  image_tag       = "1.7-1"
}

resource "aws_s3_object" "satisfaction_model" {
  count = var.enable_satisfaction_model ? 1 : 0

  bucket = aws_s3_bucket.datalake.id
  key    = local.satisfaction_model_key
  source = local.satisfaction_model_file
  etag   = filemd5(local.satisfaction_model_file)
}

# ------------------------------------------------------------ role assumed by SageMaker
# (AWS Academy: create_iam_roles = false -> LabRole, like the Lambdas)

data "aws_iam_policy_document" "sagemaker_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["sagemaker.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "sagemaker" {
  statement {
    sid       = "ReadModelArtifact"
    actions   = ["s3:GetObject"]
    resources = ["${aws_s3_bucket.datalake.arn}/models/satisfaction/*", "${aws_s3_bucket.datalake.arn}/models/profiles/*"]
  }

  statement {
    sid       = "PullBuiltInContainer"
    actions   = ["ecr:GetAuthorizationToken", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer", "ecr:BatchCheckLayerAvailability"]
    resources = ["*"]
  }

  statement {
    sid     = "WriteEndpointLogs"
    actions = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = [
      "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/sagemaker/Endpoints/${local.satisfaction_endpoint}:*",
      "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/sagemaker/Endpoints/${local.profiles_endpoint}:*",
    ]
  }

  statement {
    sid       = "PublishMetrics"
    actions   = ["cloudwatch:PutMetricData"]
    resources = ["*"]
  }
}

resource "aws_iam_role" "sagemaker" {
  count = local.any_sagemaker_model && var.create_iam_roles ? 1 : 0

  name               = "${var.prefix}-sagemaker-role"
  assume_role_policy = data.aws_iam_policy_document.sagemaker_assume.json
}

resource "aws_iam_role_policy" "sagemaker" {
  count = local.any_sagemaker_model && var.create_iam_roles ? 1 : 0

  name   = "${var.prefix}-sagemaker-policy"
  role   = aws_iam_role.sagemaker[0].id
  policy = data.aws_iam_policy_document.sagemaker.json
}

# ------------------------------------------------------------ model -> config -> endpoint

resource "aws_sagemaker_model" "satisfaction" {
  count = var.enable_satisfaction_model ? 1 : 0

  name               = "${var.prefix}-satisfaction-${local.satisfaction_hash}"
  execution_role_arn = local.sagemaker_role_arn

  primary_container {
    image          = data.aws_sagemaker_prebuilt_ecr_image.xgboost[0].registry_path
    model_data_url = "s3://${aws_s3_object.satisfaction_model[0].bucket}/${aws_s3_object.satisfaction_model[0].key}"
  }

  depends_on = [aws_iam_role_policy.sagemaker]
}

resource "aws_sagemaker_endpoint_configuration" "satisfaction" {
  count = var.enable_satisfaction_model ? 1 : 0

  name = "${var.prefix}-satisfaction-${local.satisfaction_hash}"

  production_variants {
    variant_name = "AllTraffic"
    model_name   = aws_sagemaker_model.satisfaction[0].name

    serverless_config {
      max_concurrency   = var.satisfaction_max_concurrency
      memory_size_in_mb = var.satisfaction_memory_mb
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_sagemaker_endpoint" "satisfaction" {
  count = var.enable_satisfaction_model ? 1 : 0

  name                 = local.satisfaction_endpoint
  endpoint_config_name = aws_sagemaker_endpoint_configuration.satisfaction[0].name
}

output "satisfaction_endpoint" {
  description = "SageMaker Serverless endpoint of the group-satisfaction model (or disabled)"
  value       = var.enable_satisfaction_model ? aws_sagemaker_endpoint.satisfaction[0].name : "disabled"
}
