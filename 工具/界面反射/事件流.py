# -*- coding: utf-8 -*-
r"""事件流.py —— 动作事件流（运行\事件流.jsonl）：脊髓所有动词共用的**唯一写入出口**。

2026-12-12（节点 ad584ae7）落地。口径（spec）：
  · 一处写入函数，所有动词共用 —— 脊髓统在 trace_begin / trace_end 里各调一次 emit()，
    那两处就是 `if __name__ == "__main__"` 里包住 main() 的唯一出口，任何动词（含走 HTTP
    服务、走子进程的）都必然经过，不靠各动词自己记得写。
  · 一行一落 —— 每行写完 flush + fsync 才返回；进程被 taskkill /F 打断，已写的行也在盘上。
  · seq 单调续号 —— 每次写入前锁住 .lock，从文件末尾反读最后一条的真实 seq +1，跨进程不撞号。
    删除/轮转文件后自动从头算，不靠内存缓存（缓存只用来省一次反读）。
  · 锁按**线程**重入（2026-12-12 节点 58f62e54）——同一线程嵌套 emit 不重复抢锁；不同线程 /
    不同进程一律真抢同一个 .lock。8811 服务是 ThreadingHTTPServer，多线程并发 emit 才是撞号的
    现场：原来那把锁是「进程级重入标志」，第二个线程看见 depth>0 就直接无锁落盘，于是两个线程
    读到同一个尾巴、写出同一个 seq，连行本身都可能被写两遍。抢不到锁就**不写**（宁缺不撞）。
  · 写失败不许让动作失败 —— emit() 吞掉一切异常，只回 None；写不进时再尽一份力记
    phase:"error" 到同一文件。动作照旧返回自己的回执。

字段（与 spec 字段表一致）：
  seq    自增序号（从 1 起，跨进程续号）
  ts     本地时间 "YYYY-MM-DD HH:MM:SS.mmm"
  phase  start | end | error
  verb   脊髓动词名（status / click / plan ...）
  target 动作落点（逻辑坐标 {"x","y"}，取不到 null）
  at     落点两套坐标 {"logical": [x,y]|null, "physical": [x,y]|null}，取不到就 null，不编
  gate   闸结论 {"verdict": "pass|refused|n/a|error", "ms": int|null, "target": "hwnd:123|none|..."}
  state  end 行的三态：true（做成了）/ false（没做成）/ "unknown"（不知道；拒绝、未验证）
  ms     本动词耗时（end）
  why    回执里的说明（end）
  pid    写这行的进程号（强杀后据此认出是谁写的）
  trace  与 训练\ui-detect\trace.jsonl 里同一条 trace 的 id

测试接口（测试_事件流.py 直接用）：
  emit(phase, verb, ...)   ← 也接受 emit('end','x', at=..., gate=...)
  EV_PATH()                ← 当前落点文件
  at_of(point, scale)      ← 逻辑/物理两套坐标
变异档（只给测试用，正常运行为空）：
  SPINE_EV_MUT=noflush  去掉每行 flush（写不落盘，一行一落必然红）
  SPINE_EV_MUT=seq1     seq 每次从 1 开始（续号必然红）
  SPINE_EV_MUT=nolock   不抢文件锁（并发必然撞号——判定 1 自己红）
"""
import json
import os
import sys
import time

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # 工作区根：正常= D:\嘎嘎大鱼，
# 按本文件路径推导，abspath 即可（本例与 realpath 同值：这棵树里没有任何链接；若将来引入
# junction / symlink，abspath 会停在链接路径上，那时必须换成 realpath 才解析回真身）。
# 在 worktree（...\.superworker\worktrees\<id>\工具\界面反射）里跑就落到那个 worktree 自己
# 的运行\ —— 这样「忘了设 SPINE_EV_PATH」也绝不会把测试行写进主树的生产账本。
HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PATH = os.path.join(BASE, "运行", "事件流.jsonl")

if HERE not in sys.path:
    sys.path.insert(0, HERE)
import 落盘  # noqa: E402  （锁 / 续号 / 追加的唯一实现：见 落盘.py）


def EV_PATH():
    """当前落点：SPINE_EV_PATH 优先（测试用临时文件），否则 运行\事件流.jsonl。"""
    p = (os.environ.get("SPINE_EV_PATH") or "").strip()
    return p or DEFAULT_PATH


def _mut():
    return (os.environ.get("SPINE_EV_MUT") or "").strip().lower()


def _now_ts():
    t = time.time()
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(t)) + ".%03d" % int((t % 1) * 1000)


def _ms(v):
    """闸耗时：只收非负整数毫秒/秒以外的怪值一律 None（不编）。"""
    try:
        if v is None or isinstance(v, bool):
            return None
        n = int(float(v))
        return n if n >= 0 else None
    except (TypeError, ValueError):
        return None


def _num(v):
    try:
        if isinstance(v, bool):
            return None
        return int(v)
    except (TypeError, ValueError):
        return None


def _rect4(v):
    """窗口矩形 [x, y, w, h]（屏幕物理像素）；形状/数字不对一律 null。

    2026-12-12（节点 4fb893ef）：start 行的 target_rect 只收这一种形状，与 hud_frame 的
    _rect_of 对齐。w/h ≤ 0 的当没有——零宽矩形贴不出框，写进流里只会让人以为有目标。
    """
    if not isinstance(v, (list, tuple)) or len(v) != 4:
        return None
    out = []
    for x in v:
        n = _num(x)
        if n is None:
            return None
        out.append(n)
    if out[2] <= 0 or out[3] <= 0:
        return None
    return out


def at_of(point, scale=None):
    """落点两套坐标。

    point 是脊髓的落点（契约=屏幕**物理**像素，见 坐标.py）；scale 是该点所在显示器的缩放
    （坐标.scale_at，查不到就 1.0）。物理取整原样；逻辑=物理/scale，取不到 scale 就留 null
    （宁愿空着，也不拿物理冒充逻辑——那是编）。point 取不到 → 两项都 null。
    """
    if not isinstance(point, (list, tuple)) or len(point) < 2:
        return {"logical": None, "physical": None}
    x, y = _num(point[0]), _num(point[1])
    if x is None or y is None:
        return {"logical": None, "physical": None}
    phys = [x, y]
    try:
        s = float(scale if scale is not None else 1.0)
    except (TypeError, ValueError):
        s = 1.0
    if s <= 0:
        return {"logical": None, "physical": phys}
    return {"logical": [int(round(x / s)), int(round(y / s))], "physical": phys}


def _tail_last_seq(f, size):
    """（保留给排查用）尾部反读取最后一条真实 seq —— 真实现已搬到 落盘.tail_seq。

    变异档（--变异 seq1）故意把 seq 压成 1，那几行标了 mut/seq_bad；续号只认真实动作的行。
    """
    return 落盘.tail_seq(f, size, 1048576)


def _put(rec):
    """唯一写入口：加锁 → 续 seq → 追加一行 → flush(+fsync) → 解锁。返回写下的 seq 或 None。

    2026-12-12（节点 events-two-seq-jsonl-writers）：锁 / 续号 / 追加全在 落盘.py，
    这里只交代本流的三条差异——每行 fsync、尾部反读 1MB、不轮转；三个变异档也只是实参。
    任何异常都在这里被吃掉：事件流坏了不许连累动作（调用方拿到 None 继续走自己的路）。
    """
    path = EV_PATH()
    mut = _mut()
    try:
        r = 落盘.append_jsonl(
            path, rec,
            fsync=True,                        # 一行一 fsync：taskkill /F 也不丢
            rotate_bytes=None,                 # 不轮转：增量读只认同一份文件
            seq=1 if mut == "seq1" else None,  # 变异档：seq 压成 1
            tail_bytes=1048576,                # 尾部反读 1MB（一行可能很长）
            lock=(mut != "nolock"),            # 变异档：不抢锁 → 并发撞号
            write=(mut != "noflush"),          # 变异档：不落盘 → 活着时读不到这一行
        )
    except Exception:
        return None
    return r.get("seq")


def emit(phase, verb, target=None, at=None, gate=None, state=None, ms=None,
         why="", pid=None, trace=None, target_hwnd=None, target_rect=None):
    """所有动词共用的唯一写入口。返回写下的 seq；写不进返回 None（动作不受影响）。

    phase: start / end / error。state 只对 end 有意义（三态 true/false/"unknown"）。

    2026-12-12（节点 4fb893ef）：加 target_hwnd / target_rect —— HUD 要靠 **start 行** 就知道
    「这一笔贴谁」。原来这两个字段只藏在 end 行的回执 data.target 里，HUD 只好用「start 空就等
    end 补」的降级路径，于是看见动作的时间从「落下那一刻」推后到「动作做完」。加的是两个纯追加
    字段：老写者不传就是 null，老读者不看就当没这回事（schema 只增不改）。
    """
    try:
        ph = str(phase or "").strip().lower()
        if ph not in ("start", "end", "error"):
            ph = "end"
        rec = {"ts": _now_ts(), "phase": ph, "verb": str(verb or "")[:64],
               "target": target, "at": at, "gate": gate,
               "state": state if ph == "end" else None,
               "ms": _ms(ms), "why": str(why or "")[:300],
               "pid": int(pid if pid is not None else os.getpid()),
               "trace": (str(trace) if trace else None),
               "target_hwnd": _num(target_hwnd), "target_rect": _rect4(target_rect)}
        return _put(rec)
    except Exception:
        return None


def error(verb, code="io", trace=None, why=""):
    """写失败时的尽力记录：同一条流里补一条 phase:"error"。失败也不抛。"""
    try:
        return emit("error", verb, why="%s: %s" % (code, str(why or "")[:200]) if why else code,
                    trace=trace)
    except Exception:
        return None


if __name__ == "__main__":
    # 手工查一条：python 事件流.py probe
    v = sys.argv[1] if len(sys.argv) > 1 else "__probe"
    s1 = emit("start", v)
    s2 = emit("end", v, state=True, ms=0, why="手工探针")
    print(json.dumps({"ok": s1 is not None and s2 is not None, "path": EV_PATH(),
                      "seq": [s1, s2]}, ensure_ascii=False))
