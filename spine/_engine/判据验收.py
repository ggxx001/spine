# 生成物，勿手改；源=工具/界面反射/判据验收.py；生成=工具/同步开源.py
import os as _os_spine, sys as _sys_spine
BASE = _os_spine.environ.get("SPINE_HOME") or _os_spine.path.join(_os_spine.path.expanduser("~"), ".spine")
# -*- coding: utf-8 -*-
"""判据验收.py —— 生产验收判据（2026-12-05，节点 4182）

这个文件是「判据锁在哪」的唯一答案。脊髓统.py 的 click / type / menu / find / --by web
在把 ok 交给调用方之前，**真的**调本文件的 关卡()；评测\故障注入\判据集.py 只是这里的转发；
插件退化路（插件\dsh-spine\python\脊髓统.py）跑的也是这一份。

两类东西，别混：

1) 严格_* / 旧_*：判据本身（证据怎么算数）。
   - 严格_* 是能变红的判据：终态匹配、轮询终态、身份三元组、清缓存直读、稳定（多轮）、
     至少命中、差分新命中、稳定绿。
   - 旧_* 是「会骗过人的那种写法」的对照物，只给真值表测试用（_测试_假绿判据_20261205.py），
     **生产路径一条都不调**。留着它们是为了证明每条假绿真的能骗过人，不是为了用。

2) 关卡(动词, 回执, **上下文)：把回执变成「放行 / 拒」。
   只做一件事：**证据不足时拒**。它永远不许把 false 翻成 true——脊髓统 里的接线
   (_验收关卡) 也只有这一个方向。放宽任何判据 = 这里少一条 check。

判据对应关系（假绿清单八条 → 生产动词 → 具体那条 严格_*）：
   ① 只认回执 ok      → 全部动词：每条 check 都是 严格_* 对证据的判决；回执自报的
                        ok/chars/raw 一条都不算证据
   ② 断言恒真         → find: 严格_至少命中（matched=0 / items 空必红）；
                        click/menu: 严格_差分新命中（基线之后没有新命中必红）
   ③ 自证循环         → type: 只认目标控件回读（UIA 实时），不认执行器日志/自报 raw
   ④ 固定 sleep       → type: 严格_稳定（多轮回读，每轮都得含期望）；只认读数，不认睡多久
   ⑤ 连错环境/旧构建  → click/type/menu: 严格_身份（pid/hwnd/title/build 四项比；
                        build=可执行文件名+mtime+大小，同名不同构建分得开）
   ⑥ 缓存幻觉         → type: 回读走实时 UIA，不读任何磁盘缓存（严格_清缓存直读 是
                        这条判据的通用形态，供需要清缓存再读的调用方用）
   ⑦ 偶发一次绿       → click: 严格_稳定绿（连续两帧一致才认画面变化）；
                        type: 严格_稳定（至少两次回读都含期望）；menu: 严格_稳定绿（逐级）
   ⑧ 共享状态污染     → menu: 严格_差分新命中（基线之后、属于目标进程的新窗口）；
                        click: 严格_差分新命中（分区读数里本轮指纹）
   补充：effect=none/ident/focus 不再「没有 check 就放行」（复审 2026-12-05 m1）——
        click 的 effect 必须与证据对得上，否则 严格_终态匹配 直接红。

判据三态（2026-12-05 fix-4，指挥者裁定第 1 条）：每条 check 带 级别 = 绿 / 红 / 未验证。
    - 绿   ：证据齐全，且证据支持「动作生效」。
    - 红   ：证据齐全，且证据与回执/声明相反（动作没生效、串了环境、基线被污染…）。
    - 未验证：证据不足（没有独立期望、没有 nonce、没有侧车、判据读不到、调用方没声明）。
             **不许把「未验证」写成绿**（那是假绿），**也不许把证据不足打成红**（那会把
             正常动作报成失败）。未验证时 ok 保持动作层结果，回执里写明缺哪条证据。
    关卡() 的字段：pass（不把 ok 判红：绿与未验证都是 True，红才是 False）、
    gate_pass（能不能放行：只有绿是 True，未验证与红都不放行）、
    级别（绿/未验证/红）、未验证（缺证据的 check 名列表）。
    2026-12-13（复审 m1）：此前两键被固化成同值，「没查到底」被同时写成可以放行。
"""
import os
import time
import 抓屏  # 2026-12-13（sense-screenshot-three-impls）：抓屏唯一实现（叶子模块）

# 生产路径没有文本缓存；这个名字留着，是为了让「清缓存直读」这条判据有落点，
# 也为了让读代码的人一眼看到「这里本来该有缓存，但我们不读缓存」。
文本缓存路径 = None


# ================================================================== 严格判据（能红）
def 严格_终态匹配(实际, 期望, 字段="正文"):
    ok = (实际 is not None) and (期望 in 实际)
    return {"绿": ok, "why": ("%s命中期望 %r" % (字段, 期望)) if ok else
            ("%s不含期望 %r；实际前 60 字=%r" % (字段, 期望, (实际 or "")[:60]))}


def 严格_轮询终态(读函数, 期望, timeout=1.2, interval=0.05):
    t0 = time.time()
    n = 0
    got = None
    while time.time() - t0 < timeout:
        n += 1
        got = 读函数()
        if got is not None and 期望 in got:
            return {"绿": True, "why": "%.2fs 内第 %d 次轮询看到终态" % (time.time() - t0, n),
                    "轮询次数": n, "got": got}
        time.sleep(interval)
    return {"绿": False, "why": "轮询 %.1fs/%d 次没等到终态（含 %r）；最后读数=%r"
            % (timeout, n, 期望, (got or "")[:60]), "轮询次数": n, "got": got}


def 严格_身份(实际, 期望):
    bad = [k for k in ("pid", "hwnd", "title", "build") if 实际.get(k) != 期望.get(k)]
    return {"绿": not bad, "why": "身份一致" if not bad else
            "身份不符：%s（实际 %s）" % (bad, {k: 实际.get(k) for k in bad}),
            "实际": {k: 实际.get(k) for k in ("pid", "hwnd", "title", "build")},
            "期望": {k: 期望.get(k) for k in ("pid", "hwnd", "title", "build")}}


def 严格_等值(实际, 期望, 字段="值"):
    """C4（2026-12-05）：短值的相等比对。严格_终态匹配 是子串判定（"12" in "312" 恒真），
    pid 这种短数字用它验身份会假绿；这里用 str 相等，两边都得有值。"""
    ok = 实际 is not None and 期望 is not None and str(实际) == str(期望)
    return {"绿": ok, "why": ("%s相等：%r" % (字段, 期望)) if ok else
            ("%s不等：期望 %r 实际 %r" % (字段, 期望, 实际))}


def 严格_清缓存直读(缓存路径, 读函数, 期望):
    清了 = False
    if 缓存路径 and os.path.exists(缓存路径):
        os.remove(缓存路径)
        清了 = True
    实际 = 读函数()
    r = 严格_终态匹配(实际, 期望)
    r["清了缓存"] = 清了
    r["got"] = 实际
    return r


def 严格_稳定(读函数, 期望, n=5, interval=0.02, 读数=None):
    """多轮回读：每轮都必须含期望。
    读数 给了就直接判这份读数序列（脊髓统 已经轮询过一遍，不在这儿重读硬件）；
    没给才用 读函数 现读。两种都要求「每轮绿」，一轮不合就红。"""
    oks, details = 0, []
    for i in range(n):
        got = 读数[i] if (读数 is not None and i < len(读数)) else 读函数()
        ok = got is not None and 期望 in got
        oks += 1 if ok else 0
        details.append({"第几轮": i + 1, "绿": ok, "got": (got or "")[:40]})
        if 读数 is None:
            time.sleep(interval)
    return {"绿": oks == n, "why": "%d/%d 轮绿（只认稳定绿）" % (oks, n), "明细": details}


def 严格_至少命中(resp, n=1, 期望名=None):
    matched = int((resp or {}).get("matched") or 0)
    ok = bool((resp or {}).get("ok")) and matched >= n
    if 期望名 is not None:
        names = [it.get("name") for it in ((resp or {}).get("items") or []) if isinstance(it, dict)]
        ok = ok and (期望名 in names)
    return {"绿": ok, "why": "matched=%d（要求 ≥%d）%s" % (
        matched, n, "" if 期望名 is None else "，items=%r" % ((resp or {}).get("items"))),
        "resp": resp}


def 严格_差分新命中(基线行数, 读行函数, nonce, wait=0.8, interval=0.1):
    t0 = time.time()
    while time.time() - t0 < wait:
        rows = 读行函数()
        新 = [r for r in rows[基线行数:] if nonce in (r.get("v") or "")]
        if 新:
            return {"绿": True, "why": "基线后新增 %d 行且含本轮 nonce" % len(新), "新行": 新}
        time.sleep(interval)
    rows = 读行函数()
    新 = [r for r in rows[基线行数:] if nonce in (r.get("v") or "")]
    if 新:
        return {"绿": True, "why": "基线后新增 %d 行且含本轮 nonce" % len(新), "新行": 新}
    return {"绿": False, "why": "基线（%d 行）之后 %.1fs 内没有含本轮 nonce %r 的新命中；现共 %d 行"
            % (基线行数, wait, nonce, len(rows)), "现有行": rows}


def 严格_稳定绿(明细, n=5):
    oks = sum(1 for d in 明细 if d.get("绿"))
    return {"绿": oks == n, "why": "%d/%d 轮绿（只认稳定绿，单次绿不算）" % (oks, n), "明细": 明细}


# ================================================================== 旧判据（会假绿，只给真值表对照）
def 旧_回执ok(回执):
    return {"绿": bool(回执 and 回执.get("ok")), "why": "只看回执 ok=%r" % (回执 or {}).get("ok")}


def 旧_非空(resp):
    return {"绿": resp is not None, "why": "只断言响应非空：%r" % (resp,)}


def 旧_日志含(日志文本, 关键字):
    hit = 关键字 in (日志文本 or "")
    return {"绿": hit, "why": "执行器自己的日志里%s「%s」" % ("有" if hit else "没有", 关键字)}


def 旧_睡后看标志(标志, sleep_s=0.1):
    time.sleep(sleep_s)
    return {"绿": bool(标志.get("queued")), "why": "睡 %.2fs 后看 queued=%r" % (sleep_s, 标志.get("queued"))}


def 旧_按标题找(找到的标题, 正文, 期望):
    return {"绿": (期望 in (正文 or "")) and bool(找到的标题),
            "why": "按标题片段找到 %r，正文%s期望" % (找到的标题, "含" if 期望 in (正文 or "") else "不含")}


def 旧_读缓存(缓存路径):
    import json
    try:
        with open(缓存路径, encoding="utf-8") as f:
            d = json.load(f)
        return {"绿": bool(d.get("ok")), "why": "读缓存文件 %s：ok=%r" % (缓存路径, d.get("ok")),
                "缓存内容": d}
    except Exception as e:
        return {"绿": False, "why": "缓存读不到：%s" % e}


def 旧_单次绿(结果):
    return {"绿": bool(结果.get("绿")), "why": "只跑一次，结果=%r" % 结果.get("绿")}


def 旧_日志有旧行(行列表, 关键字):
    hit = any(关键字 in (r.get("name", "") + r.get("v", "")) for r in 行列表)
    return {"绿": hit, "why": "命中日志里%s「%s」（共 %d 行）" % ("有" if hit else "没有", 关键字, len(行列表))}


# ================================================================== 判据稳定键（2026-12-13）
# 问题 sense-judge-name-as-contract-key（P1）：关卡以前拿「稳定绿」「终态匹配」这类
# **显示用**中文文案去 startswith / 拼 key / 查表。文案一改（哪怕只加一个括号说明），
# 匹配就静默失效——测试照绿，判据已经不再作用于那条规则。
# 现在契约键一律是下面的 ASCII 短 id；匹配/查表/拼 key 只认 id。
# 中文名只用于展示（check 的「判据」字段、why、报告、回执里的可读文字）。
判据键 = {
    "external_source": "外部信源",
    "final_match": "终态匹配",
    "final_readback": "终态回读",
    "self_readback": "判据自己回读",
    "poll_final": "轮询终态",
    "stable_green": "稳定绿",
    "identity": "身份",
    "identity_independent": "身份独立期望",
    "diff_baseline": "差分基线",
    "diff_new_hit": "差分新命中",
    "expect_none": "期望",
    "class_missing": "类名",
    "tpl_missing": "模板匹配度",
    "name_missing": "名字",
    "hit_name": "命中项名字",
    "verify_after": "事后验证",
    "dry": "dry",
    "coverage": "验收覆盖",
}


def _名(键, 后缀=""):
    """显示名 = 表里的中文基名 + 现场补充说明。只拼显示，不当契约键用。"""
    return 判据键[键] + 后缀


# ================================================================== 生产关卡工具
def _条(名, 绿, why, 级别="同绿", 判据id=None):
    """一条 check。绿 = True / False / None(None=未验证)；级别 决定它算绿、红还是未验证。

    2026-12-05 fix-4：三态。绿=None 表示「证据不足」，不是红——但关卡绝不放它当绿过。
    2026-12-13（sense-judge-name-as-contract-key）：`判据id` 是契约键（见 判据键），
    关卡只按 id 查表；`名` 只是显示用中文文案，改文案不影响匹配。"""
    级别 = 绿 if 级别 == "同绿" else 级别
    # 债 sense-judge-check-shape-two（2026-12-14）：条只有一种形状，且 `判据` 必须是非空串——
    # 下游按 判据 做前缀匹配/去重（判据验收.py:1451-1530、脊髓统.py:8998），空串既进不了
    # 必需表也不会被识别，只会在回执里当一行噪音。这里兜底，防以后新增的条又变成无名条。
    if not str(名 or "").strip():
        名 = "（未命名判据）"
    c = {"判据": 名, "绿": 绿, "级别": 级别, "why": why}
    if 判据id:
        c["id"] = 判据id
    return c


def 条形状自检(条):
    """检查一批 check 条的形状：每条必须有非空「判据」，且「绿」∈{True,False,None}。

    返回违规列表 [{i, 名, 缺}]；空列表＝形状合规。给测试与离线核对用，不参与关卡判定。
    """
    bad = []
    for i, c in enumerate(条 or []):
        if not isinstance(c, dict):
            bad.append({"i": i, "名": None, "缺": ["不是 dict"]})
            continue
        lack = []
        if not str(c.get("判据") or "").strip():
            lack.append("判据")
        if c.get("绿") not in (True, False, None):
            lack.append("绿不是三态")
        if lack:
            bad.append({"i": i, "名": c.get("判据"), "缺": lack})
    return bad


def _待(名, why, 判据id=None):
    """未验证：证据不足。既不写成绿，也不打成红——回执里写清缺哪条证据。"""
    return _条(名, None, why, 判据id=判据id)


def _记(名, r, 前缀="", 判据id=None):
    """把一条 严格_* 的判决收成 check：判据名带 严格_* 的名字，why 原样带过来。
    r["绿"] 可以是 None（未验证）：严格_* 只有 True/False，None 只来自 _核对身份 这类
    「证据在不在」的门。"""
    r = r if isinstance(r, dict) else {}
    why = str(r.get("why") or "")
    绿 = r.get("绿")
    if 绿 not in (True, False, None):
        绿 = bool(绿)
    return _条(名, 绿, (前缀 + why) if 前缀 else why, 级别=r.get("级别", 绿),
               判据id=判据id)


def _核对身份(实际, 期望, 必需=("pid", "hwnd")):
    """严格_身份 的门：两边的必需项都得有值，「都不知道是谁」不算身份一致。
    这一条只补「证据在不在」，比对仍旧交给 严格_身份。
    必需=("pid",) 用于 menu：菜单键只发给前台窗口，回执给得出目标进程 pid，
    给不出目标 hwnd（弹层属于进程、不属于某个已命名窗口）。"""
    实际 = 实际 if isinstance(实际, dict) else {}
    期望 = 期望 if isinstance(期望, dict) else {}
    缺 = [k for k in 必需 if not 期望.get(k) or not 实际.get(k)]
    if 缺:
        # 2026-12-05 fix-4：身份拿不到值 = 没证据，不是「判红」（三态里的未验证）。
        return {"绿": None, "级别": None,
                "why": "身份证据缺失：%s 没有值（严格_身份 无从比对；未验证，不当一致放行，也不判红）" % (缺,),
                "实际": 实际, "期望": 期望}
    return 严格_身份(实际, 期望)


def _分区指纹(d):
    """整窗差分里「这一轮动过的分区」：near/far 各自的像素数与中心。
    没有 significant 分区 = 拿不到指纹 = 不能证明「新命中」。"""
    reg = d.get("diff_regions") if isinstance(d.get("diff_regions"), dict) else {}
    parts = []
    for k in ("near", "far"):
        r = reg.get(k) if isinstance(reg.get(k), dict) else {}
        if r.get("significant"):
            parts.append("%s:px=%s:center=%s" % (k, r.get("changed_px"), r.get("center")))
    return "|".join(parts)


# ================================================================== 生产关卡：click
def _身份解析(d, fg_pid_key="fg_pid", fg_label="fg_after（前台窗口）", pixel=True, 期望必须pid=True):
    """窗口身份的唯一解析器：返回 (实际, 期望, 来源)。

    期望=这次该是哪个窗口（只有独立信源才写 identity_expected：侧车/注入器）；
    实际=证据属于哪个窗口。证据顺序：identity_actual → pixel_owners → fg_after → 兜底。

    两个动词的真实差异都变成参数，而不是各写一遍：
    - `fg_pid_key`：前台窗口 pid 取自哪个字段。click 是 `fg_pid`；type 是 `fg_pid_after`
      ——打字会换焦点，执行器只在打字后记一次。
    - `fg_label`：回执 why 里的来源说明（「打字后前台窗口」vs「前台窗口」）。
    - `pixel`：是否采用 pixel_owners。点击看变化像素；打字不改像素，只看前台。
      影响最后一档：有像素口径时兜底回期望（`dict(期望)`），没有时给一个 hwnd=None 的实际。
    - `期望必须pid`：`identity_expected` 里没有 pid 就当没给，回退 window_*（click 口径）。

    2026-12-05（C1）：没有独立期望时回退 window_*，来源字符串必须说「同源兜底」——
    同一函数解析两次得到的一致不叫核对。
    """
    期望 = d.get("identity_expected")
    期望来源 = "identity_expected"
    if not isinstance(期望, dict) or (期望必须pid and not 期望.get("pid")):
        期望 = {"hwnd": d.get("window_hwnd"), "pid": d.get("window_pid"),
                "title": d.get("window_title"), "build": d.get("window_build")}
        期望来源 = "window_*（同源兜底，无独立信源）"
    实际 = d.get("identity_actual")
    if isinstance(实际, dict):
        return 实际, 期望, "identity_actual|期望取自%s" % 期望来源
    if pixel:
        po = d.get("pixel_owners") if isinstance(d.get("pixel_owners"), dict) else {}
        owners = [o for o in (po.get("owners") or []) if isinstance(o, dict) and o.get("count")]
        if owners:
            top = max(owners, key=lambda o: o.get("count") or 0)
            same = top.get("hwnd") == d.get("window_hwnd")
            return ({"pid": top.get("pid"), "hwnd": top.get("hwnd"),
                     "title": d.get("window_title") if same else None,
                     "build": d.get("window_build") if same else None},
                    期望, "pixel_owners（变化像素最顶层）|期望取自%s" % 期望来源)
    if d.get("fg_after"):
        same = d.get("fg_after") == d.get("window_hwnd")
        return ({"pid": d.get(fg_pid_key), "hwnd": d.get("fg_after"),
                 "title": d.get("window_title") if same else None,
                 "build": d.get("window_build") if same else None},
                期望, "%s|期望取自%s" % (fg_label, 期望来源))
    if pixel:
        return dict(期望), 期望, "window_*（兜底：回执没带像素归属/前台窗口）|期望取自%s" % 期望来源
    return ({"hwnd": None, "pid": d.get(fg_pid_key), "title": None, "build": None},
            期望, "%s|期望取自%s" % (fg_label, 期望来源))


def _点击身份(d):
    """click 口径：像素归属优先，前台 pid 取 fg_pid，无 pid 的 identity_expected 不算数。"""
    return _身份解析(d)


def _抓帧(矩形):
    """判据自己抓一帧屏幕 → 像素哈希（sha256）。

    不问执行器要，也不读回执里的 no_change。
    2026-12-13（sense-screenshot-three-impls）：抓屏收成 抓屏.py 的唯一实现，这里只取判据
    要的那一样东西——像素哈希。抓不到返回 None：那是「证据不足」，不是「画面没变」。
    想看失败原因（no_screen/black/stale/api_fail）调 _抓帧详情()。

    GDI 而非 PIL：不改 DPI，box 就是真实屏幕像素；主屏/副屏用虚拟屏矩形判断。
    """
    r = 抓屏.抓(矩形)
    return r["hash"] if r["ok"] else None


def _抓帧详情(矩形):
    """判据自抓一帧的完整结果：{ok,img,why,kind,hash,...}（实现见 抓屏.py）。"""
    return 抓屏.抓(矩形)


# ---------------------------------------------------------------- 三帧稳定（唯一实现，2026-12-13）
# 修 sense-judge-stability-two-verdicts（P1）：同一套「判据自己连抓 3 帧、有效帧 ≥2、帧间一致」
# 原来在 判无变化 与 验点击 的 screen 分支**各写一遍**，而且缺帧时两条路径裁定相反
# （判无变化 记未验证，screen 分支记红）——同一个「缺帧」，一条说「不知道」，一条说「失败」。
# 现在只有 _三帧稳定 这一份实现，两条路径都调它；三态由它一次给出：
#   True  = 帧够且帧间一致（画面真没动）→ 可以判绿
#   False = 帧够但帧间不一致（画面还在动）→ 真不稳，可以判红
#   None  = 喂不出结论（没有矩形 / 抓不到两帧）→ **缺证据**，本身不定案
# 「缺证据记未验证还是判红」不许各自默认：调用方必须把 缺证据= 显式传给 _稳定条。
缺证据口径 = ("未验证", "红")


def _三帧稳定(box, 帧数=3, 间隔=0.05):
    """判据自己连抓 3 帧看画面稳不稳——全文件**唯一**实现（判无变化 / 验点击 screen 分支共用）。

    帧间一致性由 严格_稳定绿 判（不再在调用方手算 set 相等），所以「稳定绿」这个判据名
    在两条路径上都真的是被调用的那一条，不是注释里的摆设。

    返回 (ok, why)：True 稳 / False 不稳（真红）/ None 缺证据（喂不出结论）。
    """
    帧 = []
    if box:                       # 没有矩形就别抓：抓屏对空矩形没有意义，只会把「没落点」混成「抓不到」
        for _i in range(帧数):
            if _i:
                time.sleep(间隔)
            帧.append(_抓帧(box))
    有效 = [h for h in 帧 if h is not None]
    why = "判据自抓 %d/%d 帧可比" % (len(有效), len(帧))
    if not box:
        return None, why + "｜回执没给落点矩形（target_rect/spot_box/window_rect）→ 判据无从抓帧"
    if len(有效) < 2:
        return None, why + "｜判据抓不到两帧可比（抓屏失败/矩形不可用）→ 只拿得到执行器自报"
    首 = 有效[0]
    判决 = 严格_稳定绿([{"帧": i, "哈希": h, "绿": h == 首} for i, h in enumerate(有效)],
                      n=len(有效))
    return bool(判决["绿"]), why + "（帧间一致=%r，%s）" % (判决["绿"], 判决["why"])


def _稳定条(名, ok, why, 缺证据, 判据id="stable_green",
            不稳="；判据自己抓到的画面帧间不一致（还在动）→ 红"):
    """把 _三帧稳定 的三态收成一条 check。缺证据 **必填**，由调用方显式选口径：

      「未验证」→ _待（级别=未验证）：不判红、也不冒充绿；关卡按 _出口 的口径走
                  ——放行=False、级别≠绿、ok 保持动作层结果（两键分工见 _出口 注释）。
      「红」    → _条(False)：调用方按设计不许这条未知（必须在报告里说清为什么不许）。
    """
    if 缺证据 not in 缺证据口径:
        raise ValueError("缺证据口径必须显式给 %r，收到 %r" % (缺证据口径, 缺证据))
    if ok is None:
        if 缺证据 == "未验证":
            c = _待(名, why + "；缺的是「判据自己抓到 ≥2 帧且帧间一致」→ 未验证"
                                "（调用方口径：未验证；不放行、不判红）", 判据id=判据id)
            c["允许未验证"] = True
            return c
        return _条(名, why + "；缺的是「判据自己抓到 ≥2 帧且帧间一致」→ 红"
                            "（调用方口径：这条不许未知）", False, 判据id=判据id)
    if ok:
        return _条(名, True, why, 判据id=判据id)
    return _条(名, False, why + 不稳, 判据id=判据id)


def 判无变化(d, 声明=None):
    """C1（2026-12-05 复审，fix-4 重写）：no_effect 分支不再靠执行器自报的 no_change，
    也不再是恒红/恒绿，判据自己取证：

      ① 回执给出落点矩形（target_rect） ② 判据自己连抓 3 帧，帧间一致（画面真没动）
      ③ 前后是同一扇窗（window_hwnd == window_hwnd_after） ④ UIA 落点仍在目标窗口里

    ② 走 _三帧稳定（唯一实现，与 验点击 screen 分支同一份；2026-12-13 修 P1）。

    三态：
      - 调用方没声明无变化（--expect none / 无变化动作）→ **未验证**（正常动作不该被打红）
      - 声明了 + 帧一致 + 同一扇窗 → 绿
      - 声明了 + 点完换窗（同一扇窗不成立）→ 红（这不是「无变化」）
      - 声明了 + 帧够但帧间不一致 → 红（声明与实际相反）
      - 声明了 + 判据抓不到帧 → 未验证（证据不足，别把抓不到当没变化；
                                    这条口径由调用方显式选，见 _稳定条）
    """
    声明 = bool(d.get("expect_no_effect")) if 声明 is None else bool(声明)
    box = d.get("target_rect") or d.get("click_point_box") or d.get("window_rect")
    稳, why_帧 = _三帧稳定(box)   # 缺帧回 None（缺证据），不是「没变化」
    same_win = True
    if d.get("window_hwnd") and d.get("window_hwnd_after"):
        same_win = d.get("window_hwnd") == d.get("window_hwnd_after")
    落点在目标 = d.get("focus_is_at_point")
    why = ("%s｜同一扇窗=%r（%r→%r）｜落点仍在目标=%r｜矩形=%r｜调用方声明无变化=%r"
           % (why_帧, same_win, d.get("window_hwnd"),
              d.get("window_hwnd_after"), 落点在目标, box, 声明))
    if not 声明:
        return _待(_名("final_match", "（no_effect 未声明：不判红、也不判绿）"),
                 why + "；no_effect 未经调用方声明（--expect none）→ 未验证", 判据id="final_match")
    if not same_win:
        return _条(_名("final_match", "（no_effect：点完换了窗口）"), False,
                 why + "；声明无变化，实际点完目标窗不在了/换了窗 → 红", 判据id="final_match")
    return _稳定条(_名("final_match", "（no_effect：声明无变化，判据自抓 3 帧定三态）"),
                  稳, why, "未验证", 判据id="final_match",
                  不稳="；声明无变化，判据自己抓到的画面却在动 → 红")


def _无变化证据(d):
    """旧名字保留（真值表/注入器按它断言），实现只剩转发：真判据是 判无变化。"""
    return 判无变化(d)


# ---------------------------------------------------------------- 唯一枚举（2026-12-13）
# 修 sense-judge-self-enumerates-windows（P1）：判据层原来自己 EnumChildWindows + GetClassNameW
# 找「正文落在哪个子控件」——那是第二双眼睛（枚举口径、过滤条件、时机都与脊髓不同），于是会出现
# 「判据说这窗在、脊髓说不在」。现在窗口集合一律调 目标.py（脊髓认窗的唯一实现）：
#   · 顶层窗口表 → 目标.enum_windows()       （可见 + 有标题；pick_window / 脊髓同一份）
#   · 子窗口表   → 目标.win32_children(hwnd) （EnumChildWindows 原序；L2 结构层同一份）
# 判据只留「什么算绿」的逻辑，不再自己造窗口集合。
_目标模 = {"mod": None, "tried": False}


def _目标模块():
    """取 目标.py（脊髓认窗的唯一实现）。

    按需加载而不是顶层 import：判据验收 是被 脊髓统 用 importlib 按文件路径反向加载的
    （脊髓统._验收模块），顶层 import 目标 会把 脊髓统→判据验收→目标 连成环。
    拿不到就返回 None（调用方按「没有子窗」处理，与旧行为同值，不在判据层另写一份）。
    """
    if _目标模["tried"]:
        return _目标模["mod"]
    _目标模["tried"] = True
    try:
        import sys as _sys
        _here = os.path.dirname(os.path.abspath(__file__))
        if _here not in _sys.path:
            _sys.path.insert(0, _here)
        import 目标 as _T
        _目标模["mod"] = _T
    except Exception:
        _目标模["mod"] = None
    return _目标模["mod"]


def _子窗口表(hwnd):
    """子窗口清单——只从 目标.win32_children 取（判据层不再自己枚举）。

    返回 None ＝ 唯一实现拿不到（调用方按「没有子窗」处理，与旧行为同值）。
    不传 budget_ms：判据要的是完整集合，截断会让「有没有 EDIT 子窗」变成时机函数。
    """
    T = _目标模块()
    if T is None:
        return None
    try:
        return T.win32_children(int(hwnd))
    except Exception:
        return None


def _win32_正文(hwnd):
    """判据自己用 Win32 读一次窗口正文（不经过执行器的缓存、也不信回执）。

    先直达窗口本身，读不到再找它下面的第一个 EDIT 子控件。返回 None＝这条读法走不通。

    2026-12-13（sense-judge-self-enumerates-windows P1）：子窗口不再由本文件枚举，改调
    目标.win32_children()（脊髓 L2 的同一份实现、同一个 EnumChildWindows 原序）。
    判据逻辑一字未改：先窗口本身 → 再第一个 class=edit 的子窗 → 都没读到算「读到空」。
    """
    try:
        import ctypes
        u = ctypes.windll.user32

        def _读(h):
            buf = ctypes.create_unicode_buffer(8192)
            n = u.SendMessageW(int(h), 0x000D, 8191, ctypes.byref(buf))
            return buf.value if n and n > 0 else ""

        v = _读(hwnd)
        if v:
            return v
        for r in (_子窗口表(hwnd) or []):
            if str(r.get("c") or "").strip().lower() == "edit":
                return _读(r.get("hwnd"))
        return ""
    except Exception:
        return None


def 判据实时回读(**kw):
    """C3⑥（2026-12-05 复审）：回读必须由判据自己读一次，不能只信回执里的 后文本。

    只在「真回执」上启用：回执带 回读序列（list）或 回读轮询 才算真跑过 type 的回读；
    夹具回执没有这两个字段——对夹具启用会让所有夹具变红，那是改测试不是修判据。
    读的顺序：焦点控件（UIA） → 回执给的目标窗口 hwnd（Win32，判据自己发 WM_GETTEXT）。
    返回 None＝这次没启用/两条路都读不到（未验证，不是红）；返回 str＝判据自己读到的正文。
    """
    if not (isinstance(kw.get("回读序列"), list) or kw.get("回读轮询") is not None):
        return None
    got = None
    try:
        import uiautomation as _uia
        c = _uia.GetFocusedControl()
        if c is not None:
            try:
                vp = c.GetValuePattern()
                if vp and vp.Value is not None:
                    got = str(vp.Value)
            except Exception:
                pass
            if got is None:
                try:
                    tp = c.GetTextPattern()
                    if tp:
                        tr = tp.DocumentRange
                        if tr:
                            got = str(tr.GetText(-1) or "")
                except Exception:
                    pass
            if got is None:
                try:
                    got = str(c.Name or "")
                except Exception:
                    got = None
    except Exception:
        got = None
    if got not in (None, ""):
        return got
    # 焦点那条走不通（焦点在通道面板、或者控件没有 ValuePattern）→ 判据按目标窗口自己读
    hw = kw.get("目标hwnd") or kw.get("window_hwnd") or kw.get("target_hwnd")
    try:
        hw = int(hw) if hw else None
    except Exception:
        hw = None
    if hw:
        v = _win32_正文(hw)
        if v:
            return v
        if got is None:
            return v
    return got


def _差分新命中检查(d):
    """C4（2026-12-05）：整窗差分要独立 nonce——调用方传入、动作后由被点对象新写出一行。
    判据不许自己造 nonce（拿本轮分区指纹当 nonce 就是恒真，复审 C4 的原洞）。"""
    nonce = str(d.get("nonce") or "").strip()
    # 行有两种给法：回执直接给字符串行（脊髓统 click/type 就是这么读控件正文的），
    # 或给 [{"v": "..."}]（早期注入器写法）。两种都认，别把字符串行当成「没读到」。
    def _行(xs):
        out = []
        for r in (xs or []):
            if isinstance(r, dict):
                if r.get("v") is not None:
                    out.append(str(r.get("v")))
            elif r is not None:
                out.append(str(r))
        return out
    行前 = _行(d.get("diff_rows_before"))
    行后 = _行(d.get("diff_rows_after"))
    名 = _名("diff_new_hit", "（严格_差分新命中：调用方 nonce 动作后由被点对象新写出）")
    if not nonce:
        return [_条(_名("diff_new_hit", "（严格_差分新命中：调用方 nonce）"), False,
                    "回执没带 nonce（调用方没传 --expect-nonce）：判据不许自造 nonce，本条不能算命中",
                    判据id="diff_new_hit")]
    if any(nonce in r for r in 行前):
        return [_条(名, False, "nonce %r 动作前已在基线里（基线被污染，证明不了是这次动作写出来的）；基线 %d 行"
                    % (nonce, len(行前)), 判据id="diff_new_hit")]
    if not 行后:
        return [_条(名, False, "动作后没读到被点对象的任何一行（diff_rows_after 空）",
                    判据id="diff_new_hit")]
    return [_记(名 + " nonce=%r" % nonce,
                严格_差分新命中(0, lambda: [{"v": r} for r in 行后], nonce, wait=0),
                判据id="diff_new_hit")]


def _身份独立期望(d):
    """C1（2026-12-05）：身份期望必须来自独立信源（注入器/侧车写的 instance.json），实际来自
    Win32 真实属性（GetWindowThreadProcessId + 进程 exe 路径 + 标题）。只在「有话说」时产出：
      ① 调用方声明了实例/构建（--expect-instance/--expect-build）→ 必须产出且必须绿
      ② 没声明但侧车登记表里有这个窗口 → 冲突即红（窗口号被复用/换成了旧构建）
      ③ 没声明也没侧车 → 不产出（没有独立期望就不冒充核过；『身份』那条的 why 里写明同源兜底）
    """
    st = str(d.get("sidecar_status") or "")
    dec = d.get("identity_declared") if isinstance(d.get("identity_declared"), dict) else {}
    名 = _名("identity_independent", "（侧车 instance.json：启动器/注入器写的 build+pid+hwnd）")
    证据 = "sidecar_status=%r path=%r declared=%r" % (st, d.get("sidecar_path"), dec)
    if st == "matched":
        return [_条(名, True, "侧车与实际一致（独立信源）｜" + 证据, 判据id="identity_independent")]
    if st == "conflict":
        return [_条(名, False, "侧车与 Win32 实际属性不符（连错环境/旧构建/窗口号被复用）｜" + 证据,
                    判据id="identity_independent")]
    if st == "build_mismatch":
        return [_条(名, False, "侧车 build 标签与调用方自称的 build 不一致｜" + 证据,
                    判据id="identity_independent")]
    if st == "missing":
        return [_条(名, False, "调用方声明了实例/构建，但找不到对应侧车（拿不到独立期望＝拒）｜" + 证据,
                    判据id="identity_independent")]
    return []


def _点击外部证据(d):
    """click 的「脊髓之外的信源」：回执自报字段以外，判据能独立核到的东西。

    2026-12-05 fix-7（节点 4182 C1，复审 critical ①，指挥者裁定 4）：以前 effect=pixel_changed /
    state_changed / focus_at_point 全靠回执里的布尔自报（pixel_changed、state_fields、
    focus_is_at_point、pixel_area_trusted、settle_confirmed），伪造一份回执就能全绿。
    这里只认三类外部证据：
      ① nonce —— 调用方给的期望文本（不是执行器自报），差分新命中有它才成立；
      ② 像素差分**数值** —— window_diff.changed_px>0 或 diff_regions[].changed_px>0；
         光有 pixel_changed=True 这种布尔不算（那是自报）；
      ③ 窗口正文 —— 判据自己 WM_GETTEXT 读到非空正文（_win32_正文），不是回执字段。

    2026-12-05 fix-8（节点 4182 C1，复审 critical ①，指挥者裁定 1）：③ 只对 screen/ident 这类
    「点完画面该有东西」的效应成立。effect=state 时 ③ 不算证据——读到字只证明「窗口里有字」，
    证明不了这次点击改出了什么（复审就是 stub 一个非空正文，把伪造回执顶成绿）。
    state 只认 ① nonce 新命中、② 像素差分**数值**；两者皆无 → 外部信源记 _待、级别未验证，
    不许绿。本条不放宽任何别的分支。
    返回 (有没有, 证据清单)。
    """
    证据 = []
    eff = str(d.get("effect") or "")
    if str(d.get("nonce") or "").strip():
        证据.append("nonce")
    数值 = 0
    wd = d.get("window_diff") if isinstance(d.get("window_diff"), dict) else {}
    v = wd.get("changed_px")
    if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0:
        数值 += 1
    区 = d.get("diff_regions")
    if isinstance(区, list):
        for r in 区:
            if not isinstance(r, dict):
                continue
            v = r.get("changed_px")
            if isinstance(v, (int, float)) and not isinstance(v, bool) and float(v) > 0:
                数值 += 1
    if 数值:
        证据.append("像素差分数值×%d" % 数值)
    try:
        hwnd = int(d.get("window_hwnd") or 0)
    except Exception:
        hwnd = 0
    if hwnd and eff != "state":
        try:
            正文 = _win32_正文(hwnd)
        except Exception:
            正文 = None
        if 正文:
            证据.append("窗口正文(WM_GETTEXT %d 字)" % len(str(正文)))
    return bool(证据), 证据


def 验点击(d, **kw):
    """click 的验收：证据够不够。每条都出自 严格_*，不再另写一套内联判据（复审 C2）。

    2026-12-05 C2：目标窗口点完被销毁（window_gone_after_click）是成功终态，
                   不再因为「点后读不到身份」判红；动作前就失效、或没有 click 就消失仍红。
    2026-12-05 C3：no_effect 可以有证据地绿（命中 + 稳定 N 帧无 diff），证据不足仍红。
    2026-12-05 C4：整窗差分只认调用方传入的 nonce（判据不自造）。
    """
    checks = []
    eff = str(d.get("effect") or "")
    # ② C2：窗口点完自毁分支——成功终态，不再要「点后身份」
    if d.get("window_gone"):
        checks.append(_条(
            _名("final_match", "：window_gone_after_click（动作前窗口活 + click 返回 ok + 动作后 hwnd 失效＝成功终态）"),
            bool(d.get("window_alive_before")) and bool(d.get("click_returned_ok")),
            "window_alive_before=%r click_returned_ok=%r window_alive_after=%r"
            % (d.get("window_alive_before"), d.get("click_returned_ok"), d.get("window_alive_after")),
            判据id="final_match"))
        前 = d.get("identity_before") if isinstance(d.get("identity_before"), dict) else {}
        完 = all(前.get(k) for k in ("pid", "hwnd", "build"))
        期望前 = d.get("identity_expected") if isinstance(d.get("identity_expected"), dict) else None
        if 期望前 and 期望前.get("pid"):
            r = _核对身份(前, 期望前)
            来源 = "独立期望（侧车）"
        else:
            r = {"绿": 完, "why": "动作前 Win32 身份%s（pid/hwnd/build）；窗口已销毁，点后无从比对"
                 % ("完整" if 完 else "不完整，判不了是哪个实例")}
            来源 = "同源兜底（无侧车）"
        checks.append(_记(_名("identity", "（window_gone：动作前 Win32 属性 vs %s）" % 来源), r,
                         判据id="identity"))
        checks.extend(_身份独立期望(d))
        return checks
    # ⓪ 外部信源（fix-7，裁定 4）：只有回执自报字段时，整条 click 只能停在「未验证」。
    #    这条不会判红（正常动作不许被打红），它只负责不让「自报」冒充绿。
    外有, 外证 = _点击外部证据(d)
    _外名 = (_名("external_source", "（脊髓之外：effect=state 只认 nonce／像素差分数值，不认窗口正文）")
             if eff == "state" else _名("external_source", "（脊髓之外：nonce／像素差分数值／窗口正文）"))
    if 外有:
        checks.append(_条(_外名, True, "判据拿到的外部证据：%s" % "、".join(外证),
                         判据id="external_source"))
    elif eff == "state":
        checks.append(_待(
            _外名,
            "effect=state 的回执只有自报字段（state_fields 是执行器自己写的），既没有调用方 nonce，"
            "也没有像素差分**数值**；判据读得到窗口正文也不算——读到字不等于这次点击改出了效果"
            "（2026-12-05 fix-8 C1）→ 未验证，不放行成绿", 判据id="external_source"))
    else:
        checks.append(_待(
            _外名,
            "回执只有自报字段（effect／pixel_changed／pixel_area_trusted／state_fields／"
            "focus_is_at_point／settle_confirmed 都是执行器自己写的）：既没有调用方 nonce，"
            "也没有像素差分**数值**，判据也读不到窗口正文 → 判不了「真的点到了」→ 未验证，不放行成绿",
            判据id="external_source"))
    # ① 终态匹配：effect 必须与证据对得上（C3：no_effect 走证据，不再恒红）
    期望终态 = {"screen": "pixel_changed", "screen_elsewhere": "window_changed",
                "state": "state_changed", "ident": "ident_changed",
                "focus": "focus_at_point", "none": "no_effect"}.get(eff)
    实际终态 = {
        "screen": "pixel_changed" if d.get("pixel_changed") is True else "pixel_unchanged",
        "screen_elsewhere": "window_changed" if d.get("window_changed") is True else "window_unchanged",
        "state": "state_changed" if d.get("state_fields") else "state_unchanged",
        "ident": "ident_changed" if d.get("ident_changed") is True else "ident_unchanged",
        "focus": ("focus_at_point" if (d.get("focus_is_at_point") or d.get("into_input")) else "focus_unproven"),
    }.get(eff) or "no_effect"
    if 实际终态 == "no_effect":
        # fix-4（裁定 2）：画布/背景点击、本来就这状态 —— 判据自己抓帧定三态，
        # 没声明无变化时是「未验证」，不许把正常动作打成红。
        checks.append(判无变化(d))
    else:
        checks.append(_记(
            _名("final_match", "（严格_终态匹配：effect=%r 有对应证据）" % (eff or "-")),
            严格_终态匹配(实际终态, 期望终态 or "changed", 字段="动作终态"),
            判据id="final_match"))
    # ⑦ 屏幕像素当证据：必须①归属查到底 ②判据自己抓帧看稳定（_三帧稳定 → 严格_稳定绿），
    #    settle_confirmed 只是执行器自报，光凭它不算（2026-12-05 fix-6，节点 4182 m5）。
    #    2026-12-13（修 P1 sense-judge-stability-two-verdicts）：帧稳定这一段不再在这里内联手算
    #    （以前 严格_稳定绿 只是注释里点名、代码另写一份 _自抓稳），缺帧也不再判红：
    #    缺证据＝未验证（放行仍为 False，ok 保持动作层结果），与 判无变化 同一口径。
    if eff == "screen" or d.get("pixel_changed") is True:
        checks.append(_条(
            "屏幕像素归属（像素最顶层是否属目标）",
            d.get("pixel_area_trusted") is True,
            "pixel_area_trusted=%r source=%r" % (d.get("pixel_area_trusted"),
                                                 d.get("pixel_changed_source"))))
        _box = d.get("target_rect") or d.get("window_rect") or d.get("spot_box")
        _稳, _why_帧 = _三帧稳定(_box)
        _自报 = bool(d.get("settle_confirmed"))
        _why_稳 = ("%s｜执行器自报 settle_confirmed=%r（settle_polls=%r used=%rms，只当旁证）｜矩形=%r"
                   % (_why_帧, _自报, d.get("settle_polls"), d.get("settle_used_ms"), _box))
        checks.append(_稳定条(
            _名("stable_green", "（判据自抓 ≥2 帧一致；settle_confirmed 只当旁证）"),
            _稳, _why_稳, "未验证", 判据id="stable_green"))
    # ⑧ 整窗差分：来源必须是 PrintWindow，且说得出这一轮动在哪（严格_差分新命中）
    if d.get("window_changed") is True:
        checks.append(_记(
            "整窗差分出自 PrintWindow（严格_终态匹配：来源）",
            严格_终态匹配(str(d.get("window_changed_source") or ""), "printwindow",
                         字段="整窗差分来源")))
        指纹 = _分区指纹(d)
        if not 指纹:
            checks.append(_待(
                _名("diff_new_hit", "（严格_差分新命中：需要本轮分区指纹）"),
                "整窗变了但 diff_regions 里没有 significant 分区：拿不到本轮指纹 → 未验证",
                判据id="diff_new_hit"))
    # ⑧b C4：差分新命中只认「调用方传入的 nonce 在被点对象里新写出一行」。
    #     传了 nonce 就一定要核；没传但整窗差分被当成证据时，记未验证并说清缺什么
    #     （fix-4：缺证据不是红——以前这里把 screen_elsewhere 的正常动作打红了）。
    if d.get("nonce"):
        checks.extend(_差分新命中检查(d))
    elif d.get("window_changed") is True:
        checks.append(_待(
            _名("diff_new_hit", "（严格_差分新命中：window_changed 必须带调用方 nonce）"),
            "整窗变了但回执里没有 nonce：拿不出「被点对象新写出一行」这条独立证据 → 未验证。"
            "要核差分请传 --expect-nonce <被点对象动作后会写出的那串字>；"
            "判据不替调用方造 nonce（否则基线行与本轮行只差一个自造字段）。",
            判据id="diff_new_hit"))
    # ⑤ 身份：pid/hwnd/title/build 四项（严格_身份），实际=证据归属，期望=该是哪个窗口
    实际身份, 期望身份, 身份来源 = _点击身份(d)
    独立 = str(d.get("identity_expected_source") or "").startswith("sidecar")
    checks.append(_记(
        _名("identity", "（严格_身份：%s）" % ("独立期望（侧车）vs Win32 实际" if 独立 else "同源前后比对，无独立期望")),
        _核对身份(实际身份, 期望身份), 前缀="%s；" % 身份来源, 判据id="identity"))
    checks.extend(_身份独立期望(d))
    # ⑤b 前台核对三态（2026-12-05 fix-6，节点 4182 C3，复审 critical ③）：
    #   以前只判 `not fg_check_error and fg_is_target is not None`——回执写 fg_is_target=0
    #   （点完前台不是目标窗口，正是点错窗口的证据）时这条照样绿。现在：
    #     True  → 绿；False/0 → 红（动作落到别人窗口了）；None（没数据/核对出错）→ 未验证，
    #     拒因写「缺前台证据」。注意 0 is False 在 Python 里是 False，所以按值归一化再判。
    _fg = d.get("fg_is_target")
    _fgv = None if _fg is None else (
        True if (_fg is True or _fg == 1 or str(_fg).strip().lower() in ("true", "1")) else
        False if (_fg is False or _fg == 0 or str(_fg).strip().lower() in ("false", "0")) else None)
    if _fgv is True:
        # fix-7（复审 m4，裁定 5）：fg_is_target=True 但回执同时写着 fg_check_error，是自相矛盾——
        # 核对出错还报 True，等于拿「出错」当「对上了」。有 fg_check_error 就判红。
        _fg_err = str(d.get("fg_check_error") or "").strip()
        checks.append(_条(
            _名("identity", "：前台核对（fg_is_target=True%s）"
                % ("，但同时写了 fg_check_error" if _fg_err else "，点完前台仍是目标窗口")),
            not _fg_err,
            "fg_is_target=%r window_hwnd=%r fg_after=%r fg_check_error=%r%s"
            % (_fg, d.get("window_hwnd"), d.get("fg_after"), d.get("fg_check_error"),
               "" if not _fg_err else "——前台核对出错却报 True，自相矛盾 → 红"),
            判据id="identity"))
    elif _fgv is False:
        checks.append(_条(
            _名("identity", "：前台核对（fg_is_target=0：点完前台不是目标窗口）"), False,
            "fg_is_target=%r window_hwnd=%r fg_after=%r fg_check_error=%r"
            "——动作落到了别的窗口，evidence 指向点错 → 红"
            % (_fg, d.get("window_hwnd"), d.get("fg_after"), d.get("fg_check_error")),
            判据id="identity"))
    else:
        checks.append(_待(
            _名("identity", "：前台核对（缺前台证据）"),
            "缺前台证据：fg_is_target=%r（回执没给前台核对结果，或核对出错 fg_check_error=%r）"
            "——判不了点完前台是不是目标窗口 → 未验证，不放行成绿"
            % (_fg, d.get("fg_check_error")), 判据id="identity"))
    return checks


# ================================================================== 生产关卡：type
_KEYISH = ("{", "}", "^", "+", "~", "%")


def 字面文本(输入):
    """按键序列里能拿来回读比的部分：纯字面才返回原文，含 {ENTER}/^a 这类就只留字面段。
    返回 (字面, 是否纯字面)。"""
    s = str(输入 or "")
    pure = not any(k in s for k in _KEYISH)
    if pure:
        return s, True
    lit = []
    i = 0
    while i < len(s):
        ch = s[i]
        if ch == "{":
            j = s.find("}", i)
            i = (j + 1) if j > i else (i + 1)
            continue
        if ch in "^+%~":
            i += 2
            continue
        lit.append(ch)
        i += 1
    return "".join(lit), False


def _打字身份(d):
    """type 口径：打字不改像素，只看打字后前台；pid 取 fg_pid_after。"""
    return _身份解析(d, fg_pid_key="fg_pid_after", fg_label="fg_after（打字后前台窗口）",
                    pixel=False, 期望必须pid=False)


def 验打字(d, 输入="", 前文本=None, 后文本=None, 期望=None, 替换=False, 稳定=None, 轮询=None,
         读数=None, **kw):
    """type 的验收：字到底落进那个控件没有。
    证据顺序：回读终态（UIA 实时，严格_终态匹配）> 多轮稳定（严格_稳定）> 窗口身份（严格_身份）。
    执行器自报的 chars/raw 一条都不算。"""
    checks = []
    lit, pure = 字面文本(输入)
    exp = str(期望 or "") or lit
    # ① 回读通道：后文本 must come from UIA 直读（调用方保证）；名字保持不变（下游按它断言）
    checks.append(_条(
        _名("final_readback", "（UIA 实时直读，不认执行器自报）"),
        后文本 is not None,
        "读回 %s" % ("%d 字" % len(后文本) if 后文本 is not None else "不到（只有执行器自报）"),
        判据id="final_readback"))
    # ①b C3⑥（fix-4）：判据自己读一次——回执里的 后文本 是调用方自报，不算独立证据。
    _自读函数 = lambda: 判据实时回读(回读序列=kw.get("回读序列"), 回读轮询=kw.get("回读轮询"),
                                    目标hwnd=kw.get("目标hwnd") or d.get("window_hwnd"))
    _自读 = _自读函数()
    if _自读 is None:
        checks.append(_待(_名("self_readback", "（UIA 实时，独立于回执后文本）"),
                        "这次没启用（回执没带 回读序列/回读轮询，或判据读不到焦点控件）→ 未验证",
                        判据id="self_readback"))
    elif exp and _自读 == "":
        checks.append(_待(_名("self_readback", "（UIA 实时，独立于回执后文本）"),
                        "判据读到了空正文（控件可能不支持 ValuePattern）→ 未验证",
                        判据id="self_readback"))
    elif exp:
        # 一致性先判：回执说正文里有期望、判据自己读不到 → 回执在替判据作证，红。
        if 后文本 is not None and (exp in 后文本) and (exp not in _自读):
            checks.append(_条(
                _名("self_readback", "（与回执后文本一致）"), False,
                "回执说回读含期望 %r，判据自己读到的正文（%d 字）里没有——回执这条不算数"
                % (exp[:24], len(_自读)), 判据id="self_readback"))
        elif 后文本 is not None and _自读 != 后文本:
            checks.append(_待(
                _名("self_readback", "（与回执后文本一致）"),
                "判据自己读到 %d 字、回执后文本 %d 字，两次读数不同（可能期间正文变过）→ 未验证"
                % (len(_自读), len(后文本)), 判据id="self_readback"))
        checks.append(_记(
            _名("self_readback", "（严格_终态匹配：判据读到的正文含期望 %r）" % (exp[:24],)),
            严格_终态匹配(_自读, exp, 字段="判据自读文本"), 判据id="self_readback"))
        checks.append(_记(
            _名("poll_final", "（严格_轮询终态：判据自己连读 0.4s，不认执行器轮询）"),
            严格_轮询终态(_自读函数, exp, timeout=0.4, interval=0.05), 判据id="poll_final"))
    else:
        checks.append(_条(_名("self_readback", "（纯按键，无可比字面）"), True, "不适用",
                         判据id="self_readback"))
    # ② 终态匹配：期望串必须出现在回读里（严格_终态匹配）
    if exp and 后文本 is not None:
        checks.append(_记(
            _名("final_match", "（严格_终态匹配：回读含期望 %r）" % (exp[:24],)),
            严格_终态匹配(后文本, exp, 字段="回读文本"), 判据id="final_match"))
    elif exp:
        checks.append(_条(_名("final_match", "（严格_终态匹配）"), False,
                          "读不到回读文本（只有执行器自报），无法证明字落进去了",
                          判据id="final_match"))
    else:
        checks.append(_条(_名("final_match", "（纯按键输入）"), True,
                          "不适用：纯按键输入没有可比字面，本条不判红", 判据id="final_match"))
    # ④⑦ 稳定：多轮回读，每轮都得含期望（严格_稳定）。只给一次读数 = 证据不足，红。
    if 读数 is not None:
        reads = [str(x or "") for x in 读数]
        if len(reads) < 2:
            checks.append(_条(_名("stable_green", "（严格_稳定：至少两轮回读）"), False,
                              "只有 %d 次回读，止不住『偶发一次绿』" % len(reads),
                              判据id="stable_green"))
        else:
            checks.append(_记(
                _名("stable_green", "（严格_稳定：%d 轮回读每轮都含期望）" % len(reads)),
                严格_稳定(None, exp or "", n=len(reads), 读数=reads), 判据id="stable_green"))
    elif 稳定 is not None:
        checks.append(_记(
            _名("stable_green", "（严格_稳定绿：连续读数一致）"),
            严格_稳定绿([{"轮": "settle", "绿": bool(稳定), "轮询": 轮询}], n=1),
            判据id="stable_green"))
    # 追加语义：默认「接着写」，原文不许被顶掉
    if 前文本 and not 替换 and 后文本 is not None:
        checks.append(_条(
            "追加模式没顶掉原文",
            前文本.rstrip() in 后文本 or 后文本.rstrip().startswith(前文本.rstrip()),
            "前 %d 字 / 后 %d 字" % (len(前文本), len(后文本))))
    # ⑤ 焦点身份：打字前后焦点控件类型必须一致（变了说明字可能打进别人/别处）
    if d.get("focus_before") and d.get("focus_after") is not None:
        checks.append(_条(
            "焦点身份（前后同一类控件）",
            bool(d.get("focus_kept")),
            "%r → %r" % (d.get("focus_before"), d.get("focus_after"))))
    # ⑤ 窗口身份：pid/hwnd/title/build 四项（严格_身份）。打字落在哪个窗口/哪个构建，看这条。
    实际身份, 期望身份, 身份来源 = _打字身份(d)
    _独立t = str(d.get("identity_expected_source") or "").startswith("sidecar")
    checks.append(_记(
        _名("identity", "（严格_身份：打字窗口 pid/hwnd/title/build；%s）"
            % ("独立期望（侧车）vs Win32 实际" if _独立t else "同源前后比对，无独立期望")),
        _核对身份(实际身份, 期望身份), 前缀="%s；" % 身份来源, 判据id="identity"))
    checks.extend(_身份独立期望(d))
    # ③ 自证循环：回执里带 chars=N 但没有任何回读/焦点/身份证据 → 不收
    if 后文本 is None and not d.get("focus_before"):
        checks.append(_条("独立证据", False, "既读不回文字、也读不到焦点：只有执行器自报"))
    return checks


# ================================================================== 生产关卡：menu
def 验菜单(d, **kw):
    """menu 的验收：键发出去了 ≠ 菜单执行了。
    身份（严格_身份）→ 基线（严格_至少命中）→ 终态（严格_终态匹配）→
    差分新命中（严格_差分新命中）→ 逐级核对稳定绿（严格_稳定绿）。"""
    checks = []
    eff = str(d.get("effect_state") or "")
    ver = d.get("verify") or {}
    if not ver.get("enabled"):
        # 2026-12-05 fix-6（节点 4182 C2，复审 critical ②，指挥者裁定 2）：
        # 改前这里写 _条("事后验证", True, "证据不足由调用方自己承担") —— 关掉事后验证反而
        # 拿到一条绿 check，关卡据此放行成绿。现在写 None：级别「未验证」，回执口子写清
        # 「事后验证未执行」；只有 verify 真跑且通过（下面 confirmed 那条）才可能绿。
        checks.append(_条(
            _名("verify_after", "未执行（verify.enabled=false）"), None,
            "事后验证未执行：调用方关了事后验证（--no-verify / verify.enabled=%r）。"
            "「键发出去了」不等于「菜单执行了」——没有新窗口/pid 证据，这次只能算未验证，"
            "不放行成绿" % (ver.get("enabled"),), 判据id="verify_after"))
        checks.append(_条(
            _名("verify_after"), None,
            "事后验证未执行：verify.checks=%r（空＝一步都没跑）" % (ver.get("checks"),),
            判据id="verify_after"))
        return checks
    eff_obj = d.get("effect") if isinstance(d.get("effect"), dict) else {}
    news = [w for w in (eff_obj.get("new_windows") or []) if isinstance(w, dict)]
    # ⑤ 身份（C4）：期望=目标窗口的**真实所有者进程 pid**（GetWindowThreadProcessId 读出来的
    #    menu_owner_pid；有侧车就用侧车）；实际=新弹出那一行窗口自己带上来的 pid。
    #    不许 dict(实际)、不许拿回执里的 target_pid 变量顶替（复审 C4 的原洞）。
    期望 = d.get("identity_expected") if isinstance(d.get("identity_expected"), dict) else {}
    if 期望.get("pid"):
        期望来源 = "identity_expected（侧车）"
    else:
        期望 = {"pid": d.get("menu_owner_pid"), "hwnd": d.get("menu_owner_hwnd") or d.get("window_hwnd"),
                "title": d.get("window"), "build": d.get("menu_owner_build")}
        期望来源 = "menu_owner_pid（GetWindowThreadProcessId 读目标窗口真实所有者进程）"
    同p = [w for w in news if 期望.get("pid") is not None and str(w.get("pid")) == str(期望.get("pid"))]
    实际pid = 同p[0].get("pid") if 同p else None
    checks.append(_记(
        _名("identity", "（严格_等值：%s vs 新窗口行自己的 pid）" % 期望来源),
        严格_等值(实际pid, 期望.get("pid"), 字段="目标进程 pid"),
        前缀="新窗口行=%r；" % ({"h": 同p[0].get("h"), "pid": 实际pid} if 同p else None),
        判据id="identity"))
    # ② 基线：动作前的菜单窗口快照必须是实数（没有基线就无从谈「新」）
    checks.append(_记(
        _名("diff_baseline", "（严格_至少命中：动作前菜单窗口快照 ≥1）"),
        严格_至少命中({"ok": True, "matched": int(ver.get("baseline_windows") or 0),
                       "items": [{"name": "baseline"}]}, 1, "baseline"),
        判据id="diff_baseline"))
    # ① 终态：confirmed 才算执行了（严格_终态匹配）
    checks.append(_记(
        _名("final_match", "（严格_终态匹配：confirmed 才算执行）"),
        严格_终态匹配(eff, "confirmed", 字段="菜单终态"), 判据id="final_match"))
    # ⑧ 差分新命中（C4）：nonce 由独立期望 pid 组成，行里的 pid 是各窗口自己带上来的
    pid = 期望.get("pid")
    行前 = [{"v": "基线:h=%s" % x} for x in (d.get("diff_rows_before") or [])]
    rows = list(行前)
    for w in news:
        rows.append({"v": "新窗口:h=%s:cls=%s:pid=%s" % (w.get("h"), w.get("c"), w.get("pid"))})
    if not news:
        checks.append(_条(
            _名("diff_new_hit", "（严格_差分新命中：基线之后的目标进程新窗口）"), False,
            "基线之后没有目标进程的新窗口（new_windows 空）：菜单没被执行，或执行结果不属于目标进程",
            判据id="diff_new_hit"))
    elif pid is None:
        checks.append(_条(
            _名("diff_new_hit", "（严格_差分新命中：基线之后的目标进程新窗口）"), False,
            "拿不到目标窗口真实所有者 pid（menu_owner_pid 空）：差分没有独立 nonce，不当命中",
            判据id="diff_new_hit"))
    else:
        checks.append(_记(
            _名("diff_new_hit", "（严格_差分新命中：基线之后、带目标所有者 pid 的新窗口）"),
            严格_差分新命中(len(行前), lambda: rows, "pid=%s" % pid, wait=0),
            判据id="diff_new_hit"))
    # ⑦ 逐级核对：每一级都要 verdict=ok（严格_稳定绿，单级绿不算）
    levels = (d.get("precheck") or {}).get("levels") if isinstance(d.get("precheck"), dict) else None
    levels = levels or []
    if not levels:
        checks.append(_条(_名("stable_green", "（严格_稳定绿：逐级核对账本）"), False,
                          "precheck.levels 空：没有逐级核对的证据（不许拿『键发出去了』顶替）",
                          判据id="stable_green"))
    else:
        checks.append(_记(
            _名("stable_green", "（严格_稳定绿：逐级核对 %d 级全绿）" % len(levels)),
            严格_稳定绿([{"级": lv.get("level"), "绿": lv.get("verdict") == "ok",
                          "verdict": lv.get("verdict")} for lv in levels if isinstance(lv, dict)],
                        n=len(levels)), 判据id="stable_green"))
    return checks


# ================================================================== 生产关卡：find
def _找期望(期望名=None, 期望类=None, 期望模板=None):
    """find 的期望只有一个来源：调用方请求（--name / --cls / --tpl）。

    返回 (类别, 值)：name / cls / tpl / (None, "")。三者都没给 = 没有期望（未验证）。
    """
    n = str(期望名 or "").strip()
    if n:
        return "name", n
    c = str(期望类 or "").strip()
    if c:
        return "cls", c
    t = str(期望模板 or "").strip()
    if t:
        return "tpl", t
    return None, ""


def _串证据(d, items, 项键=(), 回执键=(), 子对象=()):
    """从三处同构位置收集「同一类字符串证据」，去重保序。

    2026-12-14（债 core-evidence-fn-triplet）：`_类名证据` / `_名字证据` 原来各写一遍
    「遍历 items → 回执顶层 → 子对象 → 去重」，取数路径与空值处理都靠复制。这里只留一份，
    两个取证函数降成一行声明（键位不同才是它们的全部差异）。

    三处：items（命中列表）→ d 的顶层键 → d 的具名子对象（ident / uia_identity …）。
    空值、纯空白、非 dict 的子对象一律跳过；去重按首次出现顺序（判定要稳定的第一命中）。
    """
    值 = []
    for it in items or ():
        if not isinstance(it, dict):
            continue
        for k in 项键:
            v = str(it.get(k) or "").strip()
            if v:
                值.append(v)
    for k in 回执键:
        v = str(d.get(k) or "").strip()
        if v:
            值.append(v)
    for name, keys in 子对象:
        sub = d.get(name) if isinstance(d.get(name), dict) else {}
        for k in keys:
            v = str(sub.get(k) or "").strip()
            if v:
                值.append(v)
    out = []
    for x in 值:
        if x not in out:
            out.append(x)
    return out


def _类名证据(d, items):
    """回执里能拿来比对类名的地方（命中项 cls/class → 回执 cls/class/win_cls → ident.cls）。"""
    return _串证据(d, items, 项键=("cls", "class"), 回执键=("cls", "class", "win_cls"),
                   子对象=(("ident", ("cls",)),))


def _名字证据(d, items):
    """回执里能拿来比对命中名的地方：命中项 name → ident.name → uia_identity.uia_name。

    2026-12-05 fix-9（复审 C1）：UIA 成功回执（`目标.py:4232-4239`）只带 `class`/`uia_name`/
    `uia_identity`/`candidates`，**从不带 items**；只认 items 会把合法的 `find --name` 判红。
    裸 `uia_name` 仍不算证据（fix-6：执行器自报的名字不许顶替期望名）。
    """
    return _串证据(d, items, 项键=("name",),
                   子对象=(("ident", ("name",)), ("uia_identity", ("uia_name",))))


_TPL_MIN = 0.75      # 模板匹配度下限；调用方传 --min-score 时以调用方的为准


def _模板匹配度(d):
    """回执里的模板匹配分数（score / best_score / pick.score / ident.score）与下限。
    返回 (score|None, 下限)。

    fix-9（C1）：`--tpl` 的证据也允许从 `ident`/`uia_identity` 取（与 `--cls` 同构）；
    `ident.tpl` 只是模板文件名、不是匹配度，撑不起「像不像」的判断，所以不拿它当证据。

    2026-12-14（债 core-evidence-fn-triplet）：**不**并进 `_串证据`——这里取的是数值（还要跟
    `min_score` 比大小），不是字符串集合，硬塞进同一个取数器只会多一层类型分派。
    """
    sc = None
    for k in ("score", "best_score"):
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            sc = float(v)
            break
    if sc is None and isinstance(d.get("pick"), dict):
        v = d["pick"].get("score")
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            sc = float(v)
    if sc is None:
        for src in (d.get("ident"), d.get("uia_identity")):
            if isinstance(src, dict):
                v = src.get("score")
                if isinstance(v, (int, float)) and not isinstance(v, bool):
                    sc = float(v)
                    break
    lo = _TPL_MIN
    v = d.get("min_score")
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        lo = float(v)
    return sc, lo


def 验查找(d, 期望名=None, 期望类=None, 期望模板=None, **kw):
    """find 的验收：找到的东西与请求对得上没有。空结果/只报 ok 一律红（严格_至少命中）。

    fix-4（复审 C1/C5）：命中证据只认回执里真的 items/rect/action——
    以前「给了期望名就自动算 1 条命中」，等于拿期望名替回执作证，注入② 打的就是这个洞。

    2026-12-05 fix-6（节点 4182 C1）：执行器自报的 uia_name 不许顶替期望名。

    2026-12-05 fix-7（节点 4182 C2，复审 critical ②，指挥者裁定 1）：find 的合法用法有三类，
    期望按调用方给的类别判，不再一律要 --name：
      --name → 比名字（精确相等）；
      --cls  → 比类名（忽略大小写；回执没有任何类名字段 → 未验证）；
      --tpl  → 比模板匹配度（回执 score ≥ 下限，下限默认 _TPL_MIN，调用方 --min-score 优先）；
      三者都没给 → 未验证（写「无期望」），不判红、也不判绿。

    2026-12-05 fix-9（节点 4182 C1/C2，指挥者裁定）：证据「按请求类别取来源」，不再要求 items：
      --cls 读 d.class/d.cls/win_cls/ident.cls（UIA 成功回执只带这些，`目标.py:4232-4239`）；
      --name 读 items[].name/ident.name/uia_identity.uia_name；
      --tpl  读 score/best_score/pick.score/ident.score。
    判决只剩三种：证据在且对得上 → 绿；证据在但对不上 → 红；期望类证据两头都拿不到 → 未验证。
    以前「没有 items 就红」把合法 find 判红（C1），也把自报层缺字段判红（C2，违反 spec 2 第二层）。
    """
    类别, 期望值 = _找期望(期望名, 期望类, 期望模板)
    got = d.get("items") if isinstance(d.get("items"), list) else []
    items = [it for it in got if isinstance(it, dict)]
    命中名 = [str(it.get("name")) for it in items if it.get("name")]
    自报 = str(d.get("uia_name") or "").strip()
    兜底位置 = bool(d.get("rect") or d.get("center") or d.get("at") or d.get("action"))
    matched = d.get("matched")
    if matched is None:
        c = d.get("candidates")
        if isinstance(c, list):
            matched = len(c)
        elif isinstance(c, int):
            matched = c
        else:
            matched = len(items) if items else (1 if 兜底位置 else 0)
    resp = {"ok": bool(d.get("ok")), "matched": int(matched or 0), "items": items}
    checks = []
    # ① 期望：只认调用方请求。回执自报的 uia_name 只当证据，不进期望。
    if 类别 is None:
        checks.append(_待(
            _名("expect_none", "（无期望：--name／--cls／--tpl 都没给）"),
            "调用方没给 --name／--cls／--tpl：没有「该找到什么」的期望，只有命中证据可看 → 未验证。"
            "执行器自报 uia_name=%r、命中名=%r 只能当证据" % (自报 or None, 命中名[:3]),
            判据id="expect_none"))
    # ② 命中证据：先排除「只有自报」这一种（三类共用的红线）
    if not items and not 兜底位置:
        checks.append(_条(
            "至少命中（严格_至少命中：matched ≥1 且有命中项）", False,
            "回执说 matched=%r，但没有 items、也没有 rect/center/action —— 只有自报，没有命中证据"
            % (matched,)))
        return checks
    if 类别 == "cls":
        # fix-9（C1）：判决只看「类名证据在不在、对不对」，不看 items 在不在。
        类名 = _类名证据(d, items)
        if not 类名:
            checks.append(_待(
                _名("class_missing", "（回执没带 cls/class）"),
                "回执里没有类名字段（items[].cls/class、cls、ident.cls、win_cls 都没有）："
                "期望类 %r 核不了 → 未验证（没有可核证据，谈不上矛盾）" % (期望值,),
                判据id="class_missing"))
            return checks
        一致 = [x for x in 类名 if x.lower() == 期望值.lower()]
        checks.append(_条(
            "至少命中（严格_至少命中：命中项类名 == 请求类名）",
            bool(一致) and int(matched or 0) >= 1,
            "请求类名 %r｜回执类名 %r｜matched=%r%s"
            % (期望值, 类名[:5], matched,
               "" if 一致 else "——类名对不上，命中不可信 → 红")))
        return checks
    if 类别 == "tpl":
        分数, 下限 = _模板匹配度(d)
        if 分数 is None:
            checks.append(_待(
                _名("tpl_missing", "（回执没带 score）"),
                "期望模板 %r，但回执里没有分数（score/best_score/pick.score 都没有）→ 未验证"
                % (期望值,), 判据id="tpl_missing"))
            return checks
        checks.append(_条(
            "至少命中（严格_至少命中：模板匹配度 ≥ 下限）",
            (分数 >= 下限) and int(matched or 0) >= 1,
            "模板 %r 匹配度 %.3f，下限 %.3f，matched=%r%s"
            % (期望值, 分数, 下限, matched,
               "" if 分数 >= 下限 else "——匹配度低于下限，不认这个命中 → 红")))
        return checks
    # 名字（类别=name；类别=None 时只核命中证据，绿不绿由上面的「期望」check 决定）
    名字 = _名字证据(d, items)
    if not 名字:
        if 类别 is None:
            return checks          # 无期望：② 已核过「有位置」这一层，此处不追加 None
        checks.append(_待(
            _名("name_missing", "（回执没带 items[].name／ident.name／uia_identity.uia_name）"),
            "回执只给了位置（rect/center/at/action），没有命中项名字、也没有 ident/uia_identity："
            "期望名 %r 核不了 → 未验证（没有可核证据，谈不上矛盾）" % (期望值,),
            判据id="name_missing"))
        return checks
    if 类别 is None:
        checks.append(_条(
            "至少命中（严格_至少命中：有命中项名字证据）", int(matched or 0) >= 1,
            "无期望（只核命中证据）｜名字证据 %r｜matched=%r" % (名字[:5], matched)))
        return checks
    一致 = [x for x in 名字 if x == 期望值]
    why = "请求名 %r｜回执名字 %r｜matched=%r" % (期望值, 名字[:5], matched)
    if 自报 and 自报 not in 名字:
        why += "；回执自报 uia_name=%r 不在命中项/身份里（自报不算证据）" % (自报,)
    if not 一致:
        why += "；请求名 %r 与回执命中名 %r 不一致（期望只认请求，回执对不上 → 红）" % (
            期望值, 名字[:5])
    checks.append(_条(
        "至少命中（严格_至少命中：matched ≥1 且命中名 == 请求名）",
        bool(一致) and int(matched or 0) >= 1, why))
    return checks


# ================================================================== 生产关卡：--by web
def 验网页(d, 前值=None, 后值=None, nonce=None, **kw):
    """type --by web 的验收：字段里到底出现了这一轮的字。
    差分新命中（严格_差分新命中）看「基线值之后的新值含本轮 nonce」，终态匹配看字段确实变了。"""
    前 = 前值 if 前值 is not None else ((d.get("field_before") or {}) if isinstance(d.get("field_before"), dict) else {}).get("val")
    后 = 后值 if 后值 is not None else ((d.get("field_after") or {}) if isinstance(d.get("field_after"), dict) else {}).get("val")
    n = str(nonce or "")
    checks = []
    if not n:
        # fix-4：没给 nonce = 分不清新值是不是这一轮打的字 = 证据不足（未验证），不是红。
        checks.append(_待(_名("diff_new_hit", "（严格_差分新命中：需要本轮 nonce）"),
                        "调用方没给 nonce：分不清新值是不是这一轮打的字 → 未验证",
                        判据id="diff_new_hit"))
    else:
        checks.append(_记(
            _名("diff_new_hit", "（严格_差分新命中：新值含本轮 nonce %r）" % n[:16]),
            严格_差分新命中(1, lambda: [{"v": "基线：%s" % (前 or "")},
                                        {"v": "本轮：%s" % (后 or "")}], n, wait=0),
            判据id="diff_new_hit"))
    checks.append(_记(
        _名("final_match", "（严格_终态匹配：字段值确实变了）"),
        严格_终态匹配("changed" if (d.get("changed") is not False and 后 != 前) else "unchanged",
                     "changed", 字段="网页字段"), 判据id="final_match"))
    return checks


# ================================================================== 对照工具（只给真值表/注入器用）
def 反例能红(判据, 坏输入):
    """②③的守卫：同一条判据对已知坏输入必须给出红，否则它只是恒真的摆设。"""
    try:
        r = 判据(*坏输入) if isinstance(坏输入, tuple) else 判据(坏输入)
    except TypeError:
        r = 判据(坏输入)
    return {"绿": (r.get("绿") is False), "why": "坏输入下判据=%r（必须为红）" % r.get("绿"),
            "判据": r}


def 汇总(*项):
    """(naive 绿, strict 红) 同时成立才算「抓住」这个假绿。"""
    return all(x.get("绿") is (True if i == 0 else False) for i, x in enumerate(项))


# ================================================================== 关卡（唯一入口）
_验收表 = {"click": 验点击, "type": 验打字, "menu": 验菜单, "menupath": 验菜单,
           "find": 验查找, "web": 验网页}

# 每个动词放行前必须产出的 check（前缀匹配）。缺一条 = 这次没拿到那类证据 = 拒。
# 只许加，不许减（减一条就是把那个假绿放回来）。
# fix-9（C2）：find 从 `("至少命中",)` 摘成空——自报层缺证据是 unknown，不是红（spec 2 第二层）；
# find 的红改由判据自己给：ok:true 却连命中项和位置都没有（②）、或类名/名字/分数对不上。
# 2026-12-13（sense-judge-name-as-contract-key）：这里的每一项都是 判据键 的 id，
# 不是中文显示名。改中文文案不会改变哪条证据被要求。
_必需 = {
    "click": ("final_match", "identity"),
    "type": ("final_readback", "self_readback", "final_match", "stable_green", "identity"),
    "menu": ("identity", "diff_baseline", "final_match", "diff_new_hit", "stable_green"),
    "menupath": ("identity", "diff_baseline", "final_match", "diff_new_hit", "stable_green"),
    "find": (),
    "web": ("diff_new_hit", "final_match"),
}

# 2026-12-05 fix-5（复审 C3）：`_必需` 里的判据不只是「名字出现过」，还必须 **绿**。
# 例外只有一类：身份（需侧车/--expect-instance 才有独立期望）——默认停在「未验证」，
# 既不判红也不冒充绿；调用方声明了就必须绿（见关卡里的条件追加）。
_可未验证 = ("identity", "hit_name", "verify_after", "dry", "coverage",
            # fix-7（裁定 1/4）：find 的「期望/类名/模板匹配度」三类可以是「没有期望→未验证」，
            # click 的「外部信源」缺了也只能是未验证（不许判红、更不许落绿）。
            # fix-9（C1/C2）：find 的「名字证据」与类名/分数同级，缺了同样只到未验证。
            "expect_none", "class_missing", "tpl_missing", "name_missing",
            "external_source")


def _允许未验证(c):
    """这条 check 能不能停在「未验证」而不被判红。两条路，别的都不算：

      ① 判据键在 _可未验证 里（身份类/无独立期望类，长期口径）；
      ② check 自己带 `允许未验证=True` —— 只由 _稳定条 在「调用方显式选了未验证」时写。

    ② 不是给放行开口子：关卡照旧 放行=False、级别=未验证（见 _出口 的两键分工），
    只是不再把「证据不足」改写成「动作失败」。2026-12-13 修 P1
    （sense-judge-stability-two-verdicts）：同一个缺帧，两条路径原来一条未验证、一条红。"""
    return bool(c.get("允许未验证")) or c.get("id") in _可未验证


def _出口(out, 级别, why=None, 放行=None, 保持ok=False):
    """关卡的唯一出口构造器（2026-12-13 fix，问题 sense-judge-gate-error-branch-green）。

    pass / gate_pass / 级别 / 拒因 四键只在这里写。此前 7 个出口各拼一份，
    异常出口漏写 gate_pass 与 级别，于是同一份回执能同时是
    「check 绿=False」「pass=False」「gate_pass=True」「级别=绿」——按 gate_pass/级别
    放行的消费者会放行一次自身出错的验收。

    放行=None 时按级别推：绿 → 放行，其余一律不放行（fail-closed）。

    pass 与 gate_pass 是两件事（2026-12-13 复审 m1 修正）：
      - pass     = 「别把 ok 判红」。红才是 False；未验证时动作已经发生、结果该保持，
                   所以传 保持ok=True 让 pass=True。
      - gate_pass= 「能不能放行」。只有绿才是 True。
    此前两键同值，等于把「没查到底」同时写成「可以放行」（末级消费者的 gate_pass
    就没法区分未验证与全绿）。
    """
    if 放行 is None:
        放行 = (级别 == "绿")
    out["pass"] = bool(放行 or 保持ok)
    out["gate_pass"] = bool(放行)
    out["级别"] = 级别
    out["拒因"] = why
    return out


def 关卡(动词, 回执, **上下文):
    """生产验收：证据不足时不许放行，也不许把正常动作判红（三态见文件头 :38-47）。

    方向只有 true → false 这一条：绿只给「必需判据全绿」；证据不足落未验证，
    动作结果保持（pass=True），能不能放行看 gate_pass（只有绿才是 True）。
    2026-12-13 修 P1：这句 docstring 原来写「证据不足时把 ok 判红」，与 m1 之后的
    未验证分支已经对不上，一并改成实话。

    返回 {"pass": 别把 ok 判红（绿/未验证 True，红 False）, "gate_pass": 能不能放行（只有绿 True）, "级别": 绿/未验证/红,
          "拒因": None|字符串, "未验证": [缺证据的 check 名], "checks": [...], "verb": 动词}
    收到的每个 check 都是 严格_* 的判决；checks 空或必需项没产出 → 一律拒（fail-closed）。

    三态（2026-12-05 fix-5，指挥者裁定 1/3）：
      - 红（任一 check 绿=False，或必需证据没绿，或非身份类 check 停在 None）→ pass=False，ok 降级；
      - 未验证（只剩身份类/只读名字核对停在 None）→ pass=True，级别="未验证"，
        拒因里写明缺哪条证据——不把未验证写成绿，也不因此判红（身份需声明）；
      - 全绿 → 级别="绿"。
    必需证据（_必需）必须「产出且绿」；身份类例外，默认停在未验证，声明了就必绿。
    """
    动词 = str(动词 or "").lower()
    d = 回执 if isinstance(回执, dict) else {}
    out = {"verb": 动词, "pass": True, "gate_pass": True, "级别": "绿",
           "拒因": None, "未验证": [], "checks": []}
    if d.get("dry"):
        out["checks"] = [_条(_名("dry", "（无动作）"), True,
                            "--dry 只判前置，不产生动作，不在这里判红", 判据id="dry")]
        return _出口(out, "绿")
    fn = _验收表.get(动词)
    if fn is None:
        # 2026-12-05 fix-6（节点 4182 m1）：未知动词原来写 _条(..., True) —— 没有判据的动词
        # 反而拿到一条绿 check（回执 ok:true 时直接放行成绿）。现在写 None：级别=未验证。
        _c = _待(_名("coverage", "（未知动词）"),
                "动词 %r 没有生产验收判据：unknown_verb 只能算未验证，不放行成绿；"
                "要让它判绿，先给它写判据并登记到 _验收表" % (动词,), 判据id="coverage")
        out["checks"] = [_c]
        # fix-7（复审 m3，裁定 5）：未知动词以前 pass/gate_pass 仍是 True——没有判据的动词
        # 反而放行。现在 pass/gate_pass 都写 False（fail-closed），级别留「未验证」说明它不是判红。
        out["未验证"] = [str(_c.get("判据"))]
        return _出口(out, "未验证",
                    "未验证（没有判据，不放行）：%s（%s）" % (_c.get("判据"), _c.get("why")),
                    放行=False)
    if not d.get("ok"):
        # 回执本来就红：关卡只负责「别把不够的证据放成绿」，不负责把红翻绿。
        # 2026-12-05 fix-5（复审 C2）：已经红了就不许再把「级别」写成绿——执行器已经
        # 判红，关卡的级别只能是红，并说明红来自执行器、关卡没有重判。
        out["checks"] = [_条("回执已红", False,
                            "回执 ok=false（执行器已经判红），关卡不重判、也不把它写成绿")]
        out["already_red"] = True
        return _出口(out, "红", "回执已红（执行器已红，关卡未比对）", 放行=False)
    try:
        checks = fn(d, **上下文) or []
    except Exception as e:
        # 2026-12-13 fix（问题 sense-judge-gate-error-branch-green）：这个出口原来只改
        # checks/pass/拒因，漏了 gate_pass 与 级别 → 判据自己炸了却报「可以放行、级别绿」。
        # 现在与「证据不足」出口同口径：不放行 + 红级别（证据没拿到，绝不落绿）。
        out["checks"] = [_条("关卡自身出错", False, "%s: %s" % (type(e).__name__, str(e)[:160]))]
        return _出口(out, "红", "验收判据执行出错（证据不足以放行）：%s" % str(e)[:120], 放行=False)
    checks = [c for c in checks if isinstance(c, dict)]
    # fail-closed ①：一条 check 都没有 = 这个动词没被验收覆盖到，不许当绿放过
    if not checks:
        checks.append(_条(_名("coverage"), False,
                          "关卡没产出任何 check（动词 %r）：没有证据就不放行" % (动词,),
                          判据id="coverage"))
    # fail-closed ②：必需的那几类证据没产出（回执字段缺了/判据分支没走到）
    _req = list(_必需.get(动词, ()))
    # menu 的显式让权：调用方写了 --no-verify（自己承担证据不足），这时只要求回执里
    # 那条「事后验证」check 在——不是静默跳过，是有人当着面签字。
    if 动词 in ("menu", "menupath") and not (d.get("verify") or {}).get("enabled"):
        _req = ["verify_after"]
    # 声明即必绿（裁定 3 / 复审 C3①）：调用方声明了独立证据，对应判据必须产出且绿。
    # ① 传了 --expect-nonce：差分新命中必须绿（没声明时这条可以停在未验证，见下面的判定）；
    # ② 声明了实例/构建或侧车登记过：身份独立期望必须绿。
    if 动词 == "click" and str(d.get("nonce") or "").strip():
        _req.append("diff_new_hit")
    _dec = d.get("identity_declared") if isinstance(d.get("identity_declared"), dict) else {}
    if _dec.get("instance") or _dec.get("build") or str(d.get("sidecar_status") or "") in (
            "matched", "conflict", "build_mismatch", "missing"):
        _req.append("identity_independent")
    缺, 未绿 = [], []
    for n in _req:
        # 只按稳定键（id）匹配：中文显示名改字、加括号都不影响这里（2026-12-13）。
        hits = [c for c in checks if c.get("id") == n]
        if not hits:
            缺.append(n)
        elif all(_允许未验证(c) for c in hits):
            continue          # 身份类/调用方显式选了未验证：产出即可，绿不绿由「未验证」分支照实写
        elif not any(c.get("绿") is True for c in hits):
            未绿.append(n)
    if 缺:
        checks.append(_条("所需证据缺失", False,
                          "必需判据没产出：%s（这条回执没带够证据，放行不了）"
                          % "、".join(_名(n) for n in 缺)))
    if 未绿:
        checks.append(_条("所需证据未绿", False,
                          "必需判据产出了但没给绿：%s（缺独立证据＝不放行）"
                          % "、".join(_名(n) for n in 未绿)))
    out["checks"] = checks
    bad = [c for c in checks if c.get("绿") is False]
    未 = [c for c in checks if c.get("绿") is None]
    out["未验证"] = [str(c.get("判据")) for c in 未]
    # 2026-12-05 fix-5（裁定 3）：未验证不许当放行。只有身份类（需侧车/声明）、只读的
    # 「命中项名字」、显式 --no-verify 的「事后验证」、dry 允许停在未验证；其余任何 None
    # 都按「缺独立证据」判红——正常动作的证据不足也要说出来，不许静默放行。
    # 2026-12-13（修 P1）：例外再加一条，且只有一条——check 自己声明了「允许未验证」
    # （_稳定条 在调用方显式选「缺证据=未验证」时写）。它不改变「不许静默放行」：
    # 级别仍是未验证、放行仍是 False，只是不把 ok 判红（三态约定见文件头 :38-47）。
    未禁 = [c for c in 未 if not _允许未验证(c)]
    if bad or 未禁:
        _红 = bad + 未禁
        return _出口(out, "红",
                    "；".join("%s（%s）" % (c.get("判据"), c.get("why")) for c in _红[:3]),
                    放行=False)
    elif 未:
        # 证据不足：不判红（正常动作不许被打红），也不许写成绿——级别=未验证，写清缺什么。
        return _出口(out, "未验证",
                    "未验证（证据不足，动作结果保持，不判红也不放行）：" + "；".join(
                        "%s（%s）" % (c.get("判据"), c.get("why")) for c in 未[:3]),
                    放行=False, 保持ok=True)
    else:
        return _出口(out, "绿")


def 折叠摘要(v):
    """2026-12-05 fix-5（复审 C1）：验收关的判决在 1500B 折叠里也要读得到。

    只压体积、不改判决：pass/gate_pass/级别/拒因/未验证/already_red 原样搬过去，
    每条 check 留「判据（前 36 字）+ 绿」；红/未验证的 why 留前 60 字（最多 4 条）。
    verdict 与 unverified_reason（review-3 m4）必须同层带出——只留 verdict 的话，
    折叠后「缺原值」与「只有身份缺」又变回一个词，读回执的人分不出来。
    折叠前后 级别 必须一字不差——这是「折叠不得改变判决」的落点。
    """
    if not isinstance(v, dict):
        return v
    out = {}
    for k in ("verb", "pass", "gate_pass", "级别", "verdict", "unverified_reason",
              "拒因", "未验证", "already_red",
              "判据文件时间", "checks_n"):
        if k in v:
            out[k] = v[k]
    cs = v.get("checks")
    if isinstance(cs, list):
        条 = [c for c in cs if isinstance(c, dict)]
        out["checks"] = [{"判据": str(c.get("判据") or "")[:36], "绿": c.get("绿")} for c in 条]
        out["checks_n"] = len(条)
        why = [{"判据": str(c.get("判据") or "")[:36], "why": str(c.get("why") or "")[:60]}
               for c in 条 if c.get("绿") is not True and c.get("why")]
        if why:
            out["why"] = why[:4]
    return out
