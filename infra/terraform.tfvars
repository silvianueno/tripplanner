# Non-sensitive configuration, versioned in Git (GitOps: the repo is the source of truth).
# Secrets (AWS credentials, OpenTripMap key) are NOT here: they are GitHub secrets.

prefix = "tripplanner"
region = "us-east-1"

# Step 0 of the README: can your AWS Academy account create IAM roles?
#   aws iam create-role --role-name tripplanner-test --assume-role-policy-document '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}'
# If it works (then delete it), set this to true.
create_iam_roles = false

# If Bedrock is blocked in your account, set llm_mode = "mock": the app still works with rule-based texts.
llm_mode         = "bedrock"
bedrock_model_id = "amazon.nova-lite-v1:0"

enable_cloudfront = true
enable_analytics  = true
enable_budget     = false
alert_email       = ""
