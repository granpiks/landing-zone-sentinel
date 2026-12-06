output "platform_resource_group" {
  value = azurerm_resource_group.platform.name
}

output "landing_zone_resource_group" {
  value = azurerm_resource_group.landing_zone.name
}

output "function_app_name" {
  value = azurerm_function_app_flex_consumption.sentinel.name
}

output "storage_account_name" {
  value = azurerm_storage_account.this.name
}

output "diagnoses_container" {
  value = azurerm_storage_container.this["diagnoses"].name
}

output "memory_container" {
  value = azurerm_storage_container.this["memory"].name
}

output "foundry_anthropic_base_url" {
  value = local.foundry_anthropic_base_url
}

output "claude_deployment" {
  value = azapi_resource.claude.name
}

output "sentinel_identity_client_id" {
  value = azurerm_user_assigned_identity.sentinel.client_id
}
