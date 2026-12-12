# Guarda el secreto del webhook de pey de un negocio en SSM, sin mostrarlo en pantalla.
# Uso (PowerShell, desde la carpeta backend):
#   .\scripts\set_webhook_secret.ps1 -Tenant tn_demo
# Opcional: -Field pey_api_key   para reemplazar la llave de API de pey de la misma forma.
param(
    [Parameter(Mandatory = $true)][string]$Tenant,
    [string]$Env = "dev",
    [ValidateSet("pey_webhook_secret", "pey_api_key")][string]$Field = "pey_webhook_secret"
)
$ErrorActionPreference = "Stop"
$aws = "C:\Program Files\Amazon\AWSCLIV2\aws.exe"
$name = "/citas-cobros/$Env/tenants/$Tenant/secrets"

$secure = Read-Host "Pega el valor de $Field (no se mostrará)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $plain) { throw "No se pegó ningún valor." }

$current = & $aws ssm get-parameter --name $name --with-decryption --query Parameter.Value --output text | ConvertFrom-Json
$current.$Field = $plain
$tmp = Join-Path $env:TEMP ("s_" + [guid]::NewGuid().ToString() + ".json")
try {
    [IO.File]::WriteAllText($tmp, ($current | ConvertTo-Json -Compress))
    & $aws ssm put-parameter --name $name --type SecureString --overwrite --value ("file://" + $tmp) --query Version --output text | Out-Null
} finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}
Write-Host "Listo: $Field actualizado para $Tenant ($($plain.Length) caracteres)."
Write-Host "Nota: las Lambdas pueden tardar hasta 5 minutos en usar el valor nuevo (caché)."
