# Trip-complete e-mails: Amazon SNS (pub/sub with message filtering).
#
# One topic for the whole app. The e-mail subscriptions are NOT created here: the api Lambda
# subscribes each traveller's (Cognito-verified) e-mail when they create or join a trip, with
# a filter policy on their Cognito id. When every traveller of a trip has answered, the generator
# publishes the itinerary once and SNS only delivers it to that trip's travellers (backend/notify.py).
# Destroying the topic also deletes its subscriptions.

resource "aws_sns_topic" "trip_ready" {
  name         = "${var.prefix}-trip-ready"
  display_name = "Group Trip Planner" # sender name shown in the e-mails

  # Encryption at rest with the AWS managed key for SNS (no extra IAM or key policy needed).
  kms_master_key_id = "alias/aws/sns"
}
