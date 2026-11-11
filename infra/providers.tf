terraform {
  required_version = ">= 1.10.0" # 1.10+ needed for S3 native state locking (use_lockfile)

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
  }

  # Partial configuration (same as Lab 5.3): bucket, key and region come from
  # backend.conf, generated in CI or copied from backend.conf.example.
  backend "s3" {}
}

provider "aws" {
  region = var.region

  # Tags added to every resource: makes cost tracking and clean-up easy.
  default_tags {
    tags = {
      Project   = "tripplanner"
      ManagedBy = "terraform"
      Course    = "esade-cloud-solutions"
    }
  }
}

data "aws_caller_identity" "current" {}

locals {
  account_id = data.aws_caller_identity.current.account_id
}
