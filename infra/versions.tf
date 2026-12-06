terraform {
  required_version = ">= 1.9"

  required_providers {
    azurerm = {
      source  = "hashicorp/azurerm"
      version = "~> 4.55"
    }
    azapi = {
      source  = "Azure/azapi"
      version = "~> 2.0"
    }
    archive = {
      source  = "hashicorp/archive"
      version = "~> 2.7"
    }
    random = {
      source  = "hashicorp/random"
      version = "~> 3.6"
    }
    time = {
      source  = "hashicorp/time"
      version = "~> 0.12"
    }
  }
}

provider "azurerm" {
  features {}
  subscription_id = var.subscription_id

  # Storage accounts have shared keys disabled: the provider must use Entra ID.
  storage_use_azuread = true

  # Policy state events need both providers registered on the subscription.
  resource_providers_to_register = [
    "Microsoft.EventGrid",
    "Microsoft.PolicyInsights",
  ]
}

provider "azapi" {
  subscription_id = var.subscription_id
}
