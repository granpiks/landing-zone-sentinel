# Remote state in Azure Blob Storage, reached with Entra ID (no access key).
# scripts/bootstrap-state.ps1 creates the account and writes backend.hcl (git-ignored):
#   terraform init -backend-config=backend.hcl
terraform {
  backend "azurerm" {
    use_azuread_auth = true
  }
}
