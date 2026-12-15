"""Isolated voice integration. No Windows audio device, provider or clipboard is opened."""
from __future__ import annotations

import ctypes as ct
from collections import defaultdict
from unittest import TestCase
from unittest.mock import Mock, patch

from test_manual_draft import ManualFixture
import local_voice as voice


class VoiceTests(ManualFixture):
    def setUp(self):
        super().setUp()
        # No test, even a failing one, can reach the operating system's mic API.
        bound = patch.object(voice, "_api", side_effect=AssertionError("microphone forbidden"))
        self.api = bound.start()
        self.addCleanup(bound.stop)
        self.core._selection_target = Mock(side_effect=AssertionError("selection forbidden"))
        self.core.get_clipboard_text = Mock(side_effect=AssertionError("clipboard forbidden"))
        self.core.set_clipboard_text = Mock(side_effect=AssertionError("clipboard forbidden"))
        self.core.optimize_manual_text = Mock(side_effect=AssertionError("no send"))
        assets = patch.object(voice.voice_assets, "status", return_value="idle")
        assets.start()
        self.addCleanup(assets.stop)
        self.enter_draft()
        self.queue = []
        self.runtime.submit = self.queue.append

    def tearDown(self):
        self.api.assert_not_called()
        self.core.get_clipboard_text.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.core._selection_target.assert_not_called()
        self.core.optimize_manual_text.assert_not_called()
        self.runtime.dispose()

    def view(self):
        return self.runtime.models["settings"]["values"]

    def voice(self, command, **fields):
        fields.setdefault("token", self.view()["manual_token"])
        self.intent("settings", "voice_input", command=command, **fields)

    def test_busy_no_send_or_duplicate_and_append_before_edit(self):
        draft = "原来的文字  "
        self.keys = defaultdict(lambda: "managed")
        self.voice("start", text=draft)
        job = self.runtime.voice.job
        self.assertEqual(self.view()["voice_state"], "opening")
        self.voice("start", text="unexpected duplicate")
        self.intent("settings", "manual_send", text=draft, token=self.view()["manual_token"])
        self.assertEqual(len(self.queue), 1)
        self.assertEqual(self.view()["manual_text"], draft)

        def simulated(stage):
            stage("recording")
            self.assertEqual(self.view()["voice_state"], "recording")
            self.voice("stop")
            self.assertTrue(job.stop_event.is_set())
            stage("transcribing")
            return "请检查 Python 脚本"

        job.run = simulated
        self.queue.pop()()
        self.assertEqual(self.view()["voice_state"], "added")
        self.assertEqual(self.view()["manual_text"], draft + "\n请检查 Python 脚本")
        self.nav("providers", self.view()["manual_text"] + "。", True)
        self.assertNotIn("manual_text", self.view())
        self.nav("draft")
        self.assertEqual(self.view()["manual_text"], draft + "\n请检查 Python 脚本。")
        self.assertEqual(self.view()["voice_state"], "idle")

    def test_stop_cancel_close_and_late_result(self):
        first = self.view()["manual_token"]
        self.voice("start", text="保留原稿")
        old = self.runtime.voice.job
        self.voice("cancel")
        self.assertTrue(old.stop_event.is_set())
        old.run = lambda stage: "迟到的内容"
        self.voice("start", text="意外重播", token=first)
        self.assertIsNone(self.runtime.voice.job)
        self.voice("start", text="第二版")
        self.queue.pop(0)()
        self.assertEqual(self.view()["manual_text"], "第二版")
        job = self.runtime.voice.job
        self.intent("settings", "dismiss", draft="第二版")
        self.assertTrue(job.stop_event.is_set())
        job.run = lambda stage: "窗口关闭后才到"
        self.queue.pop()()
        self.assertNotIn("settings", self.runtime.surface_ids)
        self.assertEqual(self.enter_draft()["manual_text"], "第二版")

    def test_errors_never_lose_text_and_never_start_after_navigation(self):
        for code in ("denied", "no_device", "busy", "missing", "too_short", "quiet",
                     "capture_failed", "engine", "timeout"):
            self.voice("start", text="原稿\n  已有内容")
            self.runtime.voice.job.run = Mock(side_effect=voice.VoiceError(code))
            self.queue.pop()()
            self.assertEqual(self.view()["voice_state"], code)
            self.assertEqual(self.view()["manual_text"], "原稿\n  已有内容")
        self.voice("start", text="编辑过")
        running = self.runtime.voice.job
        token = self.view()["manual_token"]
        self.nav("general", "编辑过", True)
        self.assertTrue(running.stop_event.is_set())
        self.queue.pop()()
        self.intent("settings", "voice_input", command="start", text="", token=token)
        self.assertFalse(self.queue)
        self.assertEqual(self.runtime.manual_draft, "编辑过")

    def test_empty_draft_succeeds_and_overflow_never_truncates(self):
        self.voice("start", text="")
        self.runtime.voice.job.run = lambda stage: "my first draft"
        self.queue.pop()()
        self.assertEqual(self.view()["manual_text"], "my first draft")
        draft = "x" * (self.view()["manual_max"] - 1)
        self.voice("start", text=draft)
        self.runtime.voice.job.run = lambda stage: "more"
        self.queue.pop()()
        self.assertEqual(self.view()["voice_state"], "full")
        self.assertEqual(self.view()["manual_text"], draft)

    def test_pack_import_rejects_missing_model_stale_token_and_no_dialog_source(self):
        draft = "保留原稿"
        with patch.object(voice.voice_assets, "status", return_value="missing"), \
                patch.object(voice.voice_assets, "install") as install:
            self.voice("start", text=draft)
            self.assertIsNone(self.runtime.voice.job)
            self.assertFalse(self.queue)
            self.assertEqual(self.view()["voice_state"], "missing")
            self.assertEqual(self.view()["manual_text"], draft)
            self.voice("install", text="被篡改的文本", source="fixture-model", token="stale-token")
            self.voice("install", text="被篡改的文本")
            self.assertFalse(self.queue)
            self.assertIsNone(self.runtime.voice.job)
            self.assertEqual(self.view()["voice_state"], "missing")
            self.assertEqual(self.view()["manual_text"], draft)
            install.assert_not_called()

    def test_pack_import_updates_view_without_start_and_failures_keep_draft(self):
        draft = "保留原稿"
        with patch.object(voice.voice_assets, "install") as install, \
                patch.object(voice, "Dictation", side_effect=AssertionError("auto-start")) as dictation:
            self.voice("install", text=draft, source="fixture-model")
            self.assertEqual(len(self.queue), 1)
            install.assert_not_called()
            self.assertEqual(self.view()["voice_state"], "installing")
            self.queue.pop()()
            install.assert_called_once()
            self.assertIsNone(self.runtime.voice.job)
            self.assertFalse(self.queue)
            self.assertEqual(self.view()["voice_state"], "installed")
            self.assertEqual(self.view()["manual_text"], draft)
            dictation.assert_not_called()
            self.core.optimize_manual_text.assert_not_called()
            for error, expected in ((RuntimeError("bad pack"), "install_failed"),
                                    (ValueError("bad version"), "incompatible")):
                install.reset_mock()
                install.side_effect = error
                self.voice("install", text=draft, source="fixture-model")
                self.queue.pop()()
                self.assertEqual(self.view()["voice_state"], expected)
                self.assertEqual(self.view()["manual_text"], draft)
                self.assertIsNone(self.runtime.voice.job)
                self.assertFalse(self.queue)
                install.assert_called_once()

    def test_late_pack_import_after_cancel_or_navigation_leaves_next_draft_untouched(self):
        with patch.object(voice.voice_assets, "install") as install:
            self.voice("install", text="第一版草稿", source="fixture-model")
            cancelled = self.runtime.voice.job
            old_work = self.queue.pop(0)
            self.voice("cancel")
            self.assertTrue(cancelled.cancelled.is_set())
            self.enter_draft("第二版草稿")
            before = self.view()
            old_work()
            self.assertEqual(install.call_count, 1)
            after = self.view()
            self.assertEqual((after["manual_text"], after["voice_state"], after["manual_token"]),
                             (before["manual_text"], before["voice_state"], before["manual_token"]))
            self.assertEqual(after["manual_text"], "第二版草稿")
            self.assertIsNone(self.runtime.voice.job)

            self.voice("install", text="第二版草稿", source="fixture-model")
            navigated = self.runtime.voice.job
            work = self.queue.pop(0)
            self.nav("providers", "第二版草稿", True)
            self.assertTrue(navigated.cancelled.is_set())
            self.enter_draft("第三版草稿")
            before = self.view()
            work()
            self.assertEqual(install.call_count, 2)
            after = self.view()
            self.assertEqual((after["manual_text"], after["voice_state"], after["manual_token"]),
                             (before["manual_text"], before["voice_state"], before["manual_token"]))
            self.assertEqual(after["manual_text"], "第三版草稿")
            self.assertIsNone(self.runtime.voice.job)
            self.assertFalse(self.queue)


class NativeBoundaryTests(TestCase):
    def test_partial_buffer_flushes_before_decode_and_is_cleared(self):
        api = Mock()
        api.waveInGetNumDevs.return_value = 1
        for op in ("waveInOpen", "waveInPrepareHeader", "waveInAddBuffer", "waveInStart",
                   "waveInUnprepareHeader", "waveInClose", "waveInGetID", "waveInGetDevCapsW", "waveInReset"):
            getattr(api, op).return_value = 0
        sample = b"\x00\x10\x00\xf0" * 8000
        def flush(handle, *args):
            header = api.waveInAddBuffer.call_args[0][1]._obj
            ct.memmove(header.data, sample, len(sample))
            header.used = len(sample)
            header.flags |= voice.WHDR_DONE
            return 0
        api.waveInStop.side_effect = flush
        job = voice.Dictation()
        stages = []
        retained = []
        def stage(name):
            stages.append(name)
            if name == "recording":
                job.stop()
        def decode(pcm):
            api.waveInClose.assert_called_once()
            self.assertEqual(pcm, sample)
            retained.append(pcm)
            return "fixture"
        job._decode = decode
        with patch.object(voice, "_api", return_value=api), patch.object(voice, "_denied", return_value=False), \
                patch.object(job, "_components"):
            self.assertEqual(job.run(stage), "fixture")
        self.assertEqual(stages, ["recording", "transcribing"])
        self.assertFalse(any(retained[0]))
        api.waveInUnprepareHeader.assert_called_once()
        self.assertEqual((ct.sizeof(voice._Format), ct.sizeof(voice._Buffer)), (18, 48))

    def test_denial_absent_device_and_no_speech(self):
        with patch.object(voice, "_denied", return_value=True), patch.object(voice, "_api") as dll:
            with self.assertRaisesRegex(voice.VoiceError, "denied"):
                voice._capture(voice.Dictation(), Mock())
            dll.assert_not_called()
        with patch.object(voice, "_denied", return_value=False), patch.object(voice, "_api") as dll:
            dll.return_value.waveInGetNumDevs.return_value = 0
            with self.assertRaisesRegex(voice.VoiceError, "no_device"):
                voice._capture(voice.Dictation(), Mock())
            dll.return_value.waveInOpen.assert_not_called()
        for audio, failure in ((bytearray(10), "too_short"), (bytearray(64000), "quiet")):
            with self.assertRaisesRegex(voice.VoiceError, failure):
                voice._validate_audio(audio)
