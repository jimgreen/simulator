param(
    [string]$Python = "",
    [ValidateSet("streamable-http", "sse", "stdio")]
    [string]$Transport = "streamable-http",
    [string]$BindHost = "",
    [int]$Port = 0,
    [string]$Path = "",
    [string]$SimulatorUrl = "",
    [string]$TraineeUrl = "",
    [string]$Workspace = "",
    [string]$Scene = "",
    [switch]$Stateless,
    [switch]$JsonResponse,
    [switch]$Foreground
)

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = Split-Path -Parent $ScriptDir
$Launcher = Join-Path $ScriptDir "run.py"

# 优先使用本地虚拟环境 Python，缺失时回退系统 python
if (-not $Python) {
    $VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    if (Test-Path -LiteralPath $VenvPy) {
        $Python = $VenvPy
    } else {
        $Python = "python"
    }
}
$PythonExe = (Get-Command $Python -ErrorAction Stop).Source

$RunArgs = @("-X", "utf8", $Launcher, "--transport", $Transport)
if ($Workspace) { $RunArgs += @("--workspace", $Workspace) }
if ($Scene) { $RunArgs += @("--scene", $Scene) }
if ($SimulatorUrl) { $RunArgs += @("--simulator-url", $SimulatorUrl) }
if ($TraineeUrl) { $RunArgs += @("--trainee-url", $TraineeUrl) }

# stdio 模式严禁转后台，且严禁向 stdout 打印任何干扰 JSON-RPC 通信的文本
if ($Transport -eq "stdio") {
    Push-Location $RepoRoot
    try {
        & $PythonExe @RunArgs
        exit $LASTEXITCODE
    } finally {
        Pop-Location
    }
}

# HTTP/SSE 模式未显式指定主机/端口时，从仓库 config.py 读取默认值
if (-not $BindHost -or $Port -le 0) {
    $cfgJson = & $PythonExe -X utf8 -c "import json, sys; sys.path.insert(0, r'$RepoRoot'); import config; print(json.dumps({'host': config.get_host(), 'port': config.get_port('mcp'), 'path': str(config.SERVICES.get('mcp', {}).get('path') or '/mcp')}))"
    if ($LASTEXITCODE -eq 0 -and $cfgJson) {
        $cfg = $cfgJson | ConvertFrom-Json
        if (-not $BindHost) { $BindHost = [string]$cfg.host }
        if ($Port -le 0) { $Port = [int]$cfg.port }
        if (-not $Path -and $cfg.path) { $Path = [string]$cfg.path }
    } else {
        if (-not $BindHost) { $BindHost = "127.0.0.1" }
        if ($Port -le 0) { $Port = 18730 }
        if (-not $Path) { $Path = "/mcp" }
    }
}
if (-not $Path) { $Path = "/mcp" }
$NormPath = "/" + $Path.Trim("/")
$ProbeHost = if ($BindHost -in @("0.0.0.0", "::", "[::]")) { "127.0.0.1" } else { $BindHost }
$EndpointUrl = "http://$ProbeHost`:$Port$NormPath"

$RunArgs += @("--host", $BindHost, "--port", "$Port", "--path", $NormPath)
if ($Stateless) { $RunArgs += "--stateless" }
if ($JsonResponse) { $RunArgs += "--json-response" }

# 端口已被监听时检测是否已有本服务实例运行
$listener = @(Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue)
if ($listener.Count -gt 0) {
    $existing = Get-CimInstance Win32_Process -Filter ("ProcessId=" + $listener[0].OwningProcess) -ErrorAction SilentlyContinue
    if ($existing -and $existing.CommandLine -like "*mcp_server*run.py*") {
        Write-Host "Simulator MCP 服务已在运行: $EndpointUrl (PID=$($existing.ProcessId))"
        exit 0
    }
    throw "端口 $Port 已被其他服务占用"
}

if ($Foreground) {
    $RunArgs += "--foreground"
    Write-Host "正在前台启动 Simulator MCP 服务 ($Transport): $EndpointUrl (Ctrl+C 停止)"
} else {
    $RunArgs += "--daemon"
}

Push-Location $RepoRoot
try {
    & $PythonExe @RunArgs
    exit $LASTEXITCODE
} finally {
    Pop-Location
}
