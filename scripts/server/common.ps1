# 서버 토글 스크립트 공용 함수 (toggle-prod.ps1 / toggle-dev.ps1 에서 dot-source)
$Root   = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$RunDir = Join-Path $PSScriptRoot '.run'   # 실행 중인 서버 창 PID 기록 (gitignore)
New-Item -ItemType Directory -Force $RunDir | Out-Null

$BackendPort  = 8000
$FrontendPort = 5173

function Test-Port([int]$Port) {
    [bool](Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue)
}

function Get-PidFile([string]$Name) { Join-Path $RunDir "$Name.pids" }

# 기록된 서버 창 중 하나라도 살아 있으면 실행 중(빌드/기동 중 포함)으로 본다
function Test-Running([string]$Name) {
    $file = Get-PidFile $Name
    if (-not (Test-Path $file)) { return $false }
    foreach ($id in Get-Content $file) {
        if ($id -and (Get-Process -Id ([int]$id) -ErrorAction SilentlyContinue)) { return $true }
    }
    Remove-Item $file -Force
    return $false
}

function Test-DevOn  { (Test-Running 'dev') -or (Test-Port $FrontendPort) }
function Test-ProdOn { (Test-Running 'prod') -or ((Test-Port $BackendPort) -and -not (Test-DevOn)) }

function Show-Message([string]$Text, [int]$Icon = 64, [int]$Seconds = 4) {
    # Icon: 64=정보, 48=경고, 16=오류 / Seconds 후 자동으로 닫힘
    $null = (New-Object -ComObject WScript.Shell).Popup($Text, $Seconds, 'make-video 서버', $Icon)
}

# 최소화된 cmd 창에서 명령 실행 (오류가 나도 창이 남아 로그 확인 가능)
function Start-ServerWindow([string]$Name, [string]$Title, [string]$WorkDir, [string]$Command) {
    $p = Start-Process cmd.exe -ArgumentList "/k title $Title && $Command" `
        -WorkingDirectory $WorkDir -WindowStyle Minimized -PassThru
    Add-Content (Get-PidFile $Name) $p.Id
}

function Stop-ProcessTree([int]$Id) {
    cmd.exe /c "taskkill /T /F /PID $Id >nul 2>&1"
}

function Stop-Server([string]$Name, [int[]]$Ports) {
    $file = Get-PidFile $Name
    if (Test-Path $file) {
        foreach ($id in Get-Content $file) { if ($id) { Stop-ProcessTree ([int]$id) } }
        Remove-Item $file -Force
    }
    # 기록 밖에서 띄운 서버가 포트를 잡고 있으면 그것도 정리
    foreach ($port in $Ports) {
        Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue |
            Select-Object -ExpandProperty OwningProcess -Unique |
            ForEach-Object { Stop-ProcessTree $_ }
    }
}

function Wait-Ports([int[]]$Ports, [int]$TimeoutSec) {
    $deadline = (Get-Date).AddSeconds($TimeoutSec)
    while ((Get-Date) -lt $deadline) {
        if (-not ($Ports | Where-Object { -not (Test-Port $_) })) { return $true }
        Start-Sleep -Seconds 1
    }
    return $false
}
