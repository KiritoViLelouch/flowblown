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

1. **Select** text in a supported field. Choose **Optimize** on the capsule or press `Win + Alt + O`. With just a caret, the capsule offers to select the entire field or let you select the text yourself. Review the count and confirm before sending the whole field.
2. **Compare** the original with up to six candidates. Try a shorter and a more detailed version from the same model, or choose different models. Edit a phrase yourself, give one candidate feedback, or revisit a previous version.
3. **Copy or replace.** Click once to preview. Double-click the same candidate or choose **Replace** to write it back. FlowBlown checks the window, field and selection. After editing or switching fields, select the text again in the original window and choose **Recheck selection**. Check the displayed target before replacing. You can also copy the retained result.

After a replacement, look for **Verified**, **Not replaced**, or **Unconfirmed**. If FlowBlown can't verify the result, check the editor before retrying. Undo is available when the app can safely track the edit.

## Continue a draft

Open **Continue** and check the draft. FlowBlown brings in the whole verified writable field even if you selected a few words or left the caret in the middle. Review the receiving model and preferences, then choose **Generate continuation**. Your words and the proposed ending appear separately.

<p align="center">
  <img src="assets/flowblown/continue-after.png" width="690" alt="FlowBlown shows an original weekly report prompt above a proposed ending. A field length limit prevents appending, so the user can copy the ending or the full draft.">
</p>

*Windows 1.0 candidate, Chinese interface. The test draft asks for a sample weekly report. The suggested ending adds “and outline the next steps.” The original field is full, so nothing is appended.*

- **Copy continuation** takes only the new words. In copy-only mode, **Copy full draft** includes the opening too.
- **Confirm and append** adds the new text at the end of the original field when the target and content can be verified. If you changed the draft, changed fields or edited the original, check your text and copy manually.

<details>
<summary><b>What happens before generation?</b></summary>

Opening this panel sends no request and puts no text on the clipboard. If FlowBlown cannot safely read the field, the panel offers a recovery step. To send a smaller excerpt, edit the draft before generating.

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

**Long-term memory is off by default.** In **Memory Center**, manage rule learning and your portrait separately. You can describe your role, field, goals and boundaries. The portrait does not scan your notes or read memory from other applications.

**Teach it your style.** With portrait learning on, submitted edits and feedback can contribute local features. To contribute drafts too, opt in and mark each draft you wrote. A pattern needs at least three independent samples and support from two thirds of the samples in the same scenario and project. Review the sources, approve a suggestion, correct it or forget it. You can pause learning and application independently, export the current portrait or clear all portraits.

**What travels with a request.** Enable application to include up to three approved style instructions. Your explicit instructions for this draft take priority. The portrait sends no biographical notes or source passages. The draft you submit and other context you have separately authorized still go to your model.

**Import impressions from ChatGPT / Claude.** In Memory Center, copy a question and ask it in your own app. Choose the source and paste only the answer you want to review. Edit or remove individual observations before saving locally. FlowBlown does not sign in to those services or sync their internal memory. Saving and confirming an impression are separate from approving its use. For a writing habit, confirm it, approve a matching fixed style and enable portrait application. Pause, edit, forget, export or clear at any time. Keep exported files private.

| Control | What it changes |
|---|---|
| **Local memory** | Learning, applying preferences and sharing personal examples have separate controls. You can review permissions, limit retention or clear memory. |
| **Continue** | Sends the entire displayed draft to the selected model when you ask to generate. Authorized style preferences may travel with it. Continuation does not use personal example pairs or add to rewrite history. |
| **Rewrite history** | When enabled, stores checked outcomes after replacement attempts. Copying alone adds no history entry. You can reopen the last rewrite for ten minutes in the same session, even with history off. |
| **Model requests** | Optimization can send the selected text and allowed context to your configured provider. Multiple candidates can mean multiple requests. Local storage does not make generation offline. |

<details>
<summary><b>Clipboard and optional context</b></summary>

Ordinary text fields generally support direct replacement. Some browser editors use the Windows clipboard for a verified selection and attempt to restore previous clipboard data after a confirmed write. If clipboard formats cannot be preserved, the target changes or delivery is uncertain, inspect the editor and clipboard before copying manually. Undo verifies text and might not restore every style inside a replaced range. Some character limits and custom validation rules are invisible to Windows accessibility tools.

The separate context prediction tool can use recent local Codex or DSH session content in a model request. Leave it unused if that context is sensitive. You don't need it to optimize a selection or continue a draft.

</details>

## Windows quick start

The main ZIP supports text on its own. The optional **Voice** ZIP adds offline dictation. Compare each download with `SHA256SUMS.txt` before use.

1. Extract the **whole ZIP** on Windows x64. Keep the bundled files together and open `FlowBlown.exe`. The interface uses Microsoft Edge WebView2.
2. In Settings, configure a provider and choose a model. The candidate includes routes for OpenCode Go, Google Gemini, DeepSeek, OpenAI and Anthropic. Availability and costs depend on your account.
3. Start with a non-sensitive draft. Open the floating control with `Win + Alt + P` and choose **Optimize** or **Continue**. Use `Win + Alt + Z` to reopen the last rewrite.

**New here?** Choose **Tutorials** during setup or open **Settings → Tutorials** at any time. Pick a topic from the directory and try the actions yourself. Reading and hands-on progress are tracked separately. You can skip any exercise involving a provider, microphone or memory permissions.

**Write a draft.** Open Settings → **Draft & voice**. Type, paste, or click **Choose voice pack** and select the Voice ZIP directly. You can also import a compatible `ggml-large-v3-turbo-q5_0.bin` from a previous copy. Click **Start recording**, then **Stop & transcribe**. Edit the appended text before choosing **Send & optimize**. FlowBlown transcribes audio locally. It never downloads a model on startup.

**Add speech after the selection.** Optimize selected text and leave the selection in place. Choose **Voice supplement** on a candidate, record and stop. Check the transcript and its position. **Confirm append** inserts it immediately after the original selection, keeping the rest of the field in place. This local action supports undo and makes no text model request. **Send & refine** is a separate action that sends the transcript as feedback to the selected model. If the original range cannot be verified, you can copy the transcript.

Without a pack, try [Windows voice typing](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc) in the focused text box. **Win + H uses Microsoft Azure online.** [Voice access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access) can work offline after setup on supported Windows 11 devices and languages. You start either feature yourself. See the [test notes](ACCEPTANCE.md) for unverified cases.

Closing Settings leaves FlowBlown running. Right-click the dot to see active shortcuts and click an available row to optimize, open the capsule, reopen a result, open Settings or quit. The notification area also provides Settings and Quit.

## Why FlowBlown?

My thoughts tend to jump ahead of my sentences. **Flow** is how those ideas move. **Blown** is the lift I want from AI: catch the leap, give it momentum, and leave the direction to me.

## Project status

**1.0 candidate · Windows 11 x64.** Synthetic local tests cover modern Notepad, Windows multiline edit controls and ordinary fields in Edge and Electron. Rich web editors depend on verified local text ranges, the site and clipboard state. Use the [two-field Edge exercise](tests/acceptance/edge-fields.html) or `examples/Edge-check.html` in the package to check the selection, input events and neighboring field. Verify the actual site and microphone before relying on them.

- **Build & distribution** · [Windows build](BUILD.md) · [Third-party notices](NOTICE.md) · [Release assets](https://github.com/KiritoViLelouch/flowblown/releases). No installers, credentials or model weights are committed to this source tree.
- **Feedback:** For a reproducible report, include the Windows version, editor, a made-up prompt and the expected and actual behavior. Leave out credentials, private drafts and clipboard contents.
