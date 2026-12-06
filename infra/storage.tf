# One storage account, shared keys disabled. Containers:
# - app-package: Flex Consumption deployment package
# - agent-memory: the agent's /memories directory (memory tool)
# - diagnoses: one JSON + Markdown diagnosis per run

resource "azurerm_storage_account" "this" {
  name                            = local.names.storage
  resource_group_name             = azurerm_resource_group.platform.name
  location                        = var.location
  account_tier                    = "Standard"
  account_replication_type        = "LRS"
  account_kind                    = "StorageV2"
  min_tls_version                 = "TLS1_2"
  shared_access_key_enabled       = false
  allow_nested_items_to_be_public = false
  default_to_oauth_authentication = true
  tags                            = var.tags
}

resource "azurerm_storage_container" "this" {
  for_each = local.containers

  name                  = each.value
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"
}
