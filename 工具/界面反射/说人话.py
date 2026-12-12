"""说人话.py —— 把「UIA 判据看到的控件」翻译成一句人能看懂的中文。

脊髓原来的输出是 PaneControl / GroupControl / 空 Name，人看不懂。
这里做三层：① ControlType 词表 ② 矩形相对位置 ③ 拿不到名字时说明「这是一块区域，不是控件」。

用法：python 说人话.py --at 1280,720
      from 说人话 import explain; explain(1280, 720)
"""
import json, sys

import uiautomation as auto

WORDS = {
    "ButtonControl": "按钮",
    "MenuItemControl": "菜单项",
    "MenuControl": "菜单",
    "MenuBarControl": "菜单栏",
    "ComboBoxControl": "下拉框",
    "EditControl": "输入框",
    "DocumentControl": "文档/页面内容区",
    "TextControl": "一段文字",
    "PaneControl": "窗口面板（通常是一块空白区或容器）",
    "GroupControl": "分组容器",
    "WindowControl": "窗口本身",
    "ListControl": "列表",
    "ListItemControl": "列表项",
    "TreeControl": "树形列表",
    "TreeItemControl": "树节点",
    "TabControl": "标签栏",
    "TabItemControl": "标签页",
    "CheckBoxControl": "复选框",
    "RadioButtonControl": "单选框",
    "SliderControl": "滑块",
    "ScrollBarControl": "滚动条",
    "ToolBarControl": "工具栏",
    "ImageControl": "图片",
    "HyperlinkControl": "链接",
    "ToolTipControl": "提示气泡",
}

# 这些类型说明「点到的不是可操作控件」
NOT_CONTROL = {"PaneControl", "GroupControl", "WindowControl", "DocumentControl"}


def _where(rect, sx, sy):
    """把一个点相对控件矩形的位置说清楚。"""
    try:
        w = max(1, rect["r"] - rect["l"])
        h = max(1, rect["b"] - rect["t"])
        fx = (sx - rect["l"]) / w
        fy = (sy - rect["t"]) / h
    except Exception:
        return ""
    if not (0 <= fx <= 1 and 0 <= fy <= 1):
        return "（坐标其实不在这个控件矩形里）"
    col = "左" if fx < 0.33 else ("中" if fx < 0.67 else "右")
    row = "上" if fy < 0.33 else ("中" if fy < 0.67 else "下")
    if row == "中" and col == "中":
        return "正中"
    if row == "中":
        return col + "侧中部"
    if col == "中":
        return row + "部中间"
    return row + col + "部"


def explain(x, y):
    auto.SetGlobalSearchTimeout(1.0)
    c = auto.ControlFromPoint(int(x), int(y))
    if c is None:
        return "这个坐标上没有控件（可能是桌面空白或不可见区域）。"
    ct = c.ControlTypeName or "未知类型"
    nm = (c.Name or "").strip()
    word = WORDS.get(ct, ct)
    try:
        r = c.BoundingRectangle
        rect = {"l": r.left, "t": r.top, "r": r.right, "b": r.bottom}
    except Exception:
        rect = None
    where = _where(rect, int(x), int(y)) if rect else ""
    if ct in NOT_CONTROL:
        head = "点在%s上" % word
        if nm:
            head += "（%s）" % nm[:30]
        tail = "——它是一块区域，不是可点的控件" if ct in ("PaneControl", "GroupControl") else ""
        return head + ("，" + where if where else "") + tail + "。"
    if nm:
        return "点在%s「%s」上" % (word, nm[:30]) + ("，" + where if where else "") + "。"
    return "点在%s上（这个控件没有名字，只能靠类型和位置认）" % word + ("，" + where if where else "") + "。"


if __name__ == "__main__":
    at = ""
    for i, a in enumerate(sys.argv):
        if a == "--at" and i + 1 < len(sys.argv):
            at = sys.argv[i + 1]
    if at:
        x, y = [int(v) for v in at.split(",")]
        print(explain(x, y))
    else:
        import ctypes
        u = ctypes.windll.user32
        w, h = u.GetSystemMetrics(0), u.GetSystemMetrics(1)
        for label, (x, y) in [("左上", (int(w*0.01), int(h*0.01))), ("中心", (w//2, h//2)), ("任务栏", (w//2, int(h*0.95)))]:
            print("%-4s (%d,%d) → %s" % (label, x, y, explain(x, y)))