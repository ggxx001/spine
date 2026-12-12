# 实验：billion-context（ACP 增量压缩）

装于 2026-11-23 15:14，手工装进 desktop profile。作者 npm 包 0.1.216。
目的：把 DSH 原生压缩换成 bili 的增量压缩 + 可见压缩块，长会话少重复付费。

## 装了什么 / 怎么卸

- 配置：C:\Users\28579\.dsh\profiles\desktop\package.json
  - dependencies 加 "billion-context": "0.1.216"（约 line 60）
  - dsh.profile.bundles 追加 "billion-context"（约 line 127）
- node_modules：包 + 70 个缺失依赖已复制进 profile。
- 补丁由包自带 dsh.bundle.patch.yml 在加载时挂载：
  - 关掉 compaction-basic（auto:false），注入 bili-compaction-gate
  - 给 preset-standard/ptc/minimal/cordis 注入 biliBasicCompactionPolicy
- 回滚：备份 package.json.bak-before-bili-20261123-1514、cordis.patch.yml.bak-before-bili-20261123-1514；
  还原这两个文件 + 重启 DSH 即彻底卸载。不要只禁用 bili-compaction-gate。

## 数据与运维

- 数据目录：C:\Users\28579\.local\share\billion-context\
  - sessions\index.db（唯一持久副本，node:sqlite 内置驱动）
  - ca\combined-ca.pem（本地 CA）
- 日志：C:\Users\28579\.local\state\billion-context\bili.log
- 配置：C:\Users\28579\.config\billion-context\billion-context.json（当前只有 providers:{}）
- 管理面：http://127.0.0.1:18787/__bili/（status / overview / health / shutdown）
- 代理进程：node dist/index.js start --host 127.0.0.1 --port 18787，父进程是 DSH host；
  重启方式：POST http://127.0.0.1:18787/__bili/shutdown（优雅），下一次模型请求由插件自动 respawn。
- 建议把数据目录加进杀软排除（官方文档：Windows 不排除会 EPERM）。

## 已知与文档不符

- 文档说默认 storage 是 sqlite、JSON envelope 默认关；代码 resolveStorageMode() 在 env/file 都未设时
  直接 return "full"（sqlite/full/unified 都映射 full）。所以 /__bili/status 的 requested/effective=full
  是代码默认，不是用户配置。启动日志确认 json envelope writer 本来就 off（pure-sqlite），
  因此「FROZEN envelope」只会让验证状态变红，不影响持久化。
- 远端公告 feed（raw.githubusercontent.com）在本机不通，日志有
  "remote feed unreachable — serving last known-good copy"，只影响公告，不影响压缩。

## 补丁：refs floor 只写 byRaw 导致 DIGEST DRIFT（2026-11-23 15:31）

- 位置：node_modules\billion-context\dist\index.js
- 原文件备份：dist\index.js.bak-before-refsfloor-20261123（及脚本自动打的带时间戳备份）
- 重放脚本：工具\bili-refsfloor-patch.py（已打则跳过；升级包覆盖后重跑，再重启代理）
- 改两处：
  1) reserveRefsThrough：写 byRaw 的同时写 byRef[ref]=REF_FLOOR_RAW_ID；floor 迁移时删旧映射。
  2) pruneRefsToLiveIds：byRef 改为从 prunedByRaw 反推（跳过 BLOCKED），
     droppedRefs 从旧 byRef 里减去新 byRef（floor 不算 dropped）。
- 为什么：原生压缩 rebase 时 resetSessionCompression 清空 state 后调 reserveRefsThrough，
  内存态 floor 只在 byRaw；验证器用 index.db refs 表重建视图（两边都有 floor），
  每 20 次 ingest 比一次 shadowDigest，于是报 state.messageRefs 漂移，3 次冻结。
- 验证（重启代理后）：
  - GET /__bili/status → storage.verifyDrift=0、frozenEnvelopeSessions=0
  - bili.log 不再出现 "unified shadow DIGEST DRIFT" / "JSON envelope writes FROZEN"
  - 复现观察窗：连续 40+ 次 ingest（20 次一轮）后仍未漂移

## 体检结论（2026-11-23 15:30 前后）

- 缓存命中：首请求 4%，折叠后 16%，稳态 98–99%。宣称 96% 在稳态成立；
  首请求/折叠后必然低，不是故障。
- /__bili/overview：58 requests、input 7.5M、cached 5.66M（75%）、tokensSaved 319K、
  grossSaved 45.9M、netSaved 45.7M、repay 220.7K、costUsd 0.3187、savedUsd 0.1057。
- 唯一实测缺陷就是上面的 refs floor 漂移；index.db integrity.ok=true，无数据丢失证据。
- 原生压缩并非被完全阻断：bili 用自家快照本地应答 dsh 的 compaction 调用
  （15:15:51 "ANSWERED LOCALLY with the bili snapshot"），随后 rebase ACP 状态，
  记录一条 native-compaction 冲突（active=1）。这是设计行为，不是双压缩。


## 重启与验证（2026-11-23 15:33–15:37）

- 重启方式实测：`POST /__bili/shutdown` 优雅关闭（SQLite 干净关），约 40 秒后由 dsh-native 插件
  `recover()→ensureProxyRunning()` 自动 respawn，**不需要重启 DSH**。
  旧 PID 41880 → 新 PID 35212（15:33:34，父进程 14364），watchdog.armed=true。
- 重启后：verifyDrift=0、driftedSessions=0、frozenEnvelopeSessions=0、integrity.ok=true；
  首个请求 input=108321 cached=108160（100%）。
- 观察窗：15:34–15:37 期间 ingest 到 20/40/60/80 各做一次 shadow 校验，**四次全绿、无 DIGEST DRIFT**。
  注意：重启后状态是从 index.db 冷加载的（两边本来就对称），所以「绿」本身不能证明补丁；
  真正的验证点是**下一次 dsh 原生压缩 rebase**（见下）。
- 隔离复现（从 dist/index.js 抽 reserveRefsThrough / pruneRefsToLiveIds，与备份版对比跑）：
  - 旧版：rebase 后 byRaw 有 floor、byRef 空 → digest 不一致（byRefSize 0 vs 重建 1）；
    prune 后仍是 5 vs 6 → 与线上观察到的「只有 state.messageRefs 漂移」完全一致。
  - 新版：rebase 后 1 vs 1、prune 后 6 vs 6，两侧一致。
  - 结论：补丁确实堵住根因；但只有真的再压一次才能在线验证。

## 自动更新已关（2026-11-23 15:35）

- 配置 C:\Users\28579\.config\billion-context\billion-context.json 加 `"autoUpdate": false`
  （备份 .bak-before-autoupdate-20261123）。
- 原因：自动升级会覆盖 dist/index.js，静默撤掉 refs-floor 补丁；下次重启漂移回来。
  而且 autoRestartOnUpdate 默认 false，升级后磁盘是新版、进程跑旧版，下次重启才切换，
  切过去时未经验证，容易出混合版本。
- 生效时机：配置在进程启动时读取（无 fs.watch），所以**下次代理/DSH 启动才生效**。
- 升级要手动：npm 装新版 → `py -3.11 工具\bili-refsfloor-patch.py --check`
  （版本变了会输出 REFUSE、不动文件）→ 按新版源码重打补丁 → POST /__bili/shutdown。
- advisoryCheck 仍开着：遇到 broken-range 官方仍会强制装 pinned 版本（含回滚），这是安全网，别关。

## 其他观察（不是故障）

- `[invariant-judge] I2 violation: exemption-overflow` 只写 warn，不阻断折叠：
  折叠区里 162 条 reasoning 超过 128 的命名豁免上限，长工具会话正常现象。
- `remote feed unreachable`：raw.githubusercontent.com 不通，只影响公告。
- ECONNRESET 是客户端断连的 debug 日志，正常。
- 重启后那 1 条 active conflict（native-compaction）是 3 天窗口分类，不是待处理故障；
  要清可以用 POST /__bili/conflicts/clear。
