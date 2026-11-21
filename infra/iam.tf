# Least privilege: each Lambda only gets the exact actions on the exact
# resources it needs (theory: Authorization -> least privilege policy, RBAC).
#
# AWS Academy Learner Lab blocks iam:CreateRole, so there we fall back to the
# pre-created LabRole (create_iam_roles = false). The policies below are still
# the documented design and are applied as soon as roles can be created.

locals {
  fn_names = {
    api       = "${var.prefix}-api"
    places    = "${var.prefix}-places-fetcher"
    generator = "${var.prefix}-generator"
  }

  # ARNs built from names (avoids a dependency cycle between roles and functions)
  fn_arns    = { for k, name in local.fn_names : k => "arn:aws:lambda:${var.region}:${local.account_id}:function:${name}" }
  log_arns   = { for k, name in local.fn_names : k => "arn:aws:logs:${var.region}:${local.account_id}:log-group:/aws/lambda/${name}:*" }
  table_arns = { for k, t in aws_dynamodb_table.this : k => t.arn }

  bedrock_resources = [
    "arn:aws:bedrock:*::foundation-model/*",
    "arn:aws:bedrock:*:${local.account_id}:inference-profile/*",
  ]

  policy_documents = {
    api       = data.aws_iam_policy_document.api.json
    places    = data.aws_iam_policy_document.places.json
    generator = data.aws_iam_policy_document.generator.json
  }

  # ARN built directly (no iam:GetRole call, which some Academy accounts block)
  lab_role_arn = "arn:aws:iam::${local.account_id}:role/${var.lab_role_name}"

  lambda_role_arn = {
    for k in keys(local.fn_names) : k => var.create_iam_roles ? aws_iam_role.lambda[k].arn : local.lab_role_arn
  }
}

data "aws_iam_policy_document" "lambda_assume" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "lambda" {
  for_each = { for k, name in local.fn_names : k => name if var.create_iam_roles }

  name               = "${each.value}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume.json
}

resource "aws_iam_role_policy" "lambda" {
  for_each = { for k, doc in local.policy_documents : k => doc if var.create_iam_roles }

  name   = "${local.fn_names[each.key]}-policy"
  role   = aws_iam_role.lambda[each.key].id
  policy = each.value
}

# ------------------------------------------------------------ API function

data "aws_iam_policy_document" "api" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [local.log_arns.api]
  }

  statement {
    sid       = "TripData"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"]
    resources = [local.table_arns.trips, local.table_arns.members, local.table_arns.itineraries]
  }

  # "My trips" (GET /trips): query the members GSI by user, then read those trips in one batch.
  statement {
    sid       = "MyTrips"
    actions   = ["dynamodb:Query", "dynamodb:BatchGetItem"]
    resources = ["${local.table_arns.members}/index/byMember", local.table_arns.trips]
  }

  statement {
    sid       = "ReadPlacesCache"
    actions   = ["dynamodb:Query"]
    resources = [local.table_arns.places]
  }

  statement {
    sid       = "StartAsyncPipelines"
    actions   = ["lambda:InvokeFunction"]
    resources = [local.fn_arns.places, local.fn_arns.generator]
  }

  statement {
    sid       = "ParseFreeTextWithLLM"
    actions   = ["bedrock:InvokeModel"]
    resources = local.bedrock_resources
  }

  statement {
    sid       = "SubscribeTravellerEmails"
    actions   = ["sns:Subscribe"]
    resources = [aws_sns_topic.trip_ready.arn]
  }

  dynamic "statement" {
    for_each = var.enable_satisfaction_model ? [1] : []
    content {
      sid       = "PredictGroupSatisfaction"
      actions   = ["sagemaker:InvokeEndpoint"]
      resources = [local.satisfaction_endpoint_arn]
    }
  }

  dynamic "statement" {
    for_each = var.enable_traveller_profiles ? [1] : []
    content {
      sid       = "AssignTravellerProfile"
      actions   = ["sagemaker:InvokeEndpoint"]
      resources = [local.profiles_endpoint_arn]
    }
  }
}

# ------------------------------------------------------------ Places ETL function

data "aws_iam_policy_document" "places" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [local.log_arns.places]
  }

  statement {
    sid       = "LoadPlacesCache"
    actions   = ["dynamodb:Query", "dynamodb:PutItem", "dynamodb:BatchWriteItem"]
    resources = [local.table_arns.places]
  }

  statement {
    sid       = "WriteLandingAndCuratedZones"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.datalake.arn}/raw/*", "${aws_s3_bucket.datalake.arn}/curated/*"]
  }

  statement {
    sid       = "ReadApiKey"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = [aws_secretsmanager_secret.opentripmap.arn]
  }
}

# ------------------------------------------------------------ Generator function

data "aws_iam_policy_document" "generator" {
  statement {
    sid       = "WriteOwnLogs"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = [local.log_arns.generator]
  }

  statement {
    sid       = "TripData"
    actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"]
    resources = [local.table_arns.trips, local.table_arns.members, local.table_arns.itineraries]
  }

  statement {
    sid       = "ReadPlacesCache"
    actions   = ["dynamodb:Query"]
    resources = [local.table_arns.places]
  }

  statement {
    sid       = "RefillPlacesIfEmpty"
    actions   = ["lambda:InvokeFunction"]
    resources = [local.fn_arns.places]
  }

  statement {
    sid       = "WriteItineraryWithLLM"
    actions   = ["bedrock:InvokeModel"]
    resources = local.bedrock_resources
  }

  statement {
    sid       = "WriteAnalyticsZone"
    actions   = ["s3:PutObject"]
    resources = ["${aws_s3_bucket.datalake.arn}/analytics/*"]
  }

  statement {
    sid       = "EmailCompletedTrip"
    actions   = ["sns:Publish"]
    resources = [aws_sns_topic.trip_ready.arn]
  }
}
