"""Assemble a relocatable Windows runtime exclusively from verified upstream archives."""
from pathlib import Path
import re
import shutil
import subprocess
import sys
from zipfile import ZipFile

from inputs import VOICE, digest, model_notice, obtain, verified

# python.org and https://dotnetcli.blob.core.windows.net/dotnet/release-metadata/10.0/releases.json
RUNTIMES = [
    ("python", "python-3.12.10-embed-amd64.zip",
     "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip",
     "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"),
    ("dotnet", "core-10.0.16.zip",
     "https://builds.dotnet.microsoft.com/dotnet/Runtime/10.0.16/dotnet-runtime-10.0.16-win-x64.zip",
     "49d59abed15d08c1369a9b8b4441dc472ef95a915d38c0c1090d0b2d6b5fa9e4"
     "30cf4e6a410629afeab54dac4b3b0d102ebcdc07ae3930f5954dcf8fe0c30858"),
    ("dotnet", "windowsdesktop-runtime-10.0.16-win-x64.zip",
     "https://builds.dotnet.microsoft.com/dotnet/WindowsDesktop/10.0.16/windowsdesktop-runtime-10.0.16-win-x64.zip",
     "081637c3a6da892d79d44b7590bbfb5d773788999b91b56dc3a944bc292f5c52"
     "a158861b3d71f685037702604aec89e48b2d938407d44b582eb80513de361a76"),
]
PACKAGE_DIRS = {"attr", "attrs", "comtypes", "jsonschema", "jsonschema_specifications",
                "referencing", "rpds", "shiboken6", "typing_extensions.py", "uiautomation", "zstandard"}
QT_FILES = {
    "__init__.py", "_config.py", "_git_pyside_version.py", "pyside6.abi3.dll",
    "QtCore.pyd", "QtGui.pyd", "QtWidgets.pyd", "Qt6Core.dll", "Qt6Gui.dll", "Qt6Widgets.dll",
    "plugins/platforms/qwindows.dll", "plugins/platforms/qoffscreen.dll",
    "msvcp140.dll", "msvcp140_1.dll", "msvcp140_2.dll", "msvcp140_codecvt_ids.dll",
    "vcruntime140.dll", "vcruntime140_1.dll", "vcomp140.dll", "concrt140.dll",
}
QT_TEXTS = {
    "LGPL-3.0-only.txt": "da7eabb7bafdf7d3ae5e9f223aa5bdc1eece45ac569dc21b3b037520b4464768",
    "GPL-3.0-only.txt": "8ceb4b9ee5adedde47b31e975c1d90c73ad27b6b165a1dcd80c7c545eb65b903",
}


def unpack(archive, name, dest):
    file = dest / name
    if not file.resolve().is_relative_to(dest.resolve()) or ":" in name or "\\" in name:
        raise ValueError("Invalid package path")
    file.parent.mkdir(parents=True, exist_ok=True)
    with archive.open(name) as source, file.open("xb") as output:
        shutil.copyfileobj(source, output, 1024 * 1024)


def required(name):
    top, _, part = name.partition("/")
    if "__pycache__" in name or name.endswith((".pyc", ".pyo")):
        return False
    if top.endswith(".dist-info"):
        # Preserve distribution metadata and all notices. Wheel install paths do not apply here.
        return part not in {"RECORD", "entry_points.txt"}
    if top == "PySide6":
        return part in QT_FILES or (part.startswith("support/") and part.endswith(".py"))
    if name.startswith("comtypes/gen/"):
        return name == "comtypes/gen/__init__.py"
    if name.startswith("uiautomation/bin/") and name.endswith("_X86.dll"):
        return False
    return top in PACKAGE_DIRS and not any(i in name.split("/") for i in ("test", "tests"))


def install_wheels(cache, dest):
    lock = Path(__file__).with_name("requirements.lock")
    pins = [line.split("--hash=sha256:")[1].strip() for line in lock.read_text().splitlines() if line]
    if not pins or len(set(pins)) != len(pins) or not all(re.fullmatch("[0-9a-f]{64}", p) for p in pins):
        raise ValueError("Incomplete wheel lock")
    wheels = cache / "wheels"

    def available():
        return {digest(f): f for f in wheels.glob("*.whl") if f.is_file()}

    found = available()
    if set(pins) - found.keys():
        subprocess.run([sys.executable, "-I", "-B", "-m", "pip", "--isolated", "--disable-pip-version-check",
                        "download", "--no-deps", "--only-binary=:all:", "--require-hashes",
                        "--index-url", "https://pypi.org/simple", "--dest", wheels, "-r", lock], check=True)
        found = available()
    for pin in pins:
        with ZipFile(verified(found[pin], pin)) as archive:
            for item in archive.infolist():
                if not item.is_dir() and required(item.filename):
                    unpack(archive, item.filename, dest)
    # The upstream wheel omits this package marker. Without it, importing comtypes.client
    # creates a new file in the sealed runtime and the second launch fails integrity checks.
    # Only an empty package is shipped. UIAutomationCore bindings are generated in memory.
    gen = dest / "comtypes/gen"
    gen.mkdir(exist_ok=True)
    (gen / "__init__.py").write_bytes(b"")
    if any(p.name != "__init__.py" for p in gen.iterdir()):
        raise ValueError("Machine-specific COM wrappers must not ship")
    if not all((dest / "PySide6" / name).is_file() for name in QT_FILES):
        raise ValueError("Incomplete Qt runtime")


def runtime(cache, package, nuget):
    folder = package / "runtime"
    for platform, name, url, pin in RUNTIMES:
        with ZipFile(obtain(cache, name, url, pin)) as archive:
            for item in archive.infolist():
                if not item.is_dir():
                    unpack(archive, item.filename, folder / platform)
    python = folder / "python"
    (python / "python312._pth").write_bytes(b"python312.zip\n.\nLib/site-packages\n")
    install_wheels(cache, python / "Lib/site-packages")

    engine = folder / "voice"
    engine.mkdir()
    runner = obtain(cache, "whisper-bin-x64.zip",
                    "https://github.com/ggml-org/whisper.cpp/releases/download/v1.8.4/whisper-bin-x64.zip",
                    "74f973345cb52ef5ba3ec9e7e7af8e48cc8c71722d1528603b80588a11f82e3e")
    with ZipFile(runner) as archive:
        for name, pin in VOICE["ENGINE"].items():
            target = engine / name
            if name == "LICENSE-whisper-cpp.txt":
                source = obtain(cache, name, "https://raw.githubusercontent.com/ggml-org/whisper.cpp/v1.8.4/LICENSE", pin)
                shutil.copyfile(source, target)
            elif name == "LICENSE-whisper-model.txt":
                shutil.copyfile(model_notice(cache), target)
            else:
                target.write_bytes(archive.read("Release/" + name))
            verified(target, pin)
    notices = package / "LICENSES"
    notices.mkdir()
    for name, pin in QT_TEXTS.items():
        license_file = obtain(cache, "qt-" + name, "https://raw.githubusercontent.com/qt/qtbase/v6.8.3/LICENSES/" + name, pin)
        shutil.copyfile(license_file, notices / name)
    for name in ("LICENSE.txt", "NOTICE.txt"):
        source = nuget / "microsoft.web.webview2/1.0.4370.26" / name
        shutil.copyfile(source, notices / ("WebView2-" + name))
