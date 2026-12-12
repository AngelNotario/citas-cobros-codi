# Guarda el Client ID y el secreto de la app de Shopify en SSM, sin mostrar el secreto.
# Los datos salen de dev.shopify.com (o Partners) > tu app > Configuración > Credenciales.
# Uso (PowerShell, desde la carpeta backend):
#   .\scripts\set_shopify_app.ps1
param([string]$Env = "dev")
$ErrorActionPreference = "Stop"
$aws = "C:\Program Files\Amazon\AWSCLIV2\aws.exe"
$name = "/citas-cobros/$Env/shopify/app"

$clientId = (Read-Host "Pega el Client ID de la app de Shopify").Trim()
if (-not $clientId) { throw "No se pego el Client ID." }
$secure = Read-Host "Pega el secreto (Client secret) de la app (no se mostrara)" -AsSecureString
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $secret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr).Trim()
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $secret) { throw "No se pego el secreto." }

$tmp = Join-Path $env:TEMP ("s_" + [guid]::NewGuid().ToString() + ".json")
try {
    [IO.File]::WriteAllText($tmp, (@{ client_id = $clientId; client_secret = $secret } | ConvertTo-Json -Compress))
    & $aws ssm put-parameter --name $name --type SecureString --overwrite --value ("file://" + $tmp) --query Version --output text | Out-Null
} finally {
    Remove-Item $tmp -Force -ErrorAction SilentlyContinue
}
Write-Host "Listo: app de Shopify guardada en $name (secreto de $($secret.Length) caracteres)."
Write-Host "Nota: la Lambda puede tardar hasta 5 minutos en usar el valor nuevo (cache)."
