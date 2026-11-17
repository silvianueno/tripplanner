# Static frontend (plain HTML/JS) in S3.
#   enable_cloudfront = true  -> private bucket, CloudFront CDN with HTTPS and
#                                Origin Access Control (only CloudFront can read)
#   enable_cloudfront = false -> public S3 static website (HTTP), simpler fallback
# Terraform also uploads the files, so a release deploys infra + frontend together.

locals {
  frontend_dir   = "${path.module}/../frontend"
  frontend_files = setsubtract(fileset(local.frontend_dir, "**"), ["config.js"])

  mime_types = {
    html = "text/html; charset=utf-8"
    js   = "application/javascript"
    css  = "text/css"
    svg  = "image/svg+xml"
    png  = "image/png"
    ico  = "image/x-icon"
    json = "application/json"
  }

  frontend_url = var.enable_cloudfront ? "https://${aws_cloudfront_distribution.frontend[0].domain_name}" : "http://${aws_s3_bucket_website_configuration.frontend[0].website_endpoint}"
}

resource "aws_s3_bucket" "frontend" {
  bucket        = "${var.prefix}-frontend-${local.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "frontend" {
  bucket                  = aws_s3_bucket.frontend.id
  block_public_acls       = true
  ignore_public_acls      = true
  block_public_policy     = var.enable_cloudfront
  restrict_public_buckets = var.enable_cloudfront
}

# ------------------------------------------------------------ CloudFront (default)

resource "aws_cloudfront_origin_access_control" "frontend" {
  count = var.enable_cloudfront ? 1 : 0

  name                              = "${var.prefix}-frontend-oac"
  origin_access_control_origin_type = "s3"
  signing_behavior                  = "always"
  signing_protocol                  = "sigv4"
}

resource "aws_cloudfront_distribution" "frontend" {
  count = var.enable_cloudfront ? 1 : 0

  enabled             = true
  comment             = "${var.prefix} frontend"
  default_root_object = "index.html"
  price_class         = "PriceClass_100" # only Europe + North America edge locations (cheapest)

  origin {
    domain_name              = aws_s3_bucket.frontend.bucket_regional_domain_name
    origin_id                = "s3-frontend"
    origin_access_control_id = aws_cloudfront_origin_access_control.frontend[0].id
  }

  default_cache_behavior {
    target_origin_id       = "s3-frontend"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = "658327ea-f89d-4fab-a63d-7e88639e58f6" # AWS managed "CachingOptimized"
    compress               = true
  }

  restrictions {
    geo_restriction {
      restriction_type = "none"
    }
  }

  viewer_certificate {
    cloudfront_default_certificate = true
  }
}

# ------------------------------------------------------------ S3 website (fallback)

resource "aws_s3_bucket_website_configuration" "frontend" {
  count  = var.enable_cloudfront ? 0 : 1
  bucket = aws_s3_bucket.frontend.id

  index_document {
    suffix = "index.html"
  }
}

data "aws_iam_policy_document" "frontend_bucket" {
  dynamic "statement" {
    for_each = var.enable_cloudfront ? [1] : []
    content {
      sid       = "AllowOnlyOurCloudFront"
      actions   = ["s3:GetObject"]
      resources = ["${aws_s3_bucket.frontend.arn}/*"]

      principals {
        type        = "Service"
        identifiers = ["cloudfront.amazonaws.com"]
      }

      condition {
        test     = "StringEquals"
        variable = "AWS:SourceArn"
        values   = [aws_cloudfront_distribution.frontend[0].arn]
      }
    }
  }

  dynamic "statement" {
    for_each = var.enable_cloudfront ? [] : [1]
    content {
      sid       = "PublicReadWebsite"
      actions   = ["s3:GetObject"]
      resources = ["${aws_s3_bucket.frontend.arn}/*"]

      principals {
        type        = "*"
        identifiers = ["*"]
      }
    }
  }
}

resource "aws_s3_bucket_policy" "frontend" {
  bucket     = aws_s3_bucket.frontend.id
  policy     = data.aws_iam_policy_document.frontend_bucket.json
  depends_on = [aws_s3_bucket_public_access_block.frontend]
}

# ------------------------------------------------------------ Files

resource "aws_s3_object" "frontend" {
  for_each = local.frontend_files

  bucket        = aws_s3_bucket.frontend.id
  key           = each.value
  source        = "${local.frontend_dir}/${each.value}"
  etag          = filemd5("${local.frontend_dir}/${each.value}")
  content_type  = lookup(local.mime_types, reverse(split(".", each.value))[0], "application/octet-stream")
  cache_control = "max-age=60"
}

# config.js is generated: it tells the browser where the API and the Cognito client live
# (both are public values: the client has no secret).
locals {
  frontend_config = {
    apiBaseUrl = aws_apigatewayv2_api.http.api_endpoint
    cognito = {
      region   = var.region
      clientId = aws_cognito_user_pool_client.web.id
    }
  }
}

resource "aws_s3_object" "frontend_config" {
  bucket        = aws_s3_bucket.frontend.id
  key           = "config.js"
  content       = "window.TRIPPLANNER_CONFIG = ${jsonencode(local.frontend_config)};\n"
  content_type  = "application/javascript"
  cache_control = "no-cache"
}
