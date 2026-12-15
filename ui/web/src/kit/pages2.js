/* Batch 2 settings pages. All provider / model / memory data below is SIMULATED and labelled as such. */
export default function install(PO) {
  const { I, t } = PO;
  const sim = () => PO.chip(t('Example data', '示例数据'), 'sim');
  const head = (title, desc, actions = '') => `<header class="page-head with-actions"><div><div class="t-title">${title}</div><div class="t-desc">${desc}</div></div><span class="grow"></span>${actions}</header>`;
  const row = (label, desc, ctl, lead = '', extra = '') => `<div class="row ${extra}">${lead ? `<div class="lead">${I(lead)}</div>` : ''}<div class="text"><div class="label">${label}</div>${desc ? `<div class="t-desc">${desc}</div>` : ''}</div><div class="ctl">${ctl}</div></div>`;
  const sect = (title, body, aside = '') => `<section class="section"><div class="section-head"><span class="t-subtitle">${title}</span>${aside ? `<span class="t-desc">${aside}</span>` : ''}</div>${body}</section>`;
  const field = (inner, cls = '', style = 'min-width:220px') => `<div class="field ${cls}" style="${style}">${inner}</div>`;

  Object.assign(PO.pages, {

    /* ---------------- SHORTCUTS ---------------- */
    shortcuts() {
      const st = {
        ok: PO.chip(t('Active', '已启用'), 'success', 'check'),
        busy: PO.chip(t('In use by another app', '被其他应用占用'), 'warning', 'warning'),
        plan: PO.chip(t('Planned', '规划中'), 'neutral'),
        none: PO.chip(t('Not set', '未设置'), 'neutral'),
      };
      const rec = (keys, state, cls = '') => `<div style="display:flex; flex-direction:column; align-items:flex-end">
        <div style="display:flex; gap:10px; align-items:center">${field(keys ? `${PO.kbd(keys)}<span class="grow"></span>${I('edit')}` : `<span style="color:var(--text-3)">${t('Click to record', '点击录制')}</span><span class="grow"></span>${I('keyboard')}`, cls, 'min-width:196px')}<span style="width:150px; display:flex; justify-content:flex-end">${st[state]}</span></div></div>`;
      return head(t('Shortcuts', '快捷键'), t('Global shortcuts work in any app. Changes apply immediately.', '全局快捷键在任意应用中生效，修改即时应用。'), `<button class="btn ghost sm">${I('undo')}${t('Restore defaults', '恢复默认')}</button>`) +
        `<div class="banner" style="margin:2px 0 8px">${I('info')}<span class="grow">${t('New installs use <b>Win + Alt</b>. If you used 2.3, your chords stay as they were (<b>Current</b>) until you pick a preset. Side-button changes apply immediately.', '新安装默认使用 <b>Win + Alt</b>。如果你用过 2.3，原有组合会保持不变（<b>当前</b>），直到你选择其他预设。侧键修改即时生效。')}</span></div>` +
        sect(t('Preset', '预设'), `<div class="group"><div class="row"><div class="text"><div class="label">${t('Shortcut set', '快捷键方案')}</div><div class="t-desc">${t('Win + Alt chords don’t clash with app shortcuts or with AltGr on international keyboard layouts. “Current” keeps the 2.3 chords.', 'Win + Alt 组合不会与应用快捷键冲突，也不受国际键盘布局中 AltGr 的影响。“当前”保留 2.3 的组合。')}</div></div>
          <div class="ctl">${PO.seg([`Win + Alt<span class="tag">${t('Recommended', '推荐')}</span>`, t('Current (2.3)', '当前 (2.3)'), t('Copy twice', '双击复制'), t('Custom', '自定义')], 0)}</div></div></div>`) +
        sect(t('Global shortcuts', '全局快捷键'), `<div class="group">
          ${row(t('Optimize selection', '优化选中文本'), t('Optimize the selected text and show candidates.', '优化选中的文本并显示候选。'), rec(['Win', 'Alt', 'O'], 'ok'), 'sparkle-solo')}
          ${row(t('Show capsule at caret', '在光标处打开胶囊'), t('Open the capsule without running Optimize.', '打开胶囊但不立即优化。'), rec(['Win', 'Alt', 'P'], 'ok'), 'dot-inline')}
          ${row(t('Reopen last result', '重新打开上次结果'), t('Restores the last result panel for 10 minutes. No model call.', '在 10 分钟内恢复上次的结果面板，不调用模型。'), rec(['Win', 'Alt', 'Z'], 'ok'), 'history')}
          ${row(`${t('Voice — hold to talk', '语音 — 按住说话')} ${PO.chip(t('Planned', '规划中'), 'warning')}`, t('Hold to dictate a prompt. Separate from Windows voice typing (Win + H).', '按住口述提示词。与 Windows 语音输入 (Win + H) 相互独立。'), rec(['Win', 'Alt', 'V'], 'plan'), 'mic')}
          <div class="row"><div class="lead">${I('eye-off')}</div><div class="text"><div class="label">${t('Show or hide the tab', '显示/隐藏标签')}</div><div class="t-desc">${t('Hide the floating tab until you show it again.', '隐藏悬浮标签，直到再次显示。')}</div>
            <div class="field-msg err">${I('warning')}${t('Win + Alt + D is reserved by Windows (date & time). Try another key.', 'Win + Alt + D 已被 Windows 保留（日期和时间），请换一个键。')}</div></div>
            <div class="ctl"><div style="display:flex; gap:10px; align-items:center">${field(`${PO.kbd(['Win', 'Alt', 'D'])}<span class="grow"></span><span style="font-size:12px">${t('Listening…', '正在录制…')}</span>`, 'listening', 'min-width:196px')}<span style="width:150px; display:flex; justify-content:flex-end"><span class="t-caption">${t('Esc to cancel', 'Esc 取消')}</span></span></div></div></div>
          <div class="row"><div class="lead">${I('chat')}</div><div class="text"><div class="label">${t('Predict next message', '预测下一条消息')}</div><div class="t-desc">${t('Off by default. Turn on in General → Workflow. 2.3: Ctrl+Shift+Alt+I.', '默认关闭，在“通用 → 工作流”中开启。2.3：Ctrl+Shift+Alt+I。')}</div>
            <div class="field-msg warn">${I('info')}${t('Another app registered this chord first. Pick another one or close that app.', '其他应用已先注册该组合，请更换或关闭该应用。')}</div></div>
            <div class="ctl">${rec(['Win', 'Alt', 'I'], 'busy', 'warn')}</div></div>
          ${row(t('Open settings', '打开设置'), t('Also available from the capsule. 2.3: Ctrl+Shift+Alt+O.', '也可从胶囊进入。2.3：Ctrl+Shift+Alt+O。'), rec(null, 'none'), 'general')}
        </div>`) +
        sect(t('Mouse', '鼠标'), `<div class="group">
          ${row(t('Forward button (XBUTTON2)', '前进键 (XBUTTON2)'), t('Click to optimize the selection.', '单击优化选中的文本。'), field(`<span>${t('Optimize selection', '优化选中文本')}</span><span class="grow"></span>${I('chevron-down')}`, '', 'min-width:196px') + `<span style="width:150px; display:flex; justify-content:flex-end">${st.ok}</span>`, 'mouse')}
          ${row(t('Pass through when nothing is selected', '未选中文本时保留原功能'), t('Forward still navigates in browsers and Explorer when no text is selected.', '未选中文本时，浏览器和资源管理器中的“前进”仍然可用。'), PO.toggle(true))}
          ${row(t('Excluded apps', '排除的应用'), t('Never capture the button in these apps.', '在这些应用中不拦截该按键。'), `<span class="t-caption">mstsc.exe · ${t('1 more', '另 1 个')}</span><button class="btn secondary sm">${t('Edit', '编辑')}</button>`)}
          ${row(`${t('Long-press for voice', '长按语音')} ${PO.chip(t('Planned', '规划中'), 'warning')}`, t('Hold the button to dictate. Off by default.', '按住按键口述，默认关闭。'), PO.toggle(false, true), '', 'disabled')}
        </div>`) +
        sect(t('In the result panel', '结果面板内'), `<div class="group"><div class="keys">
          ${[[['1', '–', '6'], t('Select candidate', '选择候选')], [['Enter'], t('Replace selection', '替换选中文本')], [['↑', '↓'], t('Move between candidates', '切换候选')], [['Ctrl', 'C'], t('Copy candidate', '复制候选')], [['E'], t('Edit inline', '直接编辑')], [['R'], t('Regenerate', '重新生成')], [['C'], t('Compare', '对比')], [['/'], t('Write feedback', '输入反馈')], [['Alt', '←', '→'], t('Switch version', '切换版本')], [['Esc'], t('Collapse, then close', '先收起，再关闭')]]
            .map(([k, a]) => `<div><span>${k.map(x => x === '–' ? '<span class="kbd-sep">–</span>' : `<span class="kbd">${x}</span>`).join('')}</span>${a}</div>`).join('')}
        </div></div>`, t('In the review window. The compact panel never takes focus; its keys stay as in 2.3.', '适用于审阅窗口。精简面板不会获取焦点，按键与 2.3 相同。'));
    },

    /* ---------------- VOICE (planned) ---------------- */
    voice() {
      return head(`${t('Voice input', '语音输入')} ${PO.chip(t('Planned', '规划中'), 'warning')}`, t('Speak a rough prompt, then optimize it — without leaving the app you’re in.', '口述一段粗略的提示词，然后直接优化，无需离开当前应用。')) +
        `<div class="banner plan" style="margin-bottom:6px">${I('info')}<span class="grow">${t('Design concept for a planned feature. The current version does not record audio.', '这是规划中功能的设计概念。当前版本不会录制音频。')}</span></div>` +
        sect(t('Capture', '采集'), `<div class="group">
          ${row(t('Microphone access', '麦克风访问'), t('Windows → Privacy & security → Microphone → “Let desktop apps access your microphone”.', 'Windows → 隐私和安全性 → 麦克风 →“允许桌面应用访问麦克风”。'), `${PO.chip(t('Off in Windows', 'Windows 中已关闭'), 'danger', 'lock')}<button class="btn secondary sm">${I('external')}${t('Open Windows settings', '打开 Windows 设置')}</button>`, 'lock')}
          ${row(t('Microphone', '麦克风'), t('Uses the Windows default unless you pick one.', '默认使用 Windows 默认设备。'), field(`<span>${t('Windows default', 'Windows 默认')}</span><span class="grow"></span>${I('chevron-down')}`), 'mic')}
          ${row(t('Capture mode', '采集方式'), t('Hold: talk while the key or mic is held. Toggle: click to start, click to stop.', '按住：按住按键或麦克风时说话；切换：点击开始，再次点击停止。'), PO.seg([t('Hold to talk', '按住说话'), t('Toggle', '切换')], 0))}
          ${row(t('Shortcut', '快捷键'), t('Set in Shortcuts. Separate from Windows voice typing (Win + H).', '在“快捷键”中设置，与 Windows 语音输入 (Win + H) 相互独立。'), field(`${PO.kbd(['Win', 'Alt', 'V'])}<span class="grow"></span>${I('chevron-right')}`, '', 'min-width:196px'))}
        </div>`) +
        sect(t('Transcription', '转写'), `<div class="group">
          ${row(t('Engine', '引擎'), t('On-device keeps audio on this PC. Provider sends audio to the speech endpoint of a provider you configured.', '本机：音频不离开此电脑。供应商：音频发送至你配置的供应商语音接口。'), PO.seg([`${I('lock')}${t('On-device', '本机')}`, `${I('providers')}${t('Provider (BYOK)', '供应商 (自带密钥)')}`], 0))}
          ${row(t('Spoken language', '口述语言'), t('Auto-detects English and Chinese, including mixed sentences.', '自动识别中英文，包括中英混说。'), field(`<span>${t('Auto (English / 中文)', '自动（English / 中文）')}</span><span class="grow"></span>${I('chevron-down')}`))}
          ${row(t('After dictation', '口述结束后'), t('Review the transcript first, or go straight to candidates.', '先检查转写文本，或直接生成候选。'), PO.seg([t('Show transcript', '显示转写'), t('Optimize immediately', '立即优化')], 0))}
        </div>`) +
        sect(t('Privacy', '隐私'), `<div class="group">
          ${row(t('Audio is never saved', '音频从不保存'), t('Audio is discarded as soon as it is transcribed. Only the text you keep is stored.', '转写完成后立即丢弃音频，只保存你保留的文本。'), PO.chip(t('Always', '始终'), 'success', 'check'), 'privacy')}
          ${row(t('Learn from dictated prompts', '从口述提示词中学习'), t('Follows “Learn from optimization behavior” in Privacy.', '遵循“隐私”中的“从优化行为中学习”设置。'), `<button class="link">${t('Privacy', '隐私')}${I('chevron-right')}</button>`, 'memory')}
        </div>`);
    },

    /* ---------------- PROVIDERS ---------------- */
    providers() {
      const P = [
        ['OpenCode Go', 'ok', t('Connection verified', '连接已验证')],
        ['Google Gemini', '', t('Key saved · connection untested', '密钥已保存 · 连接未测试')],
        ['OpenAI', 'warn', t('Route pending live validation', '线路待真实验证')],
        ['Anthropic', 'warn', t('Route pending live validation', '线路待真实验证')],
        ['DeepSeek', 'warn', t('Route pending live validation', '线路待真实验证')],
      ];
      const list = `<div class="list">${P.map((p, i) => `<div class="li ${i === 0 ? 'on' : ''}"><div class="avatar">${p[0][0]}</div><div class="grow"><div class="ttl">${p[0]}</div><div class="sub ${p[1] === 'err' ? 'err' : ''}"><span class="sdot ${p[1]}"></span>${p[2]}</div></div>${I('chevron-right', 's16')}</div>`).join('')}</div>`;
      const detail = `<div class="detail">
        <div class="detail-head"><div class="avatar" style="width:40px;height:40px;border-radius:10px;display:grid;place-items:center;background:var(--neutral-soft);font-weight:600">G</div><div><div class="t-subtitle">OpenCode Go</div><div class="t-caption">${t('Default route in 2.3', '2.3 默认线路')}</div></div><span class="grow"></span>${PO.chip(t('Connection verified', '连接已验证'), 'success', 'check')}</div>
        <div style="padding:16px 18px; display:flex; flex-direction:column; gap:14px">
          <div><div class="field-label">${t('API key', 'API 密钥')}<span>${t('Stored encrypted on this PC · never shown again', '加密保存在此电脑 · 不会再次显示')}</span></div>
            <div style="display:flex; gap:8px">${field(`${I('lock')}<span class="secret">••••••••••••••••</span><span class="grow"></span><span class="t-caption">${t('Saved', '已保存')}</span>`, 'wide', '')}<button class="btn secondary">${t('Replace', '替换')}</button></div></div>
          <div><div class="field-label">${t('Endpoint', '接口地址')}<span>${t('Fixed for this provider', '此供应商固定')}</span></div>${field('opencode.ai · Go gateway', 'wide mono', '')}</div>
          <div class="kv">
            <span>${t('Connection', '连接')}</span><span style="display:flex; flex-wrap:wrap; gap:6px 8px; align-items:center"><span class="field-msg ok" style="margin:0">${I('check')}${t('Verified 2 min ago', '2 分钟前验证通过')}</span><span class="grow"></span><button class="btn secondary sm">${I('refresh')}${t('Test connection', '测试连接')}</button></span>
            <span>${t('Models', '模型')}</span><span style="display:flex; gap:8px; align-items:center"><span>gpt-6-luna</span><button class="link">${t('Choose in Models', '在“模型”中选择')}${I('chevron-right')}</button></span>
            <span>${t('Use for optimization', '用于优化')}</span><span>${PO.toggle(true)}</span>
          </div>
        </div>
        <div class="detail-foot"><button class="btn danger-ghost sm">${I('trash')}${t('Remove provider', '移除供应商')}</button><span class="foot-end"><span class="t-caption">${t('Changes save automatically', '自动保存')}</span></span></div>
      </div>`;
      return head(t('Providers', '供应商'), t('Connect providers with your own API keys. Keys stay on this PC and are never displayed after saving.', '使用你自己的 API 密钥连接供应商。密钥保存在本机，保存后不再显示。'), `${sim()}<button class="btn primary sm">${I('plus')}${t('Add provider', '添加供应商')}</button>`) +
        `<div class="split" style="margin-top:4px">${list}${detail}</div>` +
        `<div class="banner warn" style="margin-top:14px">${I('info')}<span class="grow"><b>OpenAI · Anthropic · DeepSeek</b> · ${t('These direct routes are pending live validation. You can save a key, but optimization won’t use them until they are validated.', '这些直连线路仍待真实验证。可以先保存密钥，但验证前不会用于优化。')}</span></div>`;
    },

    /* ---------------- MODELS ---------------- */
    models() {
      const M = [
        ['gpt-6-luna', 'OpenCode Go', ['Fast'], 'measured', [1, 2]],
        ['gemini-3.1-flash-lite', 'Google Gemini', ['Fast', 'Long context'], 'none', [3]],
        ['gpt-4.1', t('OpenAI · pending', 'OpenAI · 待验证'), ['Reasoning'], 'none', []],
        ['claude-sonnet-4.5', t('Anthropic · pending', 'Anthropic · 待验证'), ['Reasoning', 'Long context'], 'none', []],
      ];
      const capT = { Reasoning: t('Reasoning', '推理'), 'Long context': t('Long context', '长上下文'), Fast: t('Fast', '快速'), Local: t('Local', '本地') };
      const bench = { measured: PO.chip(t('Measured · view', '已测量 · 查看'), 'success'), queued: PO.chip(t('Queued', '排队中'), 'cyan'), none: PO.chip(t('Not measured', '未测量'), 'neutral') };
      return head(t('Models', '模型'), t('Choose which models generate candidates. Benchmarks appear only after a real run — never estimated.', '选择用于生成候选的模型。基准结果仅在真实运行后显示，绝不估算。'), sim()) +
        sect(t('Candidate slots', '候选槽位'), `<div class="slots">${[['gpt-6-luna', t('Concise · Concise angle', '简略 · 简洁角度')], ['gpt-6-luna', t('Detailed · Complete brief', '详细 · 完整需求')], ['gemini-3.1-flash-lite', t('Concise · Action-first', '简略 · 行动优先')]].map((s, i) => `<div class="slot"><span class="n">${i + 1}</span><div style="flex:1"><div class="m">${s[0]}</div><div class="v">${s[1]}</div></div>${I('chevron-down', 's16')}</div>`).join('')}</div>`, t('3 candidates · slots 1–2 use “One model, two versions”', '3 个候选 · 槽位 1–2 使用“同模型两个版本”')) +
        `<section class="section"><div style="display:flex; gap:10px; align-items:center; margin-bottom:12px">${field(`${I('search')}<span style="color:var(--text-3)">${t('Search models', '搜索模型')}</span>`, '', 'min-width:260px')}
          <div class="fchips">${[t('All providers', '全部供应商'), 'OpenCode Go', 'Gemini', t('Pending', '待验证')].map((x, i) => `<span class="fchip ${i === 0 ? 'on' : ''}">${x}</span>`).join('')}</div><span style="flex:1"></span>
          <div class="fchips">${['Reasoning', 'Fast', 'Local'].map(x => `<span class="fchip">${capT[x]}</span>`).join('')}</div></div>
          <div class="group" style="padding:0 4px"><table class="tbl"><thead><tr><th>${t('Model', '模型')}</th><th>${t('Provider', '供应商')}</th><th>${t('Capabilities', '能力')}</th><th>${t('Benchmark', '基准')}</th><th style="text-align:right">${t('Used in', '使用于')}</th></tr></thead><tbody>
          ${M.map((m, i) => `<tr class="${i === 0 ? 'on' : ''}"><td class="mname">${m[0]}</td><td>${m[1]}</td><td><div class="caps">${m[2].map(c => PO.chip(capT[c], c === 'Local' ? 'cyan' : 'neutral')).join('')}</div></td><td>${bench[m[3]]}</td><td style="text-align:right">${m[4].length ? m[4].map(s => PO.chip(t('Slot ', '槽位 ') + s, 'accent')).join(' ') : `<button class="btn ghost sm">${t('Assign', '分配')}</button>`}</td></tr>`).join('')}
          </tbody></table></div>
          <div class="t-caption" style="margin-top:10px">${t('Capability labels come from provider metadata or your own tags. Results stay on this PC.', '能力标签来自供应商元数据或你的自定义标签。结果保存在本机。')}</div></section>`;
    },

    /* ---------------- PROFILES ---------------- */
    profiles() {
      const L = [
        [t('Payments service', '支付服务'), true, t('Development', '日常开发')],
        [t('Marketing copy · 中文', '营销文案 · 中文'), false, t('Writing', '表达润色')],
        [t('Thesis writing', '论文写作'), false, t('Learning', '学习与知识')],
        [t('Weekly reports', '周报'), false, t('Work & Planning', '工作与规划')],
      ];
      const list = `<div class="list">${L.map((p, i) => `<div class="li ${i === 0 ? 'on' : ''}"><div class="avatar">${I('profiles', 's18')}</div><div class="grow"><div class="ttl">${p[0]}</div><div class="sub">${p[1] ? `<span class="sdot ok"></span>${t('Active', '启用中')} · ` : ''}${p[2]}</div></div></div>`).join('')}
        <div style="padding:8px 4px 2px"><button class="btn ghost sm" style="width:100%">${I('plus')}${t('New profile', '新建档案')}</button></div></div>`;
      const instr = t(`Project: payments service (Python 3.12, FastAPI).
• Keep public function signatures unchanged.
• Prefer pure functions and pytest tests.
• Never suggest new third-party dependencies.
• Money is Decimal — never float.`, `项目：支付服务（Python 3.12，FastAPI）
• 保持公共函数签名不变
• 优先使用纯函数与 pytest 测试
• 不引入新的第三方依赖
• 金额一律使用 Decimal，禁止 float`);
      const detail = `<div class="detail">
        <div class="detail-head"><div><div class="t-subtitle">${L[0][0]}</div><div class="t-caption">${t('Added to every optimization while active', '启用时附加到每次优化')}</div></div><span class="grow"></span><span class="toggle-wrap">${t('Active', '启用')}${PO.toggle(true)}</span></div>
        <div style="padding:16px 18px; display:flex; flex-direction:column; gap:14px">
          <div><div class="field-label">${t('Name', '名称')}</div>${field(L[0][0], 'wide', '')}</div>
          <div><div class="field-label">${t('Applies to scenarios', '适用场景')}<span>${t('Empty = all scenarios', '留空 = 全部场景')}</span></div><div class="fchips">${PO.SCENARIOS.map((s, i) => `<span class="fchip ${i === 0 || i === 4 ? 'on' : ''}">${I(s.icon)}${t(s.en, s.zh)}</span>`).join('')}</div></div>
          <div><div class="field-label">${t('Instructions', '指令')}<span>${instr.length} / 4000</span></div><div class="area focus">${instr}</div></div>
          <div class="banner info">${I('info')}<span class="grow">${t('Only one profile is active at a time. Activating another pauses this one.', '同一时间只启用一个档案，启用其他档案会暂停当前档案。')}</span></div>
        </div>
        <div class="detail-foot"><button class="btn danger-ghost sm">${I('trash')}${t('Delete', '删除')}</button><button class="btn ghost sm">${I('copy')}${t('Duplicate', '复制')}</button><span class="foot-end"><span class="t-caption" style="display:inline-flex;gap:6px;align-items:center"><span class="sdot warn"></span>${t('Unsaved changes', '有未保存的更改')}</span><button class="btn secondary sm">${t('Discard', '放弃')}</button><button class="btn primary sm">${t('Save', '保存')}</button></span></div>
      </div>`;
      return head(t('Prompt Profiles', '提示档案'), t('Reusable project instructions added to your prompts while a profile is active.', '可复用的项目指令，启用档案时会附加到你的提示词中。'), sim()) + `<div class="split" style="margin-top:4px">${list}${detail}</div>`;
    },

    /* ---------------- LANGUAGE ---------------- */
    language() {
      return head(t('Language', '语言'), t('Interface language and the language of optimized prompts are set separately.', '界面语言与优化结果语言分别设置。')) +
        sect(t('Interface', '界面'), `<div class="group">${row(t('Display language', '显示语言'), t('System follows the Windows display language.', '“跟随系统”使用 Windows 显示语言。'), PO.seg([t('System', '跟随系统'), 'English', '简体中文'], 0), 'language')}</div>`) +
        sect(t('Optimized prompts', '优化结果'), `<div class="group">
          ${row(t('Output language', '输出语言'), t('“Same as input” keeps Chinese prompts in Chinese and English in English.', '“与输入相同”会让中文提示词保持中文，英文保持英文。'), field(`<span>${t('Same as input', '与输入相同')}</span><span class="grow"></span>${I('chevron-down')}`), 'chat')}
          ${row(t('Keep code and identifiers as written', '保持代码与标识符原样'), t('Never translate code, file names, API names or text in backticks.', '不翻译代码、文件名、API 名称或反引号中的内容。'), PO.toggle(true), 'code')}
        </div>`) +
        sect(t('Preview', '预览'), `<div class="cmp">
          <div class="pane"><div class="pane-head">English</div><div class="pane-body" style="display:flex; flex-direction:column; gap:10px; align-items:flex-start">${PO.capsule().replace('优化</button>', 'Optimize</button>')}<span class="tip" style="position:relative">Click to open Prompt Optimizer</span></div></div>
          <div class="pane"><div class="pane-head">简体中文</div><div class="pane-body" style="display:flex; flex-direction:column; gap:10px; align-items:flex-start">${PO.capsule().replace('Optimize</button>', '优化</button>')}<span class="tip" style="position:relative">点击打开 Prompt Optimizer</span></div></div>
        </div>`);
    },

    /* ---------------- MEMORY CENTER ---------------- */
    memory(tab = 'prefs') {
      const P = [
        [t('Keep code identifiers in backticks', '代码标识符保留在反引号中'), t('Development', '日常开发'), 9, 'Active'],
        [t('Prefer numbered steps for plans', '计划类内容使用编号步骤'), t('Work & Planning', '工作与规划'), 5, 'Active'],
        [t('Remove greetings and sign-offs', '去掉问候语与结尾客套'), t('All scenarios', '全部场景'), 7, 'Active'],
        [t('Formal register for Chinese output', '中文输出使用正式语体'), t('Writing', '表达润色'), 3, 'Proposed'],
        [t('Add acceptance criteria to tasks', '为任务补充验收标准'), t('Development', '日常开发'), 2, 'Paused'],
      ];
      const stC = { Active: PO.chip(t('Active', '生效中'), 'success'), Proposed: PO.chip(t('Needs review', '待确认'), 'warning'), Paused: PO.chip(t('Paused', '已暂停'), 'neutral') };
      const strip = `<div class="group"><div class="stats">
        <div><div class="lbl">${t('Learning', '学习状态')}</div><div style="display:flex; gap:6px; margin-top:6px; flex-wrap:wrap">${PO.chip(t('Local: on', '本地：开启'), 'success', 'check')}${PO.chip(t('Cloud: authorization required', '云端：需要授权'), 'warning')}</div></div>
        <div><div class="num">5</div><div class="lbl">${t('Preferences', '偏好')}</div></div>
        <div><div class="num">14</div><div class="lbl">${t('Personal examples', '个人示例')}</div></div>
        <div><div class="num">26</div><div class="lbl">${t('Evidence events', '证据事件')}</div></div>
      </div></div>`;
      const tabs = `<div class="tabs" style="margin-top:22px"><span class="${tab === 'prefs' ? 'on' : ''}">${t('Learned preferences', '已学习偏好')}<span class="count">5</span></span><span class="${tab === 'examples' ? 'on' : ''}">${t('Personal examples', '个人示例')}<span class="count">14</span></span><span>${t('Activity', '学习动态')}</span></div>`;
      let body;
      if (tab === 'prefs') {
        const list = `<div class="list">${P.map((p, i) => `<div class="li ${i === 0 ? 'on' : ''}" style="align-items:flex-start"><div class="grow"><div class="ttl" style="white-space:normal">${p[0]}</div><div class="sub" style="margin-top:4px">${p[1]} · ${t(`${p[2]} edits`, `${p[2]} 次修改`)}</div></div>${stC[p[3]]}</div>`).join('')}</div>`;
        const ev = [
          ['VS Code', t('Dec 8', '12 月 8 日'), `${t('Refactor', '重构')} <del class="d">parseOrder</del> <ins class="d">\`parseOrder()\`</ins> ${t('and add tests', '并添加测试')}`],
          ['Chrome · ChatGPT', t('Dec 5', '12 月 5 日'), `${t('Explain why', '解释为什么')} <del class="d">useEffect</del> <ins class="d">\`useEffect\`</ins> ${t('runs twice', '会执行两次')}`],
          ['Windows Terminal', t('Dec 2', '12 月 2 日'), `${t('Fix the failing', '修复失败的')} <del class="d">test_refund</del> <ins class="d">\`test_refund\`</ins> ${t('case', '用例')}`],
        ];
        const detail = `<div class="detail">
          <div class="detail-head"><div style="flex:1"><div class="t-subtitle">${P[0][0]}</div><div class="t-caption" style="margin-top:2px">${t('Learned from 9 of your edits · first seen Nov 21', '来自你的 9 次修改 · 首次出现于 11 月 21 日')}</div></div>${stC.Active}</div>
          <div style="padding:14px 18px">
            <div class="kv" style="margin-bottom:14px"><span>${t('Scope', '范围')}</span><span>${PO.seg([t('All', '全部'), t('Development', '日常开发'), t('This app', '此应用')], 1)}</span>
            <span>${t('Stored', '存储')}</span><span style="display:flex; gap:6px">${PO.chip(t('This PC only', '仅此电脑'), 'cyan', 'lock')}</span></div>
            <div class="field-label">${t('Evidence — your edits', '证据 — 你的修改')}<span>${t('3 of 9', '9 条中的 3 条')}</span></div>
            ${ev.map(e => `<div class="evi"><div class="meta">${I('pen', 's14')}<span>${e[0]}</span><span>·</span><span>${e[1]}</span></div><div class="txt">${e[2]}</div></div>`).join('')}
            <button class="link" style="margin-top:10px">${t('Show all 9', '显示全部 9 条')}${I('chevron-down')}</button>
          </div>
          <div class="detail-foot"><button class="btn danger-ghost sm">${I('trash')}${t('Forget', '遗忘')}</button><span class="foot-end"><button class="btn secondary sm">${I('edit')}${t('Edit wording', '修改描述')}</button><button class="btn secondary sm">${t('Pause', '暂停')}</button></span></div>
        </div>`;
        body = `<div class="split" style="grid-template-columns: 300px 1fr">${list}${detail}</div>`;
      } else {
        const X = [
          [t('help me refactor this function and add tests', '帮我重构这个函数并加测试'), t('Refactor `parseOrder()` into small pure functions, keep its signature, and add pytest tests for edge cases.', '将 `parseOrder()` 重构为小的纯函数，保持签名不变，并为边界情况添加 pytest 测试。'), t('Development', '日常开发'), 'VS Code', t('Dec 8', '12 月 8 日')],
          [t('write weekly update', '写周报'), t('Draft this week’s status update as numbered sections: done, in progress, blocked, next.', '以编号分节撰写本周进展：已完成、进行中、受阻、下一步。'), t('Work & Planning', '工作与规划'), 'Outlook', t('Dec 6', '12 月 6 日')],
          [t('explain useEffect twice', '解释 useEffect 执行两次'), t('Explain why `useEffect` runs twice in React 18 development mode, with a minimal example.', '解释为什么 React 18 开发模式下 `useEffect` 会执行两次，并给出最小示例。'), t('Learning', '学习与知识'), 'Chrome', t('Dec 5', '12 月 5 日')],
        ];
        body = `<div class="banner info" style="margin-bottom:12px">${I('lock')}<span class="grow">${t('Examples stay on this PC. Sending them to your provider is off in Privacy.', '示例保存在本机。“隐私”中已关闭将其发送给供应商。')}</span><button class="link">${t('Privacy', '隐私')}${I('chevron-right')}</button></div>
          <div class="group">${X.map(x => `<div class="row" style="align-items:flex-start; padding:14px 18px"><div class="text">
            <div class="quote" style="margin-top:0; grid-template-columns:72px 1fr"><b>${t('You typed', '你输入')}</b><span style="color:var(--text-2)">${x[0]}</span><b>${t('You kept', '你保留')}</b><span>${x[1].replace(/`([^`]+)`/g, '<code class="i">$1</code>')}</span></div>
            <div class="t-caption" style="margin-top:8px; display:flex; gap:8px; align-items:center">${PO.chip(x[2], 'neutral')}<span>${x[3]} · ${x[4]}</span>${PO.chip(t('This PC only', '仅此电脑'), 'cyan', 'lock')}</div></div>
            <div class="ctl"><button class="icon-btn">${I('eye-off', 's18')}</button><button class="icon-btn">${I('trash', 's18')}</button></div></div>`).join('')}</div>`;
      }
      return head(t('Memory Center', '记忆中心'), t('What Prompt Optimizer has learned from your edits, with the evidence behind each item.', 'Prompt Optimizer 从你的修改中学到的内容，以及每项背后的证据。'), PO.chip(t('Simulated data', '模拟数据'), 'sim')) + strip + tabs + body;
    },

    /* ---------------- PRIVACY ---------------- */
    privacy() {
      const perm = (icon, on, title, desc, flow, flowIcon, side, req = '') => `<div class="perm"><div class="lead ${on ? 'on' : ''}">${I(icon)}</div>
        <div><div class="title">${title}</div><div class="t-desc" style="margin-top:3px">${desc}</div><div class="flow-chip">${I(flowIcon)}${flow}</div>${req}</div>
        <div class="side">${side}</div></div>`;
      return head(t('Privacy', '隐私'), t('Four independent permissions. Turning one off never turns another on, and you can revoke any of them at any time.', '四项相互独立的权限。关闭任何一项都不会开启另一项，且可随时撤销。')) +
        `<div class="group">
          ${perm('memory', true, t('Learn from optimization behavior', '从优化行为中学习'), t('Uses which candidate you pick and how you edit it to propose preferences in Memory Center.', '根据你选择的候选和修改方式，在记忆中心中提出偏好。'), t('Stays on this PC', '仅保留在此电脑'), 'lock', PO.toggle(true) + PO.chip(t('On', '已开启'), 'success'))}
          ${perm('profiles', true, t('Retain personal examples locally', '在本地保留个人示例'), t('Keeps “what you typed → what you kept” pairs as examples. Delete them any time in Memory Center.', '保留“你输入 → 你保留”的示例对，可随时在记忆中心删除。'), t('Stays on this PC', '仅保留在此电脑'), 'lock', PO.toggle(true) + PO.chip(t('On · 14 examples', '已开启 · 14 条'), 'success'))}
          ${perm('external', false, t('Allow personal examples to be sent externally', '允许将个人示例发送到外部'), t('Adds up to 3 matching examples to requests sent to your configured provider, to match your style.', '向你配置的供应商发送请求时，附带最多 3 条匹配示例以贴合你的风格。'), t('Leaves this PC → your provider', '离开此电脑 → 你的供应商'), 'external', PO.toggle(false) + PO.chip(t('Off', '已关闭'), 'neutral'),
            `<div class="req">${I('info')}${t('Requires “Retain personal examples locally”.', '需要先开启“在本地保留个人示例”。')}</div>`)}
          ${perm('language', false, t('Allow cloud semantic learning', '允许云端语义学习'), t('Lets a cloud service generalize preferences from your examples. Not yet verified with a real provider.', '允许云端服务从你的示例中归纳偏好。尚未通过真实供应商验证。'), t('Leaves this PC → cloud learning service', '离开此电脑 → 云端学习服务'), 'external', PO.toggle(false) + PO.chip(t('Authorization required', '需要授权'), 'warning'),
            `<div style="margin-top:10px"><button class="btn secondary sm">${I('shield')}${t('Review & authorize…', '查看并授权…')}</button></div>`)}
        </div>` +
        sect(t('Sent with normal optimizations', '随普通优化发送'), `<div class="group">
          ${perm('memory', true, t('Send related memory rules', '发送相关记忆规则'), t('Adds rules that match the scenario, profile or target AI to each optimization request. Exists in 2.3 (“Send related rules with normal optimizations”).', '在每次优化请求中附带与场景、档案或目标 AI 匹配的规则。2.3 已有（“随普通优化发送相关偏好”）。'), t('Leaves this PC → your provider', '离开此电脑 → 你的供应商'), 'external', PO.toggle(true) + PO.chip(t('On', '已开启'), 'success'))}
        </div>`, t('Active Prompt Profile and Personal Style are sent too — the result panel’s “Applied” list shows each request (proposed).', '启用中的提示词档案与个人表达偏好也会随请求发送 — 结果面板的“已应用”列表会逐次展示（提议）。')) +
        sect(t('Data on this PC', '此电脑上的数据'), `<div class="group">
          ${row(t('Export learning data', '导出学习数据'), t('Preferences, evidence and examples as a JSON file.', '将偏好、证据与示例导出为 JSON 文件。'), `<button class="btn secondary sm">${t('Export…', '导出…')}</button>`, 'external')}
          ${row(t('Delete all learning data', '删除全部学习数据'), t('Removes preferences, evidence and examples. Permissions stay as they are.', '删除偏好、证据与示例，权限设置保持不变。'), `<button class="btn danger-ghost sm">${I('trash')}${t('Delete all…', '全部删除…')}</button>`, 'trash')}
        </div>`);
    },
  });
}
