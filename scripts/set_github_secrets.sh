#!/usr/bin/env bash
# AWS Academy credentials expire with every lab session (about 4 hours).
# Run this after "Start Lab" to refresh the GitHub Actions secrets (Lab 5.3, step 1.6).
#
#   1. In AWS Academy: AWS Details > AWS CLI > copy the 3 lines into a file named "credentials"
#   2. ./scripts/set_github_secrets.sh credentials            (repo detected from the git remote)
#      ./scripts/set_github_secrets.sh credentials owner/repo
set -euo pipefail

CREDS_FILE="${1:-credentials}"
REPO_ARG=()
if [[ $# -ge 2 ]]; then REPO_ARG=(--repo "$2"); fi

get() { grep -i "^$1" "$CREDS_FILE" | head -1 | cut -d= -f2- | tr -d ' \r'; }

KEY_ID="$(get aws_access_key_id)"
SECRET="$(get aws_secret_access_key)"
TOKEN="$(get aws_session_token)"

if [[ -z "$KEY_ID" || -z "$SECRET" || -z "$TOKEN" ]]; then
  echo "Could not read the 3 values from $CREDS_FILE" >&2
  exit 1
fi

gh secret set AWS_ACCESS_KEY_ID --app actions --body "$KEY_ID" ${REPO_ARG[@]+"${REPO_ARG[@]}"}
gh secret set AWS_SECRET_ACCESS_KEY --app actions --body "$SECRET" ${REPO_ARG[@]+"${REPO_ARG[@]}"}
gh secret set AWS_SESSION_TOKEN --app actions --body "$TOKEN" ${REPO_ARG[@]+"${REPO_ARG[@]}"}
echo "GitHub secrets updated. They are valid until your AWS Academy session ends."
