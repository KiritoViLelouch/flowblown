"""Native Windows winmm ABI tests for local_voice. No microphone is opened."""
import ctypes as ct
from ctypes import wintypes as wt
from pathlib import Path
import sys
import unittest
from unittest import mock

import local_voice


if sys.platform == "win32":
    GET_ID = ct.WINFUNCTYPE(wt.UINT, wt.HANDLE, ct.POINTER(wt.UINT))
    GET_CAPS = ct.WINFUNCTYPE(
        wt.UINT, ct.c_size_t, ct.POINTER(local_voice._Caps), wt.UINT
    )


@unittest.skipUnless(sys.platform == "win32", "Windows winmm ABI")
class WinmmAbiTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(local_voice, "_denied", return_value=False)
        self.addCleanup(patcher.stop)
        patcher.start()

    def _api(self, get_id_code=0, caps_code=0, name="Microphone"):
        api = local_voice._api()

        @GET_ID
        def get_id(device, index):
            index[0] = 7
            return get_id_code

        # ctypes does not propagate assertions raised inside callbacks.
        calls = []
        expected = [] if get_id_code else [(7, ct.sizeof(local_voice._Caps))]
        self.addCleanup(self.assertEqual, calls, expected)

        @GET_CAPS
        def get_caps(device_id, caps, size):
            calls.append((device_id, size))
            if not caps_code:
                caps.contents.name = name
            return caps_code

        api.waveInGetID = get_id
        api.waveInGetDevCapsW = get_caps
        return api

    def test_real_caps_rejects_invalid_device_id(self):
        api = local_voice._api()

        @GET_ID
        def get_id(device, index):
            index[0] = 0xFFFFFFFE
            return 0

        self.assertIs(api.waveInGetDevCapsW.argtypes[0], ct.c_size_t)
        api.waveInGetID = get_id
        with self.assertRaises(local_voice.VoiceError) as caught:
            local_voice._input_is_output(api, wt.HANDLE(1))
        self.assertEqual(caught.exception.args, ("no_device",))

    def test_typed_caps_detects_output_names(self):
        cases = (
            ("Microphone (USB Audio)", False),
            ("Stereo Mix (Realtek)", True),
            ("立体声混音 (Realtek)", True),
            ("What U Hear", True),
        )
        for name, expected in cases:
            with self.subTest(name=name):
                api = self._api(name=name)
                self.assertIs(
                    local_voice._input_is_output(api, wt.HANDLE(1)), expected
                )

    def test_failure_classes(self):
        for get_id_code, caps_code, status in (
            (2, 0, "no_device"),
            (3, 0, "no_device"),
            (6, 0, "no_device"),
            (4, 0, "busy"),
            (1, 0, "capture_failed"),
            (0, 2, "no_device"),
            (0, 4, "busy"),
            (0, 1, "capture_failed"),
            (0x80070005, 0, "denied"),
        ):
            with self.subTest(get_id=get_id_code, caps=caps_code):
                api = self._api(get_id_code=get_id_code, caps_code=caps_code)
                with self.assertRaises(local_voice.VoiceError) as caught:
                    local_voice._input_is_output(api, wt.HANDLE(1))
                self.assertEqual(caught.exception.args, (status,))

        api = self._api(get_id_code=5)
        with self.assertRaises(local_voice.VoiceError) as caught:
            local_voice._input_is_output(api, wt.HANDLE(1))
        self.assertEqual(caught.exception.args, ("capture_failed",))

        with mock.patch.object(local_voice, "_denied", return_value=True):
            with self.assertRaises(local_voice.VoiceError) as caught:
                local_voice._input_is_output(api, wt.HANDLE(1))
        self.assertEqual(caught.exception.args, ("denied",))

    def test_unicode_model_folder_is_passed_via_wide_working_directory(self):
        session = local_voice.Dictation()
        engine = Path("C:/FlowBlown/runtime/voice")
        model = Path("C:/合成 目录/语音") / local_voice.voice_assets.MODEL
        with mock.patch.object(session, "_components", return_value=(engine, model)), \
                mock.patch.object(local_voice.subprocess, "Popen") as popen:
            popen.return_value.communicate.return_value = (b"sample", None)
            popen.return_value.returncode = 0
            self.assertEqual(session._decode(bytearray(3200)), "sample")
        args = popen.call_args.args[0]
        self.assertEqual(args[0], str(engine / local_voice.voice_assets.CLI))
        self.assertEqual(args[args.index("-m") + 1], model.name)
        self.assertEqual(popen.call_args.kwargs["cwd"], model.parent)

    def test_argument_error_is_capture_failed(self):
        session = local_voice.Dictation()
        stages = []
        with mock.patch.object(session, "_components"), mock.patch.object(
            local_voice, "_capture", side_effect=ct.ArgumentError("ABI mismatch")
        ), mock.patch.object(session, "_decode") as decode:
            with self.assertRaises(local_voice.VoiceError) as caught:
                session.run(stages.append)
        self.assertEqual(caught.exception.args, ("capture_failed",))
        self.assertEqual(stages, [])
        decode.assert_not_called()


if __name__ == "__main__":
    unittest.main()
