# API keys live in Secrets Manager, never in code or in GitHub.
# The Lambda reads the value at runtime (places/storage.py -> get_api_key).

resource "aws_secretsmanager_secret" "opentripmap" {
  name                    = "${var.prefix}-opentripmap-api-key"
  description             = "OpenTripMap API key used by the places ETL Lambda"
  recovery_window_in_days = 0 # lab environment: delete immediately on destroy
}

# Optional: only if the key is passed as TF_VAR_opentripmap_api_key (GitHub secret).
# Alternative that keeps the key out of the Terraform state:
#   aws secretsmanager put-secret-value --secret-id tripplanner-opentripmap-api-key --secret-string "<key>"
resource "aws_secretsmanager_secret_version" "opentripmap" {
  count         = nonsensitive(var.opentripmap_api_key != "") ? 1 : 0
  secret_id     = aws_secretsmanager_secret.opentripmap.id
  secret_string = var.opentripmap_api_key
}
