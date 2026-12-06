variable "subscription_id" {
  description = "Subscription that hosts both the sentinel platform and the demo landing zone."
  type        = string
}

variable "location" {
  description = "Region for every regional resource. Claude on Foundry is offered in East US 2 and Sweden Central."
  type        = string
  default     = "swedencentral"

  validation {
    condition     = contains(["swedencentral", "eastus2"], var.location)
    error_message = "location must be swedencentral or eastus2."
  }
}

variable "prefix" {
  description = "Short lowercase prefix for resource names."
  type        = string
  default     = "lzs"

  validation {
    condition     = can(regex("^[a-z][a-z0-9]{1,7}$", var.prefix))
    error_message = "prefix must be 2 to 8 lowercase letters or digits, starting with a letter."
  }
}

variable "tags" {
  description = "Tags applied to every resource group and resource."
  type        = map(string)
  default = {
    project = "landing-zone-sentinel"
  }
}

# --- Claude on Microsoft Foundry ---------------------------------------------

variable "claude_model_name" {
  description = "Claude model to deploy (model.name in the Foundry deployment)."
  type        = string
  default     = "claude-sonnet-5-5"
}

variable "claude_model_version" {
  description = "Foundry model version: \"2\" is Hosted on Azure, \"1\" is Hosted on Anthropic infrastructure."
  type        = string
  default     = "2"
}

variable "claude_capacity" {
  description = "sku.capacity of the GlobalStandard deployment. Real throughput is capped by the subscription quota (pay-as-you-go default for Sonnet 5.5: 40 RPM, 40k ITPM, 8k OTPM)."
  type        = number
  default     = 25
}

variable "accept_anthropic_marketplace_terms" {
  description = "Deploying a Claude model subscribes to the Anthropic offer on Azure Marketplace and accepts its terms. Set to true only after reading them."
  type        = bool
  default     = false

  validation {
    condition     = var.accept_anthropic_marketplace_terms
    error_message = "Read the Anthropic offer terms on Azure Marketplace, then set accept_anthropic_marketplace_terms = true."
  }
}

variable "claude_organization_name" {
  description = "Organization name sent to Anthropic with the Marketplace subscription (modelProviderData)."
  type        = string
}

variable "claude_country_code" {
  description = "Two-letter country code sent with the Marketplace subscription."
  type        = string
  default     = "FR"

  validation {
    condition     = length(var.claude_country_code) == 2
    error_message = "claude_country_code must be a two-letter code."
  }
}

variable "claude_industry" {
  description = "Industry sent with the Marketplace subscription."
  type        = string
  default     = "technology"

  validation {
    condition     = contains(["technology", "finance", "healthcare", "education", "retail", "manufacturing", "government", "media", "other"], var.claude_industry)
    error_message = "claude_industry must be one of: technology, finance, healthcare, education, retail, manufacturing, government, media, other."
  }
}

# --- Agent -------------------------------------------------------------------

variable "agent_effort" {
  description = "Claude effort level for the diagnosis loop (low, medium, high)."
  type        = string
  default     = "medium"

  validation {
    condition     = contains(["low", "medium", "high"], var.agent_effort)
    error_message = "agent_effort must be low, medium or high."
  }
}

variable "operator_principal_id" {
  description = "Optional object ID of the person running the demo. Gets read access to diagnoses and memory, and can call the Claude deployment locally."
  type        = string
  default     = ""
}
