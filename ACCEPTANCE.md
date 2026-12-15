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

## English

Verify the checksums, extract the full main ZIP into a fresh folder, and open `FlowBlown.exe`. From Settings → **Draft & voice**, type a prefix and try editing without a model. For offline dictation, select the matching Voice ZIP or a compatible local model, then click **Start recording** and **Stop & transcribe**. Check that the original text remains editable, a failed attempt leaves it intact, and a restart reuses the model. Only **Send & optimize** should send this draft to the providers you configure. This may cost money.

For a comparison, try the sample sentence above with one input method at a time. **Win + H** uses [Microsoft Azure online recognition](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc). [Voice access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access) can work offline after setup on supported devices and languages. FlowBlown never starts these features for you.

**Still requires a physical device** · Real capture, both Windows recognition paths and transcription accuracy need hands-on testing. The optional `Verify.cmd` checks files, startup, WebView2 and isolated Windows controls. It does not test a microphone, a live provider or arbitrary third-party editors.
