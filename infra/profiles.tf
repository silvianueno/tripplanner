# Traveller profiles: K-Means model served with SageMaker Serverless Inference (owner: Silvia).
#
#   ml/profiles/train.py -> ml/model/profiles.tar.gz (profiles.json + code/inference.py)
#        -> S3 data lake  models/profiles/<hash>/model.tar.gz
#        -> SageMaker Model on the official scikit-learn serving container
#        -> Endpoint config with serverless_config (pay per request, scales to zero)
#        -> Endpoint, invoked by the API Lambda when a traveller saves her preferences
#           (backend/profiles.py); the profile is stored in DynamoDB, so it is asked once.
#
# Retraining changes the hash: a new model + endpoint config is created and the endpoint is
# updated in place, without redeploying any Lambda.

locals {
  profiles_model_file   = "${path.module}/../ml/model/profiles.tar.gz"
  profiles_endpoint     = "${var.prefix}-profiles"
  profiles_hash         = var.enable_traveller_profiles ? substr(filemd5(local.profiles_model_file), 0, 8) : "disabled"
  profiles_model_key    = "models/profiles/${local.profiles_hash}/model.tar.gz"
  profiles_endpoint_arn = "arn:aws:sagemaker:${var.region}:${local.account_id}:endpoint/${local.profiles_endpoint}"
}

# Official SageMaker scikit-learn image for this region. Our inference.py only needs Python
# (the model is the list of cluster centres), so the container version cannot break it.
data "aws_sagemaker_prebuilt_ecr_image" "sklearn" {
  count = var.enable_traveller_profiles ? 1 : 0

  repository_name = "sagemaker-scikit-learn"
  image_tag       = "1.2-1-cpu-py3"
}

resource "aws_s3_object" "profiles_model" {
  count = var.enable_traveller_profiles ? 1 : 0

  bucket = aws_s3_bucket.datalake.id
  key    = local.profiles_model_key
  source = local.profiles_model_file
  etag   = filemd5(local.profiles_model_file)
}

resource "aws_sagemaker_model" "profiles" {
  count = var.enable_traveller_profiles ? 1 : 0

  name               = "${var.prefix}-profiles-${local.profiles_hash}"
  execution_role_arn = local.sagemaker_role_arn

  primary_container {
    image          = data.aws_sagemaker_prebuilt_ecr_image.sklearn[0].registry_path
    model_data_url = "s3://${aws_s3_object.profiles_model[0].bucket}/${aws_s3_object.profiles_model[0].key}"
    environment = {
      SAGEMAKER_PROGRAM          = "inference.py"
      SAGEMAKER_SUBMIT_DIRECTORY = "/opt/ml/model/code" # code/ inside model.tar.gz
      SAGEMAKER_REGION           = var.region
    }
  }

  depends_on = [aws_iam_role_policy.sagemaker]
}

resource "aws_sagemaker_endpoint_configuration" "profiles" {
  count = var.enable_traveller_profiles ? 1 : 0

  name = "${var.prefix}-profiles-${local.profiles_hash}"

  production_variants {
    variant_name = "AllTraffic"
    model_name   = aws_sagemaker_model.profiles[0].name

    serverless_config {
      max_concurrency   = 1
      memory_size_in_mb = var.profiles_memory_mb
    }
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_sagemaker_endpoint" "profiles" {
  count = var.enable_traveller_profiles ? 1 : 0

  name                 = local.profiles_endpoint
  endpoint_config_name = aws_sagemaker_endpoint_configuration.profiles[0].name
}

output "profiles_endpoint" {
  description = "SageMaker Serverless endpoint of the traveller-profiles model (or disabled)"
  value       = var.enable_traveller_profiles ? aws_sagemaker_endpoint.profiles[0].name : "disabled"
}
