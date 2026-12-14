"""`_covering_popup` 的九条直测（2026-12-14）。

为什么单独写这一支：C 系用例全在验「排除输入有没有传进去」，而 `_covering_popup`
**内部判定**（白名单 / 标题空 / 尺寸 / 落点命中 / 是否最上层 / 三个 skip）从来没被直测过。
它依赖 4 个外部（`_root_window_at` / `_dialogs_visible` / `_hwnd_pid` / `POPUP_MIN`），
全都可以 monkeypatch，所以不必碰真机。

跑法：python _测试_covering_popup.py   （全绿时输出 PASS n/n）
"""

import sys

sys.path.insert(0, r"D:\嘎嘎大鱼\工具\界面反射")

fails = []


def ck(name, got, want):
    if got != want:
        fails.append("%s：期望 %r，实得 %r" % (name, want, got))


def main():
    import 脊髓统 as S

    _old = (S._root_window_at, S._dialogs_visible, S._hwnd_pid)
    try:
        def setup(dialogs, root, pids=None):
            pids = pids or {}
            S._root_window_at = lambda x, y: root
            S._dialogs_visible = lambda: list(dialogs)
            S._hwnd_pid = lambda h: pids.get(int(h or 0))

        big = {"hwnd": 11, "title": "保存修改？", "cls": "#32770", "rect": [0, 0, 400, 300]}
        P = S.POPUP_MIN

        # 1 盖住且是最上层 → 返回它
        setup([big], root=11)
        ck("盖住且最上层", bool(S._covering_popup(100, 100)), True)

        # 2 盖住但不是最上层（root 是别人）→ None
        setup([big], root=99)
        ck("被压着的后台弹窗不算挡路", S._covering_popup(100, 100), None)

        # 3 白名单放行
        setup([dict(big, allowed=True)], root=11)
        ck("白名单里不挡", S._covering_popup(100, 100), None)

        # 4 标题空
        setup([dict(big, title="  ")], root=11)
        ck("标题空不挡", S._covering_popup(100, 100), None)

        # 5 尺寸小于 POPUP_MIN（宽不足）
        setup([dict(big, rect=[0, 0, P - 1, 300])], root=11)
        ck("宽不足不挡", S._covering_popup(100, 100), None)

        # 6 尺寸小于 POPUP_MIN（高不足）
        setup([dict(big, rect=[0, 0, 400, P - 1])], root=11)
        ck("高不足不挡", S._covering_popup(100, 100), None)

        # 7 落点在矩形外
        setup([big], root=11)
        ck("落点不在矩形内不挡", S._covering_popup(999, 999), None)

        # 8 skip_hwnd 命中（目标窗口自己就是对话框）
        setup([big], root=11)
        ck("skip_hwnd 命中不挡", S._covering_popup(100, 100, skip_hwnd=11), None)

        # 9 skip_set 命中（装着目标控件的父链）
        setup([big], root=11)
        ck("skip_set 命中不挡", S._covering_popup(100, 100, skip_set=(11, 22)), None)

        # 10 same_pid 命中（同进程自己的模态框）
        setup([big], root=11, pids={11: 4242})
        ck("same_pid 命中不挡", S._covering_popup(100, 100, same_pid=4242), None)

        # 11 边界：落点正好落在右下角（<=，不是 <）
        setup([dict(big, rect=[0, 0, 400, 300])], root=11)
        ck("落点在右下边界仍算命中", bool(S._covering_popup(400, 300)), True)
    finally:
        (S._root_window_at, S._dialogs_visible, S._hwnd_pid) = _old

    total = 11
    if fails:
        for f in fails:
            print("[FAIL]", f)
        print("结论：%d/%d 失败" % (len(fails), total))
        return 1
    print("PASS %d/%d" % (total, total))
    return 0


if __name__ == "__main__":
    sys.exit(main())
