"""Windows receiver. Verifications are offline. No installation and no access to the developer checkout."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from datetime import datetime, timezone
import uuid

ROOT = Path(__file__).resolve().parent
DOTNET = ROOT / "runtime/dotnet"
SHELL = ROOT / "app/shell/artifacts/bin/PromptOptimizer.Shell/release/PromptOptimizer.Shell.exe"
ENTRY = ROOT / "portable_entry.py"


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def integrity():
    index = read(ROOT / "HANDOFF.json")
    expected = index["sha256"]
    for name, digest in expected.items():
        path = ROOT / name
        if path.resolve() != path or not path.is_relative_to(ROOT) or not path.is_file():
            raise ValueError(f"Missing or redirected file: {name}")
        with path.open("rb") as stream:
            if hashlib.file_digest(stream, "sha256").hexdigest() != digest:
                raise ValueError(f"Changed file: {name}")
    for folder in ("app", "runtime"):
        for path in (ROOT / folder).rglob("*"):
            if path.is_file() and path.relative_to(ROOT).as_posix() not in expected:
                raise ValueError(f"Unexpected file in {folder}: {path.relative_to(ROOT).as_posix()}")
    manifest = read(ROOT / "RC-MANIFEST.json")
    if manifest["commit"] != index["commit"]:
        raise ValueError("Wrong application build")
    if index["package_revision"] != "windows-1" or (
            manifest["product"], manifest["version"], manifest["compatibility"]
    ) != ("FlowBlown 1.0", "1.0", "2.4.2"):
        raise ValueError("Wrong product identity")
    print(f'PASS {index["commit"]} / {len(expected)} files', flush=True)
    return index


def offline_check(run, summary):
    command = [sys.executable, "-B", "-X", "utf8", ENTRY, "rc_launch.py", "check", "offline"]
    try:
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", timeout=90)
    except subprocess.TimeoutExpired as exc:
        (run / "offline-check.json").write_text('{"error":"Timeout after 90 seconds"}\n', encoding="utf-8")
        raise ValueError("Offline check timed out after 90 seconds") from exc
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError:
        report = {"error": "No valid launcher report", "stderr_tail": result.stderr[-2048:]}
    if result.returncode or report.get("ok") is not True:
        # Exact import exceptions can include local paths. Keep them out of feedback.json.
        failures = {name: item.get("error", "Module outside the package")
                    for name, item in report.get("imports", {}).items() if not item.get("ok")}
        detail = {"exit_code": result.returncode, "imports": failures,
                  **{k: report[k] for k in ("problems", "error", "stderr_tail") if k in report}}
        (run / "offline-check.json").write_text(json.dumps(detail, indent=2, ensure_ascii=False) + "\n",
                                                encoding="utf-8")
        summary.update(offline_exit=result.returncode, failed_imports=list(failures))
        if "comtypes.gen.UIAutomationClient" in failures or "uiautomation" in failures:
            summary["uia"] = "FAIL"
        raise ValueError(f"Offline launcher check failed. Local diagnostics: {run / 'offline-check.json'}")
    summary["uia"] = "PASS"


def replace_check(run, index, summary):
    """Use the packaged code in a private desktop. Never send keys or access the system clipboard."""
    output = run / "replace"
    summary["replace_check"] = "FAIL"
    result = subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", ROOT / "verify_replace.py",
                             "--rc", ROOT, "--out", output],
                            capture_output=True, encoding="utf-8", errors="replace", timeout=120)
    if result.returncode:
        (run / "replace-error.log").write_text(result.stderr[-2048:], encoding="utf-8")
        raise ValueError("Isolated replacement check failed. See the local results folder.")
    report = read(output / "replace.json")
    cases = report["cases"]
    if (report["commit"] != index["commit"] or report["revision"] != index["package_revision"]
            or report["independent_desktop"] is not True or report["provider_calls"] != 0
            or len(cases) != 12 or not all(case["pass"] is True for case in cases.values())
            or not cases["frame_only"]["focus_unchanged"] or not cases["normal"]["undo_readback"]):
        raise ValueError("Replacement checks failed or do not match this build")
    summary.update(replace_check="PASS", replace_cases=len(cases))
    print(f"PASS {len(cases)} offline replacement checks, synthetic clipboard and isolated Windows editors")


def verify(index):
    run = ROOT / "results" / (datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%SZ-")
                              + uuid.uuid4().hex[:6])
    run.mkdir(parents=True)
    summary = {
        "commit": index["commit"], "integrity": "PASS", "offline_check": "NOT RUN",
        "windows": sys.getwindowsversion().build, "shell": "NOT RUN", "smoke": "NOT RUN",
        "owner": "NOT RUN", "uia": "NOT RUN", "package_revision": index["package_revision"],
        "live_check": "NOT RUN", "replace_check": "NOT RUN",
    }
    try:
        summary["offline_check"] = "FAIL"
        offline_check(run, summary)
        # Detect import-time writes before a second launch rejects the sealed runtime.
        summary["integrity"] = "FAIL"
        integrity()
        summary["integrity"] = "PASS"
        summary["offline_check"] = "PASS"
        print("PASS local UI Automation client, offline imports, shell paths and profile isolation", flush=True)
        # The public executable follows the web startup route with --check and
        # never installs hooks, accesses a key, or starts a model request.
        summary["live_check"] = "FAIL"
        live_env = {**os.environ, "LOCALAPPDATA": str(run / "live-check")}
        live_env["DOTNET_ROOT_X64"] = live_env["DOTNET_ROOT"] = str(run / "no-global-runtime")
        exe = subprocess.run([ROOT / "FlowBlown.exe", "--check"], cwd=run, env=live_env,
                             capture_output=True, timeout=120)
        if exe.returncode:
            raise ValueError(f"FlowBlown.exe --check failed ({exe.returncode})")
        summary.update(live_check="PASS", paid_calls=0)
        print("PASS FlowBlown.exe, private runtime and web startup check. No model requested.")
        replace_check(run, index, summary)
        summary["shell"] = "FAIL"
        report = run / "self-test.json"
        result = subprocess.run([SHELL, "--self-test", report, "--web-root", ROOT / "app/ui/web/dist",
                                 "--user-data", run / "webview"], timeout=300, capture_output=True)
        if not report.is_file():
            raise ValueError("Shell did not return a report. Check Windows x64 and WebView2 Runtime.")
        shell = read(report)
        checks = shell["checks"]
        names = [c["name"] for c in checks]
        summary.update(webview=shell["webview"], dpi=shell["dpi"], checks=len(checks),
                       failed=[c["name"] for c in checks if c["pass"] is not True])
        if (result.returncode or summary["failed"] or shell["failed"] != 0
                or shell["passed"] != len(checks) or names != index["shell_checks"]):
            raise ValueError("Shell checks failed or differ from the developer run")
        summary["shell"] = "PASS"
        print(f'PASS WebView2 {shell["webview"]} / {len(checks)} shell checks')
        summary["smoke"] = "FAIL"
        smoke = subprocess.run([sys.executable, "-B", "-X", "utf8", ENTRY, "app/tools/web_rc_check.py",
                                "smoke", "--profile", run / "smoke-profile", "--out", run],
                               capture_output=True, timeout=180)
        if smoke.returncode or read(run / "smoke.json").get("pass") is not True:
            raise ValueError("Isolated WebView2 application smoke test failed")
        summary["smoke"] = "PASS"
        print("PASS isolated application startup, result, settings and shutdown")
    finally:
        receipt = run / "feedback.json"
        receipt.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        print(f"Local feedback: {receipt.relative_to(ROOT)}")
    print("Manual acceptance is still pending. See ACCEPTANCE.md.")


def main(mode):
    if mode not in ("stop", "verify"):
        raise ValueError("Unknown action")
    os.chdir(ROOT)
    os.environ.update(DOTNET_ROOT_X64=str(DOTNET), DOTNET_ROOT=str(DOTNET))
    if mode == "stop":
        return subprocess.call([sys.executable, "-B", "rc_launch.py", "stop"])
    verify(integrity())
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1]))
    except Exception as exc:
        sys.exit(f"FAIL {type(exc).__name__}: {exc}")
