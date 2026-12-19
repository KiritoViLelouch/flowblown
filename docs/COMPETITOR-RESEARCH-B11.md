# FlowBlown B11 · 同类工具与游戏开发流程研究

本记录只用于产品取舍。没有安装第三方软件，没有登录账户，也没有调用真实供应商。

## 可迁移的交互

| 来源 | 可取之处 | FlowBlown 的处理 |
| --- | --- | --- |
| [Chrome Help me write](https://support.google.com/chrome/answer/14582048?hl=en-0) | Polish、Elaborate、Formalize、Shorten、Rephrase、Retry，以及预览后 Insert / Replace | 保留现有候选、反馈和显式替换。专业模式先提供本地术语提示，后续可以增加不自动发送的目标方向 chips |
| [Microsoft Edge Compose](https://learn.microsoft.com/microsoft-edge/privacy-whitepaper) | Tone、Format、Length 组合，复制或插入 | B11 的专业模式与普通场景隔离，仍由用户确认发送和写回 |
| [SideNote Pro features](https://sidenotepro.com/features) | 侧栏动作、Continue、Regenerate、Edit、Save to notes、来源可见 | FlowBlown 已有胶囊、候选、续写、撤销和复制。未来可增加可排序的本地动作 |
| [Nemo Assistant](https://github.com/SevenBT/nemo-assistant) | 光标旁动作条、自定义按钮、结果可编辑、确认替换、不能核实选区时只复制 | B10 已具备安全回退。B11 先不增加截图 OCR 或后台 agent，避免扩大数据边界 |
| [Raycast Windows](https://www.raycast.com/windows) / [Snippets](https://manual.raycast.com/snippets) | 标签、关键词、动态占位符、本地 preset | FlowBlown 已有模板变量。下一步可以给专业动作增加标签和模式绑定 |
| [PowerToys Advanced Paste](https://learn.microsoft.com/windows/powertoys/advanced-paste) | 执行前预览、保存 custom actions、动作级模型覆盖、选中文本选项默认关闭 | B11 专业模式只在显式选择时启用，本地提示预览不发请求 |
| [Promptfoo](https://www.promptfoo.dev/docs/) | 声明式用例、可重复比较、失败用例回收 | 后续可为四个专业模式提供本地固定样例和意图检查，不调用 provider |

## xQc 相关证据边界

可以核验的公开章节和报道包括 [xQc's Vibe Coding is getting Serious](https://www.youtube.com/watch?v=xn62VNS-IsM) 的 New Game / Motion Capture、[xQc Rage prompts his First Unreal Engine 5 Game!](https://www.youtube.com/watch?v=sK_0avt6bOQ) 的 UE5 rageprompting / Playtest，以及 [Pong Master 报道](https://www.talkesport.com/streaming/xqc-mocap-suit-vibe-coding-ping-pong-game/)中提到的 motion capture suit、角色动画和模型参考。

没有完整直播逐字稿，所以不能声称 xQc 使用过 Niagara、Trail Renderer 等具体词。能确认的工作流需求是，把“我想要的感觉”整理成：

1. 玩家动作或 game loop
2. 角色与动画
3. 镜头响应
4. VFX / 材质 / 粒子
5. playtest 验收条件
6. 未确定的引擎、资产和参数

B11 的游戏模式已经沿这条路线提示 Trail、Hit Stop、Camera Shake、Afterimage、Ribbon、IK、Blend Tree、CCD、LOD、Normal Map、Retopology、Playtest 和 Motion Capture。它们是可选表达，不会假定 Unreal、Unity、Godot 或 Blender。

## 术语来源

详见 [PROFESSIONAL-TERMS.md](PROFESSIONAL-TERMS.md)。工业术语来自 Siemens 文档，软件术语来自 MDN、Microsoft Learn、OpenTelemetry、PostgreSQL、Cucumber 和 web.dev，游戏术语来自 Unity、Epic、Blender、Godot 和公开游戏开发资料，量化术语来自 QuantConnect、Investor.gov 和 FINRA。

## B11 的边界

专业模式只提供本机内置提示词帮助。它不执行设备控制、下单、回测、部署、下载资产或自动发送。选择模式不产生模型请求，真实请求和写回仍必须由用户主动触发。
