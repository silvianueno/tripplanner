# The 4 tables of the team contract (section 5). Serverless, pay per request,
# encrypted at rest by default. One resource block + for_each instead of 4 copies.

locals {
  tables = {
    trips       = { hash = "tripId", range = null, range_type = null, ttl = null }
    members     = { hash = "tripId", range = "memberId", range_type = "S", ttl = null }
    places      = { hash = "destination", range = "placeId", range_type = "S", ttl = "expiresAt" }
    itineraries = { hash = "tripId", range = "version", range_type = "N", ttl = null }
  }
}

resource "aws_dynamodb_table" "this" {
  for_each = local.tables

  name         = "${var.prefix}-${each.key}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = each.value.hash
  range_key    = each.value.range

  attribute {
    name = each.value.hash
    type = "S"
  }

  dynamic "attribute" {
    for_each = each.value.range == null ? [] : [each.value]
    content {
      name = attribute.value.range
      type = attribute.value.range_type
    }
  }

  # Places cache: DynamoDB deletes expired items automatically (free).
  dynamic "ttl" {
    for_each = each.value.ttl == null ? [] : [each.value.ttl]
    content {
      attribute_name = ttl.value
      enabled        = true
    }
  }
}
