# -*- coding: utf-8 -*-
"""测试_胶囊跟框.py —— StatusBar 信息胶囊跟随当前 trace 的框（离线，不建真窗）。

    python eye-test\测试_胶囊跟框.py

覆盖：
  1) 有框：贴框底外 +8、左沿对齐框左沿；
  2) 框矩形变化：胶囊位置跟着变，且 tick 内容签名会触发重绘；
  3) 无框 / 映射里没有当前 trace：回原右下角；
  4) 框底距工作区底 < 胶囊高+4：进框内底部（按实际行高）；
  5) 水平/纵向夹进工作区。
"""
import os
import sys
import time
import types
from types import SimpleNamespace

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import hud_frame as H          # noqa: E402


class Fail(Exception):
    pass


def need(cond, msg):
    if not cond:
        raise Fail(msg)


WORK = (0, 0, 1920, 1040)


class StubWin(object):
    hwnd = 1


def run():
    seen = []
    old = (H.work_rect, H.work_rect_for, H.place_clamped)
    H.work_rect = lambda: WORK
    H.work_rect_for = lambda hwnd: WORK
    H.place_clamped = lambda win, x, y, w, h: seen.append((x, y, w, h))
    try:
        bar = H.StatusBar()
        now = time.time()
        bar.start("tr-a", "脊髓正在操作 测试窗 · click", now)
        w, h = 240, H.STATUS_CARD_H2

        # 1) 贴框下沿外侧 +8，左沿对齐
        rect_a = (100, 100, 500, 300)
        x, y, cr = bar._place_status(StubWin(), w, h, False, (),
                                     {"tr-a": rect_a}, "tr-a")
        need((x, y) == (100, 308),
             "贴框下沿外侧应为 (100,308)，实际 (%r,%r)" % (x, y))
        need(seen[-1][:4] == (100, 308, w, h), "place_clamped 收到的落位不对：%r" % (seen[-1],))

        # 2) 框移动 → 胶囊位置跟着变
        rect_b = (240, 180, 640, 380)
        x2, y2, _ = bar._place_status(StubWin(), w, h, False, (),
                                      {"tr-a": rect_b}, "tr-a")
        need((x2, y2) == (240, 388),
             "框移动后胶囊没跟：期望 (240,388)，实际 (%r,%r)" % (x2, y2))

        # 3) 无框 / 映射里没有当前 trace → 原右下角
        rx, ry = 1920 - w - int(H.STATUS_MARGIN), 1040 - int(H.STATUS_MARGIN) - h
        x3, y3, cr3 = bar._place_status(StubWin(), w, h, False, (), None, "tr-a")
        need(cr3 is None, "无映射仍被判有框")
        need((x3, y3) == (rx, ry),
             "无框回落右下角不对：期望 (%d,%d)，实际 (%r,%r)" % (rx, ry, x3, y3))
        x4, y4, cr4 = bar._place_status(StubWin(), w, h, False, (),
                                        {"tr-other": rect_a}, "tr-a")
        need(cr4 is None and (x4, y4) == (rx, ry),
             "映射里只有别的 trace 时没回右下角：(%r,%r)" % (x4, y4))

        # 4) 贴底：进框内底部（单行）
        rect_low = (100, 900, 500, 1030)      # 距工作区底 10 < h+4
        x5, y5, _ = bar._place_status(StubWin(), w, h, False, (),
                                      {"tr-a": rect_low}, "tr-a")
        need((x5, y5) == (100, 1030 - h),
             "贴底应进框内底部 (100,%d)，实际 (%r,%r)" % (1030 - h, x5, y5))

        # 5) 水平夹进工作区
        x6, y6, _ = bar._place_status(StubWin(), w, h, False, (),
                                      {"tr-a": (-50, 100, 350, 300)}, "tr-a")
        need(x6 == 0, "框左沿出工作区应夹到 0，实际 %r" % x6)
        x7, y7, _ = bar._place_status(StubWin(), w, h, False, (),
                                      {"tr-a": (1800, 100, 2100, 300)}, "tr-a")
        need(x7 == 1920 - w, "框右沿出工作区应夹到 %d，实际 %r" % (1920 - w, x7))

        # 6) 完成态多行高：按实际高度进框内底部
        hd = H.STATUS_CARD_H3
        rect_low2 = (100, 800, 500, 1020)
        x8, y8, _ = bar._place_status(StubWin(), w, hd, False, (),
                                      {"tr-a": rect_low2}, "tr-a")
        need((x8, y8) == (100, 1020 - hd),
             "完成态贴底进框内应为 (100,%d)，实际 (%r,%r)" % (1020 - hd, x8, y8))

        # 7) tick 旧调用签名兼容 + 框矩形变化进签名（触发重绘）
        bar2 = H.StatusBar()
        bar2.start("tr-x", "x", now)
        calls = []

        def fake_paint(self, rec, extra, alpha, badge_on=False, frame_rects=(),
                       trace_rects=None, cur_trace=""):
            cur_rect = self._frame_rect_of(trace_rects, cur_trace)
            calls.append((cur_trace, cur_rect))
            self.win = SimpleNamespace(topmost=lambda: None)
            self._sig = (rec.get("done") is not None, rec["text"], extra,
                         repr(rec.get("done")) if rec.get("done") else "",
                         round(alpha, 2), bool(badge_on), tuple(frame_rects),
                         cur_trace, cur_rect)

        bar2._paint = types.MethodType(fake_paint, bar2)
        bar2.tick(now)
        bar2.tick(now, False, ())
        need(len(calls) == 1 and calls[0][1] is None, "旧签名 tick(now)/frame_rects 调用坏了：%r" % (calls,))
        bar2.tick(now, trace_rects={"tr-x": rect_a})
        bar2.tick(now, trace_rects={"tr-x": rect_a})
        need(len(calls) == 2 and calls[-1][1] == rect_a,
             "同一框矩形重复 tick 不该重绘：%r" % (calls,))
        bar2.tick(now, trace_rects={"tr-x": rect_b})
        need(len(calls) == 3 and calls[-1][1] == rect_b,
             "框移动后 tick 没触发重绘：%r" % (calls,))
        bar2.tick(now)
        need(len(calls) == 4 and calls[-1][1] is None, "框没了没回右下路径：%r" % (calls,))

        need(H.CAP_ON == (os.environ.get("HUD_CAPSULE", "0") == "1"),
             "HUD_CAPSULE 开关语义被改了")
        return ("离线全过：贴框下沿/跟随移动/无框右下/贴底进框内/"
                "横向夹取/完成态行高/tick 旧签名兼容+移动触发重绘")
    finally:
        H.work_rect, H.work_rect_for, H.place_clamped = old


if __name__ == "__main__":
    try:
        print("[PASS] " + run())
        sys.exit(0)
    except Fail as e:
        print("[FAIL] " + str(e))
        sys.exit(1)
