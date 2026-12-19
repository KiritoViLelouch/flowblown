<a id="readme-top"></a>
<p align="center">
  <img src="assets/flowblown/flowblown.svg" width="100%" alt="FlowBlown">
</p>

<h3 align="center">让想法在原处成形。</h3>

<p align="center">
  一款 Windows 提示词优化器，直接在你正在打字的应用里工作。<br>
  选中一段粗糙的提示词，对照几种更好的写法，再决定写回什么。
</p>

<p align="center">
  <a href="#项目状态"><img src="assets/flowblown/badge-status-candidate.svg" height="24" alt="1.0：发布候选版"></a>
  <a href="BUILD.md"><img src="assets/flowblown/badge-platform.svg" height="24" alt="Windows 11 x64"></a>
  <img src="assets/flowblown/badge-ui.svg" height="24" alt="界面：英文和简体中文">
  <a href="#记忆与隐私"><img src="assets/flowblown/badge-memory.svg" height="24" alt="记忆：主动开启，存在本机"></a>
</p>

<p align="center">
  <a href="#快速开始"><b>快速开始</b></a> ·
  <a href="#怎么用">怎么用</a> ·
  <a href="#功能">功能</a> ·
  <a href="#记忆与隐私">隐私</a> ·
  <a href="#常见问题">常见问题</a> ·
  <a href="README.md">English</a>
</p>

> [!NOTE]
> **这里是 1.0 发布候选版（B11）**，位于 `codex/flowblown-1.0-b11` 分支，比 `main` 新，仍在审阅中。**目前还没有预编译下载包**，请先[从源码构建](#快速开始)。第一个公开安装包会发布在 [Releases](https://github.com/KiritoViLelouch/flowblown/releases)。

## 怎么用

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/flowblown/how-it-works-zh-dark.svg">
  <img src="assets/flowblown/how-it-works-zh-light.svg" width="100%" alt="三步：在受支持的 Windows 输入框里选中草稿，按 Win+Alt+O；对照最多六个候选，用「改成问句」这样的一句话再改；然后复制，或在 FlowBlown 复核窗口、输入框和选区后替换原选区。">
</picture>

<sub>流程示意图，不是截图。</sub>

<table>
<tr>
<td width="33%" valign="top">

**就在打字的地方用**<br>
在受支持的 Windows 输入框里选中文字，按 <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd>。不用在聊天窗口和编辑器之间来回复制粘贴。

</td>
<td width="33%" valign="top">

**不经你同意，什么都不写回**<br>
复制永远不动原编辑器。替换前先复核窗口、输入框和选区，核实不了目标就不写入。

</td>
<td width="33%" valign="top">

**记忆由你决定开不开**<br>
长期记忆默认关闭。开启后，学到的每条偏好都可以查看、纠正、暂停或删除。

</td>
</tr>
</table>

### 一个小例子

| | 提示词 |
| --- | --- |
| **你的草稿** | 催一下大家交测试结果，周五前，语气轻松点，别提开会。 |
| **候选 A** | 帮我写一条友好的提醒，请团队在周五前发来测试结果，不要提议开会。 |
| **反馈「改成问句」后** | 用一句轻松的问话，问问大家能不能在周五前发来测试结果。不要提议开会。 |

这里改的是**要交给 AI 的提示词**，同事不会因此收到任何消息。

## 功能

### 原处改写

- **选中。** 在受支持的输入框里选中文字，点胶囊上的**优化**，或按 <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd>。只有光标时，可以自己选一段，也可以让胶囊全选当前输入框，核对字数并确认后才会发送。
- **对照。** 原文和 1 到 6 个候选并排显示。可以让同一个模型各写简版和详版，也可以比较不同模型。
- **再改。** 自己改几个字、给某一版补一句反馈，或者回到之前的版本。结果窗里可以换修订模型，只换模型不会发请求。
- **写回。** 单击候选只预览，点**替换**或双击同一候选才会写回。切换过输入框后，重新选中文字，再点**重新核对选区**。

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="assets/flowblown/write-back-zh-dark.svg">
  <img src="assets/flowblown/write-back-zh-light.svg" width="100%" alt="替换前复核窗口、输入框和选区。仍然一致才写入一次，并显示已验证或无法确认；不一致就不写入，显示未替换，结果仍可复制。">
</picture>

看到**无法确认**时，先看一眼编辑器再决定要不要重试。FlowBlown 能安全追踪的改动可以撤销。剪贴板被占用或无法保留时，候选会继续保留；排除原因后，同一个已核实的选区会出现**重试替换**。

### 接着写

开头已经满意？**接着写**只生成下一部分。即使你只选了一句话，它也会读取整个已核实的输入框，并把你的原文和新写的部分分开显示。

<p align="center">
  <img src="assets/flowblown/continue-after.png" width="640" alt="中文界面的接着写窗口。选中的原文是请撰写合成周报，续写部分补上了说明后续安排。原输入框无法再追加，所以窗口提供复制续写和复制完整草稿。">
</p>

<p align="center"><sub>早期 1.0 候选版测试中的真实 Windows 界面：中文界面、合成文本、受控回包。模型名称是测试配置。你构建出来的版本可能略有不同。</sub></p>

可以只复制续写、复制完整草稿，或点**确认追加**把它接到已核实输入框的末尾。如果草稿或输入框在这期间变了，FlowBlown 不会动原输入框，改为手动复制即可。

### 草稿与语音

| 想做什么 | 怎么做 |
| --- | --- |
| **从空白开始** | 打开**设置 → 草稿与语音**，打字或粘贴。这一步不需要模型。 |
| **离线听写** | 在**草稿与语音**里导入可选的 **Voice ZIP**（本地 Whisper），录音、转写、修改，再点**发送并优化**。录音留在你的电脑上。 |
| **用语音给候选补一句** | 装好语音模型后，**语音补充**会先给出可编辑的转写。**确认追加**把它接在原选区后面，不发模型请求；**发送并调整**则把它当作反馈发给模型。 |
| **用 Windows 听写** | <kbd>Win</kbd>+<kbd>H</kbd> 打开 [Windows 语音键入](https://support.microsoft.com/en-us/accessibility/windows/use-voice-typing-to-talk-instead-of-type-on-your-pc)，需要联网识别。[语音访问](https://support.microsoft.com/en-us/accessibility/windows/voice-access/set-up-voice-access)在受支持的设备和语言上设置好后可以离线使用。 |

### 守住关键细节

- **提示档案**保存项目指令和模板，比如 `请 {{team}} 在 {{deadline}} 前更新进度。`
- **意图守护**帮你发现丢掉的要求或「不要」，支持中英文。
- **工程辅助**（可选）会提示 `250 ms` 被改成 `250 s` 这类细节。它只比较文字，可能漏检，也不能验证程序或设备。
- **功能教程**在**设置 → 功能教程**里，逐项带你上手，阅读进度和动手进度分开记录。

## 专业提示词模式

在**设置 → 提示工具**里选择一次运行的专业模式。模式不会读取项目档案、个人风格或长期记忆，切换模式时旧请求不能写回。关闭后回到普通改写。

### 工业自动化

工业模式延续原有的意图守护和单位保护，并理解常见的 PLC / HMI 表达。它可以帮助把“核对 4–20 mA 的量程换算”“确认 TON 的 PT、Q、ET”“列出 permissive 与 interlock 条件”“用 PLCSIM 做逻辑仿真验收”等描述写成工程师可检查的提示词。

它不会替你选择硬件、地址、现场安全回路或参数，也不会把仿真说成现场验证。原文里的位号、地址、单位、否定和未知项会保留。

![工业专业模式设置页](assets/flowblown/screens/professional-assist.png)

![工业与工程写回后的实际 Windows 界面](assets/flowblown/screens/rewrite-edge.png)

### 软件开发

**软件开发**模式适合把“重复点几次不要产生两条数据”“列表很长时滚动要顺滑”“请求失败要能恢复”等描述转成可讨论的术语。可能使用幂等性、指数退避、熔断器、防抖、节流、键集分页、虚拟列表、乐观更新、取消信号、Trace ID、ETag 和事务边界。

它不会假定你使用 React、.NET、PostgreSQL 或某个云服务。只有草稿明确表达了对应的可观察行为，术语提示才会出现。

![软件开发专业模式设置页](assets/flowblown/screens/professional-software.png)

![普通多行输入框替换后的实际 Windows 界面](assets/flowblown/screens/rewrite-ordinary.png)

### 游戏开发与实时效果

**游戏开发**模式适合描述“挥剑后留下一道光”“命中时短暂停顿”“背景分层移动”“角色落地更有重量”等效果。它可以提示运动拖尾、命中停顿、镜头震动、粒子爆发、噪声溶解、泛光、边缘光、景深、运动模糊、表面贴花、视差滚动和序列帧等术语。

这些词只是帮助你和程序员、美术或技术美术沟通。模式不会擅自决定 Unreal、Unity、Godot、Blender、材质、数值、粒子数量或资产风格。你说“不加泛光”时，泛光不会被当成新增要求。

![游戏开发专业模式设置页](assets/flowblown/screens/professional-game.png)

![续写确认前的实际 Windows 界面](assets/flowblown/screens/continue.png)

### 交易、投资与量化

**交易与量化**模式可以把“回测别只看最好的股票”“把预期价和成交价比较”“按目标权重定期调整”等描述整理成专业讨论的提示词。它会在相关场景下提示滑点、最大回撤、夏普比率、基准比较、前视偏差、幸存者偏差、滚动前向验证、过拟合、交易成本、流动性、再平衡和订单类型。

它不会给出买卖建议、预测收益或保证成交。价格、费用、税务、风险承受能力、数据时间点和策略结果都仍需你提供或确认。这个模式适合写研究、回测和风险检查 prompt，不是投资顾问。

![交易与量化专业模式设置页](assets/flowblown/screens/professional-quant.png)

![剪贴板无法安全保留时仍保留候选的实际 Windows 界面](assets/flowblown/screens/refusal.png)

### 共同的安全边界

- 术语提示是本机内置的可审阅建议，不会自动发送。
- 选择模式不会产生模型请求，只有你主动点优化或发送才会请求所选模型。
- 术语只追加到模型指令，不覆盖你的草稿。你可以先复制、编辑，再决定是否发送。
- 工业、软件、游戏和量化模式都默认隔离项目档案、风格和记忆，避免把私人偏好混入专业任务。

## 实机功能截图索引

| 功能 | 实际截图 |
| --- | --- |
| Edge 富文本局部替换 | [替换后](assets/flowblown/screens/rewrite-edge.png) |
| Edge 富文本撤销 | [撤销后](assets/flowblown/screens/rewrite-undo.png) |
| 普通输入框替换 | [普通输入框](assets/flowblown/screens/rewrite-ordinary.png) |
| 候选保留与安全恢复 | [剪贴板提示](assets/flowblown/screens/refusal.png) |
| 接着写预览 | [续写预览](assets/flowblown/screens/continue.png) |
| 接着写确认追加 | [追加后](assets/flowblown/screens/continue-append.png) |
| 接着写撤销 | [撤销追加](assets/flowblown/screens/continue-undo.png) |
| 语音补充后的原处写回 | [语音写回](assets/flowblown/screens/voice.png) |
| 全部 Windows 现场截图 | [Windows 实机图库](assets/flowblown/screens/windows-gallery.html) |

> 截图来自开发机 Windows 11 隔离配置、Microsoft Edge / WebView2 和合成文本。它们证明界面、选区保护、写回和撤销路径，不代表真实模型质量、真实网站兼容性或投资结果。
## 记忆与隐私

| | 会发生什么 |
| --- | --- |
| **模型请求** | 只有你主动要结果时，草稿和你允许的上下文才会发给你配置的服务商。多个候选可能意味着多次计费请求。 |
| **长期记忆** | 默认关闭。在**记忆中心**里，学习、应用偏好、分享示例文本是三个独立开关，任何内容都可以查看、纠正、暂停或删除。 |
| **自画像**（可选） | 从你授权的材料里提议常见的写作习惯。你批准之前不会生效，当次的指令优先。 |
| **从 ChatGPT 或 Claude 导入印象** | 手动操作：复制一个问题，粘贴你想保留的回答，在本机审阅。不登录这些服务，也不同步。 |
| **剪贴板** | 有些编辑器需要借助 Windows 剪贴板读取或替换选区。如果 FlowBlown 改为提供剪贴板文字，先确认内容。 |
| **历史** | 可选，和记忆分开管理。关掉记忆不会删除已保存的数据，要用对应的清空操作。 |

记忆存在本机、语音在本机转写，不代表在线生成也在本机。可选的上下文预测工具会读取本机最近的 Codex 或 DSH 会话；普通改写和接着写都不需要它。

## 快速开始

> [!IMPORTANT]
> FlowBlown 1.0 还没有正式发布。从源码构建需要几样工具，但不需要 API 密钥、账号或麦克风。

**准备：** Windows 11 x64、Git、PowerShell 7.4 及以上、CPython 3.12.10 x64、Node.js 24、.NET SDK 10.0.405，以及 Microsoft Edge WebView2 Runtime。准确版本和选项见 [BUILD.md](BUILD.md)。

```powershell
git clone https://github.com/KiritoViLelouch/flowblown.git
cd flowblown
git switch codex/flowblown-1.0-b11
pwsh -NoProfile -File .\tools\windows\build.ps1
```

1. 在 `out` 里用 `SHA256SUMS.txt` 核对主包的 SHA-256。
2. 把 ZIP **完整解压**到新文件夹，打开 `FlowBlown.exe`，附带的文件要和它放在一起。
3. 打开**设置**，添加服务商并选择模型。第一次改写用一段虚构文字试试。

<details>
<summary><b>快捷键</b></summary>
<br>

| 快捷键 | 作用 |
| --- | --- |
| <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd> | 优化当前选区 |
| <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>P</kbd> | 打开悬浮胶囊 |
| <kbd>Win</kbd>+<kbd>Alt</kbd>+<kbd>Z</kbd> | 重新打开近期结果 |
| <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>Alt</kbd>+<kbd>O</kbd> | 打开设置 |

以上是默认值。右键托盘图标可以查看当前生效的快捷键、重新打开设置或退出。关掉设置窗口后 FlowBlown 仍在运行。

</details>

<details>
<summary><b>可选的 Voice ZIP 和离线检查</b></summary>
<br>

构建 Voice ZIP 时，先取得固定版本的 `ggml-large-v3-turbo-q5_0.bin` 模型，再用 `-Model` 传入。应用自己不会下载模型。解压后，`Verify.cmd check` 会离线检查文件、启动、WebView2 和隔离的 Windows 控件，不调用任何服务商。包里还附有 `examples/Edge-check.html`，这是一个双输入框练习页，可以检查改的是哪个输入框、是否只写入一次、撤销能否恢复。详见 [BUILD.md](BUILD.md) 和 [ACCEPTANCE.md](ACCEPTANCE.md)。

</details>

## 项目状态

| | |
| --- | --- |
| **源码** | 1.0 发布候选版 B11，位于 `codex/flowblown-1.0-b11`，审阅中。`main` 是更早的 1.0 源码。 |
| **平台** | 仅 Windows 11 x64。 |
| **下载** | 暂无。还没有发布 GitHub Release、标签或签名版本。 |
| **测试** | 仓库里有离线检查和一份动手[验收指南](ACCEPTANCE.md)。第三方编辑器的兼容情况各不相同，先用虚构文字试试你常用的编辑器。 |

## 常见问题

<details>
<summary><b>FlowBlown 会把我的文字发到哪里？</b></summary>
<br>
只会在你主动要结果时，发给你自己配置的模型服务商。复制、对照、本地记忆和离线听写本身都不会发送任何内容。
</details>

<details>
<summary><b>能用哪些模型服务商？</b></summary>
<br>
使用你自己的账号和密钥。源码里包含 OpenCode Go、Google Gemini、DeepSeek、OpenAI 和 Anthropic 的接入方式。能否使用以及费用取决于你的账号。
</details>

<details>
<summary><b>在哪些应用里能用？</b></summary>
<br>
受支持的 Windows 输入框。有些编辑器只支持复制，FlowBlown 无法安全替换时会告诉你。正式依赖替换功能之前，先用虚构文字试一下你的编辑器。
</details>

<details>
<summary><b>有 macOS 或 Linux 版本吗？</b></summary>
<br>
没有。FlowBlown 1.0 面向 Windows 11 x64。
</details>

<details>
<summary><b>FlowBlown 用什么许可证？</b></summary>
<br>
目前没有覆盖整个项目的许可证。来自 Prompt Optimizer 的代码保留其 MIT 声明，第三方组件沿用各自的许可证。这个快照没有授予 FlowBlown 名称、标志、截图、文档或其他资源的使用许可。详见 <a href="NOTICE.md">NOTICE.md</a>。
</details>

## 反馈

遇到问题请[提交 issue](https://github.com/KiritoViLelouch/flowblown/issues)，写上构建版本、Windows 版本、编辑器、一段虚构的提示词，以及预期和实际表现。请不要附上 API 密钥、真实草稿、剪贴板内容或原始日志。

## 为什么叫 FlowBlown？

我的思路很跳，常常话还没说完，想法已经跑到下一句。**Flow** 是这种流动感，**Blown** 是我希望 AI 给的那股推力：接住这些跳跃，再往前推一把。往哪儿走，还是我来选。

<p align="right"><a href="#readme-top">回到顶部 ↑</a></p>
