# 프로젝트 루트에 서버 토글 바로가기 2개를 만든다 (.lnk는 PC별 절대경로가 들어가므로 gitignore)
#   실행: powershell -ExecutionPolicy Bypass -File scripts\create_shortcuts.ps1
$Root = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$ServerDir = Join-Path $PSScriptRoot 'server'
$Shell = New-Object -ComObject WScript.Shell

$items = @(
    @{ Name = '일반서버 켜기·끄기'; Script = 'toggle-prod.ps1'; Icon = 'prod.ico'; Desc = '일반서버(빌드 + 8000) 켜기/끄기' },
    @{ Name = '개발서버 켜기·끄기'; Script = 'toggle-dev.ps1';  Icon = 'dev.ico';  Desc = '개발서버(8000 --reload + 5173) 켜기/끄기' }
)

foreach ($it in $items) {
    $lnk = $Shell.CreateShortcut((Join-Path $Root "$($it.Name).lnk"))
    $lnk.TargetPath = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
    $lnk.Arguments = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$(Join-Path $ServerDir $it.Script)`""
    $lnk.WorkingDirectory = $Root
    $lnk.IconLocation = "$(Join-Path $ServerDir "icons\$($it.Icon)"),0"
    $lnk.Description = $it.Desc
    $lnk.WindowStyle = 7   # 최소화
    $lnk.Save()
    Write-Host "생성: $($it.Name).lnk"
}
