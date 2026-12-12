# selfcheck 的绿灯与三个坑（2026-11-28.43）

## 一、selfcheck 为什么一直是红的
不是脊髓找不到东西，是**没给目标窗口**：`selfcheck` 不带 `--window` 时直接报「需要一个窗口」。
她重启后是红的，我查到的就是这样。现在改成：不给 `--window` 就自检**前台窗口**（`目标.pick_window("")`），并把标题前面的 `*`（未保存标记）去掉——否则拿它当标题片段会失配。

实测（CLI）：`selfcheck` 1433ms / n 3/3 / negative 5/5；`--window _e2e_target` 1032ms 3/3。

## 二、两个让「新码没生效」的坑
1. **端口被老进程占着**：`Get-NetTCPConnection -LocalPort 8811` 显示 pid 31636（维修线 28.40 起的），我新起的进程绑不上端口就悄悄退了，客户端还能连——连的是**旧码**。判据：先看 8811 监听 pid 再验行为。
2. **token 双文件**：`服务token.txt` 是 11-19 的老 token，旧客户端优先读它；服务每次启动换新 token → 一律 401。修法：服务启动时**同时**写 `spine-token.txt` 与 `服务token.txt`（备份 `服务token.txt.bak-before-sync-20261128`）；修完 `客户端.py status` 19ms。

## 三、服务里跑 selfcheck 会自锁（真 bug）
服务端 `selfcheck` 的 `see` 步一直超时（8s 不行、30s 也不行），而同一窗口 CLI `see` 490ms、服务侧单跑 `see` 113ms。
根因：服务是**单 worker**，selfcheck 在服务里跑着，它派生的 `see` 子进程会回调 `8811/status`——请求排在 selfcheck 自己后面，等到超时。这是自锁，不是慢。
修法：给 `see` 步骤标 `skip_in_service`，服务内直接跳过并**如实记账**（回执里 `skipped:true` + 原因），CLI 仍然完整跑 3/3。
服务侧现在：`ok:true / n 3 ok_n 3 / failed_steps [] / 16431ms`（其中 see 标 skipped）。

## 四、边界
- 服务内跳过 see = 服务里少验一步；要完整自检请走 CLI（`python 脊髓统.py selfcheck`）。
- 8s 预算只是把误杀推迟，不是解法；自锁只能靠「子步骤不回调自己」解。
- token 双写是兼容旧客户端的权宜，将来客户端全改用 `spine-token.txt` 后可删 legacy。

## 回退
删 `反射服务.py` 里 `SPINE_IN_SERVICE` 设置与 legacy 双写；删 `脊髓统.py` 的 `skip_in_service` 分支与 steps 里那个标记；标题 `lstrip("* ")` 可留（有益）。
