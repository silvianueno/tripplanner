# The 4 tables of the team contract (section 5). Serverless, pay per request,
# encrypted at rest by default. One resource block + for_each instead of 4 copies.
#
# members has a Global Secondary Index (GSI) "byMember": the same rows, keyed by the
# Cognito user id instead of the trip id. It answers "which trips is this user in?"
# (GET /trips, the "My trips" list) with one Query instead of scanning the whole table.

locals {
  tables = {
    trips = { hash = "tripId", range = null, range_type = null, ttl = null, gsi = null }
    members = {
      hash = "tripId", range = "memberId", range_type = "S", ttl = null
      gsi = {
        name = "byMember", hash = "memberId", range = "joinedAt", range_type = "N"
        # Only what the list needs is copied into the index (not the preferences): smaller and cheaper.
        non_key_attributes = ["name", "isCreator", "submitted"]
      }
    }
    places      = { hash = "destination", range = "placeId", range_type = "S", ttl = "expiresAt", gsi = null }
    itineraries = { hash = "tripId", range = "version", range_type = "N", ttl = null, gsi = null }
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

  # Sort key of the GSI (its partition key, memberId, is already declared above).
  dynamic "attribute" {
    for_each = each.value.gsi == null ? [] : [each.value.gsi]
    content {
      name = attribute.value.range
      type = attribute.value.range_type
    }
  }

  dynamic "global_secondary_index" {
    for_each = each.value.gsi == null ? [] : [each.value.gsi]
    content {
      name               = global_secondary_index.value.name
      hash_key           = global_secondary_index.value.hash
      range_key          = global_secondary_index.value.range
      projection_type    = "INCLUDE"
      non_key_attributes = global_secondary_index.value.non_key_attributes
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
