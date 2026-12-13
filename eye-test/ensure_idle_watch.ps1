$log='D:\嘎嘎大鱼\eye-test\idle-watch-guard.log'
$procs = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue
$PYW = 'C:\Users\28579\AppData\Local\Programs\Python\Python311\pythonw.exe'
function Alive($name) {
  return [bool]($procs | Where-Object { $_.CommandLine -like ('*' + $name + '*') })
}

# 2026-11-03 第三次修：前两次都是「修好了、一重启又没了」。
# 根因是这些 pythonw 由 DSH 的 shell 进程树拉起，DSH 一重启整个 Job 被回收，连带杀光。
# 现在统一用 WMI 创建进程：父进程是 WmiPrvSE.exe，跟调用者无关，DSH 重启杀不到。
function TryStart($name, $argList, $workDir) {
  try {
    $cmd = '"' + $PYW + '" ' + $argList
    $a = @{ CommandLine = $cmd }
    if ($workDir) { $a.CurrentDirectory = $workDir }
    $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a -ErrorAction Stop
    if ($r.ReturnValue -ne 0) { throw ('WMI 返回码 ' + $r.ReturnValue) }
    Start-Sleep -Milliseconds 700
    $again = Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" -ErrorAction SilentlyContinue
    if (-not [bool]($again | Where-Object { $_.CommandLine -like ('*' + $name + '*') })) { throw '起完没存活' }
    ('{0}  {1} restarted ok (detached)' -f (Get-Date -Format 'HH:mm:ss'), $name) | Out-File -FilePath $log -Append -Encoding utf8
    return $true
  } catch {
    ('{0}  {1} RESTART FAILED: {2}' -f (Get-Date -Format 'HH:mm:ss'), $name, $_.Exception.Message) | Out-File -FilePath $log -Append -Encoding utf8
    return $false
  }
}

# 闸门数据过期 = 传感器死了（2026-11-01 卡了 2.5 小时才发现：文件停在 21:18，让位闸门一直报 busy）
$staleFile = 'D:\嘎嘎大鱼\eye-test\user_idle.json'
$staleSec = 9999
if (Test-Path $staleFile) { $staleSec = ((Get-Date) - (Get-Item $staleFile).LastWriteTime).TotalSeconds }
if ($staleSec -gt 60) {
  $procs | Where-Object { $_.CommandLine -like '*input_watch.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
  TryStart 'input_watch.py' 'input_watch.py' 'D:\嘎嘎大鱼\eye-test' | Out-Null
} elseif (-not (Alive 'input_watch.py')) {
  TryStart 'input_watch.py' 'input_watch.py' 'D:\嘎嘎大鱼\eye-test' | Out-Null
}

# 2026-12-11 知鱼：只在真录屏时才起录制条。原来无条件拉起 -> 她没录屏也每分钟冒一个 tk 小窗。
$recOn = $false
try { $recOn = ((Get-Content 'C:/gdm/rec_state.json' -Raw -ErrorAction Stop | ConvertFrom-Json).state -ne 'idle') } catch { }
if ($recOn -and (-not (Alive 'hud_rec.py'))) {
  TryStart 'hud_rec.py' 'hud_rec.py' 'D:\嘎嘎大鱼\eye-test' | Out-Null
}
# hud_cursor 自带 HOLD 一小时就退，给 86400 免得一小时掉一次
# 2026-12-11 知鱼：hud_cursor 实测起完 4 秒内静默退出且无报错，每分钟重试=每分钟建一次 Tk 再毁=闪。
# 改成只在脊髓真在操作（hud_beat.txt 30 秒内刷新）时才起，平时一次都不碰。
$beat = 'D:/嘎嘎大鱼/eye-test/hud_beat.txt'
$beatFresh = $false
if (Test-Path $beat) { $beatFresh = (((Get-Date) - (Get-Item $beat).LastWriteTime).TotalSeconds -lt 30) }
if ($beatFresh -and (-not (Alive 'hud_cursor.py'))) {
  TryStart 'hud_cursor.py' 'hud_cursor.py 86400' 'D:\嘎嘎大鱼\eye-test' | Out-Null
}
if (-not (Alive 'room_server.py')) {
  TryStart 'room_server.py' 'D:\嘎嘎大鱼\房间\room_server.py' '' | Out-Null
}
if (-not (Alive 'waiting.py')) {
  TryStart 'waiting.py' 'D:\嘎嘎大鱼\工具\waiting.py' '' | Out-Null
}
if (-not (Alive 'input_habits.py')) {
  TryStart 'input_habits.py' 'input_habits.py' 'D:\嘎嘎大鱼\eye-test' | Out-Null
}
if (-not (Alive 'idle_watch.py')) {
  TryStart 'idle_watch.py' 'idle_watch.py' 'D:\嘎嘎大鱼\eye-test' | Out-Null
}
# 感知原来不在兜底名单里。DSH 一重启它就没了，也没人管
#（第二次出现「提示又没了」才发现：hud 有兜底、感知没有）
if (-not (Alive '感知.py')) {
  TryStart '感知.py' 'D:\嘎嘎大鱼\工具\感知.py 3' 'D:\嘎嘎大鱼\工具' | Out-Null
}

# 每天清一次刷视频的临时文件（她 2026-11-01 定：临时文件快清，好素材长期留）
$stamp = 'D:\嘎嘎大鱼\拉片\_tmp\.last-clean'
$today = (Get-Date).ToString('yyyy-MM-dd')
if ((Get-Date).Hour -ge 4 -and (-not (Test-Path $stamp) -or (Get-Content $stamp -Raw).Trim() -ne $today)) {
  try {
    $a = @{ CommandLine = ('"' + $PYW + '" "D:\嘎嘎大鱼\工具\素材清理.py"') }
    Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a | Out-Null
    New-Item -ItemType Directory -Force -Path 'D:\嘎嘎大鱼\拉片\_tmp' | Out-Null
    $today | Out-File -FilePath $stamp -Encoding utf8
  } catch { }
}

