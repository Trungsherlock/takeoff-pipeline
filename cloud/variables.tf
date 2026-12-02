variable "region" {
  description = "AWS Region for the demo. Use the same Region for smoke testing."
  type        = string
  default     = "us-east-2"
}

variable "prefix" {
  description = "Resource prefix matching the deployment user's IAM role permissions."
  type        = string
  default     = "revailo-demo"

  validation {
    condition     = can(regex("^revailo-demo(-[a-z0-9-]+)?$", var.prefix)) && length(var.prefix) <= 40
    error_message = "Use revailo-demo or revailo-demo-<suffix>, at most 40 characters."
  }
}
