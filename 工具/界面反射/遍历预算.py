"""遍历预算：「扫没扫完」的唯一口径（债 locate-dfs-budget-skeleton，2026-12-14）。

以前 UIA 树扫（`目标._scan_named_nodes`）、文本探针的 BFS（`目标._text_probe`）、Win32
EnumChildWindows（`目标.win32_children`）各自维护已扫节点数、各自写超时判定、各自组 diag：
有的用 `nodes_seen`、有的用 `nodes_scanned`、有的判 `budget_ms`、有的判 `deadline`，所以
「扫到 0 个」到底是「没扫完」还是「真没有」在不同层给出不同答案。

这里只统一**预算与截断**这一段，遍历结构各留各的——UIA 的 BFS、文本探针的 while、Win32 的
回调不是同一个形状，硬套成一份遍历会毁可读性，也会把「哪一层扫的」这条证据抹掉。

diag 键统一成：`ms` / `nodes_scanned` / `truncated` / `truncated_by`（``""``|``budget``|``cap``）
/ `budget_ms` / `cap` / `mode`。调用方可以再叠自己的键（`named` / `engine` / `nodes_seen` 等）。
"""

import time

__all__ = ["预算"]


class 预算(object):
    """一次遍历的预算与计数。`tick()` 就是「还能不能再取一个节点」。

    >>> b = 预算(budget_ms=50, cap=3)
    >>> [b.tick() for _ in range(4)]
    [True, True, True, False]
    >>> b.truncated, b.truncated_by, b.n
    (True, 'cap', 3)
    """

    def __init__(self, budget_ms=None, cap=None, mode=""):
        self.t0 = time.perf_counter()
        self.budget_ms = None if budget_ms is None else float(budget_ms)
        self.cap = None if cap is None else int(cap)
        self.mode = mode or ""
        self.n = 0
        self.truncated_by = ""

    def spent(self):
        """已花多少毫秒（整数，回执用）。"""
        return int((time.perf_counter() - self.t0) * 1000)

    def why(self):
        """"" | "cap" | "budget"。只查不记。"""
        if self.cap is not None and self.n >= self.cap:
            return "cap"
        if self.budget_ms is not None and (time.perf_counter() - self.t0) * 1000.0 > self.budget_ms:
            return "budget"
        return ""

    def over(self):
        return bool(self.why())

    def tick(self):
        """取下一个节点前调：还能扫 → True 且 n+1；不能扫 → 记 truncated_by 并 False。"""
        w = self.why()
        if w:
            self.truncated_by = w
            return False
        self.n += 1
        return True

    def stop(self, why):
        """外部原因停下（报错/调用方主动收手）也记一笔，别让「截断」和「真没有」混在一起。"""
        self.truncated_by = str(why or "stopped")

    @property
    def truncated(self):
        return bool(self.truncated_by)

    def diag(self, **extra):
        """统一形状的诊断块；extra 里的同名键优先（老调用方要保自己的口径）。"""
        d = {"ms": self.spent(), "nodes_scanned": self.n, "truncated": self.truncated}
        if self.truncated_by:
            d["truncated_by"] = self.truncated_by
        if self.budget_ms is not None:
            d["budget_ms"] = int(self.budget_ms)
        if self.cap is not None:
            d["cap"] = self.cap
        if self.mode:
            d["mode"] = self.mode
        d.update(extra)
        return d
