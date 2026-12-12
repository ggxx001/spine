# 收尾清扫.py —— 脊髓卫生的定时/手动入口（t18，2026-11-24）
#
# 用途：把「不用的窗口和后台进程」随时收掉。只清我们自己起的（launched.jsonl 里有记录），
# 白名单/前台/系统进程/被复用的 pid 一律跳过；先 WM_CLOSE，3 秒不退才 Stop-Process。
#
# 用法：
#   python 收尾清扫.py                 # 完整清扫：无标题窗口 + 闲置 >10 分钟的自动化 pid
#   python 收尾清扫.py --dry --json    # 只看会关谁，不动手
#   python 收尾清扫.py --all           # 把 launched.jsonl 里所有还活着的都关（实验收尾用）
#   python 收尾清扫.py --light         # 轻量：只发 WM_CLOSE，不等不退（<200ms）
# 定时（每小时，Windows 计划任务示例）：
#   schtasks /Create /TN "脊髓收尾清扫" /SC HOURLY /TR "pythonw D:\嘎嘎大鱼\工具\界面反射\收尾清扫.py" /F
#
# 输出：关 N 个、释放 X MB、跳过 M 个（他人/前台）；写 维护日志\收尾清扫.log 与 训练\ui-detect\卫生统计.jsonl
import os
import sys
import json
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import 卫生  # noqa: E402


def collect(idle_min=10.0, all_=False):
    """返回 (待关列表[(row,why)], 跳过列表[(row,why)])。"""
    rows = 卫生._entries()
    fg = 卫生.foreground_pid()
    todo, skip = [], []
    now = time.time()
    for row in rows:
        pid = int(row["pid"])
        why = 卫生._skip_reason(pid, row, fg)
        if why:
            if why != "已退出":
                skip.append((row, why))
            continue
        if 卫生.run_record(row) is None:
            skip.append((row, "无 run 快照（旧记录，保守不关）"))
            continue
        if 卫生.run_active(row):
            skip.append((row, "所属弧 30 分钟内还在跑（未收尾）"))
            continue
        wins = 卫生.windows_of(pid)
        untitled = [h for h, t in wins if not t.strip()]
        age_min = (now - float(row.get("epoch") or now)) / 60.0
        if all_:
            todo.append((row, "全部清扫"))
        elif untitled:
            todo.append((row, "无标题窗口"))
        elif age_min >= idle_min:
            todo.append((row, "闲置 %.0f 分钟" % age_min))
    return todo, skip


def sweep(all_=False, dry=False, light=False, idle_min=10.0, wait=3.0):
    t0 = time.time()
    if light:
        todo, skip = collect(idle_min, all_=True)
        closed = 0
        for row, _why in todo:
            pid = int(row["pid"])
            for hwnd, _t in 卫生.windows_of(pid):
                卫生.close_hwnd(hwnd)
            closed += 1
        res = {"closed": closed, "freed_mb": 0.0, "skipped": len(skip), "ms": int((time.time() - t0) * 1000),
               "mode": "light"}
        if not dry and (closed or skip):
            卫生.stats_append("sweep_light", res)
        卫生.log_append("轻量清扫：关 %d 个、跳过 %d 个（%dms）" % (closed, len(skip), res["ms"]))
        return res

    todo, skip = collect(idle_min, all_)
    closed, freed, details = 0, 0.0, []
    for row, why in todo:
        pid = int(row["pid"])
        ok, mb, how = 卫生._close_one(pid, dry=dry, wait=wait)
        if ok:
            closed += 1
            freed += mb
            details.append({"pid": pid, "exe": row.get("exe", ""), "why": why, "how": how, "mb": mb})
        else:
            skip.append((row, "关不掉"))
    residual = []
    for row in 卫生._entries():
        pid = int(row["pid"])
        if 卫生.alive(pid):
            residual.append((pid, 卫生.ws_mb(pid)))
    hit, total_mb, lines = 卫生.threshold_report(residual)
    res = {"closed": closed, "freed_mb": round(freed, 1), "skipped": len(skip),
           "ms": int((time.time() - t0) * 1000), "mode": "all" if all_ else "full",
           "residual": len(residual), "residual_mb": total_mb, "threshold": hit,
           "details": details,
           "skipped_details": [{"pid": int(r["pid"]), "exe": r.get("exe", ""), "why": w} for r, w in skip][:20]}
    if not dry:
        卫生.stats_append("sweep", res, {"residual": len(residual), "residual_mb": total_mb,
                                        "threshold": hit})
        卫生.log_append("清扫：关 %d 个、释放 %.1f MB、跳过 %d 个（他人/前台）｜残留 %d 个 / %.1f MB%s"
                        % (closed, freed, len(skip), len(residual), total_mb, "  [THRESHOLD]" if hit else ""))
        if hit:
            卫生.log_append("[THRESHOLD] " + " ｜ ".join(x.strip() for x in lines[1:8]))
    return res


def main(argv):
    as_json = "--json" in argv
    dry = "--dry" in argv
    light = "--light" in argv
    all_ = "--all" in argv
    idle_min = 10.0
    wait = 3.0
    for i, a in enumerate(argv):
        if a == "--idle-min" and i + 1 < len(argv):
            idle_min = float(argv[i + 1])
        if a == "--wait" and i + 1 < len(argv):
            wait = float(argv[i + 1])
    res = sweep(all_=all_, dry=dry, light=light, idle_min=idle_min, wait=wait)
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=1))
    else:
        print("关 %d 个、释放 %.1f MB、跳过 %d 个（他人/前台）｜%dms%s"
              % (res["closed"], res["freed_mb"], res["skipped"], res["ms"],
                 "  [dry]" if dry else ""))
        if res.get("threshold"):
            print("[THRESHOLD] 残留 %d 个 / %.1f MB，超过门槛（>5 个或 >1536 MB）"
                  % (res.get("residual", 0), res.get("residual_mb", 0.0)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
