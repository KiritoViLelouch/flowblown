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
2. 在多行文本框里分别将光标停在末尾、放在中间、只选中一部分、全部选中。逐次打开「接着写」，检查首屏包含整个输入框，原框和剪贴板没有变化。先检查全文，再决定是否生成。生成后检查口吻和衔接，只有确认追加才应把新内容接到末尾。改过待续写草稿、切换目标或修改原文时，先查看状态并手动复制。
3. 在结果窗点模型名，选择新模型。选择本身不发送，旧稿仍显示实际生成它的模型。本窗口切换候选或进入「调整」后，单条生成沿用新选择。「跟随版本」恢复各条自己的模型，新一轮独立优化使用设置中的默认值。重写全部按各条原模型生成，重试使用该次失败的模型。换供应商时先试取消，确认没有额外生成。
4. 失败时核对原因、原稿和已生成的版本。只反馈版本、操作、阶段、错误类别与状态码。请勿发送日志全文、凭据、截图中的正文或个人配置。

### 从首启走到结果

1. 在独立配置内确认首次引导可跳过，重启后不会反复弹出。在「设置 → 功能教程」看完整目录。先选最后一课，再返回第一课。核对阅读与实操分开计数，退出、重开和重置都不改动原稿。只看教程不应发送草稿。
2. 右击圆点，尝试点「打开设置」「展开胶囊」等可用行。确认未注册和不可用的动作能说明原因。检查不同缩放下的圆点、悬停、拖动和再展开。把「退出」留到最后。
3. 在两个可写的普通文本框中分别写入相同的「前言。请整理会议记录。结尾。」。仅在第一个框选中中间一句，试用不同模型的三个候选。生成中应显示进度。有结果时立即可选，失败只出现在对应条目。重试前核对失败原因和目标模型。再用稍长的合成草稿试一次。
4. 单击各候选只切换预览。双击准备采用的一条，检查只替换一次，首尾保留，第二框未改。核对整框后点撤销。再试单条重写、换模型后双击、普通替换和撤销。换到第二个框或手动改了原文后不应错写。遇到无法核实的编辑器，使用保留的结果手动复制。
5. 安装可选语音包，点「语音补充」。用前面的话测试，核对显示的插入位置。确认追加应只在原选区末尾增加转写，保留所选文字和后文。撤销后检查整框。另试切换到同文框、取消录音、转写失败和按钮连点。不得错写、重复追加或自动请求模型。只有主动选择「发送并调整」才把文字作为反馈发给模型。

### 画像练习

在独立测试配置的「记忆中心」分别查看规则学习、画像学习、草稿授权和应用状态。画像开关对该配置所有场景与项目生效，画像内容分别归纳。只用合成材料。

1. 允许画像学习和本人草稿，先不开应用。分别在「草稿与语音」输入三份自己编写的不同短稿，逐篇勾选本人原稿。只有同意向所选模型发送测试文字时才点生成。也可以用已确认的编辑和已提交的修改要求。未提交的输入不算。
2. 查看「自画像」和「发言习惯」里的来源与计数。重复趋势要有至少三份独立样本支持，且支持比例达到三分之二。检查临时要求、重复输入或未认领的原稿不会被当成稳定习惯。
3. 确认一条建议并允许应用。在同一场景下重开，核对风格仍在。分别试纠正、忘记、只暂停学习和只暂停应用。把已确认的简洁偏好与本次明确的详细要求对照。画像只允许随请求附带最多三条已确认的固定风格提示，画像自述和证据原文不作为画像发送。
4. 导出当前范围到一个新的本地 JSON 文件，核对后妥善保管。只在一次性配置验证撤回和清空。撤回本人草稿会移除该配置下各范围的草稿样本，清空画像会清掉所有范围的画像和画像授权。普通规则、项目指令、历史和导出文件需要分开管理。
5. 点「从 ChatGPT / Claude 导入印象」。逐一复制提问。无需访问真实账户，可用以下两条虚构内容模拟回复，每条独占一行。第一条写“长期目标：让图书馆通知更清楚。”，第二条写“表达习惯：偏好简明的短句。”。选好来源，先编辑、移除、取消，再确认保存。换一个来源重复导入相同观察，检查来源时间和去重。重启后仍应能看到它们。确认属实、选择固定风格、授权及开启应用是分开的动作。测试暂停、纠正、忘记、导出和清空，未确认的描述不能进入模型请求。

### Microsoft Edge 对照

用 Edge 打开源码的 `tests/acceptance/edge-fields.html` 或主包里的 `examples/Edge-check.html`。依次试单行、多行与四种富文本。A 和 B 初始文字完全相同。先看“只放光标”能否正确全选，再看选中一句后优化、单点预览、双击与按钮替换。记下 A 和 B 的输入次数和全文。替换应只改 A 的中间句一次，撤销后恢复。等候时切到 B，确认后应拒写两栏并保留候选。重选 A 再核对原选区，应能恢复。另试语音插入选区后和续写追加全文末尾的区别。最后在常用网站的可丢弃草稿中复测，不发送到该网站。

先另存剪贴板里需要保留的内容。在 Edge 对照页选择「富文本 · 多个段落」，勾选「复现网页复制格式」，点 A 的「选中中间句」，按 Ctrl+C。页面这一次会向浏览器提供纯文本、带格式的示例和一个自定义类型，随后自动取消勾选。实际写入的格式由浏览器决定。不要再复制别的内容。分别用「替换」和双击候选写回。每次检查 A、B 两框，撤销后在空白测试文档中粘贴，核对仍是先前复制的中间句。粘贴只能核对可见内容。测试原生格式时还要在本机内存中逐个比对格式与字节，不要记录正文。

如果提示剪贴板被占用、内容有变化或无法安全保留，先检查原框和保留的候选。排除原因后，保持原选区和同一候选，点「重试替换」。若已换框或改稿，先重新核对选区。送达情况不明时先检查原框，避免重复写入。手动复制候选会覆盖当前剪贴板。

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
2. With the caret at the end, in the middle, with a partial selection and with all text selected, open Continue in a multiline field. Look for the full field every time. Check the editor and clipboard are unchanged. Review the entire outgoing draft. Check the author’s voice and the join. Only a confirmed append should add text at the end. If you edit the draft, change fields or change the source text, check the status and use manual copy.
3. Choose another model on a result. The choice should make no request and leave the previous version attributed to its actual model. Switch candidates and open Refine. Check the selected model stays active for single revisions in this window. Follow the version restores per-version routing. A new optimization uses your settings. Batch actions keep individual models and retry repeats the failed route. Cancel a provider change and check no request occurs.
4. On failure, check the reason, original and retained versions. Report only the build, steps, stage, error category and status code. Keep full logs, drafts, credentials and local settings private.

### From first launch to a result

1. Skip first-run setup in a disposable profile and restart. Open **Settings → Tutorials**. Choose the last lesson first, return to the catalog and open the first lesson. Check that viewing and doing are counted separately and that exit, replay and reset do not send text or change the editor.
2. Right-click the dot and try available rows, including Settings and the capsule. Check unavailable rows, focus, zoom, hover and dragging. Save Quit for last.
3. Put “Intro. Please review the outline. End.” in two ordinary text fields. Select only the middle sentence of the first. Try three candidates with different models. Expect progress during generation, usable results as they arrive and slot-specific failures. Check the error and target before retrying. Try a longer synthetic draft as well.
4. Click a candidate once to preview, twice to replace. Check a single edit, both surrounding sentences and the untouched second field. Undo. Try ordinary replacement and double-clicking a revision after changing models. Switching fields or changing the original must never redirect a write. If a target cannot be verified, copy the retained result manually.
5. With the optional voice pack installed, select a middle phrase, optimize it and choose **Voice supplement**. Speak, stop and inspect the transcript. Confirm a local insertion immediately after that selection. Check both surrounding fragments, exact undo, cancellation, focus changes, failed decoding and repeat clicks. Only use **Send & refine** if you want to send your transcript as feedback to the selected model.

### Portrait exercise

Use a disposable profile and synthetic examples. Check rule learning, portrait learning, draft permission and style application in Memory Center. Portrait switches apply across this profile. Observations and choices are scoped to the current scenario and project.

1. Enable portrait learning and draft permission. Leave application off. In Draft & voice, mark three different short drafts as your own, one at a time. Only submit if you agree to send the synthetic text to the selected provider. Saved edits and submitted feedback can also contribute. Unsubmitted typing should not count.
2. Check the portrait, writing habits and source counts. A pattern needs three independent examples covering at least two thirds of the samples. A one-time instruction, a duplicate or an unclaimed draft should not become a permanent style.
3. Approve a style and enable application. Restart in the same context. Check correction, forgetting and pausing learning or use separately. Try an explicit request for detail with a concise preference. A request can include up to three approved fixed portrait hints. Biographical notes and source passages stay out of portrait hints.
4. Export this context to a new local JSON file. Keep it private. Test revocation and clearing only in the disposable profile. Withdrawing draft permission removes draft observations across contexts. Clearing portraits resets all portraits and their permissions. Manage ordinary rules, project instructions, history and exported files separately.
5. Open **Import impressions from ChatGPT / Claude**. Copy each question. Use synthetic answers with two lines such as “Goals: Clarify library notices.” and “Writing style: Prefers concise sentences.” Choose the source. Try review, exclusion, correction and cancel before confirming. Import the same items from the other source, inspect the dates and check for duplicates. Restart. Verify that confirming an observation and approving a fixed style are independent. Check pause, edit, forget, export and clearing. The imported observation must remain local.

### Microsoft Edge exercise

Open `tests/acceptance/edge-fields.html` in the source tree or `examples/Edge-check.html` in the package. Try single-line, multiline and the four editable web variants. A and B start with identical content. Test caret-only selection and confirmation, ordinary replacement and double-clicking a version. Only the intended part of A should change once, followed by verified undo. Move to B during generation and verify neither changes, the candidate remains available and rechecking A restores the action. Compare speech at the selection boundary with continuation at the field end. Finally repeat in a disposable draft on your usual website. Do not submit the draft to that site.

Save any clipboard content you need first. On the Edge exercise page choose the multi-paragraph field (富文本 · 多个段落), tick 复现网页复制格式, select the middle sentence in A and press Ctrl+C. The page offers the sample as plain text, HTML and a custom type for this copy, then clears the checkbox. The browser chooses the native formats. Avoid copying anything else. Try Replace and a double-click on a candidate in separate runs. Inspect both fields, undo and paste into a blank disposable document. You should see the sentence copied earlier. To check native formats as well, compare each format and its bytes locally in memory without logging content.

If the clipboard is busy, has changed or cannot be preserved, check the field and the retained result. Resolve the cause and use Retry replacement with the same selection and candidate. If you switched fields or edited the draft, recheck the selection first. When delivery is uncertain, inspect the field before taking another action. Copying a candidate manually replaces the clipboard.
