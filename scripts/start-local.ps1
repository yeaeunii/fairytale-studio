$ErrorActionPreference = 'Stop'
$projectDirectory = Split-Path -Parent $PSScriptRoot
$pythonExecutable = Join-Path $projectDirectory 'backend\.venv\Scripts\python.exe'
$frontendEntry = Join-Path $projectDirectory 'frontend\dist\index.html'
if (-not (Test-Path -LiteralPath $pythonExecutable)) {
    throw 'Python environment is missing. Follow README setup steps after installation approval.'
}
if (-not (Test-Path -LiteralPath $frontendEntry)) {
    throw 'Frontend build is missing. Build the frontend after installation approval.'
}
Set-Location -LiteralPath (Join-Path $projectDirectory 'backend')
$appUrl = 'http://127.0.0.1:8000'
$existing = Get-NetTCPConnection -LocalAddress '127.0.0.1' -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($existing) { throw 'Port 8000 is already in use. Close the existing FairyTale server before starting another.' }
$workspaceData = Join-Path $projectDirectory '.local\ui-data'
if (Test-Path -LiteralPath (Join-Path $workspaceData 'database\fairytale.sqlite3')) {
    $env:FAIRYTALE_DATA_ROOT = $workspaceData
    $env:FAIRYTALE_CONFIG_HOME = Join-Path $projectDirectory '.local\ui-config'
}
$chromePath = 'C:\Program Files\Google\Chrome\Application\chrome.exe'
$edgePath = 'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'
$server = Start-Process -FilePath $pythonExecutable -ArgumentList @('-m','uvicorn','app.main:app','--host','127.0.0.1','--port','8000') -WorkingDirectory (Get-Location).Path -WindowStyle Hidden -PassThru
try {
    $ready = $false
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        if ($server.HasExited) { throw "Server exited with code $($server.ExitCode)." }
        try {
            Invoke-RestMethod -Uri "$appUrl/api/session" -Headers @{'X-FairyTale-Client'='local-web'} -TimeoutSec 1 | Out-Null
            $ready = $true
            break
        } catch { Start-Sleep -Milliseconds 300 }
    }
    if (-not $ready) { throw 'Local server did not become ready on port 8000.' }
    if (Test-Path -LiteralPath $chromePath) { Start-Process -FilePath $chromePath -ArgumentList $appUrl }
    elseif (Test-Path -LiteralPath $edgePath) { Start-Process -FilePath $edgePath -ArgumentList $appUrl }
    else { Start-Process -FilePath $appUrl }
    Write-Host "FairyTale is running at $appUrl. Press Ctrl+C to stop."
    $server.WaitForExit()
} finally {
    if (-not $server.HasExited) { Stop-Process -Id $server.Id }
}
