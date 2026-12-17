"""Stage a Windows candidate from a clean Git checkout and verified build inputs."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from inputs import ROOT, VOICE, digest, zip_file
from runtime_files import runtime


def git(*args):
    return subprocess.check_output(["git", "-C", ROOT, *args], encoding="utf8").strip()


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf8", newline="\n")


def copy(source, dst):
    if source.resolve(strict=True) != source or dst.exists():
        raise ValueError(f"Ambiguous input: {source.name}")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, dst)


def contents(path):
    return [(f.relative_to(path).as_posix(), f) for f in sorted(path.rglob("*")) if f.is_file()]


def application(stage, folder):
    app = folder / "app"
    for name in git("ls-files", "--", "src", "ui/contract").splitlines():
        if name.endswith((".py", ".json", ".sql")) and name != "ui/contract/generate.py":
            copy(ROOT / name, app / name)
    copy(ROOT / "tools/web_rc_check.py", app / "tools/web_rc_check.py")
    # Native self-test reads only these four synthetic view models (outside the web root).
    for fixture in ("toast-verified", "gate", "result-single", "settings-general"):
        path = "ui/web/test/fixtures/" + fixture + ".json"
        copy(ROOT / path, app / path)
    for asset in ("index.html", "host.js", "css/tokens.css", "css/components.css", "css/host.css"):
        copy(ROOT / "ui/web/dist" / asset, app / "ui/web/dist" / asset)
    shell = app / "shell/artifacts/bin/PromptOptimizer.Shell/release"
    build = stage / "PromptOptimizer.Shell"
    for name in ("PromptOptimizer.Shell.exe", "PromptOptimizer.Shell.dll",
                 "PromptOptimizer.Shell.deps.json", "PromptOptimizer.Shell.runtimeconfig.json",
                 "Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.WinForms.dll",
                 "runtimes/win-x64/native/WebView2Loader.dll"):
        copy(build / name, shell / name)
    launcher = {}
    for suffix in ("exe", "dll", "deps.json", "runtimeconfig.json"):
        name = "FlowBlown." + suffix
        copy(stage / "FlowBlown.Launcher" / name, folder / name)
        launcher[name] = digest(folder / name)
    return launcher


def extras(folder):
    for name in ("portable_entry.py", "receive.py"):
        copy(ROOT / "tools/handoff" / name, folder / name)
    copy(ROOT / "tools/rc_launch.py", folder / "rc_launch.py")
    copy(ROOT / "tests/acceptance/replace_focus.py", folder / "verify_replace.py")
    copy(ROOT / "tests/acceptance/edge-fields.html", folder / "examples/Edge-check.html")
    for doc in ("ACCEPTANCE.md", "NOTICE.md", "LICENSES/Prompt-Optimizer.txt"):
        copy(ROOT / doc, folder / doc)
    for command in ("verify", "stop"):
        pause = 'if "%~1"=="" ' + ('' if command == "verify" else 'if not "%result%"=="0" ') + 'pause'
        body = ["@echo off", "setlocal DisableDelayedExpansion",
                r'"%~dp0runtime\python\python.exe" -I -B -X utf8 "%~dp0receive.py" ' + command,
                'set "result=%errorlevel%"', pause, "exit /b %result%", ""]
        (folder / (command.title() + ".cmd")).write_bytes("\r\n".join(body).encode("ascii"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--commit", required=True)
    for name in ("stage", "cache", "out"):
        parser.add_argument("--" + name, type=Path, required=True)
    args = parser.parse_args()
    commit = args.commit
    if commit != git("rev-parse", "HEAD") or git("status", "--porcelain"):
        raise ValueError("Build from a clean checkout at the specified commit")
    package = args.stage.resolve() / "package"
    package.mkdir()
    launcher = application(args.stage.resolve(), package)
    runtime(args.cache.resolve(), package, Path(os.environ["NUGET_PACKAGES"]).resolve())
    extras(package)
    identity = json.loads((ROOT / "src/product.json").read_bytes())
    if identity != {"name": "FlowBlown", "version": "1.0", "compatibility": "2.4.2"}:
        raise ValueError("Unexpected product identity")
    epoch = int(git("show", "-s", "--format=%ct", commit))
    write_json(package / "RC-MANIFEST.json", {
        "product": identity["name"] + " " + identity["version"], "version": identity["version"],
        "compatibility": identity["compatibility"], "commit": commit,
        "source_date": datetime.fromtimestamp(epoch, timezone.utc).isoformat(),
        "files": [{"path": name, "bytes": file.stat().st_size, "sha256": digest(file)}
                  for name, file in contents(package / "app")], "launcher": launcher,
    })
    if any(name.lower().endswith((".gguf", ".bin", ".onnx", ".wav", ".pdb", ".log", ".env"))
           or file.stat().st_size >= VOICE["MODEL_BYTES"] for name, file in contents(package)):
        raise ValueError("Unexpected payload in the main package")
    write_json(package / "HANDOFF.json", {
        "commit": commit, "package_revision": "windows-1", "channel": "Candidate", "release": False,
        "voice_pack": VOICE["pack_manifest"](),
        "shell_checks": json.loads(Path(__file__).with_name("shell-checks.json").read_bytes()),
        "sha256": {name: digest(file) for name, file in contents(package)},
    })
    args.out.mkdir(parents=True, exist_ok=True)
    target = args.out / f"FlowBlown-1.0-windows-x64-{commit[:10]}.zip"
    if target.exists():
        raise FileExistsError(target)
    with tempfile.TemporaryDirectory(dir=args.out) as tmp:
        artifact = Path(tmp) / target.name
        with ZipFile(artifact, "x") as archive:
            for name, source in contents(package):
                zip_file(archive, name, source)
        if git("rev-parse", "HEAD") != commit or git("status", "--porcelain"):
            raise ValueError("Source changed before packaging completed")
        artifact.rename(target)
    print(digest(target), " ", target.name, sep="")


if __name__ == "__main__":
    main()
