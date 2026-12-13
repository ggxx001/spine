# 确保看门在跑（由计划任务 GagaKanmen 每 3 分钟调用一次）
# 目的：看门本身不能依赖 DSH 进程树——DSH 重启会把它一起带走
$ErrorActionPreference = 'SilentlyContinue'
$Log = 'D:\嘎嘎大鱼\工具\ensure_kanmen.log'
function Say($m) { Add-Content -Path $Log -Value ("{0}  {1}" -f (Get-Date -Format 'MM-dd HH:mm:ss'), $m) -Encoding UTF8 }

$procs = Get-CimInstance Win32_Process -Filter "Name='powershell.exe'" | Where-Object { $_.CommandLine -match '看门\.ps1' }
if ($procs) { return }   # 已经在跑，什么都不做

Start-Process -FilePath 'wscript.exe' -ArgumentList '//nologo','D:\嘎嘎大鱼\eye-test\run-hidden.vbs','D:\嘎嘎大鱼\工具\看门.ps1' -WindowStyle Hidden
Say '看门不在，已用 run-hidden.vbs 拉起'
