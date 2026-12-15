"""Pinned, read-only portable speech components. No discovery, PATH lookup or downloads."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import tempfile
import zipfile
import zlib

# Source https://github.com/ggml-org/whisper.cpp/releases/tag/v1.8.4
# whisper-bin-x64.zip SHA256 74f973345cb52ef5ba3ec9e7e7af8e48cc8c71722d1528603b80588a11f82e3e
# Model https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1
MODEL = "ggml-large-v3-turbo-q5_0.bin"
CLI = "whisper-cli.exe"
FILES = {
    MODEL: "394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2",
    CLI: "d4c598cf97de103f888d1a53b8abddc85bf27ab752f785ca69318cedc8a2cf64",
    "ggml-base.dll": "138a2b1a03b7dd757d764f60b39a8b32a08137e21fce4d3d78fbac6c5e716f9d",
    "ggml-cpu.dll": "9a74d977527dbac38d96900fd7ce422aebbf96001aff5be6a05d7c547dcb9bcb",
    "ggml.dll": "9f2b124cbe1d002dc25de9a5ff9813c4fec7ef9f3bb9f41035fc6b46fb77bfa0",
    "whisper.dll": "ce1958796ebd9d03aafc56cdc2f04c21f214a9c7623889a0a23bc6c162976e87",
    "LICENSE-whisper-cpp.txt": "94f29bbed6a22c35b992c5c6ebf0e7c92f13b836b90f36f461c9cf2f0f1d010d",
    "LICENSE-whisper-model.txt": "b5d65a59060e68c4ff940e1eddfa6f94b2d68fdf58ed7f4dd57721c997e35e9d",
}


MODEL_BYTES = 574_041_195
PACK_ID = "whisper-large-v3-turbo-q5_0-v1"
PACK_FORMAT = "flowblown-voice/1"
ENGINE = {name: digest for name, digest in FILES.items() if name != MODEL}
PACK_MODEL = "Voice/" + MODEL
PACK_LICENSE = "Voice/LICENSE-whisper-model.txt"
PACK_MANIFEST = "Voice/manifest.json"


def pack_manifest() -> dict:
    # A model is compatible by content, independent of application build or package filename.
    return {"format": PACK_FORMAT, "id": PACK_ID, "file": MODEL, "bytes": MODEL_BYTES,
            "sha256": FILES[MODEL]}


def location() -> Path:
    """Only the executable files sealed by the main application. No PATH lookup."""
    return Path(__file__).resolve().parents[2] / "runtime" / "voice"


def _library() -> Path | None:
    folder = os.environ.get("LOCALAPPDATA")
    if not folder or not Path(folder).is_absolute():
        return None
    return Path(folder) / "FlowBlown" / "Voice" / FILES[MODEL][:16] / MODEL


def candidates():
    shared = _library()
    if shared is not None:
        yield shared
    yield location().parents[1] / "Voice" / MODEL


def _local(path: Path):
    # No URLs, device paths, ADS, redirected directories or mapped network drives.
    if (not path.is_absolute() or path.drive.startswith("\\\\")
            or any(":" in part for part in path.parts[1:])):
        raise ValueError("Choose a local file")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        get_drive_type = ctypes.WinDLL("kernel32").GetDriveTypeW
        get_drive_type.argtypes = [wintypes.LPCWSTR]
        get_drive_type.restype = wintypes.UINT
        if get_drive_type(str(path.anchor)) not in (2, 3, 6):
            raise ValueError("Choose a local drive")
    if path.resolve() != path:
        raise ValueError("Unexpected redirection")
    return path


def status() -> str:
    """A cheap presence check on the draft page. Full verification precedes any capture."""
    if not all((location() / n).is_file() for n in ENGINE):
        return "missing"
    problem = "uninstalled"
    for path in candidates():
        try:
            if _local(path).is_file():
                if path.stat().st_size == MODEL_BYTES and _data_only(path):
                    return "idle"
                problem = "incompatible"
        except (ValueError, OSError, RuntimeError):
            problem = "incompatible"
    return problem


def present() -> bool:
    return status() == "idle"


@lru_cache(maxsize=len(FILES) + 2)
def _verified(path: Path, size: int, mtime_ns: int, file_id: int, expected: str) -> bool:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest() == expected


def _matches(path: Path, digest: str) -> bool:
    stat = path.stat()
    return (path.resolve(strict=True) == path and path.is_file()
            and _verified(path, stat.st_size, stat.st_mtime_ns, stat.st_ino, digest))


def verified_location() -> Path:
    """Validate only the app's pinned engine. A voice package may not supply native code."""
    base = location()
    if (base.resolve(strict=True) != base or {p.name for p in base.iterdir()} != set(ENGINE)
            or any(not _matches(base / name, sha) for name, sha in ENGINE.items())):
        raise OSError("Incomplete speech runtime")
    return base


def _data_only(path: Path) -> bool:
    # The CLI uses this working directory to keep non-ASCII user paths out of argv.
    # Never run it in a folder containing an extra DLL, script or subdirectory.
    allowed = {MODEL, "manifest.json", "LICENSE-whisper-model.txt"}
    return all(p.name in allowed and p.is_file() and p.resolve(strict=True) == p
               for p in path.parent.iterdir())


def verified_model() -> Path:
    for path in candidates():
        try:
            if (_local(path).stat().st_size == MODEL_BYTES and _data_only(path)
                    and _matches(path, FILES[MODEL])):
                return path
        except (OSError, ValueError, RuntimeError):
            continue
    raise ValueError("No compatible local speech model")


def _copy_model(source, output, cancelled):
    digest = hashlib.sha256()
    total = 0
    while not cancelled.is_set():
        block = source.read(1024 * 1024)
        if not block:
            break
        total += len(block)
        if total > MODEL_BYTES:
            raise ValueError("Oversized model")
        output.write(block)
        digest.update(block)
    if cancelled.is_set():
        raise InterruptedError
    if total != MODEL_BYTES or digest.hexdigest() != FILES[MODEL]:
        raise ValueError("Incompatible model")


def _read_pack(path, output, cancelled):
    if path.suffix.lower() == ".bin":
        if path.stat().st_size != MODEL_BYTES:
            raise ValueError("Unexpected model size")
        with path.open("rb") as model:
            _copy_model(model, output, cancelled)
        return
    if path.suffix.lower() != ".zip" or path.stat().st_size > MODEL_BYTES + 2**20:
        raise ValueError("Unexpected archive")
    # No extraction of user-controlled filenames. Only a bounded, pinned data stream is accepted.
    with zipfile.ZipFile(path) as pack:
        if sorted(pack.namelist()) != sorted((PACK_MODEL, PACK_LICENSE, PACK_MANIFEST)):
            raise ValueError("Unexpected archive members")
        if (pack.getinfo(PACK_MODEL).file_size != MODEL_BYTES
                or any(pack.getinfo(n).file_size > 8192 for n in (PACK_MANIFEST, PACK_LICENSE))
                or any(f.flag_bits & 1 or f.compress_type not in (0, 8) for f in pack.infolist())
                or json.loads(pack.read(PACK_MANIFEST)) != pack_manifest()
                or hashlib.sha256(pack.read(PACK_LICENSE)).hexdigest() != FILES["LICENSE-whisper-model.txt"]):
            raise ValueError("Pack version or notice mismatch")
        with pack.open(PACK_MODEL) as model:
            _copy_model(model, output, cancelled)


def install(path: Path, cancelled) -> None:
    """Explicit import. Never modify the chosen file. Publish only a completely verified model."""
    path = _local(path)
    dest = _library()
    if dest is None:
        raise OSError("Local application storage unavailable")
    _local(dest)
    if not path.is_file():
        raise ValueError("Expected a local voice pack or model")
    if dest.parent.exists() and not _data_only(dest):
        raise OSError("Unexpected file in the model directory")
    if dest.is_file() and _matches(dest, FILES[MODEL]):
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    _local(dest)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile(dir=dest.parent.parent, prefix="voice-", suffix=".partial", delete=False) as f:
            tmp = Path(f.name)
            try:
                _read_pack(path, f, cancelled)
            except (zipfile.BadZipFile, zlib.error, EOFError, UnicodeError, RuntimeError) as exc:
                raise ValueError("Invalid voice pack") from exc
        if cancelled.is_set():
            raise InterruptedError
        os.replace(tmp, dest)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)
