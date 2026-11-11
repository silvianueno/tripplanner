# Monitoring and cost control.
#   * CloudWatch alarm per Lambda on errors -> SNS e-mail (if alert_email is set)
#   * Optional AWS Budgets alert (normally blocked in AWS Academy, which already
#     tracks the credit; keep enable_budget = false there)

resource "aws_sns_topic" "alerts" {
  count = var.alert_email != "" ? 1 : 0
  name  = "${var.prefix}-alerts"
}

resource "aws_sns_topic_subscription" "alerts_email" {
  count     = var.alert_email != "" ? 1 : 0
  topic_arn = aws_sns_topic.alerts[0].arn
  protocol  = "email"
  endpoint  = var.alert_email
}

resource "aws_cloudwatch_metric_alarm" "lambda_errors" {
  for_each = local.fn_names

  alarm_name          = "${each.value}-errors"
  alarm_description   = "The ${each.value} Lambda raised errors in the last 5 minutes"
  namespace           = "AWS/Lambda"
  metric_name         = "Errors"
  dimensions          = { FunctionName = each.value }
  statistic           = "Sum"
  period              = 300
  evaluation_periods  = 1
  threshold           = 1
  comparison_operator = "GreaterThanOrEqualToThreshold"
  treat_missing_data  = "notBreaching"
  alarm_actions       = aws_sns_topic.alerts[*].arn

  depends_on = [aws_lambda_function.fn]
}

resource "aws_budgets_budget" "monthly" {
  count = var.enable_budget && var.alert_email != "" ? 1 : 0

  name         = "${var.prefix}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.budget_limit_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 80
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.alert_email]
  }
}
