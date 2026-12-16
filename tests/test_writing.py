"""Run with -I -B -X utf8. Synthetic text and in-memory transport only."""

from io import BytesIO
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from ui_fixture import UIFixture
from enhancement import SCENARIOS, Settings, continuation_messages, continuation_suffix, preserve_units, rewrite_input
from model_client import Client, ModelError


class RewriteTests(unittest.TestCase):
    def setUp(self):
        fixture = UIFixture(config={"scenario": "writing", "overlay_mode": "compact", "candidates": 1,
                                    "compact_single_default": True, "history_enabled": False},
                            portable_live=True)
        self.addCleanup(fixture.close)
        self.core = fixture.app
        self.model = self.core.get_model()

    def test_single_and_multi_slot_directions(self):
        draft = "Review this draft and then"
        for single in (False, True):
            session = self.core.new_enhancement_session(draft, single=single)
            only, = session.candidate_ids
            settings = session.settings(only)
            system, user = rewrite_input(draft, settings)
            self.assertIn("Predictive:", system)
            self.assertIn("未写完的草稿", user)
            self.assertTrue(user.endswith("\n\n" + draft))
            self.assertEqual(session.original_draft, draft)
        self.assertTrue(self.core.set_candidate_count(6))
        session = self.core.new_enhancement_session(draft)
        self.assertEqual([session.settings(key).direction.split(":")[0] for key in session.candidate_ids],
                         ["Minimal repair", "Predictive", "Complete coverage", "Casual", "Cautious", "Action-first"])

    def test_shape_depth_and_feedback(self):
        settings = Settings(self.model, "writing", "quick", self.core.VARIANT_ANGLES[1][1])
        seed = "写交接说明"
        system, message = rewrite_input(seed, settings)
        self.assertTrue(message.endswith("\n\n" + seed))
        self.assertIn("很短的种子", message)
        self.assertIn("Markdown", system)
        complete = "请核对这份入库说明，保留原来的日期。"
        self.assertEqual(rewrite_input(complete, settings)[1], complete)
        for draft in ("只改错别字：请复河", "Fix typos only: see the anex."):
            system, message = rewrite_input(draft, settings)
            self.assertNotIn("Predictive:", system)
            self.assertEqual(message, draft)
        for action in ("refine", "more_complete"):
            _, user = rewrite_input(seed, settings, action, previous="first", feedback="不增加条件")
            payload = {"original_draft": seed, "selected_version": "first"}
            if action == "refine":
                payload["feedback"] = "不增加条件"
            self.assertEqual(json.loads(user), payload)

    def test_completion_is_not_limited_to_one_scenario(self):
        direction = self.core.VARIANT_ANGLES[1][1]
        for scenario in SCENARIOS:
            for depth in ("quick", "deep"):
                settings = Settings(self.model, scenario, depth, direction)
                with self.subTest(scenario=scenario, depth=depth):
                    for action in ("initial", "regenerate"):
                        for text in ("Review the dates, then", "请看看清单，不要加入新模块，然后"):
                            system, user = rewrite_input(text, settings, action)
                            self.assertIn("UNFINISHED", system)
                            self.assertIn(direction, system)
                            self.assertTrue(user.endswith("\n\n" + text))
                        for text in ("不要扩写，只要纠错：整理表格", "Only fix typos: keep it short."):
                            system, user = rewrite_input(text, settings, action)
                            self.assertNotIn(direction, system)
                            self.assertEqual(text, user)

    def test_industrial_inputs_do_not_acquire_personal_or_prediction_hints(self):
        for mode in ("assist", "brief"):
            self.assertTrue(self.core.set_engineering_mode(mode))
            text = "核对采样周期 50 ms，不变更参数"
            session = self.core.new_enhancement_session(text)
            settings = session.settings(session.candidate_ids[0])
            system, message = rewrite_input(text, settings)
            self.assertEqual(message, text)
            self.assertIn("Industrial prompt editing", system)
            self.assertNotIn("Predictive:", system)
            self.assertFalse(settings.profile or settings.aoi or settings.style)
        self.assertEqual(preserve_units("人均预算 180。", "预算每人 180 元。").strip(), "预算每人 180。")

    def test_question_gets_one_attempt_and_no_write(self):
        prefix = "能帮我看一下报名表吗"
        for suffix, expected in (("当然可以，请把表格发给我。", None),
                                 ("我想确认还有什么需要填写。", "？我想确认还有什么需要填写。")):
            response = json.dumps({"suffix": suffix}, ensure_ascii=False)
            data = {"choices": [{"message": {"content": response}, "finish_reason": "stop"}]}
            transport = Mock(return_value=BytesIO(json.dumps(data).encode()))
            client = Client(lambda _: "synthetic", open_request=transport)
            with patch.object(self.core, "_model_client", client):
                settings = self.core.continuation_settings()
                if expected:
                    self.assertEqual(self.core.run_continuation(prefix, settings, None, lambda: False), expected)
                else:
                    with self.assertRaises(ModelError) as err:
                        self.core.run_continuation(prefix, settings, None, lambda: False)
                    self.assertEqual(err.exception.code, "invalid_response")
            transport.assert_called_once()
            request = json.loads(transport.call_args.args[0].data)
            self.assertFalse(request["stream"])
            self.assertEqual(json.loads(request["messages"][-1]["content"]), {"prefix": prefix})
        self.core.set_clipboard_text.assert_not_called()
        self.core.record_history.assert_not_called()


class ContinuationTests(unittest.TestCase):
    def accept(self, prefix, suffix, expected=None):
        value = continuation_suffix(prefix, json.dumps({"suffix": suffix}))
        self.assertEqual(value, suffix if expected is None else expected)

    def reject(self, prefix, suffix):
        with self.assertRaisesRegex(ValueError, "invalid_continuation"):
            continuation_suffix(prefix, json.dumps({"suffix": suffix}))

    def test_progress_is_not_an_offer_to_work_for_the_reader(self):
        status = "我已经在核对了"
        self.reject(status, "我会跟进核对进度，整理好后向你汇报。")
        self.reject("我正在校对这份清单。", "我可以帮你处理。")
        self.reject("I am editing the manuscript.", "I can help with that.")
        self.reject("I'm reviewing a draft.", "Of course, I'd be happy to help.")
        self.reject("I am still reviewing the file.", "I'll monitor progress and report back.")
        self.accept(status, "我想先确认范围。", "。我想先确认范围。")
        self.accept(status, "，还需要注意什么吗？")
        self.accept(status, "。我会把建议交给编辑。")
        self.accept("我正在核对这份清单。", "“我会帮助你”这句不自然。")
        self.accept("我正在核对这份清单。", "你能帮我确认一下吗？")
        self.accept("I am editing the manuscript.", "I will send it to my editor.", " I will send it to my editor.")
        self.accept("I am editing my notes.", '"I can help you" sounds odd.', ' "I can help you" sounds odd.')
        self.accept("I am editing the manuscript because", " I can help with that.")
        self.accept("请起草回复：", "我可以帮你处理。")
        self.accept("我已经答应同事了。", "我会帮你整理。")
        system, payload = continuation_messages(status, ("brief",))
        self.assertIn("monitor progress or report", system)
        self.assertIn("something to verify", system)
        self.assertIn("something to verify", continuation_messages("I am reviewing the draft.")[0])
        self.assertNotIn("something to verify", continuation_messages("Could you review my draft?")[0])
        self.assertEqual(json.loads(payload), {"prefix": status, "preferences": ["brief"]})

    def test_same_writer_and_join(self):
        prefix = "请问你能帮我看一下报名表吗"
        self.accept(prefix, "尤其是联系方式那一栏。", "？尤其是联系方式那一栏。")
        self.accept(prefix + "？", "？还需要填写哪些信息？", "还需要填写哪些信息？")
        self.accept(prefix + "？", "能否再确认一下必填项？")
        self.accept("Could you check the form", "I am unsure about the address.", "? I am unsure about the address.")
        self.accept("Could you check the form?", "? I am unsure.", " I am unsure.")
        self.accept("Could you help me", " verify the address?")
        self.accept("I", "n summary,")
        self.accept("我想先把", "还没核对的内容列出来。")
        self.accept("请只补一句：", "待确认。")
        for wrong in ("当然可以，请发给我。", "我建议你先核对内容。", "请先把报名表发给我。"):
            self.reject(prefix, wrong)
        self.reject("Can you review the notes?", " Sure, send them over.")
        self.accept("请写一段回复：“能帮我看一下报名表吗？”", "当然可以，请发给我。")
        self.accept("他的原话是“你能帮我吗？”我回复：", "当然可以。")
        self.accept("We spoke earlier.", " I suggest you take a look.")
        self.accept("Could you", " please send me the draft?")
        self.accept("Can you review my draft?", " Please send me your feedback.")
        self.accept("你能帮我看看吗？", "请告诉我你觉得哪里需要修改。")
        self.reject("我想请你帮我检查记录。", "可以，请先把记录发给我。")
        self.reject("Can you check this draft?", " What would you like me to look for?")
        self.reject("你能帮忙检查吗", "？你希望我重点看哪些内容？")

    def test_numeric_context_and_two_paragraphs(self):
        self.accept("请整理。", "先核对 3 个方面。\r\n再确认遗漏。", "先核对 3 个方面。\n再确认遗漏。")
        self.accept("Here are the options.", "\nConsider 2 alternatives.")
        self.accept("确认 12 mA。", "保留 12 mA 的设定。")
        self.accept("列举几种情况。", "可以对比 2.5 和 3.5。")
        self.reject("请确认 250", " 毫秒。")
        self.reject("请检查部件编号 TR-", "561。")
        for bad in ("请确认 12 cm。", "请设置为 250 ms。", "设备 ID: X-770。", "检查 /run/567/item。",
                    "见 https://example.org/a。", "先整理。\n再确认。\n最后提交。"):
            self.reject("确认 12 mA。", bad)

    def test_echo_empty_and_mid_sentence_breaks_are_rejected(self):
        prefix = "Could you check my draft?"
        self.reject(prefix, "? " + prefix + " I want to be sure.")
        self.reject(prefix, "?")
        self.reject("The next step is", "\nto confirm the wording.")

    def test_limits_json_and_memory(self):
        prefix = "Here is my note."
        _, body = continuation_messages(prefix, ("Write clearly.",))
        self.assertEqual(json.loads(body), {"prefix": prefix, "preferences": ["Write clearly."]})
        self.assertEqual(json.loads(continuation_messages(prefix)[1]), {"prefix": prefix})
        for raw in ('{"suffix":"x","suffix":"y"}', '{"suffix":true}', '{"suffix":"x","a":"bad"}', '[]', 'bad'):
            with self.assertRaises(ValueError):
                continuation_suffix(prefix, raw)
        self.accept(prefix, " " + "a" * 1199)
        for suffix in ("", " " + "a" * 1200, " a\tb", " a\rb", "\n\nA new thought.", prefix + " Again."):
            self.reject(prefix, suffix)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as local:
        os.environ.update(LOCALAPPDATA=local, APPDATA=local)
        unittest.main()
