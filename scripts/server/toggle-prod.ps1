# 일반서버 토글: 켜져 있으면 끄고, 꺼져 있으면 프런트 빌드 후 백엔드(8000)로 켠다
. (Join-Path $PSScriptRoot 'common.ps1')

if (Test-ProdOn) {
    Stop-Server 'prod' @($BackendPort)
    Show-Message '일반서버를 껐습니다.'
    exit
}

if (Test-DevOn) {
    Show-Message "개발서버가 켜져 있어 일반서버를 켤 수 없습니다.`n개발서버 아이콘으로 먼저 꺼 주세요." 48
    exit
}

Start-ServerWindow 'prod' 'make-video PROD (8000)' $Root `
    "cd frontend && npm run build && cd ..\backend && py -m uvicorn app.main:app --port $BackendPort"
Show-Message "일반서버를 켜는 중입니다 (프런트 빌드 포함).`n준비되면 브라우저가 열립니다." 64 3

if (Wait-Ports @($BackendPort) 180) {
    Start-Process "http://localhost:$BackendPort"
} else {
    Show-Message "일반서버가 3분 안에 뜨지 않았습니다.`n작업 표시줄의 'make-video PROD' 창에서 오류를 확인하세요." 16 10
}
