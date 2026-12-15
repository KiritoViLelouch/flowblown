"""One user-initiated Windows dictation. No microphone, network or model work on import."""
from __future__ import annotations

import ctypes as ct
from ctypes import wintypes as wt
from io import BytesIO
import os
from pathlib import Path
import subprocess
import threading
import time
import wave

import voice_assets

RATE = 16_000
LIMIT_SECONDS = 60
MAX_BYTES = RATE * 2 * LIMIT_SECONDS
WHDR_DONE = 1
WAVE_MAPPER = 0xFFFFFFFF


class VoiceError(Exception):
    """Only a non-sensitive status code crosses the web bridge."""


class _Format(ct.Structure):
    _pack_ = 1
    _fields_ = [
        ("tag", wt.WORD), ("channels", wt.WORD), ("rate", wt.DWORD),
        ("bytes_per_second", wt.DWORD), ("align", wt.WORD),
        ("bits", wt.WORD), ("extra", wt.WORD),
    ]


class _Buffer(ct.Structure):
    _fields_ = [
        ("data", ct.c_void_p), ("capacity", wt.DWORD), ("used", wt.DWORD),
        ("user", ct.c_size_t), ("flags", wt.DWORD), ("loops", wt.DWORD),
        ("next", ct.c_void_p), ("reserved", ct.c_size_t),
    ]


class _Caps(ct.Structure):
    _fields_ = [
        ("manufacturer", wt.WORD), ("product", wt.WORD), ("version", wt.DWORD),
        ("name", wt.WCHAR * 32), ("formats", wt.DWORD), ("channels", wt.WORD),
        ("reserved", wt.WORD),
    ]


def _api():
    # Load from System32 only. WAVE_MAPPER selects the default input, never
    # an output capture API. Do not enumerate the user's devices at startup.
    api = ct.WinDLL("winmm.dll", winmode=0x800)
    signatures = {
        "waveInGetNumDevs": [],
        "waveInOpen": [ct.POINTER(wt.HANDLE), wt.UINT, ct.POINTER(_Format),
                       ct.c_size_t, ct.c_size_t, wt.DWORD],
        "waveInGetID": [wt.HANDLE, ct.POINTER(wt.UINT)],
        "waveInGetDevCapsW": [ct.c_size_t, ct.POINTER(_Caps), wt.UINT],
        "waveInPrepareHeader": [wt.HANDLE, ct.POINTER(_Buffer), wt.UINT],
        "waveInAddBuffer": [wt.HANDLE, ct.POINTER(_Buffer), wt.UINT],
        "waveInStart": [wt.HANDLE],
        "waveInStop": [wt.HANDLE],
        "waveInReset": [wt.HANDLE],
        "waveInUnprepareHeader": [wt.HANDLE, ct.POINTER(_Buffer), wt.UINT],
        "waveInClose": [wt.HANDLE],
    }
    for name, argtypes in signatures.items():
        func = getattr(api, name)
        func.argtypes = argtypes
        func.restype = wt.UINT
    return api


def _denied():
    import winreg
    base = r"SOFTWARE\Microsoft\Windows\CurrentVersion\CapabilityAccessManager\ConsentStore\microphone"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for key in (base, base + r"\NonPackaged"):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    if winreg.QueryValueEx(handle, "Value")[0] == "Deny":
                        return True
            except OSError:
                continue
    return False


def _check(code):
    if code:
        if code == 0x80070005 or _denied():
            raise VoiceError("denied")
        if code in (2, 3, 6):
            raise VoiceError("no_device")
        if code == 4:
            raise VoiceError("busy")
        raise VoiceError("capture_failed")


def _input_is_output(api, device):
    index, caps = wt.UINT(), _Caps()
    _check(api.waveInGetID(device, ct.byref(index)))
    _check(api.waveInGetDevCapsW(int(index.value), ct.byref(caps), ct.sizeof(caps)))
    name = caps.name.casefold()
    return any(s in name for s in ("stereo mix", "立体声混音", "立體聲混音", "what u hear", "loopback"))


def _capture(session, started):
    if _denied():
        raise VoiceError("denied")
    api = _api()
    if not api.waveInGetNumDevs():
        raise VoiceError("no_device")
    fmt = _Format(1, 1, RATE, RATE * 2, 2, 16, 0)
    device = wt.HANDLE()
    storage = ct.create_string_buffer(MAX_BYTES)
    header = _Buffer(ct.addressof(storage), MAX_BYTES)
    ptr, size = ct.byref(header), ct.sizeof(header)
    session.check_cancelled()
    _check(api.waveInOpen(ct.byref(device), WAVE_MAPPER, ct.byref(fmt), 0, 0, 0))
    prepared = queued = False
    try:
        if _input_is_output(api, device):
            raise VoiceError("no_device")
        _check(api.waveInPrepareHeader(device, ptr, size))
        prepared = True
        _check(api.waveInAddBuffer(device, ptr, size))
        queued = True
        session.check_cancelled()
        _check(api.waveInStart(device))
        expires = time.monotonic() + LIMIT_SECONDS
        started()
        while not (header.flags & WHDR_DONE) and time.monotonic() < expires:
            if session.stop_event.wait(.05):
                break
        # Stop finalizes dwBytesRecorded on the current, partially filled
        # header. Reset then returns any remaining buffers before close.
        _check(api.waveInStop(device))
        _check(api.waveInReset(device))
        queued = False
        session.check_cancelled()
        if not header.flags & WHDR_DONE or header.used > MAX_BYTES:
            raise VoiceError("capture_failed")
        return bytearray(memoryview(storage)[:header.used - (header.used % 2)])
    finally:
        if queued:
            api.waveInReset(device)
        if prepared:
            api.waveInUnprepareHeader(device, ptr, size)
        api.waveInClose(device)
        ct.memset(ct.addressof(storage), 0, MAX_BYTES)


def _validate_audio(pcm):
    if len(pcm) < RATE:  # less than half a second
        raise VoiceError("too_short")
    if len(pcm) > MAX_BYTES or len(pcm) % 2:
        raise VoiceError("capture_failed")
    samples = memoryview(pcm).cast("h")
    # Require multiple audible frames. A click should not become invented text.
    frames = 0
    for start in range(0, len(samples), 320):
        block = samples[start:start + 320]
        if sum(v * v for v in block) > len(block) * 70 * 70:
            frames += 1
            if frames >= 8:
                return
    raise VoiceError("quiet")


def _wav(pcm):
    stream = BytesIO()
    with wave.open(stream, "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(RATE)
        output.writeframes(pcm)
    return stream.getvalue()


def _environment(folder):
    # A portable Python already ships the MSVC and OpenMP runtime libraries.
    # Do not propagate user credentials, browser configuration or a custom PATH.
    root = Path(os.environ["SystemRoot"])
    python = folder.parent / "python"
    return {
        "SystemRoot": str(root), "WINDIR": str(root),
        "PATH": os.pathsep.join(map(str, (python, python / "Lib/site-packages/PySide6", root / "System32"))),
    }


class Dictation:
    """Stop releases input before inference. Cancel invalidates the entire operation."""

    def __init__(self):
        self.stop_event = threading.Event()
        self._cancelled = threading.Event()
        self._lock = threading.Lock()
        self._process = None

    def stop(self):
        self.stop_event.set()

    def cancel(self):
        self._cancelled.set()
        self.stop_event.set()
        with self._lock:
            process = self._process
            if process is not None and process.poll() is None:
                try:
                    process.terminate()
                except OSError:
                    pass

    def check_cancelled(self):
        if self._cancelled.is_set():
            raise VoiceError("cancelled")

    def _components(self):
        # Verify data and the trusted runner before even attempting to open a device.
        state = voice_assets.status()
        if state != "idle":
            raise VoiceError(state)
        try:
            return voice_assets.verified_location(), voice_assets.verified_model()
        except ValueError:
            raise VoiceError("incompatible") from None
        except (OSError, RuntimeError):
            raise VoiceError("missing") from None

    def run(self, stage):
        self.check_cancelled()
        self._components()
        self.check_cancelled()
        try:
            pcm = _capture(self, lambda: stage("recording"))
        except PermissionError:
            raise VoiceError("denied") from None
        except (ct.ArgumentError, OSError):
            raise VoiceError("capture_failed") from None
        try:
            self.check_cancelled()
            _validate_audio(pcm)
            stage("transcribing")
            return self._decode(pcm)
        finally:
            pcm[:] = bytes(len(pcm))

    def _decode(self, pcm):
        self.check_cancelled()
        folder, model = self._components()
        # '-' reads a WAV on stdin. A non-dash -of with no output format uses
        # the stdout callback instead of opening CON on Windows. No temp files.
        # The pinned CLI uses narrow argv. Win32 accepts a Unicode working directory.
        # verified_model() allows only the fixed data files in this directory.
        args = [str(folder / voice_assets.CLI), "-m", model.name, "-f", "-", "-of", "stream",
                "-ng", "-nt", "-np", "-t", str(min(os.cpu_count() or 2, 6)), "-bs", "1", "-bo", "1",
                "-l", "zh", "--prompt", "Mixed Mandarin Chinese and English. Preserve original words and punctuation."]
        self.check_cancelled()
        try:
            with self._lock:
                self.check_cancelled()
                process = subprocess.Popen(
                    args, cwd=model.parent, env=_environment(folder), creationflags=subprocess.CREATE_NO_WINDOW,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                )
                self._process = process
            try:
                with process:
                    try:
                        result, _ = process.communicate(input=_wav(pcm), timeout=150)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.communicate()
                        raise VoiceError("timeout") from None
            finally:
                with self._lock:
                    self._process = None
            self.check_cancelled()
            if process.returncode:
                raise VoiceError("engine")
            text = result.decode("utf-8-sig").replace("\r\n", "\n").strip()
        except (OSError, UnicodeError, subprocess.SubprocessError):
            self.check_cancelled()
            raise VoiceError("engine") from None
        if not text or "\0" in text or text in {"[BLANK_AUDIO]", "[silence]", "(silence)"}:
            raise VoiceError("quiet")
        return text
