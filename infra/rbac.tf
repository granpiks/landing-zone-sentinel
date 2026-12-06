# Every permission the sentinel holds is here. Read top to bottom: it can
# read the landing zone, call Claude, receive from its inbox, and write to
# its own storage. Nothing else.

locals {
  sentinel_roles = {
    landing_zone_reader = {
      scope = azurerm_resource_group.landing_zone.id
      role  = "Reader"
    }
    claude_user = {
      scope = azapi_resource.foundry.id
      role  = "Cognitive Services User"
    }
    inbox_receiver = {
      scope = azurerm_servicebus_queue.inbox.id
      role  = "Azure Service Bus Data Receiver"
    }
    storage_owner = {
      # Functions runtime, deployment package, memory and diagnoses.
      # Microsoft Learn gives Blob Data Owner as the minimum for the
      # identity-based AzureWebJobsStorage connection.
      scope = azurerm_storage_account.this.id
      role  = "Storage Blob Data Owner"
    }
    storage_tables = {
      # Also required by Microsoft Learn for AzureWebJobsStorage: the host
      # persists diagnostic events in Table Storage.
      scope = azurerm_storage_account.this.id
      role  = "Storage Table Data Contributor"
    }
    telemetry_publisher = {
      scope = azurerm_application_insights.this.id
      role  = "Monitoring Metrics Publisher"
    }
  }

  operator_roles = var.operator_principal_id == "" ? {} : {
    claude_user = {
      scope = azapi_resource.foundry.id
      role  = "Cognitive Services User"
    }
    storage_reader = {
      scope = azurerm_storage_account.this.id
      role  = "Storage Blob Data Reader"
    }
  }
}

resource "azurerm_role_assignment" "sentinel" {
  for_each = local.sentinel_roles

  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = azurerm_user_assigned_identity.sentinel.principal_id
  principal_type       = "ServicePrincipal"
}

resource "azurerm_role_assignment" "operator" {
  for_each = local.operator_roles

  scope                = each.value.scope
  role_definition_name = each.value.role
  principal_id         = var.operator_principal_id
}
