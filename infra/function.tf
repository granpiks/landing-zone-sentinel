# The worker: a Python Function on the Flex Consumption plan, triggered by the
# inbox queue with sessions enabled.

resource "azurerm_log_analytics_workspace" "this" {
  name                = local.names.log_analytics
  resource_group_name = azurerm_resource_group.platform.name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = 30
  tags                = var.tags
}

resource "azurerm_application_insights" "this" {
  name                         = local.names.app_insights
  resource_group_name          = azurerm_resource_group.platform.name
  location                     = var.location
  workspace_id                 = azurerm_log_analytics_workspace.this.id
  application_type             = "other"
  local_authentication_enabled = false # telemetry accepted with Entra ID only
  tags                         = var.tags
}

resource "azurerm_service_plan" "this" {
  #checkov:skip=CKV_AZURE_225:Flex Consumption demo: no zone redundancy, the sentinel tolerates a regional outage by redelivery.
  #checkov:skip=CKV_AZURE_212:Flex Consumption scales from zero by design; no always-ready instances for a demo.
  name                = local.names.plan
  resource_group_name = azurerm_resource_group.platform.name
  location            = var.location
  os_type             = "Linux"
  sku_name            = "FC1"
  tags                = var.tags
}

locals {
  identity_settings = {
    credential = "managedidentity"
    clientId   = azurerm_user_assigned_identity.sentinel.client_id
  }
}

resource "azurerm_function_app_flex_consumption" "sentinel" {
  name                = local.names.function_app
  resource_group_name = azurerm_resource_group.platform.name
  location            = var.location
  service_plan_id     = azurerm_service_plan.this.id
  https_only          = true
  tags                = var.tags

  runtime_name           = "python"
  runtime_version        = "3.11"
  maximum_instance_count = 40
  instance_memory_in_mb  = 2048

  storage_container_type            = "blobContainer"
  storage_container_endpoint        = "${azurerm_storage_account.this.primary_blob_endpoint}${azurerm_storage_container.this["deployment"].name}"
  storage_authentication_type       = "UserAssignedIdentity"
  storage_user_assigned_identity_id = azurerm_user_assigned_identity.sentinel.id

  webdeploy_publish_basic_authentication_enabled = false

  identity {
    type         = "UserAssigned"
    identity_ids = [azurerm_user_assigned_identity.sentinel.id]
  }

  site_config {
    application_insights_connection_string = azurerm_application_insights.this.connection_string
  }

  app_settings = {
    # Functions host storage, through the managed identity.
    "AzureWebJobsStorage__accountName" = azurerm_storage_account.this.name
    "AzureWebJobsStorage__credential"  = local.identity_settings.credential
    "AzureWebJobsStorage__clientId"    = local.identity_settings.clientId

    # Service Bus trigger connection, through the managed identity.
    "ServiceBusConnection__fullyQualifiedNamespace" = "${azurerm_servicebus_namespace.this.name}.servicebus.windows.net"
    "ServiceBusConnection__credential"              = local.identity_settings.credential
    "ServiceBusConnection__clientId"                = local.identity_settings.clientId

    # Application Insights with Entra ID authentication.
    "APPLICATIONINSIGHTS_AUTHENTICATION_STRING" = "ClientId=${local.identity_settings.clientId};Authorization=AAD"

    # DefaultAzureCredential picks the user-assigned identity from this.
    "AZURE_CLIENT_ID" = local.identity_settings.clientId

    # Agent settings.
    "FOUNDRY_BASE_URL"          = local.foundry_anthropic_base_url
    "CLAUDE_DEPLOYMENT"         = azapi_resource.claude.name
    "AGENT_EFFORT"              = var.agent_effort
    "SENTINEL_STORAGE_URL"      = azurerm_storage_account.this.primary_blob_endpoint
    "MEMORY_CONTAINER"          = azurerm_storage_container.this["memory"].name
    "DIAGNOSES_CONTAINER"       = azurerm_storage_container.this["diagnoses"].name
    "LANDING_ZONE_SCOPE"        = azurerm_resource_group.landing_zone.id
    "LANDING_ZONE_SUBSCRIPTION" = var.subscription_id
  }

  depends_on = [azurerm_role_assignment.sentinel]
}

# --- Code deployment -----------------------------------------------------------
# Flex Consumption takes a zip of the project root; Python needs a remote build
# so that dependencies are built for Linux. This runs the documented command
# (az functionapp deployment source config-zip --build-remote true).

data "archive_file" "app" {
  type        = "zip"
  source_dir  = "${path.module}/../src"
  output_path = "${path.module}/.build/sentinel.zip"
  excludes = [
    ".venv",
    "local.settings.json",
    "__pycache__",
    "sentinel/__pycache__",
  ]
}

resource "terraform_data" "deploy_code" {
  triggers_replace = [
    data.archive_file.app.output_sha256,
    azurerm_function_app_flex_consumption.sentinel.id,
  ]

  provisioner "local-exec" {
    command = "az functionapp deployment source config-zip --subscription ${var.subscription_id} --resource-group ${azurerm_resource_group.platform.name} --name ${azurerm_function_app_flex_consumption.sentinel.name} --src \"${data.archive_file.app.output_path}\" --build-remote true"
  }
}
