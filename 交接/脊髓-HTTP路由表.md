# 脊髓：反射服务 HTTP 路由表（分支账）

> 2026-12-14 立（债 `act-http-handler-monolith`，P2）。目的不是重写路由，而是把「哪条路由占多少行、
> 该先拆谁」变成可查的数。数据来源：ast 遍历 `反射服务.H` 的 `do_GET`/`do_POST`，取 test 里含
> `path` 的 `If` 分支，行数 = `end_lineno - lineno + 1`（含嵌套块）。
> 闸门（`auth`/`none`/`gate`）不在这张表里——那是 `反射服务.ROUTES` 的事，本表只管**体积**。

## 一、总体

| 方法 | 行数 | 分支数 | 最大分支 |
|---|---|---|---|
| `do_GET` | **267**（`:3844-4110`） | 17 | `/sense` 34 |
| `do_POST` | **466**（`:4112-4577`） | 11 | `/job/<id>/result` **93** |

合计 **733 行**（债写「约 650 行」，实测偏大）。

## 二、`do_GET`（17 条，按行数降序）

| 行数 | 路由 | 位置 |
|---|---|---|
| 34 | `path in ('/sense', '/sense/')` | `:3956` |
| 28 | `path.startswith('/health')` | `:3879` |
| 24 | `path in ('/metrics', '/metrics/')` | `:3907` |
| 23 | `path.startswith('/panel')` | `:3846` |
| 23 | `path == '/ps'` | `:4045` |
| 22 | `path == '/tasks'` | `:4006` |
| 16 | `path == '/jobs'` | `:4068` |
| 15 | `path.startswith('/task/')` | `:4028` |
| 14 | `path in ('/lease', '/lease/', '/lease/list')` | `:3942` |
| 14 | `path.startswith('/job/')` | `:4084` |
| 13 | `path.startswith('/status')` | `:4098` |
| 12 | `path in ('/sense/cursor', '/sense/cursor/')` | `:3990` |
| 11 | `path in ('/capabilities', '/capabilities/')` | `:3931` |
| 5 | `path.startswith('/interfaces')` | `:4106` |
| 4 | `path.startswith('/epoch')` | `:4002` |
| 3 | `path == '/healthz' or startswith('/healthz/')` | `:3871` |
| 3 | `path == '/version' or startswith('/version/')` | `:3876` |

`do_GET` 没有超过 40 行的分支，最碎的一档是 3-5 行的健康检查类。

## 三、`do_POST`（11 条，按行数降序）

| 行数 | 路由 | 位置 |
|---|---|---|
| **93** | `path.startswith('/job/') and ...endswith('/result')` | `:4348` |
| **61** | `path == '/job'` | `:4250` |
| 35 | `path.startswith('/job/') and ...endswith('/signal')` | `:4312` |
| 34 | `path == '/claim'` | `:4201` |
| 26 | `path == '/shutdown'` | `:4141` |
| 25 | `path in ('/lease/acquire', '/lease/release', '/lease/renew')` | `:4176` |
| 17 | `path == '/task'` | `:4441` |
| 14 | `path == '/release'` | `:4235` |
| 12 | `path == '/do'` | `:4460` |
| 6 | `DRAINING and path != '/shutdown' and ...` | `:4125` |
| 4 | `path == '/authcheck'` | `:4168` |

**`do_POST` 的 733 行里有 189 行（26%）集中在三条 `/job*` 路由上**（93 + 61 + 35）。

## 四、拆的前置（不是拆法）

要把某个分支抽成方法，**必须先定 return 语义**：现在分支体里的 `return` 是「结束整个 `do_POST`」，抽成方法后 `return` 只结束方法、`do_POST` 会继续往下走，于是同一条请求可能被处理两次。可行形状是「方法返回 `True`=已处理 / `False`=没认领」，调用处 `if self._h_x(...): return`——但那要求分支体内**所有** `return` 改成返回值，一处漏掉就是重复处理。

## 五、这一轮做了什么

只立表，未改代码。下一步如果要拆，**先拆 `/job/<id>/result`（93 行，独占 20%）**——它虽是最长的一条，但实测**分支内有 10 处 `return`**（`:4353`/`:4358`/`:4374`/`:4386`/`:4393`/`:4403`/`:4411`/`:4427`/`:4433`/`:4440`），所以拆它要同时改 10 个出口，是三条 `/job*` 里**最麻烦**的一条，不是最不耦合的。按 return 数重排优先级，应先拆 `/task`（17 行）与 `/do`（12 行）这类单出口的练手，再动 `/job*`。
