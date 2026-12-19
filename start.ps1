# Start HR Connect on this computer, connected to the Supabase project described in the file ".env".
# Run:  start.bat   (or: powershell -ExecutionPolicy Bypass -File .\start.ps1)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

$envFile = Join-Path $PSScriptRoot ".env"
if (-not (Test-Path $envFile)) {
    Write-Host "No .env file yet." -ForegroundColor Yellow
    Write-Host "1. Copy .env.example to .env   (in this folder: $PSScriptRoot)"
    Write-Host "2. Open .env in Notepad and fill in the values after each = sign."
    Write-Host "3. Run start.bat again."
    exit 1
}

# Read KEY=VALUE lines. Blank lines, lines starting with # and trailing '# comments' are ignored. Quotes around a value are removed.
$wanted = "DATABASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "HRC_SECRET_KEY", "HRC_PORT"
$values = @{}
foreach ($line in Get-Content $envFile) {
    if ($line -match '^\s*([A-Z_]+)\s*=\s*(.*?)\s*$') {
        $k = $Matches[1]; $v = $Matches[2]
        if ($v -match '^"(.*)"$' -or $v -match "^'(.*)'$") { $v = $Matches[1] } else { $v = ($v -replace '\s+#.*$', '') }
        if ($wanted -contains $k) { $values[$k] = $v }
    }
}

$problems = @()
foreach ($k in "DATABASE_URL", "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY", "HRC_SECRET_KEY") {
    if (-not $values.ContainsKey($k) -or [string]::IsNullOrWhiteSpace($values[$k])) { $problems += "$k is empty in .env" }
}
if ($values.ContainsKey("DATABASE_URL") -and $values["DATABASE_URL"] -ne "") {
    $d = $values["DATABASE_URL"]
    if ($d -notmatch '^postgres(ql)?://') { $problems += "DATABASE_URL must start with postgresql://" }
    if ($d -match '\[|\]') { $problems += "DATABASE_URL still has [ ] brackets. Remove them and type only the password." }
    if ($d -match '@db\.[a-z0-9]+\.supabase\.co') { $problems += "DATABASE_URL is the direct connection. Use the SESSION POOLER string (host contains pooler.supabase.com)." }
}
foreach ($k in $values.Keys) { if ($values[$k] -match 'YOURPROJECTCODE|YOURPASSWORD|REGION|xxxxxxxx') { $problems += "$k still has the example text. Replace it with your real value." } }
if ($values.ContainsKey("SUPABASE_URL") -and $values["SUPABASE_URL"] -match '/(rest|auth)/v1' ) { $problems += "SUPABASE_URL must end at .supabase.co with nothing after it." }
if ($values.ContainsKey("HRC_SECRET_KEY") -and $values["HRC_SECRET_KEY"] -ne "" -and $values["HRC_SECRET_KEY"].Length -lt 32) { $problems += "HRC_SECRET_KEY is too short (needs 32 or more characters)." }
if ($problems.Count) {
    Write-Host "Cannot start. Fix these in .env first:" -ForegroundColor Red
    $problems | ForEach-Object { Write-Host "  - $_" -ForegroundColor Red }
    exit 1
}

foreach ($k in $values.Keys) { Set-Item -Path "Env:$k" -Value $values[$k] }
if (-not $env:HRC_PORT) { $env:HRC_PORT = "5051" }
Remove-Item Env:HRC_DATABASE, Env:HRC_TEST_FAST_HASH -ErrorAction SilentlyContinue

$hostPart = ($env:DATABASE_URL -split '@')[-1]
Write-Host "Database host : $hostPart" -ForegroundColor Cyan
Write-Host "Supabase      : $($env:SUPABASE_URL)" -ForegroundColor Cyan
Write-Host ""
python manage.py check
if ($LASTEXITCODE -ne 0) { Write-Host "(FAIL lines about production, HTTPS and a spare Super Admin are normal on your own computer.)" -ForegroundColor DarkGray }
$first = (python manage.py check 2>&1 | Select-Object -First 1)
if ($first -notmatch "PostgreSQL") {
    Write-Host "Not connected to Supabase: $first" -ForegroundColor Red
    exit 1
}
Write-Host ""
Write-Host "Open  http://127.0.0.1:$($env:HRC_PORT)  in your browser.  Press Ctrl+C here to stop." -ForegroundColor Green
python manage.py run
