# FlowBlown 1.0 · Windows candidate / Windows 候选版

## 中文

1. 先核对 `SHA256SUMS.txt`。将主包完整解压到新目录，双击 `FlowBlown.exe`。旧目录请保留。主包内的 `Verify.cmd` 只做离线检查，日常使用不需要运行。可从托盘退出。
2. 首次引导可跳过供应商配置，选「写草稿或录音」。以后从托盘打开设置 →「草稿与语音」。文字输入不需要语音包。先打「保留这段」，测试时每次都从相同的草稿开始。
3. 试读 **“请把 TIA Portal V21 的刷新间隔设为 250 毫秒，不要修改报警阈值。”**。一次只用一种方式，比较原稿是否保留、能否继续编辑、英文版本号、数字、单位和「不要」是否准确。
   - **Win + H** 由 Windows 使用微软 Azure 在线识别。仅在接受录音联网时，把光标放入草稿框，自己按 Win + H。
   - **语音访问** 在支持的 Windows 11 设备上先联网安装支持的语言模型，再离线尝试听写。中文界面不能证明设备已支持中文听写。缺少合适语言或设备时记为未测。
   - **离线 Whisper** 点「选择语音包」，选配套的 Voice ZIP，无需解压。也可以选已有的 `ggml-large-v3-turbo-q5_0.bin`。校验成功后点「开始录音」，说完点「停止并转写」。录音留在本机。权限、设备或转写失败时原稿应保留。
4. 编辑追加的文字。确实要联网优化时，自己在设置里配置供应商和模型，再点「发送并优化」。模型会收到草稿文字及允许使用的上下文，可能产生费用。未配置时可以先测试输入与编辑。
5. 重启应用后，兼容的本地模型应仍然可用。临时草稿只保留到退出。遇到问题请记下 `HANDOFF.json` 的 commit、系统版本、输入方式和实际现象。不要提交私人草稿、密钥、录音或原始日志。

### 验证改写和接着写

只使用测试文字。以下生成操作会将文字发给所选模型，可能产生费用。请先在界面上核对模型和偏好提示，决定是否发送。单独解压的候选会共用当前 Windows 用户的候选设置。需要空白配置时，请使用独立测试用户。

1. 用单候选优化「请核对这份发货说明，然后」。看它能否顺势补全要检查的内容。再试「只改错别字：请仔细复河」，核对是否只修字、不扩写。
2. 在可写文本框选中「你能帮我看一下这份清单吗」，从圆点展开「接着写」。原文应原样保留，新增内容应继续以你的口吻提问或说明来意，不能替对方作答。拼起来应该只有一个问号。
3. 比较预览与「复制续写」「复制完整草稿」。复制或取消均不应修改原文。仅当界面允许且原选区仍有效，才点「确认追加」，核对前后文，再试撤销。切换到其他输入框后，任何框都不应被误写。若生成失败，先检查原文是否仍在，手动决定是否重试。

## English

Verify the checksums, extract the full main ZIP into a fresh folder, and open `FlowBlown.exe`. From Settings → **Draft & voice**, type a prefix and try editing without a model. For offline dictation, select the matching Voice ZIP or a compatible local model, then click **Start recording** and **Stop & transcribe**. Check that the original text remains editable, a failed attempt leaves it intact, and a restart reuses the model. Only **Send & optimize** should send this draft to the providers you configure. This may cost money.

For a comparison, try the sample sentence above with one input method at a time. **Win + H** uses [Microsoft Azure online recognition](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc). [Voice access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access) can work offline after setup on supported devices and languages. FlowBlown never starts these features for you.

**Still requires a physical device** · Real capture, both Windows recognition paths and transcription accuracy need hands-on testing. The optional `Verify.cmd` checks files, startup, WebView2 and isolated Windows controls. It does not test a microphone, a live provider or arbitrary third-party editors.

### Rewriting and continuing a draft

Use synthetic text. Check the model and preference notice before sending. Generation may incur provider charges. Separate extractions share the Windows user's candidate profile. Use a separate test user for a fresh profile.

1. With one answer selected, optimize “Check this shipping note and then”. Look for a natural next step. A request to correct typos only should stay narrow.
2. Select “Could you check this list for me” in a writable field and open **Continue** from the dot. Check the join, including the question mark. The new text should still sound like you asking for help.
3. Compare the preview with both copy actions. Copy and cancel should leave the original intact. Where supported, confirm the append with the original selection still active, check surrounding text and try Undo. Changing fields must never write into the new field. On an unusable response, look for the intact draft before deciding whether to retry.
