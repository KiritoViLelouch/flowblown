# FlowBlown 专业术语来源与边界

本文件记录 B11 内置术语提示的来源方向。术语提示只帮助用户把可观察的需求说得更清楚，不能替用户选择技术方案、设备、资产或投资策略。匹配到术语后，模型仍必须服从原文、显式否定和未确认项。

## 工业自动化

- [Siemens SCALE_X / NORM_X](https://docs.tia.siemens.cloud/r/simatic_s7_1200_manual_collection_enus_20/basic-instructions/conversion-operations/scale_x-scale-and-norm_x-normalize) 支持量程换算术语。
- [Siemens TON](https://docs.tia.siemens.cloud/r/en-us/v20/scl-s7-1200-s7-1500/timer-operations-s7-1200-s7-1500/ton-generate-on-delay-s7-1200-s7-1500) 支持 IN、PT、Q、ET 和复位边界。
- [Siemens R_TRIG](https://docs.tia.siemens.cloud/r/en-us/v21/lad-s7-1200-s7-1500-s7-1200-g2/bit-logic-operations-s7-1200-s7-1500-s7-1200-g2/r_trig-detect-positive-signal-edge-s7-1200-s7-1500-s7-1200-g2) 支持上升沿和单周期脉冲表达。
- [Siemens PID_Compact](https://docs.tia.siemens.cloud/r/en-us/v20/using-pid_compact-s7-1200-s7-1500/technology-object-pid_compact-s7-1200-s7-1500) 支持设定值、过程值、输出限幅与采样周期。
- [Siemens MB_CLIENT](https://docs.tia.siemens.cloud/r/en-us/v20/modbus-tcp-s7-1200-s7-1500/modbus-tcp-for-the-library-versions-v4.0-and-later-of-the-s7-1200-cpus-and-as-of-v3.x-of-the-s7-1500-cpus-s7-1200-s7-1500/description-of-mb_client-s7-1200-s7-1500) 支持 DONE、ERROR、STATUS 和超时边界。
- [Siemens Trace](https://docs.tia.siemens.cloud/r/simatic_s7_1500_et_200mp_manual_collection_enus_21/comprehensive-information/cpu-function-manuals/web-server/web-pages/record) 支持信号采样和记录描述。
- [Siemens PLC tags](https://docs.tia.siemens.cloud/r/en-us/v20/programming-basics/using-and-addressing-operands/addressing-operands/addressing-plc-tags/addressing-plc-tags) 支持符号位号和绝对地址的保真。
- [Siemens analog alarms](https://docs.tia.siemens.cloud/r/en-us/v21/working-with-alarms-basic-panels-panels-comfort-panels-rt-advanced-rt-professional/working-with-alarms-basic-panels-panels-comfort-panels-rt-advanced-rt-professional/configure-alarms-basic-panels-panels-comfort-panels-rt-advanced/configuring-analog-alarms-basic-panels-panels-comfort-panels-rt-advanced) 支持死区、迟滞、确认与恢复。
- [Siemens digital input filter](https://docs.tia.siemens.cloud/r/simatic_s7_1200_manual_collection_enus_20/device-configuration/configuring-the-operation-of-the-cpu/configuring-digital-input-filter-times) 支持短脉冲和滤波时间边界。
- [Siemens PLCSIM](https://docs.tia.siemens.cloud/r/en-us/v21/compiling-and-loading-rt-unified/simulating-control-with-plcsim-rt-unified/working-with-plcsim-rt-unified) 仅支持把逻辑仿真和现场验证分开。

## 软件开发

- [MDN Idempotent](https://developer.mozilla.org/en-US/docs/Glossary/Idempotent) 与 [MDN AbortController](https://developer.mozilla.org/en-US/docs/Web/API/AbortController/abort) 支持重复请求和取消传播。
- [MDN Debounce](https://developer.mozilla.org/en-US/docs/Glossary/Debounce) 与 [MDN Throttle](https://developer.mozilla.org/en-US/docs/Glossary/Throttle) 支持输入频率边界。
- [EF Core Pagination](https://learn.microsoft.com/en-us/ef/core/querying/pagination) 支持键集分页。
- [web.dev Virtualize long lists](https://web.dev/articles/virtualize-long-lists-react-window) 支持长列表可视窗口表达。
- [TanStack optimistic updates](https://tanstack.com/query/v3/docs/framework/react/guides/optimistic-updates) 支持本地快照、确认和回滚。
- [OpenTelemetry trace data model](https://opentelemetry.io/docs/specs/otel/trace/data-model/) 支持 Trace ID 与 span 关联。
- [MDN ETag](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Headers/ETag) 支持条件缓存和版本校验。
- [PostgreSQL transactions](https://www.postgresql.org/docs/current/tutorial-transactions.html) 支持原子提交、回滚和事务边界。
- [Microsoft transient faults](https://learn.microsoft.com/azure/architecture/best-practices/transient-faults) 支持退避重试与失败边界。

## 游戏开发

- [Unity Trail Renderer](https://docs.unity3d.com/2022.3/Documentation/Manual/class-TrailRenderer.html)、[Unity Particle emission](https://docs.unity3d.com/2022.3/Documentation/Manual/PartSysEmissionModule.html)、[Unity inverse kinematics](https://docs.unity3d.com/2022.3/Documentation/Manual/InverseKinematics.html)、[Unity CCD](https://docs.unity3d.com/2022.3/Documentation/Manual/ContinuousCollisionDetection.html) 和 [Unity Blend Trees](https://docs.unity3d.com/2022.3/Documentation/Manual/class-BlendTree.html) 支持运动拖尾、粒子、IK、连续碰撞检测和动画混合。
- [Epic Niagara ribbon effects](https://dev.epicgames.com/documentation/en-us/unreal-engine/how-to-create-a-ribbon-effect-in-niagara-for-unreal-engine) 支持连续带状粒子效果。
- [Epic camera shakes](https://dev.epicgames.com/documentation/unreal-engine/camera-shakes-in-unreal-engine) 支持镜头震动术语。
- [Epic Fresnel materials](https://dev.epicgames.com/documentation/unreal-engine/using-fresnel-in-your-unreal-engine-materials?lang=en-US)、[Epic volumetric fog](https://dev.epicgames.com/documentation/en-us/unreal-engine/volumetric-fog-in-unreal-engine?lang=en-US)、[Epic decals](https://dev.epicgames.com/documentation/en-us/unreal-engine/decal-materials-in-unreal-engine) 和 [Epic LOD](https://dev.epicgames.com/documentation/en-us/unreal-engine/creating-and-using-lods-in-unreal-engine) 支持边缘光、体积雾、表面贴花和模型细节层级。
- [Godot 2D parallax](https://docs.godotengine.org/en/stable/tutorials/2d/2d_parallax.html) 支持视差滚动。
- [Maddy Thorson 的 Celeste & Forgiveness](https://www.mattmakesgames.com/articles/celeste_and_forgiveness/index.html) 支持 coyote time 和 jump buffering 的游戏手感表达。
- [Unity post-processing bloom](https://docs.unity3d.com/es/2018.4/Manual/PostProcessing-Bloom.html) 支持泛光边界。该术语只在原文表达亮部外溢时出现。
- [Blender Principled BSDF](https://docs.blender.org/manual/en/latest/render/shader_nodes/shader/principled.html) 与 [Blender Normal Map](https://docs.blender.org/manual/en/5.2/render/shader_nodes/displacement/normal_map.html) 支持材质和法线细节表达。
- [Blender retopology](https://docs.blender.org/manual/en/dev/modeling/meshes/retopology.html) 支持重拓扑术语。

## 交易与量化研究

- [QuantConnect glossary](https://www.quantconnect.com/docs/v2/writing-algorithms/key-concepts/glossary) 支持 alpha、drawdown、Sharpe ratio、look-ahead bias 等研究术语。
- [QuantConnect research guide](https://www.quantconnect.com/docs/v2/writing-algorithms/key-concepts/research-guide) 支持样本外与数据时间点检查。
- [QuantConnect walk-forward optimization](https://www.quantconnect.com/docs/v2/writing-algorithms/optimization/walk-forward-optimization) 支持滚动前向验证。
- [QuantConnect transaction fees](https://www.quantconnect.com/docs/v2/writing-algorithms/reality-modeling/transaction-fees/key-concepts) 支持交易成本。
- [Investor.gov order types](https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/types-orders) 支持订单类型和未成交处理。
- [Investor.gov asset allocation](https://www.investor.gov/additional-resources/general-resources/publications-research/info-sheets/beginners-guide-to-asset-allocation) 支持再平衡与分散化表达。
- [Investor.gov ask price](https://www.investor.gov/introduction-investing/investing-basics/glossary/ask-price) 与 [FINRA market liquidity](https://syndication.finra.org/content/understanding-market-liquidity-and-your-investments) 支持买卖价差和流动性。
- [FINRA stock due diligence](https://syndication.finra.org/content/stock-investing-and-due-diligence) 与 [Investor.gov 10-K](https://www.investor.gov/introduction-investing/getting-started/researching-investments/how-read-10-k) 支持基本面研究边界。
- [CFA Program glossary](https://www.cfainstitute.org/programs/cfa-program/candidate-resources/glossary-terms) 是专业投资和金融基础词汇的参考索引。[Investor.gov glossary](https://www.investor.gov/introduction-investing/investing-basics/glossary) 用于核对面向投资者的定义。

## xQc 公开词汇索引的边界

- [xQc AI Academy dictionary](https://xqc.academy/dictionary) 和 [Swarm words](https://xqc.academy/swarm-words) 是粉丝制作的学习网站，不是 xQc 官方术语库。B11 只把其中和游戏开发常见实践一致的词作为可选匹配，例如 hit confirmation、sound occlusion、coyote time、input buffering、sightlines、diegetic UI、property test 和 replay seed。
- [xQc 的“知道术语就更能控制细节”片段](https://xqc.academy/prompt-godhood/words/know-the-words)明确举了 global illumination。它说明“把视觉目标翻译为专业词汇”这个需求，但不能证明 xQc 逐字使用了 B11 的每个游戏术语。
- B11 不会把 rage prompting、swarm、megacook 或 zerg it 变成默认产品指令，也不会让用户的提示词自动启动 agent swarm。它们只留在研究记录中，避免把二手总结误当成技术规格。
