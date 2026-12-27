$ErrorActionPreference = 'Stop'

$projectRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $projectRoot 'backend'
$frontendDir = Join-Path $projectRoot 'frontend'
$python = Join-Path $backendDir '.venv\Scripts\python.exe'
$viteEntry = Join-Path $frontendDir 'node_modules\vite\bin\vite.js'
$runPrefix = 'e2e-' + [guid]::NewGuid().ToString('N')
$workRoot = Join-Path $projectRoot '.local-run'
$fixtureDir = Join-Path $workRoot ('maternalai-e2e-fixtures-' + $runPrefix)
$storageDir = Join-Path $workRoot ('maternalai-e2e-private-' + $runPrefix)
$evidenceDir = Join-Path $PSScriptRoot 'evidence'
$apiUrl = 'http://127.0.0.1:8787'
$webUrl = 'http://127.0.0.1:5188'
$adminEmail = "$runPrefix-admin@example.test"
$adminPassword = "$runPrefix-Admin!Synthetic-Password-478"
$testExit = 1
$cleanupFailed = $false
$backendProcess = $null
$frontendProcess = $null

$envNames = @(
  'MATERNALAI_DATABASE_URL', 'MATERNALAI_TEST_DATABASE_URL', 'MATERNALAI_JWT_SECRET',
  'MATERNALAI_MODEL_PATH', 'MATERNALAI_REPORT_STORAGE_DIR', 'FRONTEND_ORIGIN',
  'VITE_API_BASE_URL', 'PYTHONPATH', 'E2E_PREFIX', 'E2E_ADMIN_EMAIL', 'E2E_ADMIN_PASSWORD',
  'E2E_BASE_URL', 'E2E_API_BASE_URL', 'E2E_EVIDENCE_DIR', 'E2E_FIXTURE_DIR',
  'E2E_COMPLETE_PDF', 'E2E_INCOMPLETE_PDF', 'E2E_PNG', 'E2E_JPEG'
)
$originalEnvironment = @{}
foreach ($name in $envNames) { $originalEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process') }

try {
  if (-not (Test-Path -LiteralPath $python) -or -not (Test-Path -LiteralPath $viteEntry)) {
    throw 'Required backend or frontend virtual environment dependencies are missing.'
  }
  if ((Test-Path -LiteralPath $fixtureDir) -or (Test-Path -LiteralPath $storageDir)) {
    throw 'A per-run synthetic directory unexpectedly already exists.'
  }
  foreach ($port in @(8787, 5188)) {
    $listener = [Net.Sockets.TcpListener]::new([Net.IPAddress]::Loopback, $port)
    try { $listener.Start() } catch { throw "Verification port $port is already occupied." }
    finally { if ($listener.Server.IsBound) { $listener.Stop() } }
  }
  New-Item -ItemType Directory -Force -Path $evidenceDir | Out-Null

  $dbUser = (docker exec maternalai-postgres printenv POSTGRES_USER).Trim()
  $dbPassword = (docker exec maternalai-postgres printenv POSTGRES_PASSWORD).Trim()
  if (-not $dbUser -or -not $dbPassword) { throw 'PostgreSQL container credentials were not available.' }
  $encodedUser = [uri]::EscapeDataString($dbUser)
  $encodedPassword = [uri]::EscapeDataString($dbPassword)
  $env:MATERNALAI_DATABASE_URL = "postgresql+psycopg://${encodedUser}:${encodedPassword}@127.0.0.1:5432/maternalai_test_phase5d4d2"
  $env:MATERNALAI_TEST_DATABASE_URL = $env:MATERNALAI_DATABASE_URL
  $env:MATERNALAI_JWT_SECRET = [guid]::NewGuid().ToString('N') + [guid]::NewGuid().ToString('N')
  $env:MATERNALAI_MODEL_PATH = Join-Path $backendDir 'models\maternal-risk-v1\random_forest.joblib'
  $env:MATERNALAI_REPORT_STORAGE_DIR = $storageDir
  $env:PYTHONPATH = $backendDir
  $env:FRONTEND_ORIGIN = $webUrl
  $env:VITE_API_BASE_URL = $apiUrl
  $env:E2E_PREFIX = $runPrefix
  $env:E2E_ADMIN_EMAIL = $adminEmail
  $env:E2E_ADMIN_PASSWORD = $adminPassword
  $env:E2E_BASE_URL = $webUrl
  $env:E2E_API_BASE_URL = $apiUrl
  $env:E2E_EVIDENCE_DIR = $evidenceDir
  $env:E2E_FIXTURE_DIR = $fixtureDir
  $env:E2E_COMPLETE_PDF = Join-Path $fixtureDir "synthetic-complete-$runPrefix.pdf"
  $env:E2E_INCOMPLETE_PDF = Join-Path $fixtureDir "synthetic-incomplete-$runPrefix.pdf"
  $env:E2E_PNG = Join-Path $fixtureDir "synthetic-image-$runPrefix.png"
  $env:E2E_JPEG = Join-Path $fixtureDir "synthetic-image-$runPrefix.jpg"

  & $python (Join-Path $PSScriptRoot 'bootstrap_e2e.py')
  if ($LASTEXITCODE -ne 0) { throw 'Disposable PostgreSQL preflight or synthetic fixture setup failed.' }

  $backendProcess = Start-Process -FilePath $python -ArgumentList @(
    '-m', 'uvicorn', 'main:app', '--host', '127.0.0.1', '--port', '8787', '--log-level', 'warning'
  ) -WorkingDirectory $backendDir -WindowStyle Hidden -PassThru
  $frontendProcess = Start-Process -FilePath (Get-Command node.exe).Source -ArgumentList @(
    $viteEntry, '--host', '127.0.0.1', '--port', '5188'
  ) -WorkingDirectory $frontendDir -WindowStyle Hidden -PassThru

  $ready = $false
  for ($attempt = 0; $attempt -lt 60; $attempt++) {
    try {
      $dbHealth = Invoke-RestMethod -Uri "$apiUrl/health/db" -TimeoutSec 2
      $front = Invoke-WebRequest -Uri $webUrl -UseBasicParsing -TimeoutSec 2
      if ($dbHealth.status -eq 'ok' -and $front.StatusCode -eq 200) { $ready = $true; break }
    } catch { Start-Sleep -Milliseconds 500 }
  }
  if (-not $ready) { throw 'Isolated backend and frontend did not become ready.' }

  Push-Location $frontendDir
  try { npm.cmd run test:e2e; $testExit = $LASTEXITCODE }
  finally { Pop-Location }
} catch {
  Write-Output ("E2E failure: " + $_.Exception.GetType().Name)
  $testExit = 1
} finally {
  foreach ($process in @($frontendProcess, $backendProcess)) {
    if ($null -ne $process) {
      try { Stop-Process -Id $process.Id -Force -ErrorAction Stop } catch { $cleanupFailed = $true }
    }
  }
  if ($env:MATERNALAI_DATABASE_URL -and $env:E2E_PREFIX) {
    try {
      & $python (Join-Path $PSScriptRoot 'cleanup_e2e.py')
      if ($LASTEXITCODE -ne 0) { $cleanupFailed = $true }
    } catch { Write-Output ("Synthetic database cleanup failed: " + $_.Exception.GetType().Name); $cleanupFailed = $true }
  }
  foreach ($ownedDir in @($storageDir, $fixtureDir)) {
    if (Test-Path -LiteralPath $ownedDir) {
      try {
        $resolved = [IO.Path]::GetFullPath($ownedDir)
        if (-not $resolved.StartsWith([IO.Path]::GetFullPath($workRoot), [StringComparison]::OrdinalIgnoreCase)) {
          throw 'Cleanup target is outside the dedicated verification work directory.'
        }
        Remove-Item -LiteralPath $resolved -Recurse -Force
        if (Test-Path -LiteralPath $resolved) { throw 'Dedicated temporary directory remains after cleanup.' }
      } catch { Write-Output 'Synthetic temporary directory cleanup failed'; $cleanupFailed = $true }
    }
  }
  foreach ($name in $envNames) {
    $oldValue = $originalEnvironment[$name]
    if ($null -eq $oldValue) { Remove-Item "Env:$name" -ErrorAction SilentlyContinue }
    else { Set-Item "Env:$name" $oldValue }
  }
}

if ($cleanupFailed) { Write-Output 'RESULT FAIL cleanup'; exit 2 }
if ($testExit -ne 0) { Write-Output 'RESULT FAIL Playwright'; exit $testExit }
Write-Output 'RESULT PASS Playwright and synthetic cleanup'
