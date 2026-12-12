# -*- coding: utf-8 -*-
"""100% 档一次性驱动：备份 → 改缩放 → 真跑矩阵 → finally 恢复 → 回读。

只做一件事：把 HKCU\Control Panel\Desktop\PerMonitorSettings\<当前屏> 的 DpiValue
从「跟随推荐值(-2)」改成 0(=100%)，等桌面真生效后跑 测试_兼容矩阵.py，然后**无条件**恢复。

用法: python _100档.py [--wait 8] [--n 10]
输出: 每步一行；末尾 JSON {applied, restored, before, after, matrix:{...}}
"""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
import winreg

HERE = os.path.dirname(os.path.abspath(__file__))
NODE = r"D:\嘎嘎大鱼\.superworker\nodes\db93038f-bae6-4b6e-9886-c4f12682e2e7"
TMP = os.path.join(NODE, "temp")
PY = sys.executable
KEY = r"Control Panel\Desktop\PerMonitorSettings"
TARGET_SUB = "BOE0B7D0_1C_07E6_F7_10DE_28E0_00000001_00000000_1105^D36A2FB907A91A22AB02864D907A0BF6"


def read_all():
    out = {}
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY, 0, winreg.KEY_READ) as k:
        i = 0
        while True:
            try:
                name = winreg.EnumKey(k, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(k, name, 0, winreg.KEY_READ) as sk:
                    val, _t = winreg.QueryValueEx(sk, "DpiValue")
                out[name] = int(val)
            except OSError:
                out[name] = None
    return out


def write_value(name, val):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, KEY + "\\" + name, 0, winreg.KEY_SET_VALUE) as sk:
        winreg.SetValueEx(sk, "DpiValue", 0, winreg.REG_DWORD, int(val) & 0xFFFFFFFF)


SPI_GET = 0x009E
SPI_SET = 0x009F


def spi_get():
    u = ctypes.WinDLL("user32", use_last_error=True)
    v = ctypes.c_int(-99)
    ok = u.SystemParametersInfoW(SPI_GET, 0, ctypes.byref(v), 0)
    return int(v.value) if ok else None


def spi_set(val):
    u = ctypes.WinDLL("user32", use_last_error=True)
    v = ctypes.c_int(int(val))
    ok = u.SystemParametersInfoW(SPI_SET, 0, ctypes.byref(v), 0)
    return bool(ok), ctypes.get_last_error()


def broadcast():
    """DPI override 是每人会话的状态，改注册表后要让桌面重读一次。"""
    r = ctypes.c_size_t()
    for msg, wp, lp in ((0x001A, 0, "UserPreferencesMask"), (0x001A, 0, "WindowMetrics"),
                        (0x007E, 0x00100000, None)):
        try:
            ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, msg, wp, lp, 0x0002, 3000,
                                                    ctypes.byref(r))
        except Exception:
            pass


def probe_dpi():
    """全新进程（自己做 PMv2 感知）读真实监视器 DPI —— 不能在自己进程里查，会读到旧值。"""
    code = ("import sys,json;sys.path.insert(0,r'%s');import 坐标;"
            "print(json.dumps({'mon':坐标.monitors(),'vs':list(坐标.virtual_screen())}))" % HERE)
    p = subprocess.run([PY, "-c", code], capture_output=True, timeout=60,
                       env=dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1"))
    txt = (p.stdout or b"").decode("utf-8", "replace").strip()
    for line in reversed(txt.splitlines()):
        if line.startswith("{"):
            return json.loads(line)
    return {"error": (p.stderr or b"").decode("utf-8", "replace")[-400:]}


def run_spi(a, res):
    """走 SPI_SETLOGICALDPIOVERRIDE：不注销、当场生效的那条老路（值 -4 = 跟随每屏默认）。"""
    old = spi_get()
    res["before"] = {"spi": old}
    print("[1] SPI_GETLOGICALDPIOVERRIDE 原值=%r（-4=跟随每屏默认）" % old, flush=True)
    if old is None:
        print("[!] 读不到 SPI 值，停手不动")
        return 1
    prev = probe_dpi()
    print("[2] 改前回读 scale=%s" % [m.get("scale") for m in prev.get("mon", [])], flush=True)

    def run_matrix(tag):
        env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
        p = subprocess.run([PY, os.path.join(HERE, "测试_兼容矩阵.py"), "--mode", "scale",
                            "--n", str(a.n), "--tag", tag], cwd=HERE, env=env,
                           capture_output=True, timeout=900)
        out = (p.stdout or b"").decode("utf-8", "replace")
        with open(os.path.join(TMP, "100pct_matrix.log"), "w", encoding="utf-8") as f:
            f.write(out + "\n--- stderr ---\n" + (p.stderr or b"").decode("utf-8", "replace"))
        print(out.strip().splitlines()[-1] if out.strip() else "（无输出）", flush=True)
        try:
            return json.loads(out.strip().splitlines()[-1])
        except Exception:
            return {"raw_tail": out[-600:]}

    try:
        ok, err = spi_set(0)
        print("[3] SPI_SET=0 → ok=%s err=%d" % (ok, err), flush=True)
        t0 = time.time()
        while time.time() - t0 < a.wait:
            time.sleep(1.0)
            cur = probe_dpi()
            scales = [m.get("scale") for m in cur.get("mon", [])]
            print("    等待生效 %.0fs: scale=%s" % (time.time() - t0, scales), flush=True)
            if scales and all(abs(s - 1.0) < 1e-6 for s in scales):
                res["applied"] = True
                break
        if res["applied"]:
            print("[4] 桌面已切 100%%，跑 10 靶点", flush=True)
            res["matrix"] = run_matrix("100")
    finally:
        try:
            back_ok, back_err = spi_set(old)
            print("[5] 恢复 SPI=%r → ok=%s err=%d" % (old, back_ok, back_err), flush=True)
        except Exception as e:
            print("[!!] 恢复 SPI 失败：%s —— 需要人工把值改回 %r" % (e, old), flush=True)
        back = None
        t0 = time.time()
        while time.time() - t0 < 12:
            time.sleep(1.0)
            back = probe_dpi()
            scales = [m.get("scale") for m in back.get("mon", [])]
            dpis = [m.get("dpi") for m in back.get("mon", [])]
            print("    恢复回读 %.0fs: scale=%s dpi=%s（SPI=%r）" %
                  (time.time() - t0, scales, dpis, spi_get()), flush=True)
            if scales and all(abs(s - 1.5) < 1e-6 for s in scales):
                res["restored"] = True
                res["readback"] = {"scale": scales, "dpi": dpis, "spi": spi_get()}
                break
        if res["restored"] is None:
            res["restored"] = False
            res["readback"] = {"last": back, "spi": spi_get()}
    m = res.get("matrix", {})
    # 2026-12-06 fix-2（m8）：pass 只表示「100% 档真的切过去并跑通了矩阵」。
    # 原来 applied=False（根本没切）也回 pass=true，产物会被下一步读成「100% 档通过」。
    # 那种情况是「干净跳过」，改写进 clean，SKIP 就是 SKIP。
    tail = {"via": "spi", "applied": res["applied"], "restored": res["restored"],
            "readback": res["readback"],
            "matrix": {k: m.get(k) for k in ("pass", "hits", "max_err", "out")},
            "pass": bool(res["applied"] and m.get("pass") and res["restored"] is True),
            "clean": bool((not res["applied"]) and res["restored"] is True)}
    with open(os.path.join(TMP, "100pct_result.json"), "w", encoding="utf-8") as f:
        json.dump({**res, "summary": tail}, f, ensure_ascii=False, indent=1)
    print(json.dumps(tail, ensure_ascii=False), flush=True)
    return 0 if (tail["pass"] or tail["clean"]) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--wait", type=float, default=8.0)
    ap.add_argument("--n", type=int, default=10)
    ap.add_argument("--via", default="reg", choices=["reg", "spi"])
    a = ap.parse_args()
    os.makedirs(TMP, exist_ok=True)
    res = {"before": None, "applied": False, "restored": None, "readback": None, "via": a.via}
    if a.via == "spi":
        return run_spi(a, res)
    before = read_all()
    res["before"] = before
    with open(os.path.join(TMP, "permonitor_backup.json"), "w", encoding="utf-8") as f:
        json.dump(before, f, ensure_ascii=False, indent=1)
    old = before.get(TARGET_SUB)
    print("[1] 备份 permonitor_backup.json；目标键原值 DpiValue=%r" % old, flush=True)
    if old is None:
        print("[!] 目标键不存在，停下不动")
        return 1
    prev = probe_dpi()
    print("[2] 改前回读 scale=%s dpi=%s" % (
        [m.get("scale") for m in prev.get("mon", [])],
        [m.get("dpi") for m in prev.get("mon", [])]), flush=True)
    try:
        write_value(TARGET_SUB, 0)
        broadcast()
        t0 = time.time()
        while time.time() - t0 < a.wait:
            time.sleep(1.0)
            cur = probe_dpi()
            scales = [m.get("scale") for m in cur.get("mon", [])]
            print("    等待生效 %.0fs: scale=%s" % (time.time() - t0, scales), flush=True)
            if scales and all(abs(s - 1.0) < 1e-6 for s in scales):
                res["applied"] = True
                break
        if not res["applied"]:
            print("[!] 改注册表 + 广播后桌面未切到 100%（DpiValue 需重新登录才生效），"
                  "按规矩停手，先恢复", flush=True)
        else:
            print("[3] 已生效：桌面 100%%，开始跑 10 靶点矩阵", flush=True)
            env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
            p = subprocess.run([PY, os.path.join(HERE, "测试_兼容矩阵.py"), "--mode", "scale",
                                "--n", str(a.n), "--tag", "100"], cwd=HERE, env=env,
                               capture_output=True, timeout=900)
            out = (p.stdout or b"").decode("utf-8", "replace")
            with open(os.path.join(TMP, "100pct_matrix.log"), "w", encoding="utf-8") as f:
                f.write(out + "\n--- stderr ---\n" + (p.stderr or b"").decode("utf-8", "replace"))
            print(out.strip().splitlines()[-1] if out.strip() else "（无输出）", flush=True)
            try:
                res["matrix"] = json.loads(out.strip().splitlines()[-1])
            except Exception:
                res["matrix"] = {"raw_tail": out[-600:]}
    finally:
        # 无条件恢复：不管上面走到哪，机器必须回到 150%
        try:
            write_value(TARGET_SUB, old if old is not None else 0xFFFFFFFE)
            broadcast()
        except Exception as e:
            print("[!!] 恢复写注册表失败：%s —— 需要人工把 DpiValue 改回 %r" % (e, old), flush=True)
        back = None
        t0 = time.time()
        while time.time() - t0 < 12:
            time.sleep(1.0)
            back = probe_dpi()
            scales = [m.get("scale") for m in back.get("mon", [])]
            dpis = [m.get("dpi") for m in back.get("mon", [])]
            print("    恢复回读 %.0fs: scale=%s dpi=%s" % (time.time() - t0, scales, dpis), flush=True)
            if scales and all(abs(s - 1.5) < 1e-6 for s in scales):
                res["restored"] = True
                res["readback"] = {"scale": scales, "dpi": dpis}
                break
        if res["restored"] is None:
            res["restored"] = False
            res["readback"] = {"last": back}
            print("[!!] 12 秒内没回读到 150%%，注册表已写回，需要她重新登录或人工确认", flush=True)
        res["after_registry"] = read_all()
    need = res["applied"] and res["restored"] is True and \
        (res.get("matrix", {}).get("pass") is True if res.get("applied") else True)
    tail = {"applied": res["applied"], "restored": res["restored"],
            "readback": res["readback"], "host_before": {"scale": [m.get("scale") for m in prev.get("mon", [])]},
            "matrix": {k: res.get("matrix", {}).get(k) for k in ("pass", "hits", "max_err", "out")},
            "pass": bool(need)}
    with open(os.path.join(TMP, "100pct_result.json"), "w", encoding="utf-8") as f:
        json.dump({**res, "summary": tail}, f, ensure_ascii=False, indent=1)
    print(json.dumps(tail, ensure_ascii=False), flush=True)
    return 0 if tail["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
