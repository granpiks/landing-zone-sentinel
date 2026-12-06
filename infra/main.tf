data "azurerm_client_config" "current" {}

resource "random_string" "suffix" {
  length  = 5
  lower   = true
  upper   = false
  numeric = true
  special = false
}

locals {
  suffix = random_string.suffix.result

  names = {
    platform_rg     = "rg-${var.prefix}-platform"
    landing_zone_rg = "rg-${var.prefix}-landingzone"
    identity        = "id-${var.prefix}-sentinel"
    foundry         = "${var.prefix}-foundry-${local.suffix}"
    servicebus      = "sb-${var.prefix}-${local.suffix}"
    storage         = "st${var.prefix}${local.suffix}"
    log_analytics   = "log-${var.prefix}-${local.suffix}"
    app_insights    = "appi-${var.prefix}-${local.suffix}"
    plan            = "plan-${var.prefix}-${local.suffix}"
    function_app    = "func-${var.prefix}-sentinel-${local.suffix}"
    system_topic    = "evgt-${var.prefix}-policy-states"
  }

  queue_name = "inbox"

  containers = {
    deployment = "app-package"
    memory     = "agent-memory"
    diagnoses  = "diagnoses"
  }
}

# Platform: everything the sentinel runs on.
resource "azurerm_resource_group" "platform" {
  name     = local.names.platform_rg
  location = var.location
  tags     = var.tags
}

# The landing zone the sentinel watches. The agent only gets Reader here.
resource "azurerm_resource_group" "landing_zone" {
  name     = local.names.landing_zone_rg
  location = var.location
  tags     = merge(var.tags, { role = "watched-landing-zone" })
}

# One user-assigned identity for the Function: runtime storage, Service Bus,
# Foundry, and read-only access to the landing zone. No secret anywhere.
resource "azurerm_user_assigned_identity" "sentinel" {
  name                = local.names.identity
  resource_group_name = azurerm_resource_group.platform.name
  location            = var.location
  tags                = var.tags
}
