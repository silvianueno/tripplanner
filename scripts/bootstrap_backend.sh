#!/usr/bin/env bash
# One-time setup: create the S3 bucket that stores the Terraform state (Lab 5.3, step 1.2)
# and write infra/backend.conf. Run it with valid AWS Academy credentials.
#
#   export AWS_SHARED_CREDENTIALS_FILE=$(pwd)/credentials   # or export AWS_ACCESS_KEY_ID=... etc.
#   ./scripts/bootstrap_backend.sh
set -euo pipefail

REGION="${AWS_REGION:-us-east-1}"
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
BUCKET="${1:-tripplanner-tfstate-${ACCOUNT_ID}}"

if aws s3api head-bucket --bucket "$BUCKET" 2>/dev/null; then
  echo "Bucket $BUCKET already exists, reusing it."
else
  aws s3 mb "s3://${BUCKET}" --region "$REGION"
fi

# Versioning = we can recover an older state if something goes wrong.
aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
  BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true

cat > "$(dirname "$0")/../infra/backend.conf" << EOF
bucket       = "${BUCKET}"
key          = "tripplanner/terraform.tfstate"
region       = "${REGION}"
use_lockfile = true
EOF

echo
echo "State bucket: ${BUCKET}"
echo "infra/backend.conf written. Next:"
echo "  cd infra && terraform init -backend-config=backend.conf"
echo "  gh variable set s3_bucket --body \"${BUCKET}\"   # so GitHub Actions uses the same state"
