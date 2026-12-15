"""Build-time inputs. This module is never copied into the Windows application."""
import hashlib
from pathlib import Path
import runpy
import shutil
import tempfile
import urllib.request
from zipfile import ZipInfo, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[2]
VOICE = runpy.run_path(str(ROOT / "src/voice_assets.py"))


def digest(path, algorithm="sha256"):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def verified(path, checksum):
    actual = digest(path, "sha512" if len(checksum) == 128 else "sha256")
    if actual != checksum:
        raise ValueError(f"Checksum mismatch for {path.name}")
    return path


def obtain(cache, name, url, checksum):
    """Cache only bytes matching a pinned digest. Never overwrite an unverified file."""
    cache.mkdir(parents=True, exist_ok=True)
    file = cache / name
    if file.exists():
        return verified(file, checksum)
    print("Fetching", name, flush=True)
    with tempfile.TemporaryDirectory(dir=cache) as temp:
        candidate = Path(temp) / name
        with urllib.request.urlopen(url, timeout=150) as response, candidate.open("xb") as output:
            if not response.url.startswith("https://"):
                raise ValueError("Expected HTTPS")
            shutil.copyfileobj(response, output, 1024 * 1024)
        verified(candidate, checksum).rename(file)
    return file


def model_notice(cache):
    name = "LICENSE-whisper-model.txt"
    return obtain(cache, name, "https://raw.githubusercontent.com/openai/whisper/v20250625/LICENSE",
                  VOICE["ENGINE"][name])


def zip_info(name):
    entry = ZipInfo(name, date_time=(2024, 1, 1, 0, 0, 0))
    entry.create_system = 0
    entry.external_attr = 0x20
    entry.compress_type = ZIP_DEFLATED
    return entry


def zip_file(archive, name, source):
    # Fixed ordering, paths, timestamps and attributes. No machine-specific ZIP metadata.
    info = zip_info(name)
    info.file_size = source.stat().st_size
    with source.open("rb") as stream, archive.open(info, "w") as output:
        shutil.copyfileobj(stream, output, 1024 * 1024)
