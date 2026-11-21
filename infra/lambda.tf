# One zip with the 4 Python packages, built by Terraform itself (no build step):
# every .py / .json file of backend, places, scoring and llm except the tests.
# The 3 functions share the zip and only differ in their handler.

locals {
  python_packages = ["backend", "places", "scoring", "llm", "ml"]

  lambda_sources = toset(flatten([
    for pkg in local.python_packages : [
      for f in fileset("${path.module}/../${pkg}", "**") : "${pkg}/${f}"
      if !startswith(f, "tests/") && (endswith(f, ".py") || endswith(f, ".json"))
    ]
  ]))

  functions = {
    api       = { handler = "backend.api.handler", timeout = 29, memory = 256 }
    places    = { handler = "places.fetcher.handler", timeout = 120, memory = 256 }
    generator = { handler = "backend.worker.handler", timeout = 300, memory = 512 }
  }

  lambda_env = {
    TRIPS_TABLE             = aws_dynamodb_table.this["trips"].name
    MEMBERS_TABLE           = aws_dynamodb_table.this["members"].name
    PLACES_TABLE            = aws_dynamodb_table.this["places"].name
    ITINERARIES_TABLE       = aws_dynamodb_table.this["itineraries"].name
    DATALAKE_BUCKET         = aws_s3_bucket.datalake.bucket
    PLACES_FUNCTION_NAME    = local.fn_names.places
    GENERATOR_FUNCTION_NAME = local.fn_names.generator
    OPENTRIPMAP_SECRET_ARN  = aws_secretsmanager_secret.opentripmap.arn
    FRONTEND_URL            = local.frontend_url
    TRIP_TOPIC_ARN          = aws_sns_topic.trip_ready.arn
    LLM_MODE                = var.llm_mode
    BEDROCK_MODEL_ID        = var.bedrock_model_id
    PLACES_TTL_DAYS         = tostring(var.places_ttl_days)
    LOG_LEVEL               = "INFO"
    SATISFACTION_ENDPOINT   = var.enable_satisfaction_model ? aws_sagemaker_endpoint.satisfaction[0].name : ""
    PROFILES_ENDPOINT       = var.enable_traveller_profiles ? aws_sagemaker_endpoint.profiles[0].name : ""
  }
}

data "archive_file" "lambda" {
  type        = "zip"
  output_path = "${path.module}/.build/lambda.zip"

  dynamic "source" {
    for_each = local.lambda_sources
    content {
      content  = file("${path.module}/../${source.value}")
      filename = source.value
    }
  }
}

# Created explicitly so Terraform controls retention and deletes them on destroy.
resource "aws_cloudwatch_log_group" "lambda" {
  for_each = local.fn_names

  name              = "/aws/lambda/${each.value}"
  retention_in_days = var.log_retention_days
}

resource "aws_lambda_function" "fn" {
  for_each = local.functions

  function_name    = local.fn_names[each.key]
  role             = local.lambda_role_arn[each.key]
  runtime          = var.lambda_runtime
  handler          = each.value.handler
  timeout          = each.value.timeout
  memory_size      = each.value.memory
  filename         = data.archive_file.lambda.output_path
  source_code_hash = data.archive_file.lambda.output_base64sha256

  environment {
    variables = local.lambda_env
  }

  depends_on = [aws_cloudwatch_log_group.lambda, aws_iam_role_policy.lambda]
}

# Async invocations: never retry the generator (it would pay the LLM twice and
# it already stores status = failed); retry the places ETL once.
resource "aws_lambda_function_event_invoke_config" "generator" {
  function_name                = aws_lambda_function.fn["generator"].function_name
  maximum_retry_attempts       = 0
  maximum_event_age_in_seconds = 600
}

resource "aws_lambda_function_event_invoke_config" "places" {
  function_name                = aws_lambda_function.fn["places"].function_name
  maximum_retry_attempts       = 1
  maximum_event_age_in_seconds = 900
}
