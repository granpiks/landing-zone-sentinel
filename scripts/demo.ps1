<#
.SYNOPSIS
  Runs the demo scenario: create a non-compliant storage account in the
  watched landing zone, then wait for the sentinel's diagnosis.

.DESCRIPTION
  Requires: az CLI signed in, terraform outputs available in ../infra, and
  operator_principal_id set in terraform.tfvars (read access to diagnoses).
  The script itself changes one thing in Azure: it creates the demo storage
  account. Remove it with scripts/cleanup.ps1.
#>
param(
    [switch] $TriggerScan,          # optional: ask Azure Policy for an on-demand scan
    [int]    $TimeoutMinutes = 45
)

$ErrorActionPreference = 'Stop'
$infra = Join-Path $PSScriptRoot '..\infra'

$out = terraform -chdir="$infra" output -json | ConvertFrom-Json
$lzRg     = $out.landing_zone_resource_group.value
$storage  = $out.storage_account_name.value
$container = $out.diagnoses_container.value

$demoName = "stpublic$((Get-Random -Maximum 99999).ToString('00000'))"
$location = (az group show --name $lzRg --query location -o tsv)
$started  = (Get-Date).ToUniversalTime()

Write-Host "Creating $demoName in $lzRg with anonymous blob access allowed..."
az storage account create --name $demoName --resource-group $lzRg --location $location `
    --sku Standard_LRS --kind StorageV2 --allow-blob-public-access true --min-tls-version TLS1_2 `
    --output none

if ($TriggerScan) {
    Write-Host "Requesting an on-demand policy scan of $lzRg (asynchronous)..."
    az policy state trigger-scan --resource-group $lzRg --no-wait
}

Write-Host "Azure Policy evaluates a new resource after about 15 minutes; Event Grid can add up to 20 more."
Write-Host "Waiting for a diagnosis in $storage/$container (timeout $TimeoutMinutes min)..."

$deadline = (Get-Date).AddMinutes($TimeoutMinutes)
$prefix = $started.ToString('yyyy/MM/dd')
while ((Get-Date) -lt $deadline) {
    $names = az storage blob list --account-name $storage --container-name $container --auth-mode login `
        --prefix $prefix --query "[?ends_with(name, '.md') && contains(name, '$demoName')].name" -o tsv
    if ($names) {
        $latest = ($names -split "`n" | Sort-Object | Select-Object -Last 1).Trim()
        $file = Join-Path ([System.IO.Path]::GetTempPath()) ([System.IO.Path]::GetFileName($latest))
        az storage blob download --account-name $storage --container-name $container --auth-mode login `
            --name $latest --file $file --output none
        Write-Host "`nDiagnosis: $latest`n"
        Get-Content $file
        return
    }
    Start-Sleep -Seconds 60
    Write-Host -NoNewline '.'
}
Write-Warning "No diagnosis yet. Check the Function logs in Application Insights and the 'runs/' folder of the container."
