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

### 胶囊、模型与恢复

1. 在可写的普通文本框里放一小段测试文字，留一个光标。点胶囊上的「优化」后，先试「让我自己选」。再试「全选当前输入框」，核对选区和字数后可取消。只有点「优化所选文字」才发送整段。选区或焦点改变后不应继续发送。密码框、只读框和不能确认归属的网页区域不能作为全选目标。
2. 选中局部文字后点「接着写」，检查开头是否原样出现。确认只有光标时可手填。若无法核实选区，回到原框重新选择。可用进度陈述测试续写，留意是否替对方答话、承诺额外工作或捏造检查结果。预览通过后再决定是否追加。
3. 在结果窗点模型名，选择新模型。选择本身不发送，旧稿仍显示实际生成它的模型。本窗口切换候选或进入「调整」后，单条生成沿用新选择。「跟随版本」恢复各条自己的模型，新一轮独立优化使用设置中的默认值。重写全部按各条原模型生成，重试使用该次失败的模型。换供应商时先试取消，确认没有额外生成。
4. 失败时核对原因、原稿和已生成的版本。只反馈版本、操作、阶段、错误类别与状态码。请勿发送日志全文、凭据、截图中的正文或个人配置。

## English

Verify the checksums, extract the full main ZIP into a fresh folder, and open `FlowBlown.exe`. From Settings → **Draft & voice**, type a prefix and try editing without a model. For offline dictation, select the matching Voice ZIP or a compatible local model, then click **Start recording** and **Stop & transcribe**. Check that the original text remains editable, a failed attempt leaves it intact, and a restart reuses the model. Only **Send & optimize** should send this draft to the providers you configure. This may cost money.

For a comparison, try the sample sentence above with one input method at a time. **Win + H** uses [Microsoft Azure online recognition](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc). [Voice access](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access) can work offline after setup on supported devices and languages. FlowBlown never starts these features for you.

**Still requires a physical device** · Real capture, both Windows recognition paths and transcription accuracy need hands-on testing. The optional `Verify.cmd` checks files, startup, WebView2 and isolated Windows controls. It does not test a microphone, a live provider or arbitrary third-party editors.

### Rewriting and continuing a draft

Use synthetic text. Check the model and preference notice before sending. Generation may incur provider charges. Separate extractions share the Windows user's candidate profile. Use a separate test user for a fresh profile.

1. With one answer selected, optimize “Check this shipping note and then”. Look for a natural next step. A request to correct typos only should stay narrow.
2. Select “Could you check this list for me” in a writable field and open **Continue** from the dot. Check the join, including the question mark. The new text should still sound like you asking for help.
3. Compare the preview with both copy actions. Copy and cancel should leave the original intact. Where supported, confirm the append with the original selection still active, check surrounding text and try Undo. Changing fields must never write into the new field. On an unusable response, look for the intact draft before deciding whether to retry.

### Field selection, models and recovery

1. Place the caret in a writable text field. Choose Optimize from the capsule and try selecting text yourself. Try selecting the entire field and cancel at the character count. Sending the whole field requires another explicit click. Move focus or change the selection before confirming and check that nothing is sent. Never use private text for these checks.
2. Select a few words before opening Continue. Check the exact prefix. A verified caret allows manual entry. If the range cannot be verified, select again in the original field. For a progress update, check for a reply in the wrong voice, an unsolicited commitment or an invented finding. Confirm any append yourself.
3. Choose another model on a result. The choice should make no request and leave the previous version attributed to its actual model. Switch candidates and open Refine. Check the selected model stays active for single revisions in this window. Follow the version restores per-version routing. A new optimization uses your settings. Batch actions keep individual models and retry repeats the failed route. Cancel a provider change and check no request occurs.
4. On failure, check the reason, original and retained versions. Report only the build, steps, stage, error category and status code. Keep full logs, drafts, credentials and local settings private.
