<h1 align="center">
  <img src="assets/flowblown/flowblown.svg" width="100%" alt="FlowBlown">
</h1>

<p align="center"><strong>Your thoughts, refined in place.</strong></p>

<p align="center">
  <a href="src/product.json"><img src="assets/flowblown/source.svg" alt="FlowBlown 1.0 source" height="24"></a>
  <a href="ACCEPTANCE.md"><img src="assets/flowblown/windows.svg" alt="Tested on Windows 11 x64" height="24"></a>
  <a href="BUILD.md"><img src="assets/flowblown/package.svg" alt="Build a portable ZIP" height="24"></a>
  <img src="assets/flowblown/ui.svg" alt="English and Simplified Chinese" height="24">
</p>
<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a><br>
  <a href="#rewrite-in-place">Rewrite</a> · <a href="#draft-and-voice">Draft &amp; voice</a> · <a href="#continue-writing">Continue</a> · <a href="#memory-and-privacy">Memory</a> · <a href="#engineering-prompts">Engineering</a> · <a href="#build-for-windows">Build</a>
</p>

**FlowBlown is a Windows prompt optimizer that works across apps.** Select a rough prompt where you're typing. Compare rewrites against your original, ask for one more change, then copy the version you like or put it back in the same field.

**[Build 1.0 from source](BUILD.md)** · [Windows walkthrough](ACCEPTANCE.md) · [Release history](https://github.com/KiritoViLelouch/flowblown/releases)

The source is available now. There is no prebuilt Windows download or voice pack on GitHub Releases yet.

## Rewrite in place

You want a friendly reminder, not another meeting. The first rewrite gets the details right, but you'd rather ask than tell.

| Step | Example |
|---|---|
| Select a draft | Nudge the team about test results. By Friday. Friendly. No meeting. |
| Compare a rewrite | Draft a friendly reminder asking the team to share test results by Friday. Don't suggest a meeting. |
| Ask for one change | **Make it a question.** |
| Keep this version | Write one friendly question asking whether the team can share test results by Friday. Don't suggest a meeting. |

That's the **prompt**, not the team message. FlowBlown helps you shape the request. You choose where to use it.

1. **Select.** Highlight the prompt in a supported editor. Then open the floating control with `Win + Alt + P` or use `Win + Alt + O` to optimize the selection with your configured model.
2. **Compare.** Choose one to six candidates. Get a concise and a detailed version from one model, or compare different models. Edit a candidate, give it feedback or go back to an earlier version.
3. **Decide.** **Copy** leaves the editor alone. **Replace** rechecks the target and selection before writing. If you move to a different field or change the selection, FlowBlown can refuse the edit and leave the candidate available to copy.

**Check the outcome.** If the result is *Unconfirmed*, look at the editor before trying again. An attempted paste isn't proof that the editor accepted it. Undo is offered when the app can track the change safely.

<details>
<summary><b>Shortcuts, clipboard and history</b></summary>

- `Win + Alt + Z` reopens the last dismissed rewrite for up to ten minutes in the same session, even with history off. When history is on, it records checked replacement attempts. Copying alone adds no history entry.
- Some editors need the Windows clipboard for capture or replacement. If FlowBlown can't read a selection and offers clipboard text, check it before confirming. It may be unrelated.
- Closing Settings leaves FlowBlown running. Right-click its tray icon to see the active shortcuts, reopen Settings or quit. Shortcuts can be reassigned.

</details>

## Draft and voice

No selection yet? Open **Settings → Draft & voice**. The microphone icon on the floating control opens the draft editor. It doesn't start recording. You can type or paste without a provider key or a voice pack.

| Input | What you need | Where recognition happens |
|---|---|---|
| Type or paste | Main app only | No speech recognition |
| Offline Whisper | Main app plus a matching model | On this PC, using the bundled CPU runner |
| `Win + H` | Windows voice typing, if you choose to use it | Online, through Microsoft Azure |
| Windows Voice access | A supported Windows 11 device and language | Can work offline after the language files are installed |

For **offline dictation**, choose the [optional Voice ZIP or compatible model file](BUILD.md#optional-voice-zip), then **Start recording → Stop & transcribe**. FlowBlown checks the model locally and records up to 60 seconds. The transcript goes after your existing text. You can edit it before sending. The app doesn't download model weights for you.

**Dictation and optimization are separate.** The temporary draft lasts until you quit. Once you configure a provider, **Send & optimize** sends text and authorized context to the models shown. It doesn't send your local Whisper recording. Multiple candidates can mean multiple billable requests.

## Continue writing

When you like your opening, choose **Continue** instead of rewriting it. Check the model and preference notice, then select **Generate continuation**. The original stays separate from the proposed ending.

<p align="center">
  <img src="assets/flowblown/continue-after.png" width="650" alt="A Chinese weekly report prompt and its suggested ending appear separately. A full input field prevents appending, so the two copy options remain.">
</p>

*Earlier 1.0 Windows test build, Chinese UI, synthetic text and a simulated model response. The field was full. The ending, “and outline the next steps,” was still available to copy.*

**Copy continuation** takes just the new words. **Copy full draft** includes your opening. **Confirm and append** is limited to supported native Windows fields with a verifiable selection. If the field can't accept the edit, copy the text yourself.

<details>
<summary><b>What gets sent when I continue?</b></summary>

Opening the panel doesn't request a continuation. Generating sends the draft to the model shown. With local memory, learning and rule application enabled, relevant style rules you entered or edited can accompany it. FlowBlown doesn't use saved example pairs for continuation or add this request to local learning or rewrite history.

<p align="center">
  <img src="assets/flowblown/continue-before.png" width="560" alt="The continuation panel identifies the model and explains that the current editor only supports copying.">
</p>

*Earlier 1.0 Windows test build with a simulated copy-only editor. No live provider was called for either screenshot.*

</details>

## Memory and privacy

**Long-term memory is off by default.** A saved preference might say, “Put the deadline first in work prompts.” You can inspect which drafts it matches rather than guessing why the wording changed.

- **Privacy** separates remembering on this PC, learning from eligible choices, applying rules and sharing examples. Turning off memory doesn't erase saved data. Use **Clear memory** to remove it.
- **Memory Center** shows the evidence behind a rule. Preview matches, edit a rule, pin it, pause it or delete it. Cloud learning is a separate permission.
- **Prompt Profiles** keeps explicit project instructions and reusable templates such as `Ask {{team}} for an update by {{deadline}}.` Compare two revisions with the original locally, without a model call.

Local storage doesn't make an online rewrite private to this PC. Review the provider, draft and allowed context first. Optional context prediction can use recent local Codex or DSH session text in a model request. You don't need it for rewriting or continuation.

## Engineering prompts

“Set the refresh interval to **250 ms** in TIA Portal V21. **Do not change the alarm threshold.**”

One missing letter turns `250 ms` into `250 s`, a thousandfold change. A rewrite can also keep both numbers but assign them to the wrong settings. Intent Guard checks requirements and prohibitions. Optional engineering assistance compares identifiers, units and relationships, using a [bilingual Siemens glossary](src/knowledge/siemens.json) for terminology.

Engineering assistance is off at startup. When enabled, it skips personal style, project profiles and learned rules. It reviews **text**. It can miss mistakes and doesn't validate a program, connect to a controller or authorize equipment changes.

## Build for Windows

Use a clean clone on Windows 11 x64. The [build guide](BUILD.md) lists the required PowerShell, Python, Node.js, .NET SDK and WebView2 versions. From the repository root:

```powershell
pwsh -NoProfile -File .\tools\windows\build.ps1
```

Check the main ZIP against `SHA256SUMS.txt` in `out`, extract the **whole archive** into a fresh folder and launch `FlowBlown.exe`. Keep the runtime files beside it. The main package includes the speech engine, not the weights. Only build the data pack if you need offline dictation.

For online rewrites, configure a provider and choose your models. The source includes routes for OpenCode Go, Google Gemini, OpenAI and Anthropic. Availability and costs depend on your account.

### Verification and feedback

The [1.0 source review](https://github.com/KiritoViLelouch/flowblown/pull/1) describes clean Windows builds, isolated editor tests and local transcription of synthetic speech. A physical microphone, Windows dictation, live providers and individual third-party editors need separate checks.

[Report a problem](https://github.com/KiritoViLelouch/flowblown/issues) with your Windows version, editor, a made-up prompt and expected versus actual behavior. Leave out credentials, real drafts, recordings and raw logs. Read the [notices and redistribution requirements](NOTICE.md) before distributing a build.

## Why FlowBlown?

My thoughts tend to jump ahead of my sentences. **Flow** is how those ideas move. **Blown** is the lift I want from AI: catch the leap, give it momentum, and leave the direction to me.
