<#
.SYNOPSIS
  Creates the storage account that holds the Terraform state, then writes
  infra/backend.hcl. Run it once, from Azure Cloud Shell or any shell with az signed in.

.DESCRIPTION
  Shared keys are disabled: Terraform reads and writes the state with the
  caller's Entra ID token (use_azuread_auth = true in infra/backend.tf).
  The account lives in its own resource group, so terraform destroy leaves it.
  Blob versioning and 7-day soft delete let you recover an overwritten state.
  Safe to re-run: an existing account in the resource group is reused.
#>
param(
    [string] $Location      = 'swedencentral',
    [string] $ResourceGroup = 'rg-lzs-tfstate',
    [string] $Container     = 'tfstate',
    [string] $Key           = 'landing-zone-sentinel.tfstate'
)

$ErrorActionPreference = 'Stop'

$subscription = az account show --query id -o tsv
$me = az ad signed-in-user show --query id -o tsv

az group create --name $ResourceGroup --location $Location --tags project=landing-zone-sentinel --output none

$name = az storage account list --resource-group $ResourceGroup --query "[0].name" -o tsv
if (-not $name) {
    $name = "stlzstate$((Get-Random -Maximum 99999).ToString('00000'))"
    Write-Host "Creating storage account $name in $ResourceGroup..."
    az storage account create --name $name --resource-group $ResourceGroup --location $Location `
        --sku Standard_LRS --kind StorageV2 --min-tls-version TLS1_2 `
        --allow-blob-public-access false --allow-shared-key-access false `
        --tags project=landing-zone-sentinel --output none
} else {
    Write-Host "Reusing storage account $name in $ResourceGroup."
}

az storage account blob-service-properties update --account-name $name --resource-group $ResourceGroup `
    --enable-versioning true --enable-delete-retention true --delete-retention-days 7 --output none

# Control-plane call: works before the data-plane role below has propagated.
az storage container-rm create --storage-account $name --resource-group $ResourceGroup `
    --name $Container --public-access off --output none

$accountId = az storage account show --name $name --resource-group $ResourceGroup --query id -o tsv
$assigned = az role assignment list --assignee $me --scope $accountId `
    --role 'Storage Blob Data Contributor' --query "length(@)" -o tsv
if ($assigned -eq '0') {
    az role assignment create --assignee-object-id $me --assignee-principal-type User `
        --role 'Storage Blob Data Contributor' --scope $accountId --output none
    Write-Host 'Granted Storage Blob Data Contributor. It can take a few minutes to apply: if terraform init returns 403, wait and retry.'
}

$backend = Join-Path $PSScriptRoot '..\infra\backend.hcl'
@"
subscription_id      = "$subscription"
resource_group_name  = "$ResourceGroup"
storage_account_name = "$name"
container_name       = "$Container"
key                  = "$Key"
"@ | Set-Content -Path $backend -Encoding utf8

Write-Host "Wrote $backend. Next: cd infra; terraform init -backend-config=backend.hcl"
