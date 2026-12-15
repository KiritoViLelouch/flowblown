# FlowBlown · Notices

The existing [Prompt Optimizer MIT notice](LICENSES/Prompt-Optimizer.txt) is retained for the incorporated Prompt Optimizer code. This snapshot does not assign new license terms to the project, name, logo, screenshots, documentation or other assets. Third-party components retain their own licenses.

## Windows build inputs

This repository contains source and version locks. Application builds use the following upstream components. The portable folder includes notices with the components they describe.

- [CPython 3.12.10](https://www.python.org/downloads/release/python-31210/) uses the PSF license and the component terms in `runtime/python/LICENSE.txt`. [Microsoft .NET 10.0.16](https://dotnet.microsoft.com/download/dotnet/10.0) ships `runtime/dotnet/LICENSE.txt` and `ThirdPartyNotices.txt`.
- [WebView2 SDK](https://www.nuget.org/packages/Microsoft.Web.WebView2/1.0.4370.26) redistributables are governed by the Microsoft license and notices under `LICENSES/WebView2-*` in the package. The Evergreen WebView2 Runtime is a system prerequisite. CsWin32 and the JavaScript bundler are build tools.
- Python wheel versions and hashes are in [requirements.lock](tools/windows/requirements.lock). The runtime retains the upstream `.dist-info` notices under `runtime/python/Lib/site-packages`. These include attrs, comtypes, jsonschema, jsonschema-specifications, referencing and rpds-py (MIT), typing-extensions (PSF), uiautomation (Apache 2.0) and zstandard (BSD).
- The runtime uses dynamically linked **Qt 6.8.3**, **PySide6 Essentials 6.8.3** and **Shiboken6 6.8.3** under LGPL v3. It includes the LGPL and GPL texts under `LICENSES`. Only Qt Core, Gui, Widgets, the required platform plugins and associated bindings and support files are used. The libraries are unmodified. Upstream source is available from [Qt Base](https://download.qt.io/archive/qt/6.8/6.8.3/submodules/) and [Qt for Python](https://download.qt.io/official_releases/QtForPython/pyside6/PySide6-6.8.3-src/). See [Qt licensing](https://www.qt.io/licensing/open-source-lgpl-obligations) and the [Qt for Python notices](https://doc.qt.io/qtforpython-6/licenses.html). Recipients may replace or modify these libraries and reverse engineer for debugging such changes. Rebuild with a compatible wheel from those sources and its own hash in the local wheel lock, then generate fresh package checksums. The portable verifier checks the packaged files against that build's manifest.
- The package includes Microsoft Visual C++ runtime libraries supplied with the upstream Windows distributions. Retain the applicable Microsoft redistribution terms.

## Optional dictation

[whisper.cpp v1.8.4](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.8.4) supplies the CPU command-line recognizer and its four runtime libraries. The main ZIP includes `runtime/voice/LICENSE-whisper-cpp.txt` and `LICENSE-whisper-model.txt`. The optional data ZIP contains the [quantized multilingual model](https://huggingface.co/ggerganov/whisper.cpp/tree/5359861c739e955e79d9a303bcbc70fb988958b1) and the [OpenAI Whisper MIT notice](https://github.com/openai/whisper/blob/v20250625/LICENSE). No model weights or engine binaries are tracked in Git.

## Distribution checklist

Before distributing any binaries, verify the redistribution terms for every included file, supply the complete corresponding sources and build materials for the LGPL libraries alongside the distribution as required, and preserve their notices. Source review and candidate packaging do not authorize a public binary release.
