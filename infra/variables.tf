variable "prefix" {
  description = "Prefix for every resource name (team contract: tripplanner-)"
  type        = string
  default     = "tripplanner"
}

variable "region" {
  description = "AWS region. AWS Academy only allows us-east-1 / us-west-2; us-east-1 has the most Bedrock models"
  type        = string
  default     = "us-east-1"
}

# ------------------------------------------------------------------ IAM

variable "create_iam_roles" {
  description = "true = one least-privilege role per Lambda. false = reuse the pre-created LabRole (AWS Academy Learner Lab cannot create roles)"
  type        = bool
  default     = false
}

variable "lab_role_name" {
  description = "Existing role used when create_iam_roles = false"
  type        = string
  default     = "LabRole"
}

# ------------------------------------------------------------------ LLM

variable "llm_mode" {
  description = "bedrock = call Amazon Bedrock. mock = rule-based texts only (if Bedrock is blocked in the account)"
  type        = string
  default     = "bedrock"

  validation {
    condition     = contains(["bedrock", "mock"], var.llm_mode)
    error_message = "llm_mode must be bedrock or mock."
  }
}

variable "bedrock_model_id" {
  description = "Bedrock model used through the Converse API"
  type        = string
  default     = "amazon.nova-lite-v1:0"
}

# ------------------------------------------------------------------ Places

variable "opentripmap_api_key" {
  description = "Optional OpenTripMap API key. Empty = the places ETL uses the curated seed data"
  type        = string
  default     = ""
  sensitive   = true
}

variable "places_ttl_days" {
  description = "How long cached places live in DynamoDB before the TTL deletes them"
  type        = number
  default     = 7
}

# ------------------------------------------------------------------ Frontend / API

variable "enable_cloudfront" {
  description = "true = private S3 bucket behind CloudFront (HTTPS). false = public S3 static website (HTTP only)"
  type        = bool
  default     = true
}

variable "extra_cors_origins" {
  description = "Extra origins allowed to call the API (local development)"
  type        = list(string)
  default     = ["http://localhost:8000"]
}

variable "api_throttle_rate" {
  description = "Steady-state requests per second allowed by API Gateway"
  type        = number
  default     = 10
}

variable "api_throttle_burst" {
  description = "Burst of requests allowed by API Gateway"
  type        = number
  default     = 20
}

variable "lambda_runtime" {
  description = "Python runtime for all functions"
  type        = string
  default     = "python3.12"
}

# ------------------------------------------------------------------ Data / monitoring / cost

variable "enable_analytics" {
  description = "Create the Glue Data Catalog tables and Athena workgroup over the data lake"
  type        = bool
  default     = true
}

variable "log_retention_days" {
  description = "CloudWatch Logs retention"
  type        = number
  default     = 14
}

variable "alert_email" {
  description = "If set, Lambda error alarms are e-mailed here (SNS). Confirm the subscription e-mail"
  type        = string
  default     = ""
}

variable "enable_budget" {
  description = "Create an AWS Budgets alert (usually NOT allowed in AWS Academy, keep false there)"
  type        = bool
  default     = false
}

variable "budget_limit_usd" {
  description = "Monthly budget for the alert"
  type        = number
  default     = 20
}
