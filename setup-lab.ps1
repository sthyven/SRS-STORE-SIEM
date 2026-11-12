$ErrorActionPreference = "Stop"

function New-RandomHex {
    param([int]$ByteCount = 24)
    $bytes = New-Object byte[] $ByteCount
    $generator = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $generator.GetBytes($bytes)
    }
    finally {
        $generator.Dispose()
    }
    return [BitConverter]::ToString($bytes).Replace("-", "").ToLowerInvariant()
}

function New-RandomPassword {
    param([int]$Length = 24)
    if ($Length -lt 12) {
        throw "Password harus memiliki sedikitnya 12 karakter."
    }
    $sets = @("ABCDEFGHJKLMNPQRSTUVWXYZ", "abcdefghijkmnopqrstuvwxyz", "23456789", "!@%&*_-+?")
    $alphabet = $sets -join ""
    $random = [Security.Cryptography.RandomNumberGenerator]::Create()
    $characters = New-Object System.Collections.Generic.List[char]
    try {
        foreach ($set in $sets) {
            $byte = New-Object byte[] 1
            $random.GetBytes($byte)
            $characters.Add($set[[int]$byte[0] % $set.Length])
        }
        while ($characters.Count -lt $Length) {
            $byte = New-Object byte[] 1
            $random.GetBytes($byte)
            $characters.Add($alphabet[[int]$byte[0] % $alphabet.Length])
        }
        for ($index = $characters.Count - 1; $index -gt 0; $index--) {
            $byte = New-Object byte[] 1
            $random.GetBytes($byte)
            $swapIndex = [int]$byte[0] % ($index + 1)
            $temporary = $characters[$index]
            $characters[$index] = $characters[$swapIndex]
            $characters[$swapIndex] = $temporary
        }
    }
    finally {
        $random.Dispose()
    }
    return -join $characters.ToArray()
}

function Get-IndexerPasswordHash {
    param([string]$Password)
    $output = & docker run --rm `
        -e "HASH_PASSWORD=$Password" `
        wazuh/wazuh-indexer:4.12.0 `
        bash -c 'bash /usr/share/wazuh-indexer/plugins/opensearch-security/tools/hash.sh -p "$HASH_PASSWORD"' 2>&1
    if ($LASTEXITCODE -ne 0) {
        $output | ForEach-Object { Write-Host $_ }
        throw "Gagal membuat hash password Wazuh Indexer. Periksa pesan Docker di atas."
    }
    $match = [regex]::Match(($output -join "`n"), '\$2[aby]\$[0-9]{2}\$[./A-Za-z0-9]{53}')
    if (-not $match.Success) {
        throw "Utilitas Wazuh Indexer tidak menghasilkan hash bcrypt yang valid."
    }
    return $match.Value
}

$projectRoot = $PSScriptRoot
Set-Location $projectRoot
$envPath = Join-Path $projectRoot ".env"

if (-not (Test-Path $envPath)) {
    $entries = @(
        "JWT_SECRET=$(New-RandomHex 48)"
        "INITIAL_ADMIN_USERNAME=admin"
        "INITIAL_ADMIN_PASSWORD=$(New-RandomHex 24)"
        "INDEXER_USERNAME=admin"
        "INDEXER_PASSWORD=$(New-RandomHex 24)"
        "DASHBOARD_USERNAME=kibanaserver"
        "DASHBOARD_PASSWORD=$(New-RandomHex 24)"
        "WAZUH_API_USERNAME=wazuh-wui"
        "WAZUH_API_PASSWORD=$(New-RandomPassword 24)"
        "FIREWALL_API_TOKEN=$(New-RandomHex 32)"
        "MYSQL_ROOT_PASSWORD=$(New-RandomHex 24)"
        "MYSQL_LAB_PASSWORD=$(New-RandomHex 24)"
        "GRAFANA_PASSWORD=$(New-RandomHex 24)"
        "AUTO_BLOCK_ENABLED=false"
        "AUTO_BLOCK_MIN_LEVEL=10"
        "LAB_BLOCK_CIDRS=172.29.0.0/24"
        "LAB_EXCLUDED_IPS=172.29.0.1,172.29.0.10,172.29.0.11,172.29.0.12,172.29.0.20,172.29.0.30"
    )
    [IO.File]::WriteAllLines($envPath, $entries, [Text.Encoding]::ASCII)
    Write-Host "Secret lokal dibuat dan disimpan di .env."
}
else {
    $updatedEntries = @()
    $replacedPlaceholder = $false
    foreach ($line in Get-Content $envPath) {
        if ($line -match '^([A-Z_]+)=generate-with-setup-script$') {
            $name = $Matches[1]
            $byteCount = switch ($name) {
                "JWT_SECRET" { 48 }
                "FIREWALL_API_TOKEN" { 32 }
                default { 24 }
            }
            $line = "$name=$(New-RandomHex $byteCount)"
            $replacedPlaceholder = $true
        }
        $updatedEntries += $line
    }
    if ($replacedPlaceholder) {
        [IO.File]::WriteAllLines($envPath, $updatedEntries, [Text.Encoding]::ASCII)
        Write-Host "Placeholder pada .env diganti dengan secret acak."
    }
}

foreach ($line in Get-Content $envPath) {
    if (-not $line -or $line.TrimStart().StartsWith("#")) {
        continue
    }
    $separator = $line.IndexOf("=")
    if ($separator -lt 1) {
        continue
    }
    $name = $line.Substring(0, $separator)
    $value = $line.Substring($separator + 1)
    [Environment]::SetEnvironmentVariable($name, $value, "Process")
}

if ($env:WAZUH_API_PASSWORD -notmatch '[A-Z]' -or
    $env:WAZUH_API_PASSWORD -notmatch '[a-z]' -or
    $env:WAZUH_API_PASSWORD -notmatch '[0-9]' -or
    $env:WAZUH_API_PASSWORD -notmatch '[!@%&*_\-+?]') {
    $newApiPassword = New-RandomPassword 24
    $entries = Get-Content $envPath
    $entries = $entries | ForEach-Object {
        if ($_ -match '^WAZUH_API_PASSWORD=') {
            "WAZUH_API_PASSWORD=$newApiPassword"
        }
        else {
            $_
        }
    }
    [IO.File]::WriteAllLines($envPath, $entries, [Text.Encoding]::ASCII)
    [Environment]::SetEnvironmentVariable("WAZUH_API_PASSWORD", $newApiPassword, "Process")
    Write-Host "Password API Wazuh diperkuat agar lolos kebijakan keamanan Wazuh."
}

$requiredSettings = @(
    "JWT_SECRET", "INITIAL_ADMIN_USERNAME", "INITIAL_ADMIN_PASSWORD",
    "INDEXER_USERNAME", "INDEXER_PASSWORD", "DASHBOARD_USERNAME",
    "DASHBOARD_PASSWORD", "WAZUH_API_USERNAME", "WAZUH_API_PASSWORD",
    "FIREWALL_API_TOKEN", "MYSQL_ROOT_PASSWORD", "MYSQL_LAB_PASSWORD",
    "GRAFANA_PASSWORD", "AUTO_BLOCK_ENABLED", "AUTO_BLOCK_MIN_LEVEL",
    "LAB_BLOCK_CIDRS", "LAB_EXCLUDED_IPS"
)
foreach ($setting in $requiredSettings) {
    if (-not [Environment]::GetEnvironmentVariable($setting, "Process")) {
        throw "Konfigurasi $setting kosong atau belum ada dalam .env."
    }
}

if ($env:JWT_SECRET.Length -lt 32 -or
    $env:INITIAL_ADMIN_PASSWORD.Length -lt 12 -or
    $env:INDEXER_PASSWORD.Length -lt 12 -or
    $env:DASHBOARD_PASSWORD.Length -lt 12 -or
    $env:WAZUH_API_PASSWORD.Length -lt 12 -or
    $env:FIREWALL_API_TOKEN.Length -lt 32) {
    throw "Periksa panjang secret JWT, password admin awal, dan token firewall dalam .env."
}

$certDirectory = Join-Path $projectRoot "config\wazuh_indexer_ssl_certs"
New-Item -ItemType Directory -Force -Path $certDirectory | Out-Null

Write-Host "Membuat password hash untuk Wazuh Indexer..."
$adminHash = Get-IndexerPasswordHash $env:INDEXER_PASSWORD
$dashboardHash = Get-IndexerPasswordHash $env:DASHBOARD_PASSWORD

$internalUsers = @"
---
_meta:
  type: "internalusers"
  config_version: 2
admin:
  hash: "$adminHash"
  reserved: true
  backend_roles:
    - "admin"
  description: "SRS lab administrator"
kibanaserver:
  hash: "$dashboardHash"
  reserved: true
  description: "SRS lab dashboard service"
"@
[IO.File]::WriteAllText(
    (Join-Path $projectRoot "config\wazuh_indexer\internal_users.yml"),
    $internalUsers,
    [Text.Encoding]::ASCII
)

$dashboardApiConfig = @"
hosts:
  - 1513629884013:
      url: "https://wazuh.manager"
      port: 55000
      username: "$($env:WAZUH_API_USERNAME)"
      password: "$($env:WAZUH_API_PASSWORD)"
      run_as: false
"@
[IO.File]::WriteAllText(
    (Join-Path $projectRoot "config\wazuh_dashboard\wazuh.yml"),
    $dashboardApiConfig,
    [Text.Encoding]::ASCII
)

$rootCertificate = Join-Path $certDirectory "root-ca.pem"
if (-not (Test-Path $rootCertificate)) {
    Write-Host "Membuat sertifikat TLS internal Wazuh..."
    & docker compose -f generate-indexer-certs.yml run --rm generator
    if ($LASTEXITCODE -ne 0) {
        throw "Pembuatan sertifikat Wazuh gagal."
    }
}
if (-not (Test-Path $rootCertificate)) {
    throw "Sertifikat root Wazuh tidak ditemukan setelah generator berjalan."
}

Write-Host "Menyiapkan konfigurasi Compose..."
& docker compose config --quiet
if ($LASTEXITCODE -ne 0) {
    throw "Konfigurasi Docker Compose tidak valid."
}

Write-Host ""
Write-Host "Lab siap. Jalankan: docker compose up -d --build"
Write-Host "Dashboard SRS: http://127.0.0.1:8000"
Write-Host "Wazuh dashboard: https://127.0.0.1:8443"
Write-Host "Username admin awal: $($env:INITIAL_ADMIN_USERNAME)"
Write-Host "Kredensial tersimpan lokal di .env; jangan bagikan atau commit file tersebut."
