"""Regression tests for build_publish.py.

重点守住 2026-11-27 事故：以数字开头的要点（"381 个 AI 智能体…"）被剥序号逻辑
吃掉了首字，卡片上渲染成 "个 AI 智能体…"。

跑法：
    cd "D:/Hermes Project/xhs-daily" && python -m unittest discover -s tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import build_publish as bp  # noqa: E402


class TestStripLead(unittest.TestCase):
    def test_keeps_bare_numbers(self):
        """裸数字开头不能被当序号吃掉（11-27 事故）。"""
        for raw in [
            "381 个 AI 智能体直播攻关 P vs NP",
            "2026 年发布的新模型",
            "5 倍提速，4.2 倍更快",
            "480B 视频模型登顶",
        ]:
            self.assertEqual(bp._strip_lead(raw), raw, f"被误剥: {raw}")

    def test_removes_numbering(self):
        cases = {
            "1. 内容A": "内容A",
            "1、内容B": "内容B",
            "1️⃣ 内容C": "内容C",
            "1) 内容D": "内容D",
            "12. 内容E": "内容E",
        }
        for raw, want in cases.items():
            self.assertEqual(bp._strip_lead(raw), want, f"未剥净: {raw}")

    def test_strip_never_eats_middle(self):
        """剥序号只能动开头，后面必须原样保留。"""
        raw = "3 个团队 381 个 agent"
        out = bp._strip_lead(raw)
        self.assertEqual(out, raw)
        self.assertTrue(raw.endswith(out))


class TestHighlight(unittest.TestCase):
    def test_plain_removes_marks(self):
        raw = "吐字最高快 **4.2 倍**，零额外显存"
        self.assertEqual(bp.bullet_plain(raw), "吐字最高快 4.2 倍，零额外显存")

    def test_html_renders_marks(self):
        raw = "登顶，价格是**十分之一**"
        out = bp.bullet_html(raw)
        self.assertIn('<strong class="hl">十分之一</strong>', out)
        self.assertNotIn("**", out)

    def test_html_caps_at_two_marks(self):
        """第 3 处起不加亮（但文字保留）。"""
        raw = "**A** 和 **B** 和 **C**"
        out = bp.bullet_html(raw)
        self.assertEqual(out.count('class="hl"'), bp.MAX_HL_PER_BULLET)
        self.assertIn(" C", out)
        self.assertNotIn("**", out)

    def test_html_escapes_tags(self):
        raw = "模型 <script> 与 **4.2 倍**"
        out = bp.bullet_html(raw)
        self.assertNotIn("<script>", out)
        self.assertIn("&lt;script&gt;", out)

    def test_stats(self):
        n, longest = bp.highlight_stats("**A** 中间 **BCDE** 结尾")
        self.assertEqual(n, 2)
        self.assertEqual(longest, 4)

    def test_stats_empty(self):
        self.assertEqual(bp.highlight_stats("没有高亮"), (0, 0))


class TestTitle(unittest.TestCase):
    """2026-12-01：标题被写成「AI速览：集体踩刹车」，封面和笔记标题一起错。"""

    def test_accepts_conventional_title(self):
        for t in ["12月1日AI速览：5件事", "9月14日AI速览：5件事", "11月27日AI速览：4件事"]:
            self.assertTrue(bp._TITLE_RE.match(t), t)

    def test_rejects_free_form_title(self):
        for t in ["AI速览：集体踩刹车", "今日AI要闻", "12月1日速览"]:
            self.assertFalse(bp._TITLE_RE.match(t), t)

    def test_size_shrinks_with_length(self):
        self.assertGreater(bp._title_size("短标题"), bp._title_size("12月1日AI速览：5件事"))
        self.assertGreaterEqual(bp._title_size("12月1日AI速览：5件事"), 52)


class TestFreshness(unittest.TestCase):
    """2026-12-08 起：优先只用 1 天内的事件，凑不齐才逐天放宽。"""

    def test_age_basic(self):
        self.assertEqual(bp.bullet_age("某新闻（12/7）", "2026-12-08"), 1)
        self.assertEqual(bp.bullet_age("某新闻（12/6）", "2026-12-08"), 2)
        self.assertEqual(bp.bullet_age("某新闻（12/8）", "2026-12-08"), 0)

    def test_age_accepts_ascii_parens(self):
        self.assertEqual(bp.bullet_age("某新闻 (12/7)", "2026-12-08"), 1)

    def test_age_cross_year(self):
        """12/31 的事件在 1/1 发布 → 1 天前。"""
        self.assertEqual(bp.bullet_age("某新闻（12/31）", "2027-01-01"), 1)

    def test_no_mark_returns_none(self):
        self.assertIsNone(bp.bullet_age("没有日期标记的新闻", "2026-12-08"))

    def test_thresholds_sane(self):
        self.assertEqual(bp.FRESH_MAX_PREFERRED, 1)
        self.assertGreater(bp.FRESH_MAX_HARD, bp.FRESH_MAX_PREFERRED)


class TestHistoryDedup(unittest.TestCase):
    """2026-12-07：第 1 条与 12-05 撞车（同一条 Qwen4 新闻，激活参数还写得不一样）。"""

    def test_real_duplicate_pair_is_caught(self):
        from difflib import SequenceMatcher
        a = "阿里开源 Qwen4-35B-A3B：35B 总参数只激活 3B，原生 100 万 token 上下文，单卡可部署的多模态 MoE（12/4）"
        b = "阿里开源 Qwen4-35B-A3B：总参 35B 只激活 3.8B，原生 100 万 token 上下文，可看图看视频（12/4）"
        self.assertGreaterEqual(SequenceMatcher(None, a, b).ratio(), bp.MAX_SIM)

    def test_distinct_news_not_flagged(self):
        from difflib import SequenceMatcher
        a = "阿里开源 Qwen4-35B-A3B：35B 总参数只激活 3B，原生 100 万 token 上下文（12/4）"
        c = "OpenAI 在 GitHub 一次放出 6 篇数学论文，宣称用未公开内部模型证伪四维光滑庞加莱猜想"
        self.assertLess(SequenceMatcher(None, a, c).ratio(), bp.MAX_SIM)

    def test_history_skips_future_and_preview_files(self):
        """只比当前日期之前、且文件名是 YYYY-MM-DD 的 spec。"""
        spec = {"date": "2026-12-07", "bullets": ["随便一条"]}
        for i, d, j, r, head in bp.check_history(spec):
            self.assertLess(d, "2026-12-07", f"不该比对未来的 spec: {d}")


class TestTitleCompose(unittest.TestCase):
    """2026-12-08 起：标题 = {钩子}｜{M/D} AI速览。"""

    def test_compose_from_prefix(self):
        t, p = bp.compose_title({"date": "2026-12-08", "title_prefix": "AI开始攻纯数学"})
        self.assertEqual(t, "AI开始攻纯数学｜12/8 AI速览")
        self.assertEqual(p, "AI开始攻纯数学")

    def test_fallback_without_prefix(self):
        t, p = bp.compose_title({"date": "2026-12-08", "title": "12月8日AI速览：5件事"})
        self.assertEqual(t, "12月8日AI速览：5件事")
        self.assertEqual(p, "")

    def test_composed_title_matches_regex(self):
        t, _ = bp.compose_title({"date": "2026-12-08", "title_prefix": "巨头集体踩刹车"})
        self.assertTrue(bp._TITLE_RE.match(t), t)

    def test_prefix_cap(self):
        self.assertEqual(bp.MAX_PREFIX, 10)

    def test_visual_width_lowercase_narrower(self):
        self.assertLess(bp._visual_width("AI"), bp._visual_width("中文"))

    def test_title_size_shrinks_but_not_too_small(self):
        self.assertGreater(bp._title_size("短标题"), bp._title_size("AI开始攻纯数学｜12/8 AI速览"))
        self.assertGreaterEqual(bp._title_size("很长" * 8), 44)


class TestBody(unittest.TestCase):
    def _spec(self, bullets):
        return {
            "date": "2099-01-01",
            "title": "测试标题",
            "hook": "",
            "bullets": bullets,
            "tags": ["AI日报"],
            "sources": [{"name": "x", "url": "https://example.com"}],
        }

    def test_body_has_no_marks(self):
        spec = self._spec(["要点一 **4.2 倍**", "要点二", "要点三", "要点四", "要点五"])
        body = bp.build_body(spec)
        self.assertNotIn("**", body)
        self.assertIn("要点一 4.2 倍", body)

    def test_body_keeps_leading_numbers(self):
        spec = self._spec(["381 个 agent 协作", "b", "c", "d", "e"])
        body = bp.build_body(spec)
        self.assertIn("381 个 agent 协作", body)

    def test_points_html_has_highlight_and_number(self):
        spec = self._spec(["381 个 agent，**2400 条引理**", "b", "c", "d", "e"])
        out = bp.points_html(spec)
        self.assertIn("381 个 agent", out)
        self.assertIn('<strong class="hl">2400 条引理</strong>', out)
        self.assertNotIn("**", out)


if __name__ == "__main__":
    unittest.main()
