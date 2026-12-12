# -*- coding: utf-8 -*-
"""diff 分区三例回归器（2026-12-01，任务 t2）

用法：
    python _测试_diff分区_20261201.py before
    python _测试_diff分区_20261201.py after

做三件事：
  1) 拉起 _测试_diff三例_tk.py（已开着就复用），读它写的控件屏幕坐标；
  2) 依次真点 A 近处 / B 远处 / C 菜单，把 click 回执原样存盘；
  3) 抽出 diff_bbox / diff_center / diff_distance / diff_far_from_target / diff_near_target /
     effect / effect_hint 打成一张表，存 _tmp/diff三例_<tag>.json，并截图存证。

判据（after 应满足）：
  A：旧版 bbox=[0,0,0,0] 却给 center 与 far=true；新版 bbox 仍为空但 center=None、far=false、near=true
  B：两版都 far=true（真远端变化）；新版 near=false，hint 不再命令「怀疑坐标偏了」
  C：两版 changes 都在窗口另一处；新版 far_kind 指认菜单弹层，hint 不提「坐标偏了」
"""
import json
import os
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
TMP = os.path.join(ROOT, "_tmp")
COORD = os.path.join(TMP, "_diff三例_坐标.json")
PY = sys.executable
APP = os.path.join(HERE, "_测试_diff三例_tk.py")


def _load_coords(timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with open(COORD, "r", encoding="utf-8") as f:
                d = json.load(f)
            if d.get("title"):
                return d
        except Exception:
            pass
        time.sleep(0.3)
    return None


def _launch_app():
    if _load_coords(0.1):
        return None
    p = subprocess.Popen([PY, APP], cwd=HERE)
    return p


def _click(x, y, extra=None, tries=3):
    for i in range(tries):
        cmd = [PY, os.path.join(HERE, "脊髓统.py"), "click", "--window", "差异三例",
               "--x", str(int(x)), "--y", str(int(y)), "--allow-now", "--owner", "spine-t2"]
        if extra:
            cmd += extra
        r = subprocess.run(cmd, cwd=HERE, capture_output=True)
        out = (r.stdout or b"").decode("utf-8", "replace").strip()
        try:
            d = json.loads(out.splitlines()[-1])
        except Exception:
            d = {"_raw": out[-600:], "_rc": r.returncode,
                 "_err": (r.stderr or b"").decode("utf-8", "replace")[-300:]}
        if d.get("code") != "owner_busy" or i == tries - 1:
            return d
        time.sleep(3)
    return d


def _pick(d):
    wd = d.get("window_diff") or {}
    return {"ok": d.get("ok"), "effect": d.get("effect"),
            "diff_bbox": wd.get("bbox"), "diff_center": d.get("diff_center"),
            "diff_distance": d.get("diff_distance"),
            "diff_far_from_target": d.get("diff_far_from_target"),
            "diff_near_target": d.get("diff_near_target"),
            "diff_far_kind": d.get("diff_far_kind"),
            "diff_near_center": d.get("diff_near_center"),
            "effect_hint": d.get("effect_hint"), "why": d.get("why"),
            "window_changed": d.get("window_changed"),
            "window_diff_skipped": d.get("window_diff_skipped")}


def _dead_x(cd):
    """窗口里的一块空白（用来关掉挂着的菜单）：取窗口左上 + (450, 300)。"""
    r = (cd or {}).get("root") or [0, 0]
    return int(r[0]) + 450


def _dead_y(cd):
    r = (cd or {}).get("root") or [0, 0]
    return int(r[1]) + 300


def _shot(tag, name):
    try:
        from PIL import ImageGrab
        im = ImageGrab.grab(all_screens=True)
        p = os.path.join(TMP, "diff三例_%s_%s.png" % (tag, name))
        im.save(p)
        return p
    except Exception:
        return None


def main():
    tag = (sys.argv[1] if len(sys.argv) > 1 else "run").strip()
    os.makedirs(TMP, exist_ok=True)
    try:
        os.remove(COORD)
    except Exception:
        pass
    app = _launch_app()
    cd = _load_coords()
    if not cd:
        print(json.dumps({"ok": False, "why": "测试窗没起来（没读到坐标文件 %s）" % COORD}, ensure_ascii=False))
        return 2
    time.sleep(0.6)
    res = {"tag": tag, "coords": cd, "shots": {}, "cases": {}}
    for name, label in (("near", "A 近处变"), ("far", "B 远处变"), ("menu", "C 菜单展开"),
                        ("menu_far", "D 弹远菜单")):
        x, y = cd[name]
        d = _click(x, y)
        res["cases"][name] = {"label": label, "click": [x, y], "receipt": d, "picked": _pick(d)}
        res["shots"][name] = _shot(tag, name)
        # 菜单类例子：post 是阻塞的，菜单不会自己收；在窗口空白处点一下把它关掉，
        # 否则下一例的整窗比较里还挂着上一个菜单（实测 D 的 bbox 跟 C 一模一样）
        if name in ("menu", "menu_far"):
            _click(_dead_x(cd), _dead_y(cd))
            time.sleep(1.2)
        time.sleep(0.5)
    outp = os.path.join(TMP, "diff三例_%s.json" % tag)
    with open(outp, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    # 表：一行一例
    for name in ("near", "far", "menu", "menu_far"):
        p = res["cases"][name]["picked"]
        print("[%s] %s at=%s ok=%s effect=%s bbox=%s center=%s dist=%s far=%s near=%s kind=%s" % (
            tag, name, res["cases"][name]["click"], p["ok"], p["effect"], p["diff_bbox"],
            p["diff_center"], p["diff_distance"], p["diff_far_from_target"],
            p["diff_near_target"], p["diff_far_kind"]))
        print("      hint=%s" % (str(p["effect_hint"])[:180]))
    print("saved:", outp)
    try:
        if app is not None:
            app.terminate()
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
