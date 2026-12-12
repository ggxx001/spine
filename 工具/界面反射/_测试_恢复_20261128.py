# _测试_恢复_20261128.py —— 恢复链单元测试（假函数，不动真界面）
# 用法: python 工具\界面反射\_测试_恢复_20261128.py
# 覆盖：六类失败分类、只读/写/危险三类策略、放弃条件（连续3步/同目标2次）、回执字段。
import sys, os, json, unittest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)

import 恢复 as R


class TestClassify(unittest.TestCase):
    def test_target_missing(self):
        self.assertEqual(R.classify({"why": "没定位到 模板"}), R.TARGET_MISSING)
        self.assertEqual(R.classify({"why": "找不到窗口"}), R.TARGET_MISSING)
        self.assertEqual(R.classify({"why": "点前校验不过（目标不在跟踪里）"}), R.TARGET_MISSING)
        self.assertEqual(R.classify({"do": "wait_window", "why": "window ['记事本'] -> []"}), R.TARGET_MISSING)

    def test_handle_stale(self):
        self.assertEqual(R.classify({"code": "handle_stale"}), R.HANDLE_STALE)
        self.assertEqual(R.classify({"reason": "identity_changed", "why": "身份变了"}), R.HANDLE_STALE)
        self.assertEqual(R.classify({"why": "句柄指向的窗口关了"}), R.HANDLE_STALE)

    def test_no_effect(self):
        self.assertEqual(R.classify({"state": "no_effect"}), R.NO_EFFECT)
        self.assertEqual(R.classify({"effect": "none", "why": "点了"}), R.NO_EFFECT)
        self.assertEqual(R.classify({"why": "expect_effect=screen 实际 none"}), R.NO_EFFECT)

    def test_blocked_by_dialog(self):
        self.assertEqual(R.classify({"why": "突发阻挡（应用确认框）"}), R.BLOCKED_BY_DIALOG)
        self.assertEqual(R.classify({"blocker": "blocker", "why": "弹窗"}), R.BLOCKED_BY_DIALOG)

    def test_permission_or_stop(self):
        self.assertEqual(R.classify({"stopped": True, "why": "STOP 文件存在"}), R.PERMISSION_OR_STOP)
        self.assertEqual(R.classify({"why": "闸门不过（等了 6 秒）"}), R.PERMISSION_OR_STOP)
        self.assertEqual(R.classify({"state": "refused", "why": "动作没发出去"}), R.PERMISSION_OR_STOP)

    def test_unknown(self):
        self.assertEqual(R.classify({"why": "未知步骤 foo"}), R.UNKNOWN)

    def test_priority_stop_beats_missing(self):
        # STOP 优先于定位失败：显式 stopped 标志先命中
        self.assertEqual(R.classify({"stopped": True, "why": "没定位到"}), R.PERMISSION_OR_STOP)


class TestActionKind(unittest.TestCase):
    def test_read(self):
        for k in ("wait", "stable", "verify", "wait_window", "wait_process", "find", "see", "gate"):
            self.assertEqual(R.action_kind(k), "read", k)

    def test_write(self):
        for k in ("click", "click_kind", "type", "key", "scroll", "move", "run", "ops", "arc"):
            self.assertEqual(R.action_kind(k), "write", k)

    def test_unknown_defaults_write(self):
        self.assertEqual(R.action_kind("whatever"), "write")


class TestDanger(unittest.TestCase):
    def test_danger_hit(self):
        for w in ("发布", "提交", "支付", "下单", "登录", "删除"):
            self.assertTrue(R.is_danger_text("点%s按钮" % w), w)

    def test_danger_miss(self):
        self.assertFalse(R.is_danger_text("点确定按钮"))


class TestRetryPolicy(unittest.TestCase):
    def test_read_retry_two(self):
        p = R.retry_policy(R.TARGET_MISSING, "find", "")
        self.assertEqual(p["auto_retry"], 2)
        self.assertEqual(p["plan"], ["relocate", "change_anchor", "give_up"])
        self.assertFalse(p["human_required"])

    def test_write_max_one(self):
        p = R.retry_policy(R.TARGET_MISSING, "click", "点按钮")
        # 2026-11-28.11：她定的口径是「写操作可以重试 1 次」→ attempts 2 / auto_retry 1
        self.assertEqual(p["attempts"], 2)
        self.assertEqual(p["auto_retry"], 1)
        self.assertFalse(p["human_required"])

    def test_danger_zero_retry_human(self):
        p = R.retry_policy(R.TARGET_MISSING, "click", "提交表单")
        self.assertEqual(p["auto_retry"], 0)
        self.assertTrue(p["human_required"])
        self.assertEqual(p["plan"], ["human"])

    def test_dialog_human(self):
        p = R.retry_policy(R.BLOCKED_BY_DIALOG, "verify", "")
        self.assertTrue(p["human_required"])

    def test_unknown_human_required(self):
        # classify 返回 unknown + kind=foo（默认 write）→ 交人（human_required=true），计划 give_up，不自动重试
        cls = R.classify({"why": "未知步骤 foo"})
        self.assertEqual(cls, R.UNKNOWN)
        p = R.retry_policy(cls, "foo", "")
        self.assertTrue(p["human_required"])
        self.assertEqual(p["auto_retry"], 0)
        self.assertEqual(p["plan"], ["give_up"])


class TestTracker(unittest.TestCase):
    def test_consecutive_three(self):
        t = R.Tracker()
        for _ in range(3):
            t.on_failure(R.NO_EFFECT)
        self.assertTrue(t.should_give_up())
        self.assertIn("连续 3 步失败", t.give_up_reason)

    def test_same_target_twice(self):
        t = R.Tracker()
        t.on_failure(R.TARGET_MISSING, "发布按钮")
        t.on_failure(R.TARGET_MISSING, "发布按钮")
        self.assertTrue(t.should_give_up())
        self.assertIn("发布按钮", t.give_up_reason)

    def test_two_diff_not_give_up(self):
        t = R.Tracker()
        t.on_failure(R.TARGET_MISSING, "A")
        t.on_failure(R.TARGET_MISSING, "B")
        self.assertFalse(t.should_give_up())

    def test_success_resets_consecutive(self):
        t = R.Tracker()
        t.on_failure(R.NO_EFFECT)
        t.on_failure(R.NO_EFFECT)
        t.on_success()
        t.on_failure(R.NO_EFFECT)
        self.assertFalse(t.should_give_up())  # 只连续 1 步


class TestReceipt(unittest.TestCase):
    def test_receipt_fields(self):
        t = R.Tracker()
        t.on_failure(R.TARGET_MISSING, "发布按钮")
        r = R.receipt(R.TARGET_MISSING, ok=False, reason="没定位到", next="换锚点重试",
                      evidence_path="训练/ui-detect/失败证据/x.png", human_required=True,
                      target="发布按钮", step=3, kind="click_kind", tracker=t)
        self.assertEqual(r["recovery"], R.RECOVERY_CONTRACT)
        self.assertEqual(r["cls"], R.TARGET_MISSING)
        self.assertEqual(r["reason"], "没定位到")
        self.assertEqual(r["next"], "换锚点重试")
        self.assertTrue(r["human_required"])
        self.assertEqual(r["tracker"]["target_fails"]["发布按钮"], 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
