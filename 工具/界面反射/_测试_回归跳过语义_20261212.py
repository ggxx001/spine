# -*- coding: utf-8 -*-
"""review-7 C2 自证：回归.py 判定语义「case 级 SKIP 不吞同档 PASS」的改前/改后矩阵。

为什么要单独一个档：`回归.py` 自己的判定是**跑子进程**拿 JSON 再判，光看源码推不出矩阵；
这里造 6 个只打印 JSON 的小脚本，分别喂给
  · 改前原件 `回归.py.bak-before-ocrfix8-20261212`
  · 改后的 `回归.py`
两边都是**真代码真跑**（不是复刻规则），把两次 status 并排打出来，和期望表逐行对。

期望（判决表，改后一列就是本轮口径）：
  全 PASS            PASS → PASS        没有跳过，当然不影响
  1 SKIP + N PASS    SKIP → PASS        ← 本轮修的就是这一行（13 PASS + 1 SKIP 被吞成 SKIP）
  全 SKIP            SKIP → SKIP        整档没有任何 case 被执行，才判 SKIP
  含 FAIL            FAIL → FAIL        fail>0 压过一切
  含 FAIL + SKIP     FAIL → FAIL        跳过不许盖掉红
  基准脚本 shape     SKIP → SKIP        没有 case 计数，证明不了跑过，仍判 SKIP
"""
import importlib.machinery
import importlib.util
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
OLD_FILE = os.path.join(HERE, "回归.py.bak-before-ocrfix8-20261212")
NEW_FILE = os.path.join(HERE, "回归.py")

FIXTURES = {
    # 文件名: (脚本源码, 期望改前, 期望改后, 说明)
    "f1_all_pass.py": (
        'import json\nprint(json.dumps({"pass": True, "pass_n": 5, "fail_n": 0}))\n',
        "PASS", "PASS", "全 PASS"),
    "f2_skip_plus_pass.py": (
        'import json\nprint(json.dumps({"pass": True, "pass_n": 4, "fail_n": 0,\n'
        '                  "skips": ["机器在忙：p95 采样跳过"], "skip_n": 1}))\n',
        "SKIP", "PASS", "1 SKIP + 4 PASS"),
    "f3_all_skip.py": (
        'import json\nprint(json.dumps({"pass": True, "pass_n": 0, "fail_n": 0,\n'
        '                  "skips": ["机器在忙", "没有已打开的文档"], "skip_n": 2}))\n',
        "SKIP", "SKIP", "全 SKIP（一条 case 都没跑）"),
    "f4_with_fail.py": (
        'import json, sys\nprint(json.dumps({"pass": False, "pass_n": 3, "fail_n": 2,\n'
        '                  "fails": [{"case": "判据1", "why": "没找到正例"},'
        ' {"case": "判据2", "why": "负例误命中"}]}))\nsys.exit(1)\n',
        "FAIL", "FAIL", "含 FAIL"),
    "f5_fail_plus_skip.py": (
        'import json, sys\nprint(json.dumps({"pass": False, "pass_n": 3, "fail_n": 1,\n'
        '                  "fails": ["判据1 没找到正例"], "skips": ["机器在忙"], "skip_n": 1}))\n'
        'sys.exit(1)\n',
        "FAIL", "FAIL", "含 FAIL + SKIP"),
    "f6_baseline_shape.py": (
        'import json\nprint(json.dumps({"pass": 1, "total": 1,\n'
        '                  "skip": "基准脚本：不给 --url/--inproc 就什么都不做"}))\n',
        "SKIP", "SKIP", "基准脚本 shape（无 case 计数）"),
}

ORDER = ["f1_all_pass.py", "f2_skip_plus_pass.py", "f3_all_skip.py",
         "f4_with_fail.py", "f5_fail_plus_skip.py", "f6_baseline_shape.py"]


def _load(name, path):
    if not os.path.exists(path):
        raise SystemExit("缺文件：%s" % path)
    # 备份件后缀不是 .py，spec_from_file_location 会返回 None —— 用 SourceFileLoader 显式给 loader。
    loader = importlib.machinery.SourceFileLoader(name, path)
    spec = importlib.util.spec_from_loader(name, loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


def main():
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    old = _load("回归_旧", OLD_FILE)
    new = _load("回归_新", NEW_FILE)
    tmp = tempfile.mkdtemp(prefix="regress_skip_")
    bad = []
    try:
        for fn in ORDER:
            src, _exp_old, _exp_new, _why = FIXTURES[fn]
            with open(os.path.join(tmp, fn), "w", encoding="utf-8", newline="\n") as f:
                f.write(src)
        print("%-24s %-6s %-6s %-6s %-6s %s" % ("用例", "改前", "改后", "期望前", "期望后", "结果"))
        for fn in ORDER:
            src, exp_old, exp_new, why = FIXTURES[fn]
            path = os.path.join(tmp, fn)
            st_old, _po, _to, note_old, _o = old.run_one(path)
            st_new, _pn, _tn, note_new, _o2 = new.run_one(path)
            good = (st_old == exp_old and st_new == exp_new)
            if not good:
                bad.append("%s 改前=%s(期望 %s)、改后=%s(期望 %s)"
                           % (fn, st_old, exp_old, st_new, exp_new))
            print("%-24s %-6s %-6s %-6s %-6s %s  — %s"
                  % (fn, st_old, st_new, exp_old, exp_new, "OK" if good else "不符", why))
            if st_new == "PASS" and note_new:
                print("    └ 改后 note：%s" % note_new)
        print("\n改后口径：case 级 SKIP 只记「少跑几条」，只有整档没有任何 case 被执行才判 SKIP；"
              "自报失败（fail>0 / fails 非空 / pass=false）永远压过跳过意图。")
        print("矩阵结果：%s（不符 %d 条 / 期望 %d 条；rc=%d）"
              % ("管用" if not bad else "不对", len(bad), len(ORDER), 0 if not bad else 1))
        if bad:
            for b in bad:
                print("  · 不符：%s" % b)
        return 0 if not bad else 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())

