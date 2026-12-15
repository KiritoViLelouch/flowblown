<h1 align="center">
  <img src="assets/flowblown/flowblown.svg" width="100%" alt="FlowBlown">
</h1>

<p align="center"><strong>Your thoughts, refined in place.</strong></p>
<p align="center">
  <img src="assets/flowblown/windows.svg" alt="Tested on Windows 11 x64" height="24">
  <img src="assets/flowblown/package.svg" alt="Candidate package: portable ZIP" height="24">
  <img src="assets/flowblown/ui.svg" alt="English and Simplified Chinese interface" height="24">
</p>
<p align="center">
  English · <a href="README.zh-CN.md">简体中文</a><br>
  <a href="#rewrite-in-place">Rewrite</a> · <a href="#continue-a-draft">Continue</a> · <a href="#memory-and-privacy">Memory &amp; privacy</a> · <a href="#windows-quick-start">Quick start</a> · <a href="#project-status">Status</a>
</p>

**FlowBlown is a Windows prompt optimizer.** Select a rough prompt in the app you're using, compare a few ways to phrase it, then decide what goes back. If you already like the opening, ask for just the next part.

> **FlowBlown 1.0 for Windows** · [Build from source](BUILD.md) · [Releases](https://github.com/KiritoViLelouch/flowblown/releases). The release candidate is under review. A public download is pending.

## Rewrite in place

You're halfway through a prompt when you remember two things: the deadline matters, and you don't want another meeting.

| | Example prompt |
|---|---|
| **Your draft** | Nudge the team about test results. Friday. Friendly. No meeting. |
| **A short rewrite** | Draft a friendly reminder asking the team to share test results by Friday. Don't suggest a meeting. |
| **After “Make it a question”** | Write one friendly question asking whether the team can share test results by Friday. Don't suggest a meeting. |

These are illustrative drafts. **The result is still a prompt.** You decide when and where to use it.

1. **Select** the text in a supported editor. Open the floating control or press `Win + Alt + O` to optimize it with your configured model.
2. **Compare** the original with up to six candidates. Try a shorter and a more detailed version from the same model, or choose different models. Edit a phrase yourself, give one candidate feedback, or revisit a previous version.
3. **Copy or replace.** Copy leaves the editor alone. Replace checks the target and selection again. If they changed, FlowBlown stops rather than writing into the wrong field.

After a replacement, look for **Verified**, **Not replaced**, or **Unconfirmed**. If FlowBlown can't verify the result, check the editor before retrying. Undo is available when the app can safely track the edit.

## Continue a draft

Choose **Continue** to keep the opening exactly as you wrote it. Check the model and preference notice, then choose **Generate continuation**. The window separates your words from the proposed ending.

<p align="center">
  <img src="assets/flowblown/continue-after.png" width="690" alt="FlowBlown shows an original weekly report prompt above a proposed ending. A field length limit prevents appending, so the user can copy the ending or the full draft.">
</p>

*Windows 1.0 candidate, Chinese interface. The test draft asks for a sample weekly report. The suggested ending adds “and outline the next steps.” The original field is full, so nothing is appended.*

- **Copy continuation** takes only the new words. In copy-only mode, **Copy full draft** includes the opening too.
- **Confirm and append** is available only for a supported native Windows text field with a verifiable selection. If the target changes or the field rejects the text, the proposed ending stays available for manual copying.

<details>
<summary><b>What happens before generation?</b></summary>

The panel shows the selected text, the model that will receive it and whether confirmed preferences apply. If there is no usable selection, you can type an opening in the panel. Opening this panel does not send a continuation request.

<p align="center">
  <img src="assets/flowblown/continue-before.png" width="620" alt="Before generation, the Chinese panel identifies the model and explains that the editor supports copying only.">
</p>

Both screenshots show the actual Windows WebView2 interface with synthetic text and controlled responses. The provider label identifies a test configuration, not a live model call.

</details>

## Make it yours

**Choose the task.** Everyday, work, writing, learning and development prompts call for different kinds of detail. For a lesson, keep “I'm a beginner.” For a code change, keep “don't change the public API.”

**Reuse the parts that stay the same.** In **Prompt Profiles**, save project instructions or a template such as `Ask {{team}} for an update by {{deadline}}.` Fill in the variables next time. You can also compare two revisions against the original locally, without a model request.

**Check what changed.** Intent Guard looks for changes to requirements and prohibitions in English and Chinese. Optional engineering checks help you review details like a delay that went from `250 ms` to `250 s`. That's a thousandfold change. These text checks can miss mistakes and cannot validate a program or a device.

## Memory and privacy

**Long-term memory is off by default.** When you opt in, FlowBlown can learn from edits and feedback you authorize. For example, you might prefer a deadline in the first sentence of a work prompt. In **Memory Center**, inspect what matches a draft, edit a preference or remove it.

| Control | What it changes |
|---|---|
| **Local memory** | Learning, applying preferences and sharing personal examples have separate controls. You can review permissions, limit retention or clear memory. |
| **Continue** | Sends the draft to the displayed model when you ask it to generate. With permission, matching style preferences you entered or edited can travel with it. It does not use personal example pairs or add the continuation to rewrite history. |
| **Rewrite history** | When enabled, stores checked outcomes after replacement attempts. Copying alone adds no history entry. You can reopen the last rewrite for ten minutes in the same session, even with history off. |
| **Model requests** | Optimization can send the selected text and allowed context to your configured provider. Multiple candidates can mean multiple requests. Local storage does not make generation offline. |

<details>
<summary><b>Clipboard and optional context</b></summary>

Some editors require the Windows clipboard to read or replace a selection. If FlowBlown can't read the selection and offers clipboard text instead, review it before confirming. The clipboard may contain something unrelated.

The separate context prediction tool can use recent local Codex or DSH session content in a model request. Leave it unused if that context is sensitive. You don't need it to optimize a selection or continue a draft.

</details>

## Windows quick start

The main ZIP supports text on its own. The optional **Voice** ZIP adds offline dictation. Compare each download with `SHA256SUMS.txt` before use.

1. Extract the **whole ZIP** on Windows x64. Keep the bundled files together and open `FlowBlown.exe`. The interface uses Microsoft Edge WebView2.
2. In Settings, configure a provider and choose a model. The candidate includes routes for OpenCode Go, Google Gemini, DeepSeek, OpenAI and Anthropic. Availability and costs depend on your account.
3. Start with a non-sensitive draft. Open the floating control with `Win + Alt + P` and choose **Optimize** or **Continue**. Use `Win + Alt + Z` to reopen the last rewrite.

**Write a draft.** Open Settings → **Draft & voice**. Type, paste, or click **Choose voice pack** and select the Voice ZIP directly. You can also import a compatible `ggml-large-v3-turbo-q5_0.bin` from a previous copy. Click **Start recording**, then **Stop & transcribe**. Edit the appended text before choosing **Send & optimize**. FlowBlown transcribes audio locally. It never downloads a model on startup.

Without a pack, try [Windows voice typing](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc) in the focused text box. **Win + H uses Microsoft Azure online.** [Voice access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access) can work offline after setup on supported Windows 11 devices and languages. You start either feature yourself. See the [test notes](ACCEPTANCE.md) for unverified cases.

Closing Settings leaves FlowBlown running. Right-click its icon in the notification area to check active shortcuts, reopen Settings or quit. If a shortcut conflicts, use the one shown in the shortcut guide.

## Why FlowBlown?

My thoughts tend to jump ahead of my sentences. **Flow** is how those ideas move. **Blown** is the lift I want from AI: catch the leap, give it momentum, and leave the direction to me.

## Project status

**1.0 candidate · Windows 11 x64.** Targeted checks covered continuation, copying a selected candidate, and replacement safeguards in a native Windows test editor. They used synthetic text, an in-memory clipboard and no live provider calls. Independent testing and final user acceptance are pending. Compatibility with third-party editors varies.

- **Build & distribution** · [Windows build](BUILD.md) · [Third-party notices](NOTICE.md) · [Release assets](https://github.com/KiritoViLelouch/flowblown/releases). No installers, credentials or model weights are committed to this source tree.
- **Feedback:** For a reproducible report, include the Windows version, editor, a made-up prompt and the expected and actual behavior. Leave out credentials, private drafts and clipboard contents.
