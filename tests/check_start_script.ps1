# Tests the error messages of start.ps1 with FAKE values in a temporary folder. Touches no real file.
$root = Split-Path -Parent $PSScriptRoot
$t = Join-Path $env:TEMP "hrc_starttest"
Remove-Item $t -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory $t | Out-Null
Copy-Item (Join-Path $root "start.ps1") $t
Copy-Item (Join-Path $root ".env.example") $t

function Run-Case($label) {
    Write-Host "--- $label"
    $out = powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $t "start.ps1") 2>&1
    $code = $LASTEXITCODE
    $out | ForEach-Object { Write-Host "    $_" }
    Write-Host "    exit code: $code"
}

Write-Host ("real .env exists in the project: " + (Test-Path (Join-Path $root ".env")))
Run-Case "1. no .env file"

Copy-Item (Join-Path $t ".env.example") (Join-Path $t ".env")
Run-Case "2. .env copied but the secret is not filled in"

$bad = @(
  "DATABASE_URL=postgresql://postgres:[ABC]@db.abcdefghij.supabase.co:5432/postgres",
  "SUPABASE_URL=https://abcdefghij.supabase.co/rest/v1/",
  "SUPABASE_ANON_KEY=sb_publishable_x",
  "SUPABASE_SERVICE_ROLE_KEY=sb_secret_x",
  "HRC_SECRET_KEY=short")
Set-Content (Join-Path $t ".env") $bad
Run-Case "3. the mistakes made earlier (direct host, brackets, /rest/v1/, short secret)"

Remove-Item $t -Recurse -Force
