<#
.SYNOPSIS
  Deletes the demo storage accounts (names starting with "stpublic") from the
  watched landing zone. The sentinel itself stays; use terraform destroy for that.
#>
$ErrorActionPreference = 'Stop'
$infra = Join-Path $PSScriptRoot '..\infra'
$lzRg = (terraform -chdir="$infra" output -raw landing_zone_resource_group)

$names = az storage account list --resource-group $lzRg --query "[?starts_with(name, 'stpublic')].name" -o tsv
foreach ($name in ($names -split "`n" | Where-Object { $_ })) {
    Write-Host "Deleting $name"
    az storage account delete --name $name.Trim() --resource-group $lzRg --yes
}
