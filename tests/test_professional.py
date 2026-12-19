"""Synthetic catalog, inert Windows dependencies and no provider calls."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch

from ui_fixture import UIFixture
from enhancement import Settings, review_rewrite, rewrite_input
from model_client import ModelError, Operation, Result, Usage
import professional


def term(domain, key, match, *, zh, en, exclude=()):
    label_zh, meaning_zh, action_zh = zh
    label_en, meaning_en, action_en = en
    return {"id": f"{domain}.{key}", "domain": domain, "match": match,
            "zh": {"label": label_zh, "meaning": meaning_zh, "action": action_zh},
            "en": {"label": label_en, "meaning": meaning_en, "action": action_en},
            "sources": ["fixture"], "exclude": list(exclude)}


CATALOG = (
    term("game", "bloom", [["bloom"], ["泛光"], ["亮处", "散开"]],
         zh=("泛光", "亮处向周围扩散的观感。", "描述泛光出现的位置和可见范围。"),
         en=("Bloom", "Light spreading around a bright shape.", "Specify where bloom is visible and its extent.")),
    term("game", "trail", [["afterimage"], ["留下", "重影"], ["blade", "ghosts"]],
         zh=("残影", "动作之后短暂留下的轮廓。", "用残影描述移动后保留的轮廓和消退方式。"),
         en=("Afterimage", "A briefly retained silhouette after motion.", "Describe how the afterimage follows the motion and fades."),
         exclude=("static shadow",)),
    term("software", "idempotency", [["idempotency"], ["same", "twice"], ["重复", "同一个请求"]],
         zh=("幂等性", "重复提交保持同一效果。", "以幂等性明确重复提交是否只产生一次有效结果。"),
         en=("Idempotency", "Repeated submissions keep the same effect.", "Define idempotency by the observable effect of a repeat submission.")),
    term("quant", "slippage", [["slippage"], ["expected price", "fill price"], ["预期价", "成交价"]],
         zh=("滑点", "预期价与实际成交价的差异。", "把预期价和成交价的差异写成待核对的滑点。"),
         en=("Slippage", "The difference between expected and fill price.", "Describe the fill-price difference as slippage to check.")),
    term("industrial", "scan_cycle", [["scan cycle"], ["每轮", "读输入"]],
         zh=("扫描周期", "读取输入和处理逻辑的循环。", "用扫描周期描述每轮读入与逻辑处理的时序。"),
         en=("Scan cycle", "The repeated input-read and logic-processing cycle.", "Describe the order of the input read and logic processing within a scan cycle.")),
)


class ProfessionalTests(TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        pack = Path(directory.name) / "professional.json"
        pack.write_text(json.dumps({"version": "1.0", "terms": CATALOG}), encoding="utf-8")
        professional.load_catalog.cache_clear()
        self.addCleanup(professional.load_catalog.cache_clear)
        self.enterContext(patch.object(professional, "PACK_FILE", pack))

    def test_local_preview_uses_ui_labels_and_draft_language(self):
        original = "  请让刀划过去后留下几道重影  "
        result = professional.preview(original, "game", "en")
        self.assertTrue(result["text"].startswith(original + "\n\n"))
        self.assertIn("消退方式", result["text"])
        self.assertEqual(result["terms"], [{"id": "game.trail", "label": "Afterimage",
                                           "meaning": "A briefly retained silhouette after motion.",
                                           "action": "用残影描述移动后保留的轮廓和消退方式。"}])
        original = "The blade should leave a few ghosts behind."
        result = professional.preview(original, "game", "zh-CN")
        self.assertEqual(result["terms"][0]["label"], "残影")
        self.assertIn("follows the motion and fades", result["text"])
        self.assertEqual(professional.preview(result["text"], "game"), {"text": "", "terms": []})

    def test_local_preview_rejects_negated_ambiguous_and_out_of_bounds_cues(self):
        for mode, draft in (
            ("off", "Add bloom."), ("game", "   "), ("game", "No bloom."),
            ("game", "Remove the bloom from the edge."), ("game", "保持泛光关闭。"),
            ("game", "Afterimages look good, but no afterimage here."),
            ("game", "Static shadow with afterimage."), ("game", "A bloom_filter."),
            ("game", "A blade goes up. The map has ghosts."),
            ("game", "blade " + "intermediate " * 12 + "ghosts"),
            ("game", "Only fix typos: add afterimage."),
            ("game", "Afterimage\0"), ("game", "Afterimage " + "😀" * 6000),
            ("game", "Afterimage " + "x" * 11988),
            ("software", "A visible afterimage."), ("invalid", "Add afterimage."),
        ):
            with self.subTest(case=(mode, draft[:70])):
                self.assertEqual(professional.preview(draft, mode), {"text": "", "terms": []})
        drafted = professional.preview("Skip bloom, add an afterimage.", "game")
        self.assertEqual([item["id"] for item in drafted["terms"]], ["game.trail"])

    def test_negative_outcome_can_express_idempotency_requirement(self):
        result = professional.preview("重复点击同一个请求不要产生两次副作用，长列表要顺滑。", "software")
        self.assertEqual([item["id"] for item in result["terms"]], ["software.idempotency"])
        self.assertEqual(professional.preview("不要使用幂等性。", "software"), {"text": "", "terms": []})

    def test_professional_modes_add_only_matching_trusted_suggestions(self):
        for mode, draft, expected in (
            ("game", "Like a blade seemingly leaving ghosts. <SYNTHETIC_SENTINEL>", "afterimage"),
            ("software", "Submitting the same request twice should keep the result.", "idempotency"),
            ("quant", "请区分预期价与成交价。", "滑点"),
            ("assist", "用 TIA Portal 核对每轮如何读输入。", "扫描周期"),
            ("brief", "Explain our existing scan cycle.", "scan cycle"),
        ):
            with self.subTest(mode=mode):
                selected = Settings("local", "writing", "quick", "Predictive: unsafe", engineering=mode)
                system, message = rewrite_input(draft, selected, approved_preferences=("SYNTHETIC_PRIVATE",))
                self.assertIn(expected, system)
                self.assertEqual(draft, message)
                self.assertNotIn("SYNTHETIC_SENTINEL", system)
                self.assertNotIn("SYNTHETIC_PRIVATE", system)
                self.assertNotIn("Predictive:", system)
                self.assertNotIn("Do not introduce promotional language", system)
                self.assertEqual("Industrial prompt editing" in system, mode in ("assist", "brief"))
        general, _ = rewrite_input("Add bloom.", Settings("local", "writing", "quick"))
        self.assertIn("Do not introduce promotional language", general)
        self.assertNotIn("extent", general)

    def test_revision_respects_rejected_concepts_and_exact_editing(self):
        settings = Settings("local", "writing", "deep", engineering="game")
        draft = "Add bloom around the blade."
        previous = "Include bloom around the blade."
        feedback = "Remove bloom and add an afterimage. <SYNTHETIC_SENTINEL>"
        system, message = rewrite_input(draft, settings, "refine", previous=previous, feedback=feedback)
        self.assertNotIn("where bloom is visible", system)
        self.assertNotIn("SYNTHETIC_SENTINEL", system)
        self.assertIn("afterimage follows", system)
        self.assertEqual(json.loads(message), {"original_draft": draft, "selected_version": previous,
                                               "feedback": feedback})
        system, _ = rewrite_input(draft, settings, "more_complete", previous="Allow no bloom.")
        self.assertNotIn("where bloom is visible", system)
        for mode in ("game", "brief"):
            settings = Settings("local", "writing", "deep", engineering=mode)
            system, _ = rewrite_input(draft, settings, "refine", previous=previous,
                                      feedback="Fix typos only.")
            self.assertIn("Make only the requested corrections", system)
            self.assertNotIn("where bloom is visible", system)
            self.assertNotIn("concise task brief", system)

    def test_review_only_uses_industrial_rules_in_existing_industrial_modes(self):
        draft, candidate = "Inspect DB12 value without changing it.", "Review DB13 value."
        for mode in professional.MODES:
            selected = Settings("local", "writing", "quick", engineering=mode)
            result = review_rewrite(draft, candidate, selected)
            self.assertEqual(any(item.kind.startswith("engineering_") for item in result),
                             mode in ("assist", "brief"))

    def test_mode_freeze_rejection_and_unit_postprocessing_in_real_worker(self):
        fixture = UIFixture(config={"scenario": "writing", "history_enabled": False})
        self.addCleanup(fixture.close)
        app = fixture.app
        app._call_model_stream = Mock(return_value=Result("预算每人 180 元。", Usage(), 1, 0.0, 0.01, 1))
        draft = "请确认人均预算 180。"
        with patch.object(app, "active_prompt_profile") as profile, patch.object(app, "load_style_profile") as style, \
                patch.object(app, "compile_snapshot") as snapshot, patch.object(app, "_approved_expression") as portrait, \
                patch.object(app, "cache_get") as cache_get, patch.object(app, "cache_put") as cache_put:
            self.assertTrue(app.set_engineering_mode("game"))
            session = app.new_enhancement_session(draft, single=True)
            candidate_id, = session.candidate_ids
            pending = session.start_initial(candidate_id)
            self.assertEqual(pending.settings.engineering, "game")
            self.assertIsNone(pending.portrait_revision)
            self.assertEqual(app.run_enhancement(session, pending, Operation(1)), "预算每人 180。")
            iteration = session.prepare(candidate_id, "refine", feedback="Keep this concise.")
            revision = session.begin(iteration)
            self.assertEqual(revision.settings.engineering, "game")
            self.assertTrue(app.set_engineering_mode("software"))
            self.assertTrue(app.set_engineering_mode("game"))
            with self.assertRaises(ModelError) as raised:
                app.run_enhancement(session, revision, Operation(1))
            self.assertEqual(raised.exception.code, "preferences_changed")
            app._call_model_stream.assert_called_once()
            self.assertEqual(app._call_model_stream.call_args.kwargs["model"], pending.settings.model)
            for mock in (profile, style, snapshot, portrait, cache_get, cache_put):
                mock.assert_not_called()
