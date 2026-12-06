# Microsoft Foundry account and Claude deployment.
# Resource shapes follow Azure-Samples/claude (MIT), infra-terraform/infra/main.tf.

resource "azapi_resource" "foundry" {
  type      = "Microsoft.CognitiveServices/accounts@2025-10-01-preview"
  name      = local.names.foundry
  parent_id = azurerm_resource_group.platform.id
  location  = var.location
  tags      = var.tags

  identity {
    type = "SystemAssigned"
  }

  body = {
    kind = "AIServices"
    sku = {
      name = "S0"
    }
    properties = {
      customSubDomainName    = local.names.foundry
      allowProjectManagement = true
      publicNetworkAccess    = "Enabled"
      # Entra ID only: no API key exists to leak.
      disableLocalAuth = true
    }
  }

  response_export_values = ["properties.endpoint"]
}

resource "azapi_resource" "claude" {
  type      = "Microsoft.CognitiveServices/accounts/deployments@2025-10-01-preview"
  name      = var.claude_model_name
  parent_id = azapi_resource.foundry.id

  # The embedded azapi schema may not know modelProviderData yet.
  schema_validation_enabled = false

  body = {
    sku = {
      name     = "GlobalStandard"
      capacity = var.claude_capacity
    }
    properties = {
      model = {
        format  = "Anthropic"
        name    = var.claude_model_name
        version = var.claude_model_version
      }
      # Subscribes to the Anthropic offer on Azure Marketplace and accepts its
      # terms. Guarded by var.accept_anthropic_marketplace_terms.
      modelProviderData = {
        organizationName = var.claude_organization_name
        countryCode      = var.claude_country_code
        industry         = var.claude_industry
      }
      versionUpgradeOption = "OnceNewDefaultVersionAvailable"
      raiPolicyName        = "Microsoft.DefaultV2"
    }
  }
}

locals {
  # Base URL for the Anthropic Messages API on Foundry.
  foundry_anthropic_base_url = "https://${local.names.foundry}.services.ai.azure.com/anthropic"
}
