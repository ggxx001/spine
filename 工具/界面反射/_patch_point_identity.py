# -*- coding: utf-8 -*-
"""把 _py_point + _l0_validate 整块换成 validate_point 唯一实现（locate-point-identity-three）。"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
PATH = os.path.join(HERE, "目标.py")

NEW = '''# ==== 落点身份：唯一实现（2026-12-13 repair locate-point-identity-three）====
# 背景：「这个坐标下到底是哪个控件」原来写了三遍，判据宽严不同——
#   point_identity 只问 helper 的 point；_l0_validate 走 py→net→refind 三级链并带
#   +same-rect / +child 两级放宽。视觉回填用第一份、L0 缓存校验用第三份，
#   读回执看不出「identity 通过」是哪种强度。现在只有 validate_point 一份：
#   py     = python ControlFromPoint（Medium IL 1–3ms）
#   net    = helper ElementFromPoint（.NET；本机常被拒：「拒绝访问」）
#   refind = 按缓存条目的 hwnd+name 再精确 FindFirst 一次（只在 py/net 都答不上来时用）
# level='strict' 只认精确身份；'loose' 额外允许 +same-rect / +child（_l0_validate 原语义）。
# sources 只给薄包装用：point_identity 锁 ('net',)，_py_point 锁 ('py',)——保证
# 「原来只问 helper」的路径不会被 refind 兜底成「找到了」。
def _point_py_raw(x, y):
    """python 客户端的落点身份（ControlFromPoint）。它在 Medium IL 桌面会话里 1–3ms，
    但 Low IL 沙箱会抛 E_ACCESSDENIED——所以只当第一选择，失败就往下走。"""
    try:
        auto = getattr(_sem(), "auto", None)
        if auto is None:
            return None, "语义.py 没有 auto"
        c = auto.ControlFromPoint(int(x), int(y))
        if not c:
            return None, "ControlFromPoint 返回空"
        ct = ""
        try:
            ct = str(c.ControlType.ProgrammaticName or "").replace("ControlType.", "")
        except Exception:
            pass
        rc = None
        try:
            br = c.BoundingRectangle
            if br is not None and not br.isempty():
                rc = [int(br.left), int(br.top), int(br.width()), int(br.height())]
        except Exception:
            rc = None
        return {"uia_name": c.Name or "", "type": ct, "class": c.ClassName or "",
                "rect": rc, "pid": c.ProcessId}, None
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, str(e)[:80])


def _point_net_raw(x, y, timeout=4.0):
    """helper 的落点身份（.NET ElementFromPoint）。返回的节点带 pid 时一并带回来——
    旧代码在 net 这一档把 pid 丢了，等于同一份判据在两档宽严不同。"""
    j, err = _HELP.call("point --x %d --y %d" % (int(x), int(y)), timeout=timeout)
    if j is None:
        return None, err
    n = (j.get("nodes") or [None])[0]
    if not n:
        return None, "落点 (x=%d,y=%d) 上没有 UIA 元素" % (int(x), int(y))
    return {"uia_name": n.get("n"), "class": n.get("c"), "type": n.get("t"),
            "rect": n.get("r"), "pid": n.get("pid")}, None


def validate_point(x, y, want=None, level="strict", sources=None, receipt=None, net_timeout=4.0):
    """落点身份的唯一实现。返回 (ok, why, validator)——与旧 _l0_validate 同形。

    want:  缓存条目（_l0_put 写的 entry）或同形 dict。None = 只问「落点是谁」，不做身份比对。
    level: 'strict' 只认精确身份；'loose' 额外允许 +same-rect / +child 两级放宽。
    sources: None = py→net→refind 全链；('net',) / ('py',) = 只问那一层（薄包装用）。
    receipt: 可选 dict，就地写入 via(py|net|refind|none) 与 relax(none|same-rect|child)，
             回执据此把「identity 的强度」显示出来。
    net_timeout: helper point 等待上限（旧 _l0_validate 用 0.35s；point_identity 用默认 4s）。
    """
    x, y = int(x), int(y)
    lvl = "loose" if str(level).lower() == "loose" else "strict"
    srcs = tuple(sources) if sources else ("py", "net", "refind")
    box = receipt if isinstance(receipt, dict) else None
    label = {"py": "ControlFromPoint(py)", "net": "ControlFromPoint(net)", "refind": "refind"}

    def _mark(via, relax, node=None, why=None):
        if box is not None:
            box["via"] = via
            box["relax"] = relax
            box["node"] = node
            box["level"] = lvl
            if why is not None:
                box["why"] = why

    def compare(n, how):
        """一条落点节点 vs 缓存条目。返回 (ok, why, relax)；relax ∈ none/same-rect/child。"""
        r = n.get("rect") or n.get("r") or [0, 0, 0, 0]
        if r[2] <= 0 or r[3] <= 0:
            return False, "落点元素没有有效矩形 %s" % (r,), "none"
        if not (r[0] <= x <= r[0] + r[2] and r[1] <= y <= r[1] + r[3]):
            return False, "落点不在元素矩形 %s 内（落点元素 %r/%r/%r pid=%s）" \
                % (r, _short(n.get("uia_name"), 24), n.get("class"), n.get("type"), n.get("pid")), "none"
        nm, cl, ty = n.get("uia_name"), n.get("class"), n.get("type")
        ep, np_ = int(want.get("pid") or 0), int(n.get("pid") or 0)
        if ep and np_ and ep != np_:
            # 落点是别的进程的窗口：目标已被遮挡或挪走。这一条比名字比对更硬——
            # 名字可以重名，进程不会（2026-11-25 就是靠它发现「确定」按钮被一个
            # explorer.exe 崩溃对话框盖住，落点其实属于 explorer.exe）。
            return False, "落点属于另一个进程（pid %d，目标是 pid %d）——目标被遮挡或挪走" % (np_, ep), "none"

        def _nn(v):
            # UIA 名字常带装饰：落点回读可能是「/确定」而缓存是「确定」。
            return (v or "").strip().strip("/\\\\|·•-—_ ").strip()

        def _agree(a, b):
            # 点出来的元素常常读不到 class/type；一边为空就当「不知道」，不拿它判否。
            return (not a) or (not b) or a == b

        # Edit/Document 的 UIA Name 就是内容本身——只比 pid + 矩形 + class/type。
        _CONTENT_TYPES = ("EditControl", "DocumentControl")
        _content_ident = ty in _CONTENT_TYPES and (want.get("type") or "") in _CONTENT_TYPES
        name_ok = _content_ident or (_nn(nm) == _nn(want.get("name")))
        same = (name_ok and (_content_ident or _nn(nm) != "")
                and _agree(want.get("cls"), cl) and _agree(want.get("type"), ty))
        if same:
            if _content_ident:
                return (True, "落点身份一致（%s，名字是控件内容、不作比对，按 pid+矩形+类型认）"
                        % (ty or want.get("type")), "none")
            return True, "落点身份一致（%s/%s）" % (ty or want.get("type"), _short(nm, 30)), "none"
        if lvl != "loose":
            return False, "落点元素名字/类型变了（%r/%r ≠ 缓存 %r/%r；strict 不放宽）" \
                % (_short(nm, 20), ty, _short(want.get("name"), 20), want.get("type")), "none"
        # +same-rect：UIA 对 Edit/Document 的回读不稳定，pid 相同、矩形逐边差 ≤2px 就是同一个控件。
        cr = want.get("rect") or [0, 0, 0, 0]
        if (ep and np_ and ep == np_ and cr[2] > 0 and cr[3] > 0 and r[2] > 0 and r[3] > 0
                and abs(cr[0] - r[0]) <= 2 and abs(cr[1] - r[1]) <= 2
                and abs(cr[2] - r[2]) <= 2 and abs(cr[3] - r[3]) <= 2):
            return (True, "落点矩形与缓存完全一致（%s），名字变了但仍是同一个控件"
                    % _short(nm, 24), "same-rect")
        # +child：点在容器里的子元素上，子元素完整落在缓存矩形内且容器面积 ≥ 4 倍。
        if (cr[2] > 0 and cr[3] > 0
                and r[0] >= cr[0] and r[1] >= cr[1]
                and r[0] + r[2] <= cr[0] + cr[2] and r[1] + r[3] <= cr[1] + cr[3]
                and cr[2] * cr[3] >= 4 * (r[2] * r[3])):
            return (True, "落点命中容器内的子元素（%s/%s），容器仍在原位"
                    % (ty, _short(nm, 24)), "child")
        return False, "落点元素名字/类型变了（%r/%r ≠ 缓存 %r/%r）" \
            % (_short(nm, 20), ty, _short(want.get("name"), 20), want.get("type")), "none"

    err = None
    for via in srcs:
        node, e = None, None
        if via == "py":
            node, e = _point_py_raw(x, y)
        elif via == "net":
            node, e = _point_net_raw(x, y, timeout=net_timeout)
        elif via == "refind":
            if not (want and want.get("name") and want.get("hwnd")):
                continue
            j2, e = _HELP.call("find --hwnd %s --name %s" % (want["hwnd"], want["name"]), timeout=1.5)
            if j2:
                nodes = j2.get("nodes") or []
                if len(nodes) == 1:
                    nn = nodes[0]
                    node = {"uia_name": nn.get("n"), "class": nn.get("c"), "type": nn.get("t"),
                            "rect": nn.get("r"), "pid": nn.get("pid")}
                    e = None
                elif len(nodes) > 1:
                    _mark("refind", "none", None, "同名 %d 个" % len(nodes))
                    return False, "同名 %d 个，无法用 refind 定位到原控件" % len(nodes), "refind"
                else:
                    e = "refind 没找到同名控件"
            else:
                e = e or "refind 查询失败"
        else:
            continue
        if node is not None:
            if want is None:
                _mark(via, "none", node)
                nm = _short(node.get("uia_name"), 30) or node.get("class") or node.get("type") or "无名元素"
                return True, "落点身份：%s（%s）" % (nm, label[via]), label[via]
            ok, why, relax = compare(node, label[via])
            _mark(via, relax, node, why)
            if via == "refind":
                if ok:
                    return True, "精确 FindFirst 复核一致（%s）" % _short(node.get("uia_name"), 30), "refind"
                return False, why, "refind"
            return ok, why, label[via] + ("" if relax == "none" else "+" + relax)
        if e:
            err = e
    # 没有一层给出节点：py/net 都被拒、refind 也没找到。
    _mark("none", "none", None, err)
    if want is None:
        return False, "落点没有 UIA 身份：%s" % (err or "没有可用的落点查询"), "none"
    return False, "落点校验不可用：%s" % (err or "两种落点查询都被拒"), "none"


def _py_point(x, y):
    """python 客户端的落点身份（ControlFromPoint）——薄包装，转调 validate_point(sources=('py',))。
    保留函数名/签名/返回形状（node, err）：视觉回填、_测试_t7_b4 等旧调用点还在用。"""
    r = {}
    ok, why, _val = validate_point(x, y, None, "loose", sources=("py",), receipt=r)
    n = r.get("node")
    if not ok or not n:
        return None, (r.get("why") or why or "ControlFromPoint 返回空")
    n = dict(n)
    n["via"], n["relax"] = r.get("via") or "py", r.get("relax") or "none"
    return n, None


def _l0_validate(entry, center, receipt=None):
    """L0 缓存校验——薄包装，转调 validate_point(want=entry, level='loose')。
    与原实现同语义：py→net→refind 三级链 + same-rect/child 两级放宽 + pid 判据；
    返回 (ok, why, validator) 形状不变。receipt 非空时就地写入 via/relax。"""
    return validate_point(int(center[0]), int(center[1]), want=entry, level="loose",
                          net_timeout=0.35, receipt=receipt)
'''

start_marker = "def _py_point(x, y):"
end_marker = '    return False, "落点校验不可用：%s" % (err or "两种落点查询都被拒"), "none"'

with io.open(PATH, encoding="utf-8") as f:
    src = f.read()

i = src.find(start_marker)
j = src.find(end_marker)
if i < 0 or j < 0:
    raise SystemExit("marker not found i=%s j=%s" % (i, j))
j += len(end_marker)
old = src[i:j]
if "def _l0_validate" not in old or "def _py_point" not in old:
    raise SystemExit("unexpected splice window")
src = src[:i] + NEW + src[j:]

with io.open(PATH, "w", encoding="utf-8", newline="") as f:
    f.write(src)
print("spliced %d -> %d bytes" % (len(old), len(NEW)))
