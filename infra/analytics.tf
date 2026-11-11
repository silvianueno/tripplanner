# Analytics layer over the data lake (theory: Data Processing - Glue Data
# Catalog + Athena, schema-on-read). Tables are declared directly, no crawler
# needed. Query them in Athena > Query editor > workgroup tripplanner-analytics.

locals {
  analytics_db = replace("${var.prefix}_analytics", "-", "_")

  itinerary_columns = tomap({
    trip_id                 = "string"
    version                 = "bigint"
    destination             = "string"
    generated_at            = "bigint"
    days                    = "int"
    members                 = "int"
    activities              = "int"
    group_score             = "double"
    min_member_satisfaction = "double"
    max_member_satisfaction = "double"
    conflicts               = "int"
    conflicts_included      = "int"
    llm_mode                = "string"
  })

  place_columns = tomap({
    id          = "string"
    name        = "string"
    category    = "string"
    lat         = "double"
    lon         = "double"
    rating      = "double"
    pricelevel  = "int"
    durationmin = "int"
    description = "string"
    destination = "string"
  })

  athena_tables = {
    itineraries    = { prefix = "analytics/itineraries/", columns = local.itinerary_columns }
    places_curated = { prefix = "curated/places/", columns = local.place_columns }
  }
}

resource "aws_glue_catalog_database" "analytics" {
  count = var.enable_analytics ? 1 : 0
  name  = local.analytics_db
}

resource "aws_glue_catalog_table" "tables" {
  for_each = { for name, t in local.athena_tables : name => t if var.enable_analytics }

  name          = each.key
  database_name = aws_glue_catalog_database.analytics[0].name
  table_type    = "EXTERNAL_TABLE"

  parameters = {
    EXTERNAL       = "TRUE"
    classification = "json"
  }

  storage_descriptor {
    location      = "s3://${aws_s3_bucket.datalake.bucket}/${each.value.prefix}"
    input_format  = "org.apache.hadoop.mapred.TextInputFormat"
    output_format = "org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat"

    ser_de_info {
      serialization_library = "org.openx.data.jsonserde.JsonSerDe"
    }

    dynamic "columns" {
      for_each = each.value.columns
      content {
        name = columns.key
        type = columns.value
      }
    }
  }
}

resource "aws_athena_workgroup" "analytics" {
  count         = var.enable_analytics ? 1 : 0
  name          = "${var.prefix}-analytics"
  force_destroy = true

  configuration {
    enforce_workgroup_configuration = true

    result_configuration {
      output_location = "s3://${aws_s3_bucket.datalake.bucket}/athena-results/"
    }
  }
}

resource "aws_athena_named_query" "group_score_by_destination" {
  count     = var.enable_analytics ? 1 : 0
  name      = "group-score-by-destination"
  workgroup = aws_athena_workgroup.analytics[0].name
  database  = aws_glue_catalog_database.analytics[0].name
  query     = <<-SQL
    SELECT destination,
           COUNT(*)                                AS itineraries,
           ROUND(AVG(group_score), 2)              AS avg_group_score,
           ROUND(AVG(min_member_satisfaction), 2)  AS avg_worst_member,
           SUM(conflicts)                          AS conflicts_detected
    FROM itineraries
    GROUP BY destination
    ORDER BY itineraries DESC;
  SQL
}

resource "aws_athena_named_query" "places_per_category" {
  count     = var.enable_analytics ? 1 : 0
  name      = "places-per-category"
  workgroup = aws_athena_workgroup.analytics[0].name
  database  = aws_glue_catalog_database.analytics[0].name
  query     = <<-SQL
    SELECT destination, category, COUNT(*) AS places, ROUND(AVG(rating), 2) AS avg_rating
    FROM places_curated
    GROUP BY destination, category
    ORDER BY destination, places DESC;
  SQL
}
