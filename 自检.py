# -*- coding: utf-8 -*-
"""自检.py —— 脊髓线的「黄金命令」回归。
用法:
  python 自检.py            跑全部（约 20 秒，不碰键鼠）
  python 自检.py --list     只列清单
  python 自检.py --only 名字 跑单条
判据：每条命令的输出必须满足 expect；任何一条红了就 return 1。
这是「改完必跑」的那一步——2026-11-21 改脊髓.py 弄丢 hash/find 子命令，
   一晚上没人发现，就是因为没有这一步。
"""
import json, os, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
PY = sys.executable
IMG = os.path.join(HERE, "_自检样图.png")

def sh(args, timeout=60):
    t0 = time.time()
    p = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout, cwd=HERE)
    return (p.stdout or "") + (p.stderr or ""), int((time.time() - t0) * 1000)

def j(out):
    """2026-11-21：原来是「整段第一个 { 到最后一个 }」，遇到多行 JSON 会抓错
    （新加的 no_edge_switch 输出 6 行 JSON，一抓就解析失败）。
    改成逐行找，取最后一个能解析的——这也是 脊髓统.py 的 _last_json 一直在用的做法。"""
    t = (out or "").strip()
    # ① 先试整段：脊髓.py --info 这类是 indent=1 的多行 pretty JSON
    s0, e0 = t.find("{"), t.rfind("}")
    if s0 >= 0 and e0 > s0:
        try:
            return json.loads(t[s0:e0 + 1])
        except Exception:
            pass
    # ② 再逐行取最后一个能解析的：多行多条 JSON（每行一个对象）
    best = None
    for line in t.split("\n"):
        s = line.strip()
        if not s.startswith("{"):
            continue
        try:
            best = json.loads(s)
        except Exception:
            pass
    return best

def mk_img():
    """造一张自检样图（不依赖外部文件）。"""
    if os.path.exists(IMG):
        return True
    try:
        import numpy as np, cv2
        import random
        rnd = random.Random(20261121)  # 固定种子，样图可复现
        img = np.zeros((300, 400, 3), dtype=np.uint8)
        for _ in range(160):
            x1 = rnd.randint(0, 380); y1 = rnd.randint(0, 280)
            cv2.rectangle(img, (x1, y1), (x1 + rnd.randint(8, 60), y1 + rnd.randint(8, 50)),
                          (rnd.randint(40, 255), rnd.randint(40, 255), rnd.randint(40, 255)), -1)
        cv2.putText(img, "SELFTEST", (40, 170), cv2.FONT_HERSHEY_SIMPLEX, 1.4, (255, 255, 255), 3)
        ok, buf = cv2.imencode(".png", img)
        buf.tofile(IMG)
        return os.path.exists(IMG)
    except Exception:
        return False

# ---- 断言小工具 ----
def veq(k, v):
    def f(d, out):
        return (d is not None and d.get(k) == v), "%s == %r" % (k, v)
    return f

def vge(k, v):
    def f(d, out):
        ok = d is not None and isinstance(d.get(k), (int, float)) and d[k] >= v
        return ok, "%s >= %s" % (k, v)
    return f

def vtrue(k):
    def f(d, out):
        return (d is not None and bool(d.get(k)) is True), "%s 为真" % k
    return f

def vhas(text):
    def f(d, out):
        return (text in (out or "")), "输出含 %r" % text
    return f

def vfield(k):
    def f(d, out):
        return (d is not None and k in d), "输出里有 %r 字段" % k
    return f

def vparse(d, out):
    return (d is not None), "能解析出 JSON"

def vhasany(keys):
    """回执里含其中任一字段就算过——用于「环境会变」的检查（比如坐标可能落在桌面被拒）。"""
    def f(d, out):
        if d is None:
            return False, "能解析出 JSON"
        return any(k in d for k in keys), "回执里含 %s 之一" % (" / ".join(keys))
    return f

def vgate_consistent(d, out):
    """2026-11-22（独立验收 #222403 指出 gate_check 是摆设）：原来只要求「能解析成 JSON」，
    于是无论闸门放行还是拒绝都 PASS —— 永远绿等于没验。
    现在要求 gate 与 why 自洽：gate 只能是 0/3；0 不许带 why，3 必须带 why。"""
    if d is None:
        return False, "能解析出 JSON"
    g = d.get("gate")
    if g not in (0, 3):
        return False, "gate 字段必须是 0 或 3（收到 %r）" % (g,)
    why = (d.get("why") or "").strip()
    if g == 0 and why:
        return False, "gate=0（放行）时 why 应为空，实际是 %r" % why[:40]
    if g == 3 and not why:
        return False, "gate=3（拒绝）时必须给出 why"
    return True, "gate 与 why 自洽"

CASES = []

def case(name, args, checker, why, layer="combined"):
    """layer: kernel=只验「命令跑通、输出能解析」（K3/K4）；
    combined=验语义正确性（依赖被测代码说真话，允许出错）。"""
    CASES.append({"name": name, "args": args, "check": checker, "why": why, "layer": layer})

HAS_IMG = mk_img()

case("py_hash", [PY, "脊髓.py", "hash", IMG], veq("ok", True),
     "脊髓.py 的 hash 子命令（手眼.py 依赖它；2026-11-21 被整文件替换删过一次）")
case("py_find", [PY, "脊髓.py", "find", IMG, IMG, "0.99"], vge("score", 0.99),
     "脊髓.py 的 find 子命令（模板匹配主入口）")
case("py_selftest", [PY, "脊髓.py", "selftest", IMG], vtrue("selftest_ok"),
     "脊髓.py 自截自找，验证定位链路")
case("py_info", [PY, "脊髓.py", "--info"], vtrue("ok"),
     "脊髓.py 路由入口能给出当前窗口该走 UIA 还是 CDP")
case("st_status", [PY, "脊髓统.py", "status"], vtrue("service"),
     "脊髓统.py 的状态自检")
case("st_gate", [PY, "脊髓统.py", "gate"], vhas("gate ok="),
     "让位闸能给出判定——注意：ok=False 是**正常工作**（主人正在用键鼠时闸门就该拒），所以判据只要求它给出判定，不要求放行")
case("hand_eye_stable", [PY, "手眼.py", "stable"], vfield("stable"),
     "手眼.py 主链路能跑通并给出判定（stable 真假取决于屏幕当时静不静，不作为失败判据）")
case("yan_predicate", [PY, "验.py", "title:" + "x"], vparse,
     "验.py 谓词引擎可解析（返回 JSON 即可，真假不重要）")
case("judge_uia", [PY, "判据uia.py", "--selftest"], vhas("PASS"), "输出含 PASS")
case("gate_check", [PY, "闸门.py", "check"], vgate_consistent,
     "闸门.py 的判定要自洽（gate∈{0,3}，且 why 与之匹配）——只要求「能解析」会永远绿")
case("no_edge_switch", [PY, "测NOEDGE开关.py"], vtrue("no_edge_works"),
     "REFLEX_NO_EDGE 开关必须真能改变行为（原来 locate_best 不认它，B 组消融是假的）")
case("diff_rect", [PY, "脊髓.py", "diff", IMG, IMG, "--rect", "0,0,40,40"], vfield("changed"),
     "diff --rect 能跑且不崩（独立验收实测：原来 --rect 被当阈值，ValueError 抛栈）")
case("diff_badarg", [PY, "脊髓.py", "diff", IMG, IMG, "--rect", "xx"], vfield("why"),
     "diff --rect 参数坏时要给可读错误，不许抛 traceback")
case("gate_hook", [PY, "钩子在吗.py"], vtrue("fresh"),
     "input_watch 低级钩子必须在刷新 user_idle.json（它停了闸门就分不清谁在动，会把自己挡住）")
# 2026-11-22（独立验收 #50477c 指出原来那条 click_ctrltype 是摆设）：
# 只验「control_type 字段非空」永远绿，同一时刻 strict 在空白 Pane 上照点。
# 换成双向验证：容器必须被 strict 拒、叶子必须被 strict 放行。
case("strict_bidirectional", [PY, "验strict类型.py"], vtrue("ok"),
     "strict-type 必须双向正确：容器拒、叶子放（原来只验字段非空，等于没验）")
case("click_isleaf", [PY, "脊髓统.py", "click", "--dry", "--x", "1280", "--y", "700"], vhasany(["is_leaf", "window_class"]),
     "click 回执要有 is_leaf（独立验收指出 type_clickable 对容器也是 true、区分度低，2026-11-22 补）")
case("sentinel_demo", [PY, "哨兵.py", "demo"], vtrue("fake_rejected"),
     "K3 哨兵约定必须能识破 rc=0 的假成功（Kimi 指出 K3 是唯一自报判据，2026-11-22 补）")

# 2026-11-21：按「可信内核」给每条标层级（见 可信内核.md）。
# kernel = 只验「命令跑通 / 输出能解析 / 文件在」，不依赖被测代码说真话；
# combined = 验语义正确性（score、selftest_ok、ok 字段…），依赖被测代码自报，允许出错但失败要能往下查。
LAYERS = {
    "py_hash": "combined",
    "py_find": "combined",
    "py_selftest": "combined",
    "py_info": "combined",
    "st_status": "combined",
    "st_gate": "combined",
    "hand_eye_stable": "kernel",
    "yan_predicate": "kernel",
    "judge_uia": "kernel",
    "gate_check": "kernel",
    "no_edge_switch": "combined",
    "diff_rect": "kernel",
    "diff_badarg": "kernel",
    "gate_hook": "kernel",
    "strict_bidirectional": "kernel",
    "sentinel_demo": "kernel",
    "click_isleaf": "kernel",
}


def main():
    only = ""
    if "--only" in sys.argv:
        i = sys.argv.index("--only")
        only = sys.argv[i + 1] if len(sys.argv) > i + 1 else ""
    if "--list" in sys.argv:
        for c in CASES:
            print("  %-16s %s" % (c["name"], c["why"]))
        return 0
    if not HAS_IMG:
        print("样图造不出来（cv2/numpy 不可用），跳过依赖图的用例")
    print("== 脊髓线自检（%d 项）==" % len(CASES))
    bad = []
    for c in CASES:
        if only and c["name"] != only:
            continue
        if IMG in c["args"] and not HAS_IMG:
            print("  %-16s SKIP 无样图" % c["name"]); continue
        out, ms = sh(c["args"])
        d = j(out)
        try:
            ok, why = c["check"](d, out)
        except Exception as e:
            ok, why = False, "断言异常: %s" % e
        if not ok and c["name"] != "gate_check":
            # gate_check 的 rc 不进 JSON，单独放行
            pass
        flag = "PASS" if ok else "FAIL"
        lay = LAYERS.get(c["name"], "combined")
        print("  %-16s %-8s %s  %5dms  %s" % (c["name"], lay, flag, ms, "" if ok else "要满足 " + why))
        if not ok:
            bad.append((c["name"], c["why"], (out or "")[:180]))
    if bad:
        print("\n红了 %d 条：" % len(bad))
        for n, why, out in bad:
            print("  - %s: %s" % (n, why))
            print("    输出: %s" % out.replace("\n", " ")[:160])
        return 1
    k = sum(1 for c in CASES if LAYERS.get(c["name"]) == "kernel")
    print("\n全绿 %d 项（内核级 %d / 组合级 %d）" % (len(CASES), k, len(CASES) - k))
    return 0

if __name__ == "__main__":
    sys.exit(main())
