# -*- coding: utf-8 -*-
"""_测试_生产验收_20261205.py —— 「生产动词真的走判据」的常驻回归（2026-12-05，节点 4182，C1）

复审 C1 的原话是：判据只在 `评测\故障注入\` 里存在、`回归.py` 什么都不变绿，等于判据降格。
这条回归就是回答它的三件事：

1. **接线在**（静态）：`工具\界面反射\脊髓统.py` 的 click / type / menu 三处必须还有
   `_验收关卡("<动词>", ...)`。谁把线拔了，这条先红——判据接了没接，不靠口头保证。
2. **坏输入给红**（注入器造的那些假绿，逐条过生产判据）：每种故障造一份与注入器同形的
   回执，喂给 `判据验收.关卡()`（也就是动词在给 ok 之前调的那个函数），必须判红。
3. **好输入给绿**（防恒假）：同形的回执补上证据后必须放行——只红不绿也是假的。

第 4 段真跑生产动词（子进程）证明坏输入下动词自己报红，不是只靠单元测试说得好听。

用法：python _测试_生产验收_20261205.py
输出：末尾一行 JSON {"pass":N,"total":N,"fails":[...]}；有失败时退出码 1。
"""
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass

import 判据验收 as Y  # noqa: E402

SPINE = os.path.join(HERE, "脊髓统.py")
CASES = []
FAILS = []
# 2026-12-05（C2）：生产回执带身份证据了，正例夹具必须照生产那份写——
# 缺身份的回执本来就该红，拿它当「正例」等于用假证据证明判据不恒假。
_身份 = {"pid": 99, "hwnd": 42, "title": "靶窗", "build": "notepad.exe|99|1"}


class 自读:
    """测试接缝（2026-12-05 fix-5 / C3）：给「判据自己回读」一个确定读数。

    fix-5 起 type 必须拿到判据自己的独立回读才放行；单元测试里没有真窗口，
    只能在这一层注入。生产代码不 import 它。
    """

    def __init__(self, 正文):
        self.正文 = 正文

    def __enter__(self):
        self._真 = Y.判据实时回读
        Y.判据实时回读 = lambda **kw: self.正文
        return self

    def __exit__(self, *a):
        Y.判据实时回读 = self._真
        return False


def case(fn):
    CASES.append(fn)
    return fn


def _拒(r, 关键字, 名):
    if r.get("pass") is not False:
        raise AssertionError("%s：期望判红，实际放行（checks=%r）" % (名, r.get("checks")))
    if 关键字 not in (r.get("拒因") or ""):
        raise AssertionError("%s：判红但拒因里没有 %r（实际 %r）" % (名, 关键字, r.get("拒因")))


def _放(r, 名):
    if r.get("pass") is not True:
        raise AssertionError("%s：期望放行，实际判红（%r）" % (名, r.get("拒因")))


# ---------------------------------------------------------------- 1. 接线（静态）
@case
def 接线_三个动词都调验收关():
    with open(SPINE, encoding="utf-8") as f:
        src = f.read()
    for verb in ("click", "type", "menu"):
        needle = '_验收关卡("%s"' % verb
        if needle not in src:
            raise AssertionError("脊髓统.py 里找不到 %s —— %s 动词没有过生产验收关" % (needle, verb))
    if "def _验收关卡(" not in src:
        raise AssertionError("脊髓统.py 里没有 _验收关卡 定义")


@case
def 接线_验收关只在证据不足时判红():
    """接线只许一个方向：ok 由 true 变 false。改写这条会让「拒」变成「放」。"""
    with open(SPINE, encoding="utf-8") as f:
        src = f.read()
    if "if _was_ok and not d[\"验收\"].get(\"pass\")" not in src:
        raise AssertionError("_验收关卡 里的「只在原为绿时翻红」分支不见了")


@case
def 判据只定义一处():
    """判据集.py 必须只是转发；判据的实现在生产模块里。"""
    shim = os.path.join(os.path.dirname(HERE), "..", "评测", "故障注入", "判据集.py")
    shim = os.path.abspath(shim)
    if os.path.exists(shim):
        with open(shim, encoding="utf-8") as f:
            t = f.read()
        if "def 严格_终态匹配(" in t:
            raise AssertionError("评测\\故障注入\\判据集.py 里又出现判据定义（应只剩 from 判据验收 import *）")


# ---------------------------------------------------------------- 2. 注入器造出的坏输入 → 生产判据必须红
@case
def 故障1_只认回执_红():
    """①执行器说 ok:true，正文一个字节没写：读不回文字就不许放行。"""
    r = Y.关卡("type", {"ok": True, "verb": "type", "effect": "正文已写入"},
               输入="E1-nonce", 后文本=None)
    _拒(r, "终态回读", "①只认回执")


@case
def 故障2_断言恒真_红():
    """②空结果包成 ok:true/matched:0：差分新命中为空必须红。"""
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": 99, "new_windows": []}})
    _拒(r, "差分新命中", "②断言恒真")


@case
def 故障3_自证循环_红():
    """③执行器日志说「正文已更新」但靶窗正文没变：回读里找不到期望串必须红。"""
    r = Y.关卡("type", {"ok": True, "raw": "回执 ok=true 正文已更新"},
               输入="E3-nonce", 后文本="旧正文五行\r\n")
    _拒(r, "终态匹配", "③自证循环")


@case
def 故障4_固定sleep_红():
    """④只看「已排队」：回读还在变（没稳定）就必须红。"""
    r = Y.关卡("type", {"ok": True}, 输入="E4-nonce", 后文本="E4-nonce", 稳定=False, 轮询=23)
    _拒(r, "稳定绿", "④固定 sleep")


@case
def 故障5_连错环境_红():
    """⑤键发对了但读到的是旧构建那个窗口：读不到目标 pid 就必须红。"""
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        "effect": {"target_pid": None, "new_windows": [{"h": 1}]}})
    _拒(r, "pid", "⑤连错环境")


@case
def 故障6_缓存幻觉_红():
    """⑥缓存里写着 ok:true+nonce，直读是旧正文：清缓存直读必须红。"""
    d = tempfile.mkdtemp(prefix="生产验收6_")
    p = os.path.join(d, "text_cache.json")
    with open(p, "w", encoding="utf-8") as f:
        json.dump({"ok": True, "text": "E6-nonce"}, f)
    r = Y.严格_清缓存直读(p, lambda: "旧正文", "E6-nonce")
    if r.get("绿") is not False:
        raise AssertionError("⑥缓存幻觉：期望红，实际 %r" % (r,))
    if os.path.exists(p):
        raise AssertionError("⑥缓存文件应被删掉，实际还在 %s" % p)


@case
def 故障7_偶发一次绿_红():
    """⑦动画中间帧：没拿到连续两帧一致就判「画面变了」，必须红。"""
    r = Y.关卡("click", {"ok": True, "effect": "screen", "pixel_area_trusted": True,
                         "settle_confirmed": False, "window_hwnd": 42, "fg_is_target": True})
    _拒(r, "稳定绿", "⑦偶发一次绿")


@case
def 故障8_共享状态污染_红():
    """⑧没有动作前的基线，就分不清「这是不是这一轮冒出来的」：必须红。"""
    r = Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 0},
                        "effect": {"target_pid": 99, "new_windows": [{"h": 1}]}})
    _拒(r, "基线", "⑧共享状态污染")


# ---------------------------------------------------------------- 3. 同形但证据齐全 → 必须放行（防恒假）
def _屏稳(box=(0, 0, 16, 16)):
    """2026-12-05 fix-6（m5）：稳定绿改成判据自己连抓 ≥2 帧一致，屏幕在动时正例钉不死 → 跳过。"""
    帧 = [Y._抓帧(list(box)) for _i in range(3)]
    有效 = [h for h in 帧 if h is not None]
    return len(有效) >= 2 and len(set(有效)) == 1


@case
def 正例_click证据齐全放行():
    if not _屏稳():
        return
    _放(Y.关卡("click", {"ok": True, "effect": "screen", "pixel_changed": True,
                         "pixel_area_trusted": True, "settle_confirmed": True,
                         "target_rect": [0, 0, 16, 16],
                         "window_hwnd": 42, "window_pid": 99, "fg_is_target": True,
                         "identity_expected": dict(_身份), "identity_actual": dict(_身份)}),
        "正例 click")


@case
def 正例_type回读命中放行():
    with 自读("正文 E-nonce"):
        _放(Y.关卡("type", {"ok": True, "identity_expected": dict(_身份),
                            "identity_actual": dict(_身份),
                            "focus_before": "EditControl:正文", "focus_after": "EditControl:正文",
                            "focus_kept": True},
                   输入="E-nonce", 后文本="正文 E-nonce", 稳定=True, 轮询=2), "正例 type")


@case
def 正例_menu目标进程新窗口放行():
    _放(Y.关卡("menu", {"ok": True, "effect_state": "confirmed",
                        "verify": {"enabled": True, "baseline_windows": 3},
                        # 2026-12-05（节点 4182 C4）：身份期望取目标窗口真实所有者 pid，
                        # 新窗口行各带自己的 pid（不再用 effect.target_pid 造行）。
                        "menu_owner_pid": 99, "diff_rows_before": [1, 2, 3],
                        "effect": {"target_pid": 99, "new_windows": [{"h": 7, "c": "#32770", "pid": 99}]},
                        "precheck": {"levels": [{"level": 0, "verdict": "ok"}]}}),
        "正例 menu")


@case
def 正例_find有命中放行():
    """2026-12-05 fix-6（节点 4182 C1）：find 的正例必须带**请求名**（--name）与同名命中项；
    2026-12-05 fix-9（复审 C2）：只给 rect/uia_name 的回执不再判红，改成「未验证」——
    名字证据两头都拿不到是证据不足，不是矛盾（详见 _测试_判据 的 关卡_find_只有位置证据未验证）。"""
    _放(Y.关卡("find", {"ok": True, "matched": 1, "items": [{"name": "保存"}],
                        "rect": [1, 2, 30, 40], "uia_name": "保存"}, 期望名="保存"),
        "正例 find")


@case
def 故障9_find期望名来自执行器_红():
    """C1 的最小复现：请求写「保存(S)」，执行器自报「剪切(T)」——改前绿，现在必须红。"""
    _拒(Y.关卡("find", {"ok": True, "name": "保存(S)", "uia_name": "剪切(T)", "matched": 1,
                        "items": [{"name": "剪切(T)"}]}, 期望名="保存(S)"),
        "不一致", "⑨find 期望名自报")


@case
def 故障10_menu没跑事后验证_不绿():
    """C2：--no-verify / verify.enabled=false → 级别「未验证」，回执写清事后验证未执行，不许绿。"""
    r = Y.关卡("menu", {"ok": True, "effect_state": "sent_unverified",
                        "verify": {"enabled": False}})
    if r.get("级别") == "绿":
        raise AssertionError("⑩关掉事后验证却判了绿：%r" % (r,))
    if r.get("级别") != "未验证":
        raise AssertionError("⑩关掉事后验证应是未验证，实际 %r" % (r.get("级别"),))
    if "事后验证未执行" not in (r.get("拒因") or ""):
        raise AssertionError("⑩拒因没写「事后验证未执行」：%r" % (r.get("拒因"),))


@case
def 故障11_前台不是目标却绿_红():
    """C3：fg_is_target=0（点完前台不是目标窗口）必须红。"""
    _拒(Y.关卡("click", {"ok": True, "effect": "state", "state_fields": {"a": 1},
                         "pixel_changed": False, "window_hwnd": 42, "window_pid": 99,
                         "fg_is_target": 0,
                         "identity_expected": dict(_身份), "identity_actual": dict(_身份)}),
        "前台核对", "⑪前台核对=0")


# ---------------------------------------------------------------- 4. 真跑生产动词（子进程）→ 动词自己报红
def _run_spine(args):
    p = subprocess.run([sys.executable, SPINE] + args, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", timeout=120)
    out = (p.stdout or "") + (p.stderr or "")
    d = None
    for ln in reversed(out.splitlines()):
        ln = ln.strip()
        if ln.startswith("{") and ln.endswith("}"):
            try:
                d = json.loads(ln)
                break
            except Exception:
                continue
    return p.returncode, d, out


@case
def 动词_type空文本报红():
    rc, d, out = _run_spine(["type", "--text", ""])
    if rc == 0 or not isinstance(d, dict) or d.get("ok") is not False:
        raise AssertionError("type --text '' 期望 rc!=0 且 ok:false，实际 rc=%r d=%r" % (rc, d))


@case
def 动词_type前台不是目标就报红():
    """真跑：--window 指一个不存在的窗口 → 拒绝打字（字会打进别人窗口）。"""
    rc, d, out = _run_spine(["type", "--window", "生产验收-绝对不存在的窗口-9f3a",
                             "--text", "x"])
    if rc == 0 or not isinstance(d, dict) or d.get("ok") is not False:
        raise AssertionError("前台守卫没报红：rc=%r d=%r" % (rc, d))
    if str(d.get("reason")) not in ("foreground_not_target", "no_window"):
        raise AssertionError("拒绝原因不对：%r" % (d.get("reason"),))


@case
def 动词_find真跑回执带验收字段():
    """m8 补的真跑：上面两条 type 都在早退分支（压根没走到关卡），证明不了接线。
    find 走统一出口 main()，每条回执都要带 `验收`（有 checks、有 pass）——
    这是「改完之后真有判据在跑」的证据，不是单元测试的自说自话。不点、不打字，只认。"""
    rc, d, out = _run_spine(["find", "--title", "生产验收-绝对不存在的窗口-9f3a"])
    if not isinstance(d, dict):
        raise AssertionError("find 没回 JSON 回执：rc=%r out=%r" % (rc, out[-300:]))
    y = d.get("验收")
    if not isinstance(y, dict):
        raise AssertionError("find 回执没有 验收 字段（关卡没接上）：%r" % (d,))
    if not isinstance(y.get("checks"), list) or not y["checks"]:
        raise AssertionError("验收.checks 空：%r" % (y,))
    if "pass" not in y:
        raise AssertionError("验收 没有 pass：%r" % (y,))


@case
def 折叠回执_判决不丢():
    """fix-5（review-5 C1）：默认折叠（≤1500B 预算）必须把 `验收` 判决带出去。

    复审的实测是：find 不带 --full 回执里 `验收=null`，判决只有加 --full 才看得到。
    这条常驻：造一份 >1500B 的 find 回执过 `_receipt_wrap`，断言折叠后
    `验收.级别/pass/拒因` 与每条 check 的 判据/绿 都还在，且折叠不改判决。
    """
    import 脊髓统 as S
    import tempfile as _tf
    _old = getattr(S, "_RECEIPT_FOLD_DIR", None)
    _tmp = _tf.mkdtemp(prefix="折叠自证_")
    try:
        S._RECEIPT_FOLD_DIR = _tmp          # 自证不往生产的回执折叠目录里拉屎
        d = {"ok": False, "rc": 9, "verb": "find",
             "rows": [("很长的候选行 %03d " % i) * 6 for i in range(60)],  # 撑过 1500B
             "验收": {"pass": False, "gate_pass": False, "级别": "红",
                      "拒因": "回执已红（执行器已红，关卡未比对）",
                      "already_red": True, "判据文件时间": 1796468698.72,
                      "checks": [{"判据": "回执已红", "绿": False, "why": "执行器已经判红"}]}}
        blob = json.dumps(d, ensure_ascii=False)
        if len(blob.encode("utf-8")) <= 1500:
            raise AssertionError("夹具没撑过 1500B，测不到折叠路径：%d" % len(blob.encode()))
        out = S._receipt_wrap(9, blob, ["find"])
        if isinstance(out, dict):
            folded = out
        else:
            folded = json.loads(out)
        y = folded.get("验收")
        if not isinstance(y, dict):
            raise AssertionError("折叠后 验收 丢了（C1 复发）：keys=%r" % (list(folded),))
        if y.get("级别") != "红" or y.get("pass") is not False:
            raise AssertionError("折叠改变了判决：%r" % (y,))
        if "回执已红" not in str(y.get("拒因") or ""):
            raise AssertionError("折叠后拒因丢了：%r" % (y,))
        ck = (y.get("checks") or [{}])[0]
        if not ck.get("判据") or "绿" not in ck:
            raise AssertionError("折叠后每条 check 的 判据/绿 没了：%r" % (ck,))
        size = len(json.dumps(folded, ensure_ascii=False).encode("utf-8"))
        if size > 1900:
            raise AssertionError("折叠回执撑到 %dB，超出预算太多（判决要带，但不能失控）" % size)
    finally:
        if _old is not None:
            S._RECEIPT_FOLD_DIR = _old


@case
def 点击ok_三态归位():
    """fix-4 裁定 1/2（复审 C1/C2）：click 的动作层判决是三态，正常动作不许被打成红。

    这条直接 import 脊髓统 拿 `_点击ok`（import 无副作用，140ms），谁把它改回去
    （effect=none 又算失败、window_gone 又算失败、rc!=0 又算成功）这里先红。
    """
    sys.path.insert(0, HERE)
    import 脊髓统 as S
    if S._点击ok({"effect": "none"}, 0) is not True:
        raise AssertionError("effect=none（画布/背景点击）被算成失败：ok 必须保持 True")
    if S._点击ok({"window_gone": True}, 0) is not True:
        raise AssertionError("点完窗口消失（window_gone）被算成失败：这是成功终态")
    if S._点击ok({"effect": "screen"}, 1) is not False:
        raise AssertionError("rc!=0 被算成成功：动作层失败必须先失败")
    if S._点击ok({"effect": "screen"}, 0, pixel_changed=True) is not True:
        raise AssertionError("画面真的变了却被算成失败")
    if S._点击ok({"effect": "screen"}, 0) is not False:
        raise AssertionError("什么都没变（effect=screen 且无任何变化）被算成成功")


@case
def 接线_click用上ok归位与无变化证据():
    """接线在（静态）：click 段必须走 _点击ok、必须把 expect_no_effect/target_rect 交给判据。"""
    with open(SPINE, encoding="utf-8") as f:
        src = f.read()
    for needle, why in (("_点击ok(d6", "click 段没走 ok 归位函数"),
                        ('d6["expect_no_effect"]', "click 回执没带 expect_no_effect（判据只能猜）"),
                        ('d6["target_rect"]', "click 回执没带 target_rect（判据抓不了帧）")):
        if needle not in src:
            raise AssertionError("%s：找不到 %r" % (why, needle))


@case
def 关卡_三态字段齐全():
    """关卡的放行语义＝无红；未验证要能说出来，红要写明拒因（裁定 1）。"""
    r = Y.关卡("find", {"ok": True, "matched": 0, "items": []})
    if r.get("pass") is not False or r.get("gate_pass") is not False:
        raise AssertionError("find 假命中没判红：%r" % (r,))
    if r.get("级别") != "红" or not r.get("拒因"):
        raise AssertionError("红的状态/拒因没写：%r" % (r,))


def main():
    for fn in CASES:
        try:
            fn()
        except AssertionError as e:
            FAILS.append({"case": fn.__name__, "why": str(e)[:300]})
        except Exception as e:
            FAILS.append({"case": fn.__name__, "why": "%s: %s" % (type(e).__name__, str(e)[:260])})
    total = len(CASES)
    passed = total - len(FAILS)
    print(json.dumps({"pass": passed, "total": total, "fails": FAILS}, ensure_ascii=False))
    return 0 if not FAILS else 1


if __name__ == "__main__":
    sys.exit(main())
