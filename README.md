<a id="readme-top"></a>
<p align="center">
  <img src="assets/flowblown/flowblown.svg" width="100%" alt="FlowBlown">
</p>

<h3 align="center">Your thoughts, refined in place.</h3>

<p align="center">
  A Windows prompt optimizer that works inside the app you're already typing in.<br>
  Select a rough prompt, compare better versions, and decide what goes back.
</p>

<p align="center">
  <a href="#project-status"><img src="assets/flowblown/badge-status-candidate.svg" height="24" alt="1.0: release candidate"></a>
  <a href="BUILD.md"><img src="assets/flowblown/badge-platform.svg" height="24" alt="Windows 11 x64"></a>
  <img src="assets/flowblown/badge-ui.svg" height="24" alt="UI: English and Simplified Chinese">
  <a href="#memory-and-privacy"><img src="assets/flowblown/badge-memory.svg" height="24" alt="Memory: opt-in and local"></a>
</p>

<p align="center">
  <a href="#quick-start"><b>Quick start</b></a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#features">Features</a> ·
  <a href="#memory-and-privacy">Privacy</a> ·
  <a href="#faq">FAQ</a> ·
  <a href="README.zh-CN.md">简体中文</a>
</p>

> [!NOTE]
> **You're reading the 1.0 release candidate (B11)** on branch `codex/flowblown-1.0-b11`. It is newer than `main` and still under review. **There is no prebuilt download yet**, so [build it from source](#quick-start) for now. Watch [Releases](https://github.com/KiritoViLelouch/flowblown/releases) for the first public package.

## How it works

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/flowblown/how-it-works-en-dark.svg">
  <img src="assets/flowblown/how-it-works-en-light.svg" width="100%" alt="Three steps. Select a rough prompt in a supported Windows text field and press Win+Alt+O. Compare up to six candidates and refine one with feedback such as Make it a question. Then copy it, or replace the original selection after FlowBlown rechecks the window, field and selection.">
</picture>

<sub>Illustration of the workflow, not a screenshot.</sub>

<table>
<tr>
<td width="33%" valign="top">

**Works where you type**<br>
Select text in a supported Windows field and press <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd>. No copying back and forth with a chat window.

</td>
<td width="33%" valign="top">

**Nothing goes back without you**<br>
Copy never touches your editor. Replace rechecks the window, field and selection first, and writes nothing if it can't verify the target.

</td>
<td width="33%" valign="top">

**Memory is yours to switch on**<br>
Long-term memory is off by default. Turn it on and you can review, correct, pause or delete every preference it learns.

</td>
</tr>
</table>

### A quick example

| | Prompt |
| --- | --- |
| **Your draft** | Nudge the team for test results. Friday. Friendly. No meeting. |
| **Candidate A** | Draft a friendly reminder asking the team for test results by Friday. Don't suggest a meeting. |
| **After “Make it a question”** | Write a friendly question asking whether the team can share its test results by Friday. Don't suggest a meeting. |

You're improving the **prompt** you'll give an AI. Nobody on the team gets a message.

## Features

### Rewrite in place

- **Capture.** Select text in a supported field and choose **Optimize** on the capsule, or press <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd>. With only a caret, select a passage yourself, or let the capsule select the whole field and confirm the character count before anything is sent.
- **Compare.** See your original beside one to six candidates. Ask one model for a short and a detailed version, or compare different models.
- **Refine.** Edit a candidate yourself, give it feedback, or go back to an earlier version. You can switch the revision model in the result window. Switching alone sends nothing.
- **Write back.** A single click previews a candidate. **Replace**, or a double-click on the same candidate, writes it back. After you switch fields, select the text again and choose **Recheck selection**.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/flowblown/write-back-en-dark.svg">
  <img src="assets/flowblown/write-back-en-light.svg" width="100%" alt="Replace rechecks the window, field and selection. If they still match, FlowBlown writes once and reports Verified or Unconfirmed. If not, it writes nothing and reports Not replaced, and the result can still be copied.">
</picture>

If you see **Unconfirmed**, look at the editor before you try again. Undo is available for edits FlowBlown can track safely. When the clipboard is busy or can't be preserved, the candidate stays available. Once the cause is fixed, **Retry replacement** appears for the same verified selection.

### Continue a draft

Like the opening you have? **Continue** asks for the next part only. It reads the whole verified field, even if you selected a single phrase, and shows your words and the proposed ending separately.

<p align="center">
  <img src="assets/flowblown/continue-after.png" width="640" alt="The Continue window in the Chinese interface. The selected original asks for a sample weekly report; the proposed ending adds a line about next steps. The field can't accept more text, so the window offers Copy continuation and Copy full draft.">
</p>

<p align="center"><sub>Real Windows interface from an earlier 1.0 candidate test: Chinese UI, synthetic text and a controlled response. The model label is a test configuration. Your build may look slightly different.</sub></p>

Copy just the ending, copy the full draft, or choose **Confirm and append** to add it at the end of the verified field. If the draft or the field changed in the meantime, FlowBlown leaves the field alone and you copy by hand.

### Draft and dictate

| You want to | How |
| --- | --- |
| **Start from a blank page** | Open **Settings → Draft & voice** and type or paste. No model is needed for this. |
| **Dictate offline** | Import the optional **Voice ZIP** (local Whisper) in **Draft & voice**, record, transcribe, edit, then choose **Send & optimize**. Audio stays on your PC. |
| **Add to a candidate by voice** | With the voice model installed, **Voice supplement** shows an editable transcript. **Confirm append** puts it right after the original selection without a model request. **Send & refine** sends it as feedback instead. |
| **Use Windows dictation** | <kbd>Win</kbd>+<kbd>H</kbd> starts [Windows voice typing](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc), which recognizes speech online. [Voice access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access) can work offline after setup on supported devices and languages. |

### Keep the details that matter

- **Prompt Profiles** save project instructions and templates such as `Ask {{team}} for an update by {{deadline}}.`
- **Intent Guard** helps you spot a requirement or a “don't” that went missing, in English and Chinese.
- **Engineering checks** (optional) flag details like a delay that changed from `250 ms` to `250 s`. They compare text only. They can miss mistakes, and they don't validate a program or a device.
- **Tutorials** in **Settings → Tutorials** walk you through each feature, with reading and hands-on progress tracked separately.

## Professional prompt modes

Choose a one-run mode in **Settings → Prompt tools**. Professional modes do not inherit project profiles, writing style or long-term memory. Switching modes invalidates an older request before it can write back. Turn the mode off to return to ordinary rewriting.

### Industrial automation

The **Industrial** modes extend the existing intent and unit safeguards for PLC and HMI wording. They help turn requests such as checking a 4–20 mA range conversion, verifying TON PT/Q/ET, listing permissives and interlocks, or writing a PLCSIM logic-acceptance prompt into language an engineer can review.

They do not choose hardware, addresses, safety circuits or tuning parameters. Simulation is never described as field validation. Tags, addresses, units, negations and unknowns remain in scope.

![Actual Windows professional industrial mode](assets/flowblown/screens/en-professional-assist.png)

![Actual Windows result after a rich Edge write-back](assets/flowblown/screens/rewrite-edge.png)

### Software development

**Software development** mode helps turn “repeated clicks must not create two records” or “a long list should stay smooth while scrolling” into terms such as idempotency, exponential backoff, circuit breaker, debounce, throttle, keyset pagination, virtualization, optimistic update, abort signal, Trace ID, ETag and transaction boundary.

It does not assume React, .NET, PostgreSQL or a cloud vendor. A term appears only when the draft expresses the matching observable behavior.

![Actual Windows software mode](assets/flowblown/screens/en-professional-software.png)

![Actual Windows result in a normal multiline input](assets/flowblown/screens/rewrite-ordinary.png)

### Game development and real-time effects

**Game development** mode helps describe “leave a streak after the sword swing”, “pause briefly at impact”, “move background layers at different speeds”, or “make landing feel heavier”. It can surface motion trail, hit stop, camera shake, particle burst, noise dissolve, bloom, Fresnel rim, depth of field, motion blur, decal, parallax scrolling and flipbook animation.

These terms help you communicate with a programmer, artist or technical artist. The mode does not choose Unreal, Unity, Godot, Blender, a material, a numeric value, a particle count or an art style. If the draft says “no bloom”, bloom is not treated as a new requirement.

![Actual Windows game-development mode](assets/flowblown/screens/en-professional-game.png)

![Actual Windows continuation preview](assets/flowblown/screens/continue.png)

### Markets, trading and quantitative research

**Markets & quant** mode helps turn “do not only test the stocks that survived”, “compare expected and fill prices”, or “rebalance toward target weights” into research language such as slippage, maximum drawdown, Sharpe ratio, benchmark comparison, look-ahead bias, survivorship bias, walk-forward validation, overfitting, transaction costs, liquidity, rebalancing and order types.

It does not give buy or sell advice, predict returns or guarantee execution. Prices, fees, taxes, risk tolerance, data timestamps and strategy results still need to be supplied or checked. Use this mode for research, backtesting and risk-review prompts.

![Actual Windows markets and quant mode](assets/flowblown/screens/en-professional-quant.png)

![Actual Windows retained-result recovery](assets/flowblown/screens/refusal.png)

### Shared safety boundary

- Suggestions are bundled local text for review. They are not sent automatically.
- Choosing a mode makes no model request. Only an explicit optimize or send action contacts the selected model.
- Suggestions are added to the model instruction and never replace your draft. Edit or copy before sending.
- Professional modes isolate project profiles, style and memory to avoid leaking personal context into a specialist task.

## Actual Windows feature screenshots

| Feature | Screenshot |
| --- | --- |
| Rich Edge local replacement | [After replacement](assets/flowblown/screens/rewrite-edge.png) |
| Rich Edge undo | [After undo](assets/flowblown/screens/rewrite-undo.png) |
| Normal input replacement | [Normal input](assets/flowblown/screens/rewrite-ordinary.png) |
| Retained candidate and recovery | [Clipboard warning](assets/flowblown/screens/refusal.png) |
| Continue preview | [Continuation preview](assets/flowblown/screens/continue.png) |
| Continue confirmation | [After append](assets/flowblown/screens/continue-append.png) |
| Continue undo | [Undo append](assets/flowblown/screens/continue-undo.png) |
| Voice-assisted write-back | [Voice write-back](assets/flowblown/screens/voice.png) |
| Full Windows evidence gallery | [Windows evidence gallery](assets/flowblown/screens/windows-gallery.html) |

> Screenshots come from the development machine’s isolated Windows 11 configuration, Microsoft Edge / WebView2 and synthetic text. They demonstrate UI, selection protection, write-back and undo paths. They do not demonstrate provider quality, compatibility with every site or investment outcomes.
## Memory and privacy

| | What happens |
| --- | --- |
| **Model requests** | Your draft and the context you allow go to the provider you configured, and only when you ask for a result. Several candidates can mean several billable requests. |
| **Long-term memory** | Off by default. In **Memory Center**, learning, applying preferences and sharing example text are separate switches. Review, correct, pause or remove anything. |
| **Portrait** (optional) | Proposes recurring style preferences from material you authorize. Nothing applies until you approve it, and today's instructions win. |
| **Impressions from ChatGPT or Claude** | Manual: copy a question, paste the answer you want to keep, review it locally. No sign-in to those services and no sync. |
| **Clipboard** | Some editors need the Windows clipboard to read or replace a selection. If FlowBlown offers clipboard text instead, check it first. |
| **History** | Optional and separate from memory. Turning memory off doesn't erase saved data; use the matching clear control. |

Local memory and offline dictation don't make online generation local. The optional context prediction tool can read recent local Codex or DSH sessions; you don't need it for rewriting or continuing.

## Quick start

> [!IMPORTANT]
> FlowBlown 1.0 has no published Release yet. Building from source takes a few tools but no API key, account or microphone.

**You need:** Windows 11 x64, Git, PowerShell 7.4+, CPython 3.12.10 x64, Node.js 24, .NET SDK 10.0.405 and the Microsoft Edge WebView2 Runtime. Exact versions and options are in [BUILD.md](BUILD.md).

```powershell
git clone https://github.com/KiritoViLelouch/flowblown.git
cd flowblown
git switch codex/flowblown-1.0-b11
pwsh -NoProfile -File .\tools\windows\build.ps1
```

1. In `out`, compare the main ZIP's SHA-256 with `SHA256SUMS.txt`.
2. Extract **the whole ZIP** into a new folder and open `FlowBlown.exe`. Keep the bundled files next to it.
3. Open **Settings**, add a provider and pick a model. Try your first rewrite with made-up text.

<details>
<summary><b>Keyboard shortcuts</b></summary>
<br>

| Shortcut | Action |
| --- | --- |
| <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd> | Optimize the current selection |
| <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>P</kbd> | Open the floating capsule |
| <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>Z</kbd> | Reopen a recent result |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd> | Open Settings |

These are the defaults. Right-click the tray icon to see the active shortcuts, reopen Settings or quit. Closing Settings leaves FlowBlown running.

</details>

<details>
<summary><b>Optional Voice ZIP and offline checks</b></summary>
<br>

To build the Voice ZIP, get the pinned `ggml-large-v3-turbo-q5_0.bin` model and pass it with `-Model`. The app never downloads a model by itself. After extracting, `Verify.cmd check` runs offline checks of the files, startup, WebView2 and isolated Windows controls. It makes no provider calls. The package also includes `examples/Edge-check.html`, a two-field page for checking which field changes, that it changes once, and that undo restores it. Details are in [BUILD.md](BUILD.md) and [ACCEPTANCE.md](ACCEPTANCE.md).

</details>

## Project status

| | |
| --- | --- |
| **Source** | 1.0 release candidate B11 on `codex/flowblown-1.0-b11`, under review. `main` holds the earlier 1.0 source. |
| **Platform** | Windows 11 x64 only. |
| **Download** | Not yet. No GitHub Release, tag or signed build has been published. |
| **Testing** | Offline checks and a hands-on [acceptance guide](ACCEPTANCE.md) are in the repo. Compatibility with third-party editors varies, so try yours with made-up text first. |

## FAQ

<details>
<summary><b>Does FlowBlown send my text anywhere?</b></summary>
<br>
Only to the model provider you configure, and only when you ask for a result. Copy, compare, local memory and offline dictation don't send anything by themselves.
</details>

<details>
<summary><b>Which model providers can I use?</b></summary>
<br>
You bring your own account and key. The source includes routes for OpenCode Go, Google Gemini, DeepSeek, OpenAI and Anthropic. Availability and cost depend on your account.
</details>

<details>
<summary><b>Which apps does it work in?</b></summary>
<br>
Supported Windows text fields. Some editors can only be copied from, and FlowBlown tells you when it can't replace safely. Check your editor with made-up text before relying on Replace.
</details>

<details>
<summary><b>Is there a macOS or Linux version?</b></summary>
<br>
No. FlowBlown 1.0 targets Windows 11 x64.
</details>

<details>
<summary><b>What license is FlowBlown under?</b></summary>
<br>
There is no project-wide license yet. Code taken from Prompt Optimizer keeps its MIT notice, and third-party components keep their own licenses. This snapshot grants no license for the FlowBlown name, logo, screenshots, documentation or other assets. See <a href="NOTICE.md">NOTICE.md</a>.
</details>

## Feedback

Found a problem? [Open an issue](https://github.com/KiritoViLelouch/flowblown/issues) with your build, Windows version, editor, a made-up prompt, and what you expected versus what happened. Please leave out API keys, real drafts, clipboard contents and raw logs.

## Why “FlowBlown”?

My thoughts often jump ahead of my sentences. **Flow** is how those ideas move. **Blown** is the push I want from AI: catch the leap, give it momentum, and leave the direction to me.

<p align="right"><a href="#readme-top">Back to top ↑</a></p>
