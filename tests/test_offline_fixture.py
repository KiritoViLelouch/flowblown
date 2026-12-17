"""Exercise the offline Windows reply adapter without starting an application."""
import importlib.util
import json
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

import enhancement


def _load_fixture():
    fixture_path = ROOT / "tools" / "rc_launch.py"
    spec = importlib.util.spec_from_file_location("rc_launch_offline_fixture_test", fixture_path)
    if spec is None or spec.loader is None:
        raise RuntimeError("unable to load offline fixture")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FIXTURE = _load_fixture()
CANDIDATE = FIXTURE.offline_candidate
REWRITE_TEXT = "请审阅这份示例说明，并给出两项可以验证的改进建议。"
FEEDBACK_TEXT = "请先给出结论，再列出两项可以验证的改进建议。"


class OfflineFixtureContinuationTests(unittest.TestCase):
    def invoke(self, wire):
        request = SimpleNamespace(data=json.dumps(wire, ensure_ascii=False).encode("utf-8"))
        response = CANDIDATE(request, timeout=5)
        return response.getvalue().decode("utf-8")

    def continuation_wire(self, prefix, preferences=(), stream=False):
        system, user = enhancement.continuation_messages(prefix, preferences)
        return {
            "messages": [
                {"role": "system", "content": system},
                {"role": "user", "content": user},
            ],
            "stream": stream,
        }

    def assert_plain_rewrite(self, raw_body, expected):
        body = json.loads(raw_body)
        self.assertEqual(len(body["choices"]), 1)
        choice = body["choices"][0]
        self.assertEqual(choice["finish_reason"], "stop")
        self.assertIn("message", choice)
        self.assertEqual(choice["message"]["content"], expected)

    def assert_suffix_response(self, raw_body, prefix, expect_chinese):
        body = json.loads(raw_body)
        self.assertIsInstance(body, dict)
        self.assertEqual(len(body["choices"]), 1)
        choice = body["choices"][0]
        self.assertEqual(choice["finish_reason"], "stop")
        self.assertIn("message", choice)
        self.assertNotIn("delta", choice)
        content = choice["message"]["content"]
        self.assertIsInstance(content, str)
        parsed = json.loads(content)
        self.assertIsInstance(parsed, dict)
        self.assertEqual(set(parsed), {"suffix"})
        suffix = parsed["suffix"]
        self.assertIsInstance(suffix, str)
        self.assertTrue(suffix.strip())
        self.assertNotEqual(suffix, prefix)
        self.assertNotIn(prefix, suffix)
        self.assertFalse(any(ch.isdigit() for ch in suffix))
        if expect_chinese:
            self.assertTrue(any("\u4e00" <= ch <= "\u9fff" for ch in suffix))
        else:
            self.assertFalse(any("\u4e00" <= ch <= "\u9fff" for ch in suffix))
        helper_suffix = enhancement.continuation_suffix(prefix, content)
        self.assertIsInstance(helper_suffix, str)
        self.assertTrue(helper_suffix.strip())

    def test_chinese_continuation_returns_strict_suffix_json(self):
        prefix = "项目已经完成第一阶段，目前正在整理评审意见。"
        raw_body = self.invoke(self.continuation_wire(prefix))
        self.assert_suffix_response(raw_body, prefix, True)

    def test_english_continuation_returns_strict_suffix_json(self):
        prefix = "The draft explains the first milestone and leaves the review notes open."
        raw_body = self.invoke(self.continuation_wire(prefix))
        self.assert_suffix_response(raw_body, prefix, False)

    def test_multiline_continuation_with_preferences_and_no_echo(self):
        prefix = "First line of the draft.\n\nSecond line asks for a clearer closing."
        preferences = ("keep the author voice", "do not repeat the draft")
        raw_body = self.invoke(self.continuation_wire(prefix, preferences))
        self.assert_suffix_response(raw_body, prefix, False)

    def test_feedback_and_streaming_envelope_stay_compatible(self):
        action = 'Please use this "feedback": make the opening more direct.'
        wire = {"messages": [{"role": "user", "content": action}], "stream": True}
        raw_body = self.invoke(wire)
        self.assertTrue(raw_body.startswith("data: "))
        self.assertTrue(raw_body.endswith("data: [DONE]\n\n"))
        data_lines = [
            line[6:]
            for line in raw_body.splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        self.assertEqual(len(data_lines), 1)
        body = json.loads(data_lines[0])
        self.assertEqual(len(body["choices"]), 1)
        choice = body["choices"][0]
        self.assertEqual(choice["finish_reason"], "stop")
        self.assertIn("delta", choice)
        self.assertNotIn("message", choice)
        self.assertEqual(choice["delta"]["content"], FEEDBACK_TEXT)

    def test_nonstream_feedback_stays_plain(self):
        action = 'Apply this "feedback" and keep the result concise.'
        wire = {"messages": [{"role": "user", "content": action}], "stream": False}
        raw_body = self.invoke(wire)
        self.assert_plain_rewrite(raw_body, FEEDBACK_TEXT)

    def test_streaming_continuation_does_not_use_suffix_json(self):
        prefix = "这段草稿还需要补充结尾。"
        raw_body = self.invoke(self.continuation_wire(prefix, stream=True))
        self.assertTrue(raw_body.startswith("data: "))
        self.assertTrue(raw_body.endswith("data: [DONE]\n\n"))
        data_lines = [
            line[6:]
            for line in raw_body.splitlines()
            if line.startswith("data: ") and line != "data: [DONE]"
        ]
        self.assertEqual(len(data_lines), 1)
        body = json.loads(data_lines[0])
        choice = body["choices"][0]
        self.assertIn("delta", choice)
        self.assertEqual(choice["delta"]["content"], REWRITE_TEXT)

    def test_json_looking_rewrite_draft_is_not_a_continuation(self):
        draft = "A short draft that should be rewritten."
        user_content = json.dumps({"prefix": draft}, ensure_ascii=False)
        wire = {
            "messages": [
                {"role": "system", "content": "You rewrite drafts and return only the polished text."},
                {"role": "user", "content": user_content},
            ],
            "stream": False,
        }
        raw_body = self.invoke(wire)
        self.assert_plain_rewrite(raw_body, REWRITE_TEXT)

    def test_plain_input_is_not_a_continuation(self):
        wire = {
            "messages": [{"role": "user", "content": "Please review this plain sample."}],
            "stream": False,
        }
        raw_body = self.invoke(wire)
        self.assert_plain_rewrite(raw_body, REWRITE_TEXT)

    def test_wiring_through_the_local_model_client(self):
        from model_client import Client, Operation
        sample = "请检查活动通知，确认时间是否明确。\nReview the closing as well."
        client = Client(lambda _: "offline", open_request=CANDIDATE, retry=False)
        result = client.generate("opencode:gpt-6-luna", "continuation",
                                 *enhancement.continuation_messages(sample), stream=False,
                                 operation=Operation(timeout=6, max_attempts=1), output_limit=400)
        self.assertTrue(enhancement.continuation_suffix(sample, result.text).strip())
        self.assertEqual(result.attempts, 1)

    def test_malformed_continuation_like_content_falls_back_safely(self):
        system_sample, _ = enhancement.continuation_messages("示例")
        system_short, _ = enhancement.continuation_messages("short")
        cases = [
            (system_sample, '{"prefix": ""}'),
            (system_sample, "not json at all"),
            (system_short, '{"prefix": "short", "preferences": "concise"}'),
            (system_short, '{"prefix": "short", "extra": true}'),
        ]
        for system, content in cases:
            with self.subTest(content=content):
                wire = {
                    "messages": [
                        {"role": "system", "content": system},
                        {"role": "user", "content": content},
                    ],
                    "stream": False,
                }
                raw_body = self.invoke(wire)
                self.assert_plain_rewrite(raw_body, REWRITE_TEXT)


if __name__ == "__main__":
    unittest.main()
