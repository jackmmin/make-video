# 개발서버 토글: 켜져 있으면 끄고, 꺼져 있으면 백엔드(--reload, 8000) + Vite(5173)를 켠다
. (Join-Path $PSScriptRoot 'common.ps1')

if (Test-DevOn) {
    Stop-Server 'dev' @($BackendPort, $FrontendPort)
    Show-Message '개발서버를 껐습니다.'
    exit
}

if (Test-ProdOn) {
    Show-Message "일반서버가 켜져 있어 개발서버를 켤 수 없습니다.`n일반서버 아이콘으로 먼저 꺼 주세요." 48
    exit
}

Start-ServerWindow 'dev' 'make-video DEV backend (8000)' (Join-Path $Root 'backend') `
    "py -m uvicorn app.main:app --reload --port $BackendPort"
Start-ServerWindow 'dev' 'make-video DEV frontend (5173)' (Join-Path $Root 'frontend') `
    "npm run dev -- --port $FrontendPort --strictPort"
Show-Message "개발서버를 켜는 중입니다.`n준비되면 브라우저가 열립니다." 64 3

if (Wait-Ports @($BackendPort, $FrontendPort) 90) {
    Start-Process "http://localhost:$FrontendPort"
} else {
    Show-Message "개발서버가 90초 안에 뜨지 않았습니다.`n작업 표시줄의 'make-video DEV' 창에서 오류를 확인하세요." 16 10
}
