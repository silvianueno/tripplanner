# ------------------------------------------------------------------ SageMaker (group-satisfaction model)

variable "enable_satisfaction_model" {
  description = "true = deploy the satisfaction model on a SageMaker Serverless endpoint and show the warning in the app. false = app without the warning (like llm_mode = mock)"
  type        = bool
  default     = false
}

variable "satisfaction_max_concurrency" {
  description = "Max concurrent requests of the serverless endpoint (1 is enough for the course; must fit the account quota)"
  type        = number
  default     = 1
}

variable "satisfaction_memory_mb" {
  description = "Memory of the serverless endpoint: 1024-6144 in steps of 1024"
  type        = number
  default     = 2048
}

# ------------------------------------------------------------------ SageMaker (traveller profiles, K-Means)

variable "enable_traveller_profiles" {
  description = "true = serve the traveller-profiles model (K-Means) on a SageMaker Serverless endpoint and show each traveller's profile in the app"
  type        = bool
  default     = false
}

variable "profiles_memory_mb" {
  description = "Memory of the profiles serverless endpoint: 1024-6144 in steps of 1024"
  type        = number
  default     = 2048
}
