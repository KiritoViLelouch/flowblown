"""Candidate dictation over the production bridge with inert recording and model transport."""

from unittest.mock import Mock, patch

from test_manual_draft import ManualFixture
from enhancement import Session, Settings
from undo_replacement import EditorState, utf16
from ui.contract.py.transport import ContractError, notification
from ui.web_voice import VoiceError


LUNA = "opencode:gpt-6-luna"
FLASH = "opencode:deepseek-v4.1-flash"
GEMINI = "gemini:gemini-3.1-flash-lite"
SPOKEN = "把交货说明换成两段，保留周五截止时间。"


class CandidateVoiceTests(ManualFixture):
    def setUp(self):
        super().setUp()
        self.jobs = []
        self.runtime.submit = self.jobs.append
        self.core.aoi_post = Mock()
        self.core.run_enhancement_worker = Mock()
        self.core._selection_target = Mock(side_effect=AssertionError("No selection action"))
        self.core.get_clipboard_text = Mock(side_effect=AssertionError("No clipboard read"))
        self.core.set_clipboard_text = Mock(side_effect=AssertionError("No clipboard write"))
        self.dictation = self.enterContext(patch("ui.web_voice.Dictation"))
        self.enterContext(patch("ui.web_voice.voice_assets.status", return_value="idle"))
        self.open_result()

    def tearDown(self):
        self.runtime.dispose()
        if not hasattr(self, "editor_watch"):
            self.core._selection_target.assert_not_called()
            self.core.get_clipboard_text.assert_not_called()
            self.core.set_clipboard_text.assert_not_called()

    def open_result(self, *, ready=True, target=None, validator=None):
        original = "Synthetic scheduling draft."
        self.session = Session(original, [Settings(LUNA, "writing", "quick", "") for _ in range(2)])
        for index, key in enumerate(self.session.candidate_ids, 1):
            pending = self.session.start_initial(key)
            if ready:
                self.session.finish(pending.ids, f"Synthetic candidate {index}.")
            else:
                self.session.fail(pending.ids, "connection_failed")
        self.runtime._open_picker(original, (400, 280), object(), target, self.session,
                                  source="selection" if target else "manual", validate_editor=validator)

    def model(self, surface="result"):
        return self.shell.model(surface)

    def voice(self, command, surface="result", *, hwnd=0, **extra):
        model = self.model(surface)
        args = dict(model["candidate_voice"]["binding"])
        args.update(extra)
        if hwnd:
            message = notification("intent", {"surface_id": self.runtime.surface_ids[surface],
                "name": "candidate_voice", "args": dict(args, command=command)}, "from_shell")
            self.runtime.receive(dict(message, source_window=hwnd))
        else:
            self.intent(surface, "candidate_voice", command=command, **args)

    def record(self, surface="result", text=SPOKEN, *, source=0, after_stop=lambda: None):
        self.voice("open", surface, hwnd=source)
        self.voice("start", surface, hwnd=source)
        job = self.dictation.return_value

        def run(stage):
            stage("recording")
            self.assertEqual(self.model(surface)["candidate_voice"]["state"], "recording")
            self.voice("stop", surface, hwnd=source)
            after_stop()
            stage("transcribing")
            return text

        job.run.side_effect = run
        self.jobs.pop(0)()
        return job

    def selected_editor(self, foreground=501):
        original = self.runtime.picker.original
        text = "Before · " + original + " · keep tail"
        start = len(utf16("Before · ")) // 2
        end = start + len(utf16(original)) // 2
        self.editor = EditorState((501, 502, 8, 7, 6, 5, "edit"), text, (start, end))
        self.editor_watch = Mock()
        self.core._watch_voice_editor = Mock(return_value=self.editor_watch)
        self.core.user32.GetForegroundWindow.return_value = foreground
        self.core._selection_target = Mock(return_value=self.TARGET)
        self.core._writeback_state = Mock(side_effect=lambda *_, **_kw: self.editor)
        self.core._is_visible_shell_window = Mock(return_value=True)
        guard = self.core._SelectionGuard(self.TARGET, None, self.editor)
        self.open_result(target=self.TARGET, validator=guard)
        self.core._apply_choice = Mock()
        return guard

    def test_passive_result_confirms_preview_once_without_model_or_clipboard(self):
        guard = self.selected_editor()
        self.record(text="Supplement.", source=501)
        voice = self.model()["candidate_voice"]
        self.assertEqual((voice["append_status"], voice["append_original"], voice["append_suffix"]),
                         ("ready", "Synthetic scheduling draft.", " Supplement."))
        self.core._apply_choice.assert_not_called()
        self.voice("append", hwnd=501)
        self.voice("append", hwnd=501, **voice["binding"])
        self.assertEqual(len(self.jobs), 1)
        self.jobs.pop()()
        args, kwargs = self.core._apply_choice.call_args
        self.assertEqual(args, (voice["append_original"], voice["append_suffix"], self.TARGET))
        self.assertEqual((kwargs["selection_guard"], kwargs["selection_append"]), (guard, True))
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_focus_loss_during_transcription_preserves_copy_even_if_original_editor_returns(self):
        self.selected_editor()

        def lose_focus():
            self.core.user32.GetForegroundWindow.return_value = 703
            self.editor_watch.valid.return_value = False
            self.runtime.tick()
            self.core.user32.GetForegroundWindow.return_value = 501

        self.record(source=501, after_stop=lose_focus)
        voice = self.model()["candidate_voice"]
        self.assertEqual((voice["append_status"], voice["transcript"]), ("detached", SPOKEN))
        self.assertNotIn("append_suffix", voice)
        self.voice("append", hwnd=501)
        self.assertEqual(self.jobs, [])
        self.core._apply_choice.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()
        self.core.get_clipboard_text = Mock(return_value=SPOKEN)
        self.core.set_clipboard_text.side_effect = None
        self.voice("copy_transcript", hwnd=501)
        self.core.set_clipboard_text.assert_called_once_with(SPOKEN)
        self.assertEqual(self.model()["candidate_voice"]["copy_status"], "copied")

    def test_tutorial_counts_verified_direct_append_and_its_undo_separately(self):
        tutorial = self.runtime.tutorial
        tutorial.epoch = object()
        self.selected_editor()
        self.record(text="Synthetic follow-up.", source=501)
        self.assertEqual(tutorial.completed, {"voice_transcript"})
        token = "fixture-voice-undo"
        self.core.undo_state.remaining = Mock(return_value=10)
        self.core._apply_choice.side_effect = lambda *args, report_outcome, **kwargs: report_outcome(
            "verified", "Fixture editor", token)
        self.voice("append", hwnd=501)
        self.assertNotIn("voice_append", tutorial.completed)
        self.jobs.pop()()
        self.assertEqual(tutorial.completed, {"voice_transcript", "voice_append"})
        self.core.undo_optimization = Mock(side_effect=lambda value:
            self.runtime.dispatch(("undo_result", value, "undo_restored")))
        self.intent("notice", "undo")
        self.assertNotIn("voice_append_undo", tutorial.completed)
        self.jobs.pop()()
        self.assertEqual(tutorial.completed, {"voice_transcript", "voice_append", "undo", "voice_append_undo"})
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_clipboard_refusal_keeps_its_reason_and_the_transcript(self):
        self.selected_editor()
        self.record(source=501)
        self.core._apply_choice.side_effect = lambda *args, report_outcome, **kwargs: report_outcome(
            "copy_only", "Synthetic editor", reason="clipboard_unsupported")
        self.voice("append", hwnd=501)
        self.jobs.pop()()
        voice = self.model()["candidate_voice"]
        self.assertEqual((voice["append_status"], voice["writeback_reason"], voice["transcript"]),
                         ("clipboard_unavailable", "clipboard_unsupported", SPOKEN))
        self.voice("append", hwnd=501)
        self.assertEqual(self.jobs, [])
        self.core.set_clipboard_text.assert_not_called()
        self.core.run_enhancement_worker.assert_not_called()

    def test_tutorial_voice_feedback_and_late_append_do_not_count_as_direct_append(self):
        tutorial = self.runtime.tutorial
        tutorial.epoch = object()
        self.record()
        self.voice("send")
        self.jobs.pop()()
        request = self.core.run_enhancement_worker.call_args.args[1]
        self.session.finish(request.ids, "Synthetic model feedback result.")
        self.runtime.dispatch(("session_event", request.ids, "success"))
        self.assertEqual(tutorial.completed, {"voice_transcript", "voice_rewrite"})

        self.selected_editor()
        self.record(text="Synthetic follow-up.", source=501)
        self.core.undo_state.remaining = Mock(return_value=10)
        self.core._apply_choice.side_effect = lambda *args, report_outcome, **kwargs: report_outcome(
            "verified", "Fixture editor", "fixture-voice-undo")
        self.voice("append", hwnd=501)
        tutorial.epoch = object()
        tutorial.completed.clear()
        self.jobs.pop()()
        self.assertEqual(tutorial.completed, set())

    def test_foreground_review_confirm_hands_back_only_to_origin_and_refuses_stale_worker(self):
        self.selected_editor(foreground=701)
        self.runtime.restore_editor = Mock(return_value=True)
        self.intent("result", "review", mode="refine")
        self.record("review", source=701)
        self.core._watch_voice_editor.assert_called_once_with(701, None)
        self.voice("append", "review", hwnd=701)
        self.runtime.restore_editor.assert_called_once_with(self.TARGET, source=701)
        self.intent("review", "select_candidate", index=1)
        self.jobs.pop()()
        self.core._apply_choice.assert_not_called()
        self.core.run_enhancement_worker.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_review_refusal_recovers_transcript_without_implicit_copy(self):
        self.selected_editor(foreground=701)
        self.intent("result", "review", mode="refine")
        self.record("review", source=701)
        self.runtime.restore_editor = Mock(return_value=False)
        self.voice("append", "review", hwnd=701)
        current = self.model("review")["candidate_voice"]
        self.assertEqual((current["append_status"], current["transcript"]), ("detached", SPOKEN))
        self.assertEqual(self.jobs, [])
        self.core._apply_choice.assert_not_called()
        self.core.set_clipboard_text.assert_not_called()

    def test_manual_voice_preview_has_no_local_target(self):
        self.record()
        voice = self.model()["candidate_voice"]
        self.assertEqual((voice["append_status"], voice["transcript"]), ("no_target", SPOKEN))
        self.voice("append")
        self.assertEqual(self.jobs, [])
        self.core.run_enhancement_worker.assert_not_called()

    def test_confirmed_voice_uses_bound_candidate_and_model_then_keeps_failed_text(self):
        initial = self.model()["candidates"][0]
        self.record()
        self.assertEqual(self.model()["candidate_voice"]["transcript"], SPOKEN)
        self.assertEqual(self.model()["candidates"][0]["candidate_token"], initial["candidate_token"])
        self.assertEqual(self.jobs, [])
        self.intent("result", "set_next_model", index=0, candidate_token=initial["candidate_token"],
                    generation_token=initial["generation_token"], model=FLASH)
        stale = dict(self.model()["candidate_voice"]["binding"])
        self.voice("send")
        self.voice("send", **stale)
        self.assertEqual(len(self.jobs), 1)
        self.jobs.pop()()
        request = self.core.run_enhancement_worker.call_args.args[1]
        self.assertEqual(request.settings.model, FLASH)
        self.assertEqual(request.feedback, SPOKEN)
        self.assertEqual(request.ids.candidate_id, self.session.candidate_ids[0])
        self.session.fail(request.ids, "connection_failed")
        self.runtime.dispatch(("session_event", request.ids, "error"))
        self.assertEqual(self.model()["candidate_voice"]["transcript"], SPOKEN)
        self.assertEqual(self.model()["candidates"][0]["candidate_token"], initial["candidate_token"])
        self.assertEqual(self.jobs, [])

    def test_switch_and_cancel_reject_late_audio_and_stale_control(self):
        self.voice("open")
        self.voice("start")
        stale = dict(self.model()["candidate_voice"]["binding"])
        self.voice("cancel")
        self.dictation.return_value.cancel.assert_called_once()
        self.dictation.return_value.run.return_value = "Stale capture"
        self.jobs.pop(0)()
        self.voice("start", **stale)
        self.assertEqual(self.jobs, [])
        self.voice("start")
        self.intent("result", "select_candidate", index=1)
        self.dictation.return_value.run.return_value = "Wrong candidate"
        self.jobs.pop(0)()
        self.assertFalse(self.model()["candidate_voice"]["open"])
        self.assertNotIn("transcript", self.model()["candidate_voice"])
        self.assertEqual(self.jobs, [])

    def test_refine_inserts_into_feedback_and_compact_edit_enters_refine(self):
        self.record()
        self.voice("edit")
        view = self.model("review")["candidate_voice"]
        self.assertEqual(self.model("review")["mode"], "refine")
        self.assertEqual(view["editor_text"], SPOKEN)
        self.assertFalse(self.model("review")["editing"])
        self.assertEqual(self.jobs, [])
        self.record("review")
        self.voice("edit", "review", feedback="Hand-typed requirement.")
        view = self.model("review")["candidate_voice"]
        self.assertEqual(view["editor_text"], "Hand-typed requirement.\n" + SPOKEN)

    def test_cross_provider_cancel_and_retry_keep_transcript_without_a_second_recording(self):
        self.record()
        baseline = self.model()["candidates"][0]
        self.intent("result", "set_next_model", index=0, candidate_token=baseline["candidate_token"],
                    generation_token=baseline["generation_token"], model=GEMINI)
        self.voice("send")
        self.assertEqual(self.jobs, [])
        self.intent("confirm", "dismiss")
        self.assertEqual(self.model()["candidate_voice"]["transcript"], SPOKEN)
        self.voice("send")
        self.intent("confirm", "accept")
        self.jobs.pop()()
        request = self.core.run_enhancement_worker.call_args.args[1]
        self.assertEqual((request.settings.model, request.feedback), (GEMINI, SPOKEN))
        self.session.fail(request.ids, "connection_failed")
        self.runtime.dispatch(("session_event", request.ids, "error"))
        result = self.model()["candidates"][0]
        self.intent("result", "retry", index=0, candidate_token=result["candidate_token"],
                    attempt=result["failure"]["attempt"])
        self.intent("confirm", "accept")
        self.jobs.pop()()
        retry = self.core.run_enhancement_worker.call_args.args[1]
        self.assertEqual((retry.settings.model, retry.feedback), (GEMINI, SPOKEN))
        self.assertNotEqual(request.ids, retry.ids)
        self.session.finish(retry.ids, "A revised delivery note.")
        self.runtime.dispatch(("session_event", retry.ids, "success"))
        self.assertEqual(self.model()["candidates"][0]["version"], 2)
        self.assertEqual(self.model()["candidates"][1]["version"], 1)
        self.assertNotIn("transcript", self.model()["candidate_voice"])
        self.assertFalse(self.model()["can_replace"])
        self.dictation.assert_called_once()

    def test_audio_errors_and_local_pack_dialog_do_not_send(self):
        self.voice("open")
        original = self.model()["candidates"]
        for error in ("denied", "no_device", "engine", "timeout"):
            self.voice("start")
            self.dictation.return_value.run.side_effect = VoiceError(error)
            self.jobs.pop()()
            current = self.model()["candidate_voice"]
            self.assertEqual(current["state"], error)
            self.assertNotIn("transcript", current)
            self.assertEqual(self.model()["candidates"], original)
        self.dictation.reset_mock()
        with patch("ui.web_voice.voice_assets.status", return_value="uninstalled") as status, \
                patch("ui.web_voice.voice_assets.install") as install:
            self.voice("start")
            self.assertEqual(self.model()["candidate_voice"]["state"], "uninstalled")
            self.voice("install")
            install.assert_not_called()
            self.voice("install", source="fixture-package.zip")
            self.assertEqual(self.model()["candidate_voice"]["state"], "installing")
            status.return_value = "idle"
            self.jobs.pop()()
            self.assertEqual(self.model()["candidate_voice"]["state"], "installed")
            install.assert_called_once()
        self.dictation.assert_not_called()
        self.core.run_enhancement_worker.assert_not_called()

    def test_rewrite_invalidates_transcription_and_capacity_preserves_prior_candidate(self):
        self.voice("open")
        self.voice("start")
        pending_voice = self.dictation.return_value
        binding = self.model()["candidate_voice"]["binding"]
        generation = {key: binding[key] for key in ("index", "candidate_token", "generation_token")}
        self.intent("result", "regenerate_candidate", **generation)
        pending_voice.cancel.assert_called_once()
        pending_voice.run.return_value = "Late after manual regeneration."
        self.jobs.pop(0)()
        self.assertNotIn("transcript", self.model()["candidate_voice"])
        self.jobs.pop()()
        regeneration = self.core.run_enhancement_worker.call_args.args[1]
        self.session.fail(regeneration.ids, "timeout")
        self.runtime.dispatch(("session_event", regeneration.ids, "error"))
        long_transcript = "字" * 4001
        self.record(text=long_transcript)
        self.assertEqual(self.model()["candidate_voice"]["state"], "full")
        self.voice("send")
        self.voice("edit")
        self.assertEqual(self.model()["candidate_voice"]["transcript"], long_transcript)
        self.assertEqual(self.model()["candidates"][0]["candidate_token"], binding["candidate_token"])
        self.assertEqual(self.jobs, [])

    def test_no_candidate_recovers_to_voice_draft_and_never_sends(self):
        self.open_result(ready=False)
        self.voice("open")
        self.assertEqual(self.model()["candidate_voice"]["state"], "unavailable")
        self.voice("start")
        self.voice("send")
        self.assertEqual(self.jobs, [])
        self.voice("draft")
        self.assertEqual(self.shell.model("settings")["page"], "draft")
        self.dictation.assert_not_called()


class CandidateVoiceContractTests(ManualFixture):
    def test_bridge_accepts_bound_intent_and_rejects_missing_generation_or_long_feedback(self):
        args = dict(command="send", index=0, candidate_token="session:slot:version", generation_token="gen",
                    token="voice")
        def intent(fields):
            return notification("intent", {"surface_id": "result-2", "name": "candidate_voice", "args": fields},
                                "from_shell")
        intent(args)
        for bad in ({key: value for key, value in args.items() if key != "generation_token"},
                    {**args, "feedback": "x" * 4001}, {**args, "index": 6}):
            with self.assertRaises(ContractError):
                intent(bad)
