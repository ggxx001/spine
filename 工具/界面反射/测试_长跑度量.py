# -*- coding: utf-8 -*-
"""测试_长跑度量.py —— 长跑涨幅算法测试（fix-3 review-2 C2；fix-5 review-3 m2 搬进工程落点并补 steady 用例）。

被测对象：`工具\\界面反射\\长跑度量.py`（probe-run.py 用的同一份纯计算；temp 下那份是早期副本）。
跑法：python 工具\界面反射\测试_长跑度量.py -v

2026-12-07 fix-5：判据口径由指挥者裁定为「常驻漂移」——`aggregate()` 现在同时给
`steady.max_growth_steady_pct`（判绿）与 `max_sample_growth_pct`（并列披露）。下面 T4 两条就是锁这个口径的。
"""
import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import 长跑度量 as LM          # noqa: E402


class T1单采样涨幅(unittest.TestCase):
    def test_normal(self):
        self.assertEqual(LM.sample_growth_pct(1080, 1000), 8.0)
        self.assertEqual(LM.sample_growth_pct(940, 1000), -6.0)
        self.assertEqual(LM.sample_growth_pct(1101, 1000), 10.1)

    def test_missing_is_none_not_zero(self):
        """重启后 base=0 的采样必须返回 None：拿 0 冒充「没涨」会把 30 分钟里的空窗算成绿。"""
        for rss, base in ((1000, 0), (0, 1000), (None, 1000), (1000, None), (1000, -5)):
            self.assertIsNone(LM.sample_growth_pct(rss, base), "%r/%r" % (rss, base))


class T2分位(unittest.TestCase):
    def test_nearest_rank(self):
        vals = list(range(1, 101))
        self.assertEqual(LM.pctl(vals, 50), 50)
        self.assertEqual(LM.pctl(vals, 95), 95)
        self.assertEqual(LM.pctl([], 95), None)
        self.assertEqual(LM.pctl([7], 95), 7)
        self.assertEqual(LM.pctl([1, None, 3], 50), 1, "None 不参与排序")


class T3全程最大按生命期分组(unittest.TestCase):
    def _req(self, pid, rss, base, inflight=None):
        r = {"pid": pid, "rss_bytes": rss, "base_bytes": base}
        if inflight is not None:
            r["inflight"] = inflight
        return r

    def test_restart_splits_max(self):
        """两个生命期各自最大 8.1% / 9.4%：全程 max=9.4%（取各生命期最大），不是跨生命期相减。"""
        reqs = [self._req(100, 1000, 1000), self._req(100, 1081, 1000),
                self._req(200, 1600, 1600), self._req(200, 1750, 1600)]
        a = LM.aggregate(reqs)
        self.assertEqual(a["per_lifetime"]["100"]["max_sample_growth_pct"], 8.1)
        self.assertEqual(a["per_lifetime"]["200"]["max_sample_growth_pct"], 9.375)
        self.assertEqual(a["max_sample_growth_pct"], 9.375)
        self.assertEqual(a["max_of_lifetime_maxima"], a["max_sample_growth_pct"])
        self.assertTrue(a["max_sample_le_10"])
        self.assertEqual(a["lifetimes"], 2)

    def test_over_criterion_red(self):
        reqs = [self._req(100, 1000, 1000), self._req(100, 1101, 1000)]
        a = LM.aggregate(reqs)
        self.assertEqual(a["max_sample_growth_pct"], 10.1)
        self.assertFalse(a["max_sample_le_10"], "越过 10% 必须判红")

    def test_empty_and_base_zero(self):
        self.assertIsNone(LM.aggregate([])["max_sample_growth_pct"])
        a = LM.aggregate([self._req(1, 900, 0), self._req(1, 1000, 1000)])
        self.assertEqual(a["sample_count"], 1, "无基线的采样不计入")
        self.assertEqual(a["max_sample_growth_pct"], 0.0)

    def test_legacy_can_hide_the_real_peak(self):
        """fix-2 的假绿形态：首个基线 2185MB、结束后新生命期 1526MB —— 旧口径 −30%，而真实峰值 +10.1%。"""
        reqs = [self._req(100, 2406, 2185), self._req(200, 1526, 1589)]
        a = LM.aggregate(reqs)
        self.assertEqual(a["max_sample_growth_pct"], 10.114)
        self.assertFalse(a["max_sample_le_10"])
        legacy = LM.legacy_last_vs_first(
            [{"first_base_bytes": 2185 * 1048576}, {"first_base_bytes": 1589 * 1048576}],
            1526 * 1048576)
        self.assertLess(legacy, 0, "旧口径在这种形态下是负的")
        self.assertNotEqual(round(legacy, 1), a["max_sample_growth_pct"])


class T4常驻漂移口径(unittest.TestCase):
    """fix-5：判绿看 steady（inflight==0），含推理尖峰的 sample 口径只作披露。"""

    def _req(self, pid, rss, base, inflight):
        return {"pid": pid, "rss_bytes": rss, "base_bytes": base, "inflight": inflight}

    def test_busy_spike_does_not_move_steady(self):
        """混入一条 inflight=1 的 22.687% 尖峰：steady 仍是 8.24%（真峰那组的实测形状）。"""
        reqs = [self._req(100, 1000, 1000, 0),
                self._req(100, 1082.4, 1000, 0),
                self._req(100, 1584.2, 1291.3, 1),   # 22.687% 的推理尖峰
                self._req(100, 1388.8, 1291.3, 0)]   # 下一拍 7.554%
        a = LM.aggregate(reqs)
        self.assertAlmostEqual(a["max_sample_growth_pct"], 22.687, delta=0.01)
        self.assertEqual(a["steady"]["n"], 3)
        self.assertEqual(a["steady"]["max_growth_steady_pct"], 8.24)
        self.assertTrue(a["max_steady_le_10"], "常驻漂移 ≤10% 判绿")
        self.assertFalse(a["max_sample_le_10"], "含尖峰口径仍要如实红，不能拿 steady 把它抹掉")
        self.assertEqual(a["steady"]["over10_n"], 0)
        self.assertEqual(a["steady"]["busy_n"], 1)

    def test_steady_nine_nine_green_sample_red(self):
        """只有常驻 9.9% + 一次 12% 推理尖峰：steady 判绿、sample 判红——两个数都要出。"""
        reqs = [self._req(200, 1099, 1000, 0),
                self._req(200, 1120, 1000, 1)]
        a = LM.aggregate(reqs)
        self.assertEqual(a["steady"]["max_growth_steady_pct"], 9.9)
        self.assertTrue(a["max_steady_le_10"])
        self.assertEqual(a["max_sample_growth_pct"], 12.0)
        self.assertFalse(a["max_sample_le_10"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
