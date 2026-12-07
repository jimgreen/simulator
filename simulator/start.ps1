param(
    [string]$Python = 'python',
    [string]$Workspace = '',
    [string]$Scene = '',
    [switch]$Foreground
)
$ErrorActionPreference = 'Stop'
$pythonExe = (Get-Command $Python -ErrorAction Stop).Source
$launcher = Join-Path $PSScriptRoot 'run.py'
$sharedReq = Join-Path (Split-Path $PSScriptRoot -Parent) 'shared\requirements.txt'
$requirements = if (Test-Path -LiteralPath $sharedReq) { $sharedReq } else { Join-Path $PSScriptRoot 'requirements.txt' }
& $pythonExe -c 'import numpy, scipy'
if ($LASTEXITCODE -ne 0) { throw ('Install dependencies: "' + $pythonExe + '" -m pip install -r "' + $requirements + '"') }
$settings = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'startup.json') -Raw | ConvertFrom-Json
$webHost = if ($settings.host -eq '0.0.0.0') { '127.0.0.1' } else { $settings.host }
$url = 'http://' + $webHost + ':' + $settings.port
$logDir = Join-Path $PSScriptRoot 'log'
New-Item -ItemType Directory -Path $logDir -Force | Out-Null
$pidFile = Join-Path $logDir 'simulator.pid'
$listener = @(Get-NetTCPConnection -LocalPort $settings.port -State Listen -ErrorAction SilentlyContinue)
if ($listener.Count) {
    $existing = Get-CimInstance Win32_Process -Filter ('ProcessId=' + $listener[0].OwningProcess)
    if (-not $existing -or $existing.CommandLine -notlike ('*' + $launcher + '*')) {
        throw ('Port is occupied by another service: ' + $settings.port)
    }
    $health = Invoke-RestMethod ($url + '/api/health') -TimeoutSec 35
    if (-not $health.ok) { throw 'Service health check failed.' }
    Set-Content -LiteralPath $pidFile -Value "$($existing.ProcessId)" -Encoding Ascii
    [pscustomobject]@{Role='simulator';URL=$url;ProcessId=$existing.ProcessId;State='already running'}
    return
}
if ($Foreground) {
    $fgArgs = @('-X', 'utf8', '-u', $launcher, '--foreground')
    if ($Workspace) { $fgArgs += @('--workspace', $Workspace) }
    if ($Scene) { $fgArgs += @('--scene', $Scene) }
    Write-Host "正在前台启动 simulator 控制台: $url (Ctrl+C 停止)"
    & $pythonExe @fgArgs
    exit $LASTEXITCODE
}
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss-fff'
$stdout = Join-Path $logDir ('launcher-' + $stamp + '.log')
$stderr = Join-Path $logDir ('launcher-' + $stamp + '.err.log')
$argList = @('-X','utf8','-u',('"' + $launcher + '"'),'--foreground')
if ($Workspace) { $argList += @('--workspace', ('"' + $Workspace + '"')) }
if ($Scene) { $argList += @('--scene', ('"' + $Scene + '"')) }
$process = Start-Process -FilePath $pythonExe -ArgumentList $argList -WorkingDirectory $PSScriptRoot -WindowStyle Hidden -RedirectStandardOutput $stdout -RedirectStandardError $stderr -PassThru
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(40)
    $healthy = $false
    while ([DateTime]::UtcNow -lt $deadline) {
        $process.Refresh()
        if ($process.HasExited) { throw ('Startup failed: ' + (Get-Content -LiteralPath $stderr -Raw)) }
        try {
            $health = Invoke-RestMethod ($url + '/api/health') -TimeoutSec 35
            if ($health.ok) { $healthy = $true; break }
        } catch { Start-Sleep -Milliseconds 200 }
    }
    if (-not $healthy) { throw ('Health check timed out; inspect ' + $stderr) }
} catch {
    if (-not $process.HasExited) { Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue }
    throw
}
Set-Content -LiteralPath $pidFile -Value "$($process.Id)" -Encoding Ascii
[pscustomobject]@{Role='simulator';URL=$url;ProcessId=$process.Id;State='started'}
