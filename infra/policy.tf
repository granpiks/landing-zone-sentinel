# The guardrail the sentinel watches: storage accounts must not allow
# anonymous blob access. Effect Audit, so the demo resource can be created
# and shows up as non-compliant.

resource "azurerm_policy_definition" "no_public_blob" {
  name         = "${var.prefix}-storage-no-public-blob-access"
  display_name = "Storage accounts should not allow anonymous blob access"
  description  = "Audits storage accounts whose allowBlobPublicAccess property is not false (true or not set)."
  policy_type  = "Custom"
  mode         = "Indexed"

  metadata = jsonencode({
    category = "Storage"
    source   = "landing-zone-sentinel"
  })

  parameters = jsonencode({
    effect = {
      type          = "String"
      defaultValue  = "Audit"
      allowedValues = ["Audit", "Deny", "Disabled"]
      metadata = {
        displayName = "Effect"
      }
    }
  })

  policy_rule = jsonencode({
    if = {
      allOf = [
        {
          field  = "type"
          equals = "Microsoft.Storage/storageAccounts"
        },
        {
          # Same test as Microsoft's built-in definition: a missing (null)
          # property is non-compliant too, not only an explicit true.
          not = {
            field  = "Microsoft.Storage/storageAccounts/allowBlobPublicAccess"
            equals = "false"
          }
        }
      ]
    }
    then = {
      effect = "[parameters('effect')]"
    }
  })
}

resource "azurerm_resource_group_policy_assignment" "no_public_blob" {
  name                 = "${var.prefix}-no-public-blob"
  display_name         = "Landing zone: no anonymous blob access"
  description          = "Storage accounts in this landing zone must keep allowBlobPublicAccess = false. Anonymous read access to blobs exposes data to anyone with the URL."
  resource_group_id    = azurerm_resource_group.landing_zone.id
  policy_definition_id = azurerm_policy_definition.no_public_blob.id

  parameters = jsonencode({
    effect = { value = "Audit" }
  })

  # The assignment is readable with Reader on the landing zone; the custom
  # definition (subscription scope) may not be. The intent lives here too.
  non_compliance_message {
    content = "allowBlobPublicAccess must be false on storage accounts in this landing zone."
  }
}
