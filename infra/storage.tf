# One storage account, shared keys disabled. Containers:
# - app-package: Flex Consumption deployment package
# - agent-memory: the agent's /memories directory (memory tool)
# - diagnoses: one JSON + Markdown diagnosis per run

resource "azurerm_storage_account" "this" {
  #checkov:skip=CKV_AZURE_59:Public network access kept for the MVP: no VNet or private endpoints yet (README, Known limitations). Data plane is Entra ID only.
  #checkov:skip=CKV2_AZURE_33:No private endpoints in the MVP (README, Known limitations).
  #checkov:skip=CKV_AZURE_206:LRS on purpose: demo data (memory, diagnoses) can be rebuilt.
  #checkov:skip=CKV2_AZURE_1:Microsoft-managed keys; customer-managed keys are out of scope for a demo.
  #checkov:skip=CKV_AZURE_33:The queue service is not used; blob access is logged through the diagnostic setting below.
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

  # Recover a memory file or a diagnosis the agent overwrote or deleted.
  blob_properties {
    versioning_enabled = true
    delete_retention_policy {
      days = 7
    }
    container_delete_retention_policy {
      days = 7
    }
  }
}

# Audit trail of every read, write and delete on the sentinel's blobs: what
# the agent wrote to its memory and diagnoses, and with which identity.
resource "azurerm_monitor_diagnostic_setting" "blobs" {
  name                       = "blob-audit"
  target_resource_id         = "${azurerm_storage_account.this.id}/blobServices/default"
  log_analytics_workspace_id = azurerm_log_analytics_workspace.this.id

  enabled_log {
    category = "StorageRead"
  }
  enabled_log {
    category = "StorageWrite"
  }
  enabled_log {
    category = "StorageDelete"
  }
}

resource "azurerm_storage_container" "this" {
  #checkov:skip=CKV2_AZURE_21:Blob reads, writes and deletes go to Log Analytics through azurerm_monitor_diagnostic_setting.blobs.
  for_each = local.containers

  name                  = each.value
  storage_account_id    = azurerm_storage_account.this.id
  container_access_type = "private"
}
