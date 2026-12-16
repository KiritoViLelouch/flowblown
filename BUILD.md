# Build FlowBlown 1.0 for Windows

**Windows 11 x64** · Git, PowerShell 7.4 or later, CPython 3.12.10 x64 with pip, Node.js 24 with npm, [x64 .NET SDK 10.0.405](https://dotnet.microsoft.com/download/dotnet/10.0) and [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/) for testing. Use a fresh local clone, a short path and a clean working tree. Open PowerShell at its root. No provider account, microphone or API key is required to build or run offline checks.

## Main ZIP

```powershell
pwsh -NoProfile -File .\tools\windows\build.ps1
```

To select the interpreter, append `-Python 'C:\path\to\python.exe'`. The build restores locked npm and NuGet dependencies, verifies Python wheels and runtime archives by hash, builds the Windows launcher and shell, then stages only selected files. Build inputs are cached under `.cache`. Connection to upstream package hosts is needed for uncached inputs. Use `-Cache` or `-Out` to select other directories outside the source tree. Keep one candidate per output directory. The main ZIP includes a small pinned CPU runner, without model weights. The program never downloads the pack.

## Optional Voice ZIP

Obtain `ggml-large-v3-turbo-q5_0.bin` from the [pinned whisper.cpp model repository](https://huggingface.co/ggerganov/whisper.cpp/blob/5359861c739e955e79d9a303bcbc70fb988958b1/ggml-large-v3-turbo-q5_0.bin) or reuse an existing matching file. The 574,041,195-byte model must have SHA-256 `394221709cd5ad1f40c46e6031ca61bce88931e6e088c188294c6d5a55ffa7e2`.

Build both packages into a new folder with one command, or build just the data ZIP with the second command.

```powershell
pwsh -NoProfile -File .\tools\windows\build.ps1 -Model 'D:\models\ggml-large-v3-turbo-q5_0.bin' -Out .\out\pair
python -I -B -X utf8 .\tools\windows\pack_voice.py --model 'D:\models\ggml-large-v3-turbo-q5_0.bin' --cache .\.cache --out .\out\voice
```

The model pack has its own format and ID. Its manifest does not depend on the application commit. FlowBlown imports only the verified model into `%LOCALAPPDATA%\FlowBlown\Voice`, leaving the chosen file unchanged. To keep everything portable, extract the Voice ZIP into the main folder with the top-level `Voice` directory alongside `FlowBlown.exe`. Keep `app` and `runtime` unchanged. A matching shared model takes precedence. Candidate settings are isolated in `%LOCALAPPDATA%\FlowBlown\Candidate`. Existing profiles are left in place.

## Verification

```powershell
$main = Get-ChildItem .\out -File -Filter 'FlowBlown-1.0-windows-x64-*.zip'
Get-FileHash $main.FullName -Algorithm SHA256
Expand-Archive -LiteralPath $main.FullName -DestinationPath .\out\trial
& .\out\trial\Verify.cmd check
& .\out\trial\runtime\python\python.exe -I -B -X utf8 .\tools\windows\test_voice.py
& .\out\trial\runtime\python\python.exe -I -B -X utf8 .\tests\test_writing.py
foreach ($test in 'test_capsule_selection.py', 'test_result_models.py', 'test_failure_diagnostics.py') {
    & .\out\trial\runtime\python\python.exe -I -B -X utf8 -m unittest discover -s .\tests -p $test
    if ($LASTEXITCODE) { throw "Failed $test" }
}
```

For a paired build change `.\out` in these examples to `.\out\pair`. Compare hashes against `SHA256SUMS.txt`. The file `HANDOFF.json` inside the main ZIP identifies the exact Git commit and compatible pack. The voice tests use synthetic inputs and a Windows ABI check without opening a microphone. The writing tests use fixed responses and isolated settings to check the request, suffix and single-send behavior. The last three suites cover safe field selection, model choice and diagnostic handling. They make no provider calls. Check actual Windows fields and generated text separately. Verify results are local to the trial directory. For a manual pass, follow [ACCEPTANCE.md](ACCEPTANCE.md). Keep private files and logs out of Git. Read [NOTICE.md](NOTICE.md) before distributing binaries.

## 中文简要说明

上面的 `test_writing.py` 可单独离线验证改写与续写，使用合成文本和固定回包。后面三组测试覆盖选区保护、模型选择和失败诊断。实际窗口交互需单独验收，实际生成质量要另做盲评。

在 Windows 11 x64 上安装文首工具，用 PowerShell 7 在干净克隆的仓库根目录执行第一条命令，即可在 `out` 得到不含模型的主包和校验文件。需要语音时，可复用匹配的旧版模型，或从上方固定来源取得模型。用 `-Model` 和全新的 `-Out` 路径同时构建两个包。也可单独运行 `pack_voice.py` 构建可复用的语音数据包。构建过程按需获取依赖，应用本身不会自动下载语音模型。

对照 `SHA256SUMS.txt`，完整解压主包后运行 `Verify.cmd` 做离线自检。日常只需双击 `FlowBlown.exe`。首次启动可跳过密钥配置，在「草稿与语音」中直接选语音 ZIP 或兼容的旧版模型。详见[体验步骤](ACCEPTANCE.md)及[第三方声明](NOTICE.md)。
