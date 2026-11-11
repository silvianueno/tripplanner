# Data lake bucket with zones (same idea as Lab 10.1):
#   raw/        landing zone: untouched API payloads (audit, re-processing)
#   curated/    clean places as JSON Lines (Athena table places_curated)
#   analytics/  one record per generated itinerary (Athena table itineraries)
#   athena-results/  query results

resource "aws_s3_bucket" "datalake" {
  bucket        = "${var.prefix}-datalake-${local.account_id}"
  force_destroy = true # lab environment: allow terraform destroy with objects inside
}

resource "aws_s3_bucket_public_access_block" "datalake" {
  bucket                  = aws_s3_bucket.datalake.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "datalake" {
  bucket = aws_s3_bucket.datalake.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

# Storage lifecycle: raw data is only kept 90 days, Athena results 7 days.
resource "aws_s3_bucket_lifecycle_configuration" "datalake" {
  bucket = aws_s3_bucket.datalake.id

  rule {
    id     = "expire-raw"
    status = "Enabled"

    filter {
      prefix = "raw/"
    }

    expiration {
      days = 90
    }
  }

  rule {
    id     = "expire-athena-results"
    status = "Enabled"

    filter {
      prefix = "athena-results/"
    }

    expiration {
      days = 7
    }
  }
}
