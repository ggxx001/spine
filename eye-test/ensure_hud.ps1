# ensure_hud.ps1 —— HUD 常驻看守 + 重拉上限（2026-12-13，节点 90857426）
#
# HUD 本体是**单进程**：pythonw.exe hud_frame.py（无参数就是画框进程）。
# 本脚本每次只做一件判决，并把判决写进 运行\hud\hud_ensure.log（每次必写一行，
# 否则静默失败没法发现）。判决四种：
#   alive        已经在跑（顺带把 30 分钟窗口外的旧记录剪掉）
#   start        不在 → 起一次
#   skip-gaveup  上一轮已判定放弃，不再起
#   giveup       30 分钟内第 4 次重拉 → 记 gave_up=1 并写放弃原因
#
# 计数文件 运行\hud\hud_relaunch.json：
#   restarts       最近几次「不在→起」的时刻数组（升序，保留最近 6 条）
#   attempts       窗口内已起过几次（= restarts 条数；30 分钟滑动窗口，出窗自然失效）
#   window_start   窗口内最早一次起进程的时刻
#   gave_up        1 = 放弃（要复活得人先删这个 json）
#   last_exit_probe 最后一次看到它活着时的 {ts,pid,alive_s} —— 用来给放弃原因写
#                  「上次存活多久」（WMI 起的进程死了拿不到退出码，只能记存活时长）
# 判据 5：杀掉后最多重拉 3 次，第 4 次停手写日志说明原因。
#
# 2026-12-13 / C3：上一版是「存活满 300s 就把 attempts 清零」，于是 10 分钟一崩的
# HUD 永远够不到第 4 次（每次单独看都算「起成功了」），gave_up 永远不会出现。
# 现在换成「30 分钟滑动窗口」：零秒连杀、10 分钟一崩，都落进同一个窗口里数。
#
# 起法：WMI Create 而不是 Start-Process —— 挂在 DSH/PowerShell 进程树下的进程，
# DSH 一重启整个 Job 被回收，HUD 跟着没（ensure_idle_watch.ps1 2026-11-03 踩过）。
# WMI 建的进程父级是 WmiPrvSE.exe，与调用者无关。
#
# 为什么不直接 run-hidden.vbs 起 hud_frame.py：那个 vbs 的调用链是
# wscript -> pythonw 工具\隐藏跑.py -> powershell -File <参数>，参数必须是 .ps1；
# 把 .py 交给它会变成「powershell 解析 python 源码」，静默不跑。
# run-hidden.vbs 在这里只负责**本文件自己**（计划任务 -> vbs -> 本 ps1）。
#
# 本文件必须存成 **UTF-8 带 BOM**：PS 5.1 会按 ANSI 读无 BOM 文件，中文注释里的
# 引号/反斜杠会把后面的代码吃掉，结果是 rc=1 且一行日志都没有（上一轮真踩过）。
#
# 注册命令（本轮**不执行**；自启入口属于「要改先报」，等她点头再注册）：
#   schtasks /Create /TN GagaHud /SC MINUTE /MO 1 /TR "wscript.exe //nologo \"D:\嘎嘎大鱼\eye-test\run-hidden.vbs\" \"D:\嘎嘎大鱼\eye-test\ensure_hud.ps1\"" /F
#
$ErrorActionPreference = 'Stop'

# 2026-12-13（fix-2 / review-2 m5）：状态目录可被 GAGA_HUD_STATE_DIR 覆盖 ——
# 测试_常驻.py 用它把 hud_relaunch.json / hud_relaunch.log / hud_ensure.log 全放进
# eye-test\temp\state，**不碰生产 运行\hud**；不设时仍是生产目录（计划任务那条链路不变）。
$dir  = if ($env:GAGA_HUD_STATE_DIR) { [string]$env:GAGA_HUD_STATE_DIR } else { 'D:\嘎嘎大鱼\运行\hud' }
$log  = Join-Path $dir 'hud_ensure.log'
$PYW  = 'C:\Users\28579\AppData\Local\Programs\Python\Python311\pythonw.exe'
# 2026-12-14 17:52：拉的对象**改回** hud_frame.py（她定「留 hud_frame」）。frame_daemon.py 只归档不再拉。
# 2026-12-14 早先曾换成 frame_daemon.py。原因是 hud_frame.py 走「全屏离屏画布 +
# 夹进工作区」，在 150% DPI 上画布与目标不同坐标系，日志有 frame vis、屏幕上一个像素都没有
# （实测 目标 rect=(251,70,2267,1244) / 画布=(255,133,2249,1235)）。frame_daemon 每帧按
# GetWindowRect 把浮层摆到目标外沿，已由像素采样验过（左/上/右三条边 47,182,212）。
$HUD  = 'D:\嘎嘎大鱼\eye-test\hud_frame.py'
$RL   = Join-Path $dir 'hud_relaunch.json'
$GIVE = Join-Path $dir 'hud_relaunch.log'

# 2026-12-13（fix-2 / review-2 m4 + m10）：这一轮 ensure 照哪本账判「常驻在不在」。
#   生产：不设 GAGA_HUD_EVENTS → 判生产账本，起进程仍是**无参**（与历史完全一致）。
#   测试：GAGA_HUD_EVENTS=…事件流-测试.jsonl → 只把「--events 指向同一本账」的进程算常驻，
#         起进程时显式带上同一个 --events（HUD 的互斥按账本分域，带对了才不会互相挡）。
$EV      = if ($env:GAGA_HUD_EVENTS) { [string]$env:GAGA_HUD_EVENTS } else { 'D:\嘎嘎大鱼\运行\事件流.jsonl' }
$EV_NORM = ''

function Norm-EvPath([string]$p) {
  # 与 hud_frame.py:_norm_ev_path 同口径：abspath → 反斜杠统一 → 小写
  if (-not $p) { return '' }
  try { $p = [System.IO.Path]::GetFullPath($p) } catch { }
  return ($p -replace '/', '\').ToLowerInvariant()
}
$EV_NORM = Norm-EvPath $EV
$WINDOW_S      = 1800.0    # 滑动窗口 = 30 分钟
$MAX_ATTEMPTS  = 3         # 窗口内最多重拉 3 次；窗口内第 4 次放弃
$KEEP_RESTARTS = 6         # restarts 数组保留最近 6 条（够判一次窗口，又不会无限长）
$ALIVE_POLL_S  = 3.0       # 起完最多轮询 3s 判存活（每 200ms 一次）
$TS_FMT        = 'yyyy-MM-ddTHH:mm:ss'

$UTF8 = New-Object System.Text.UTF8Encoding($false)

function Write-Utf8([string]$path, [string]$text) {
  [System.IO.File]::WriteAllText($path, $text, $UTF8)
}

function Write-Log([string]$verdict, [string]$detail) {
  try {
    $line = ('{0}  {1}  {2}' -f (Get-Date -Format $TS_FMT), $verdict, $detail)
    [System.IO.File]::AppendAllText($log, ($line + "`r`n"), $UTF8)
  } catch { }
}

# 放弃原因写在独立文件里（要能事后查「为什么它不在了」），不是 ensure 的流水账
function Write-GiveUp([string]$line) {
  try {
    [System.IO.File]::AppendAllText($GIVE,
      (('{0}  {1}' -f (Get-Date -Format $TS_FMT), $line) + "`r`n"), $UTF8)
  } catch { }
}

if (-not (Test-Path $dir)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }

# 常驻 HUD = python*.exe + 命令行含 hud_frame.py + **不带 --events** + **不带 --hold**
# 2026-12-13 / m5（review-2 m4，原注写错成 m5）：上一版写死 Filter "Name='pythonw.exe'"，
# python.exe 起的 HUD 被当成「不在」→ 同一个 HUD 被再起一份（双进程双框）；两种解释器都认。
# 2026-12-13 fix-2 / review-2 m4：`--events` 子进程是测试/调试起的一次性画框进程，
# **不是常驻**。老写法把它们也算常驻，于是测试期间 ensure 记 alive、last_exit_probe 写测试
# pid，真常驻死了却不重拉、重拉账本也被污染。`--hold` 同理（m10：非一次性调参跑法，
# 同样不算常驻）。用 WQL LIKE 而不是全表枚举：仍是「一条廉价查询」，可放进 200ms 轮询。
# 隔离例外：设了 GAGA_HUD_EVENTS / GAGA_HUD_STATE_DIR 时，这本账自己起的常驻也带
# `--events <这本账>` —— 指向同一本账的要认，指向别的账的才排除（其余口径不变）。
function Hud-Procs {
  $isolated = [bool]($env:GAGA_HUD_EVENTS -or $env:GAGA_HUD_STATE_DIR)
  Get-CimInstance Win32_Process -Filter "Name LIKE 'python%.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
      $cmd = [string]$_.CommandLine
      if ($cmd -notlike '*hud_frame.py*') { return $false }
      if ($cmd -like '*--hold*') { return $false }
      $i = $cmd.IndexOf('--events')
      if ($i -lt 0) {
        # 无 --events：生产口径的 ensure 认它；隔离 ensure 只认自己那本账
        return (-not $isolated)
      }
      if (-not $isolated) { return $false }
      $rest = $cmd.Substring($i + 8).TrimStart()
      if ($rest.StartsWith('"')) {
        $j = $rest.IndexOf('"', 1)
        if ($j -lt 0) { return $false }
        return ((Norm-EvPath $rest.Substring(1, $j - 1)) -eq $EV_NORM)
      }
      $val = ($rest -split '\s+')[0]
      return ((Norm-EvPath $val) -eq $EV_NORM)
    }
}

# 状态文件：坏了就当空（坏 json 不该让看守永久停摆，但会留一行日志）
$state = [ordered]@{
  attempts = 0; window_start = $null; gave_up = $false; last_exit_probe = $null; restarts = @()
}
$stateBad = ''
if (Test-Path $RL) {
  try {
    $raw = [System.IO.File]::ReadAllText($RL, $UTF8)
    if ($raw.Trim()) {
      $o = $raw | ConvertFrom-Json
      if ($null -ne $o.attempts)       { $state.attempts = [int]$o.attempts }
      if ($null -ne $o.window_start)   { $state.window_start = [string]$o.window_start }
      if ($null -ne $o.gave_up)        { $state.gave_up = [bool]$o.gave_up }
      if ($null -ne $o.last_exit_probe){ $state.last_exit_probe = $o.last_exit_probe }
      if ($null -ne $o.restarts) {
        $state.restarts = @($o.restarts | ForEach-Object { [string]$_ } | Where-Object { $_ })
      } elseif ($state.attempts -gt 0) {
        # 旧账本（只有 attempts/window_start）→ 按窗口起点近似还原条数，别让旧状态失效
        $seed = [string]$state.window_start
        if (-not $seed) { $seed = (Get-Date -Format $TS_FMT) }
        $n = [Math]::Min([int]$state.attempts, $KEEP_RESTARTS)
        $state.restarts = @(1..$n | ForEach-Object { $seed })
      }
    }
  } catch { $stateBad = (' state_unreadable=' + $_.Exception.Message) }
}

function Save-State {
  try {
    Write-Utf8 $RL ($state | ConvertTo-Json -Compress -Depth 5)
  } catch { Write-Log 'state-write-failed' ($_.Exception.Message) }
}

function Get-RestartTimes {
  # restarts(string[]) -> 可比较的 datetime 数组（坏的条目直接跳过，不炸整个看守）
  $out = @()
  foreach ($s in @($state.restarts)) {
    if (-not $s) { continue }
    try {
      $out += [datetime]::Parse([string]$s, [Globalization.CultureInfo]::InvariantCulture)
    } catch { }
  }
  # 直接管道输出：不能用 return ,@(...) —— 那会把整个数组当成「一个元素」送进下游，
  # Prune-Window 里 $_.ToString() 拿到的是 Object[]（PS 5.1 报「找不到重载」）。
  $out | Sort-Object
}

function Prune-Window {
  # 只留 30 分钟窗口内的记录，再截到最近 $KEEP_RESTARTS 条；回写 attempts/window_start
  $cut = (Get-Date).AddSeconds(-$WINDOW_S)
  $keep = @(Get-RestartTimes | Where-Object { $_ -ge $cut })
  if ($keep.Count -gt $KEEP_RESTARTS) { $keep = @($keep | Select-Object -Last $KEEP_RESTARTS) }
  $state.restarts = @($keep | ForEach-Object { ([datetime]$_).ToString($TS_FMT) })
  $state.attempts = $state.restarts.Count
  if ($state.attempts -gt 0) { $state.window_start = [string]$state.restarts[0] }
  else                       { $state.window_start = $null }
  return [int]$state.attempts
}

function Add-Restart {
  # 记一次「不在→起」（含判放弃那次：账要对得上，attempts 才能等于条数）
  $stamp = (Get-Date).ToString($TS_FMT)
  $state.restarts = @(@($state.restarts) + $stamp)
  if ($state.restarts.Count -gt $KEEP_RESTARTS) {
    $state.restarts = @($state.restarts | Select-Object -Last $KEEP_RESTARTS)
  }
  $state.attempts = $state.restarts.Count
  $state.window_start = [string]$state.restarts[0]
}

$procs = @(Hud-Procs)
if ($procs.Count -gt 0) {
  $oldest = $procs | Sort-Object CreationDate | Select-Object -First 1
  $aliveS = 0.0
  try { $aliveS = ((Get-Date) - $oldest.CreationDate).TotalSeconds } catch { }
  $state.last_exit_probe = [ordered]@{
    ts = (Get-Date -Format $TS_FMT); pid = [int]$oldest.ProcessId
    alive_s = [math]::Round($aliveS, 1)
  }
  # 出窗的旧记录自然失效 —— 不再靠「活满 300s」清零（那正是 10 分钟一崩抓不住的根因）
  $inWin = Prune-Window
  Save-State
  Write-Log 'alive' ('pid={0} alive_s={1} attempts={2} in_window={2} procs={3}{4}' -f `
    $oldest.ProcessId, [math]::Round($aliveS, 1), $inWin, $procs.Count, $stateBad)
  exit 0
}

# ── 不在：先看是不是已经放弃 ───────────────────────────────────────────────
if ($state.gave_up) {
  Write-Log 'skip-gaveup' ('attempts={0} window_start={1}{2}' -f `
    $state.attempts, $state.window_start, $stateBad)
  exit 0
}

$lastAlive = 'unknown'
if ($null -ne $state.last_exit_probe) {
  try { $lastAlive = ('{0}s@pid{1}' -f $state.last_exit_probe.alive_s, $state.last_exit_probe.pid) } catch { }
}

# ── 判窗口：30 分钟内已经在重拉第 4 次 → 停手 ─────────────────────────────
$inWin = Prune-Window
$next  = $inWin + 1
if ($next -gt $MAX_ATTEMPTS) {
  Add-Restart                      # 第 4 次也记上：账本条数 = attempts，事后可复盘
  $state.gave_up = $true
  Save-State
  Write-GiveUp ('give_up attempts={0} max={1} last_alive={2} window_start={3} window_s={4} reason=keeps_dying' -f `
    $state.attempts, $MAX_ATTEMPTS, $lastAlive, $state.window_start, [int]$WINDOW_S)
  Write-Log 'giveup' ('attempts={0} max={1} last_alive={2} window_start={3} in_window={4}' -f `
    $state.attempts, $MAX_ATTEMPTS, $lastAlive, $state.window_start, $inWin)
  exit 0
}

# ── 起一次 ────────────────────────────────────────────────────────────────
# 起只用 pythonw：python.exe 会闪黑框＝事故（判据 3）。m5 放宽的是「识别」两种解释器
# （Hud-Procs），不是「起法」—— 她或别的工具用 python.exe 起的那份，ensure 认得出来、
# 不会再起第二份；真缺 pythonw 时宁可报 start-failed 让人看一眼。
if (-not (Test-Path $PYW)) {
  Write-Log 'start-failed' ('pythonw not found: ' + $PYW)
  exit 1
}

Add-Restart                        # 先记账再起：起崩了也算一次，不许白嫖
Save-State
try {
  # 隔离口径：只在 GAGA_HUD_EVENTS 设了时追加 --events（生产链路 CommandLine 一个字节不变）
  $hudArgs = ''
  if ($env:GAGA_HUD_EVENTS) { $hudArgs = ' --events "' + $EV + '"' }
  $a = @{ CommandLine = ('"' + $PYW + '" "' + $HUD + '"' + $hudArgs); CurrentDirectory = 'D:\嘎嘎大鱼\eye-test' }
  $r = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments $a
  if ($r.ReturnValue -ne 0) { throw ('WMI 返回码 ' + $r.ReturnValue) }
  # 2026-12-13 / m6：上一版死睡 700ms 就下结论；这里轮询到上限 3s，起得慢的也算活了
  $now = @()
  $t0 = Get-Date
  while (((Get-Date) - $t0).TotalSeconds -lt $ALIVE_POLL_S) {
    Start-Sleep -Milliseconds 200
    $now = @(Hud-Procs)
    if ($now.Count -gt 0) { break }
  }
  if ($now.Count -eq 0) {
    throw ('起完没存活（轮询 {0}s 仍查不到 python*.exe hud_frame.py）' -f [int]$ALIVE_POLL_S)
  }
  $state.last_exit_probe = [ordered]@{
    ts = (Get-Date -Format $TS_FMT); pid = [int]$r.ProcessId; alive_s = 0
  }
  Save-State
  Write-Log 'start' ('pid={0} attempts={1}/{2} window_start={3} restarts={4} procs={5} events={6}' -f `
    $r.ProcessId, $state.attempts, $MAX_ATTEMPTS, $state.window_start,
    $state.restarts.Count, $now.Count, $EV)
} catch {
  Save-State
  Write-Log 'start-failed' ('attempts={0} ' -f $state.attempts + $_.Exception.Message)
  exit 1
}
exit 0
