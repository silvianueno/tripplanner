# Amazon Cognito: user accounts (email + password) for every traveller.
#
# Authentication (who you are) is Cognito's job: the frontend signs users up and in
# directly against Cognito and receives a signed ID token (JWT). API Gateway verifies
# that token on every route (see api.tf) before the request reaches any Lambda.
# Authorisation (which trips you can see or change) stays in backend/api.py.

resource "aws_cognito_user_pool" "users" {
  name = "${var.prefix}-users"

  # Users sign in with their email; Cognito sends a 6-digit code to verify it.
  username_attributes      = ["email"]
  auto_verified_attributes = ["email"]

  username_configuration {
    case_sensitive = false
  }

  password_policy {
    minimum_length                   = 8
    require_lowercase                = true
    require_numbers                  = true
    require_uppercase                = false
    require_symbols                  = false
    temporary_password_validity_days = 7
  }

  account_recovery_setting {
    recovery_mechanism {
      name     = "verified_email"
      priority = 1
    }
  }

  # Cognito's built-in email sender: no SES setup needed (limited to ~50 emails/day, enough for the MVP).
  email_configuration {
    email_sending_account = "COGNITO_DEFAULT"
  }

  verification_message_template {
    default_email_option = "CONFIRM_WITH_CODE"
    email_subject        = "Your Group Trip Planner code"
    email_message        = "Your verification code is {####}"
  }

  mfa_configuration   = "OFF"
  deletion_protection = "INACTIVE" # so the Destroy workflow can remove it
}

# Public client used by the browser: no client secret (it could not be kept secret in JavaScript).
resource "aws_cognito_user_pool_client" "web" {
  name         = "${var.prefix}-web"
  user_pool_id = aws_cognito_user_pool.users.id

  generate_secret = false
  explicit_auth_flows = [
    "ALLOW_USER_PASSWORD_AUTH", # password sent over HTTPS to Cognito only, never to our API
    "ALLOW_REFRESH_TOKEN_AUTH",
  ]
  prevent_user_existence_errors = "ENABLED" # do not reveal which emails have an account

  id_token_validity      = 60 # minutes
  access_token_validity  = 60 # minutes
  refresh_token_validity = 30 # days
  token_validity_units {
    id_token      = "minutes"
    access_token  = "minutes"
    refresh_token = "days"
  }
}

locals {
  cognito_issuer = "https://cognito-idp.${var.region}.amazonaws.com/${aws_cognito_user_pool.users.id}"
}
