# -*- coding: utf-8 -*-
"""t7 / B4 取证：L0 缓存里的「空名字条目」读侧到底认不认、命中还续不续 TTL。

用法：python -X utf8 _测试_t7_b4_20261202.py
对拍：目标.py.bak-t7-20261202-0012（旧） vs 目标.py（新）。
每个用例各用一份临时缓存文件，绝不碰真的 目标缓存.json。

注意：`_l0_store()` 挂在 sys.modules['_spine_target_l0_v1'] 上，**两个模块副本共用一份**，
每个用例前必须整个清掉，否则上一轮把 entries/loaded 带过来。
"""
import ctypes
import importlib.machinery as M
import importlib.util as U
import io
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ctl = ctypes.windll.user32
KEEP = "_spine_target_l0_v1"


def load(path, name):
    L = M.SourceFileLoader(name, path)
    S = U.spec_from_loader(name, L)
    m = U.module_from_spec(S)
    L.exec_module(m)
    return m


def reset_store():
    sys.modules.pop(KEEP, None)


def find_notepad():
    out = []

    @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
    def _cb(h, _):
        buf = ctypes.create_unicode_buffer(300)
        ctl.GetWindowTextW(h, buf, 300)
        if ctl.IsWindowVisible(h) and "记事本" in buf.value:
            out.append({"hwnd": int(h), "title": buf.value})
        return True

    ctl.EnumWindows(_cb, 0)
    return out


def write_case(m, key, entry):
    fd, tmp = tempfile.mkstemp(suffix=".json", prefix="l0test_")
    os.close(fd)
    io.open(tmp, "w", encoding="utf-8").write(json.dumps(
        {"v": 1, "stat": {}, "entries": {key: entry}}, ensure_ascii=False))
    m.L0_FILE = tmp
    return tmp


def read_entries(tmp):
    try:
        return (json.load(io.open(tmp, encoding="utf-8")).get("entries") or {})
    except Exception:
        return {}


def main():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
    except Exception:
        ctl.SetProcessDPIAware()
    wins = find_notepad()
    if not wins:
        print(json.dumps({"ok": False, "err": "没有记事本窗口，先开一个"}, ensure_ascii=False))
        return 2
    win = wins[0]
    print("现场窗口:", win)

    res = {"win": win}
    for tag, path, mod in (("old", "目标.py.bak-t7-20261202-0012", "mb_b4_old"),
                           ("new", "目标.py", "mb_b4_new")):
        reset_store()
        m = load(os.path.join(HERE, path), mod)
        # 找一个真控件的真实矩形当缓存矩形（= 审查里那条「矩形是整块编辑区」的形状）
        rc = ctypes.wintypes.RECT() if hasattr(ctypes, "wintypes") else None
        import ctypes.wintypes as WT
        rc = WT.RECT()
        ctl.GetWindowRect(ctypes.c_void_p(win["hwnd"]), ctypes.byref(rc))
        wr = [rc.left, rc.top, max(1, rc.right - rc.left), max(1, rc.bottom - rc.top)]
        px, py = int(wr[0] + wr[2] * 0.5), int(wr[1] + wr[3] * 0.42)
        node, err = m._py_point(px, py)
        if not node:
            print(json.dumps({"ok": False, "err": "落点读不到控件：%r" % (err,)}, ensure_ascii=False))
            return 2
        r = node.get("rect") or node.get("r")
        cxy = [int(r[0] + r[2] / 2), int(r[1] + r[3] / 2)]
        pid = int(node.get("pid") or 0)
        base = {"rect": list(r), "center": cxy, "name": "", "cls": node.get("class") or "",
                "type": node.get("type") or "", "hwnd": win["hwnd"], "pid": pid,
                "source": "uia", "win": win["title"], "hits": 3}
        d = res.setdefault(tag, {})
        d["probe"] = {"pt": [px, py], "ctl": {"name": node.get("uia_name"), "cls": node.get("class"),
                                              "type": node.get("type"), "rect": list(r), "pid": pid}}

        # ① 空名字条目：旧版认不认、新版认不认
        reset_store()
        e1 = dict(base, ts=time.time() - 60)
        k1 = m._l0_key(win, "搜索", "", "", -1, False)
        tmp = write_case(m, k1, e1)
        why, deg = [], []
        hit = m.l0_lookup(win, "搜索", "", "", -1, False, why, deg)
        d["empty_name"] = {"hit": bool(hit), "why": why, "degraded": deg,
                           "entry_left": len(read_entries(tmp)),
                           "validator": (hit or {}).get("validator")}

        # ② 名字正常的一条：命中两次后 ts 会不会被刷新
        reset_store()
        e2 = dict(base, ts=time.time() - 100, name=str(node.get("uia_name") or ""))
        k2 = m._l0_key(win, e2["name"], "", "", -1, False)
        tmp2 = write_case(m, k2, e2)
        why2, deg2 = [], []
        h2 = m.l0_lookup(win, e2["name"], "", "", -1, False, why2, deg2)
        after = read_entries(tmp2).get(k2) or {}
        d["ttl"] = {"hit": bool(h2), "ts_delta_s": round(float(after.get("ts") or 0) - e2["ts"], 3),
                    "last_hit": bool(after.get("last_hit")), "why": why2,
                    "validator": (h2 or {}).get("validator")}
        for t in (tmp, tmp2):
            try:
                os.unlink(t)
            except Exception:
                pass
    reset_store()

    o, n = res["old"], res["new"]
    res["verdict"] = {
        "①空名条目·旧版被采信": o["empty_name"]["hit"] is True,
        "①空名条目·新版被拒": n["empty_name"]["hit"] is False,
        "②新版丢掉该条": n["empty_name"]["entry_left"] == 0,
        "③旧版命中续 TTL": abs(o["ttl"]["ts_delta_s"]) > 1,
        "④新版命中不续 TTL": abs(n["ttl"]["ts_delta_s"]) < 0.01,
        "⑤新版写 last_hit": n["ttl"]["last_hit"] is True,
    }
    print(json.dumps(res, ensure_ascii=False, indent=1))
    print("ALL_PASS" if all(res["verdict"].values()) else "HAS_FAIL:" + ",".join(
        k for k, v in res["verdict"].items() if not v))
    return 0


if __name__ == "__main__":
    sys.exit(main())
