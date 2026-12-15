/* Batch 2.5 (design coverage pass): History & Advanced settings page, onboarding frames, result-panel
   streaming and error states. All content is SIMULATED sample data. */
export default function install(PO) {
  const { I, t } = PO;
  const head = (title, desc, actions = '') => `<header class="page-head with-actions"><div><div class="t-title">${title}</div><div class="t-desc">${desc}</div></div><span class="grow"></span>${actions}</header>`;
  const row = (label, desc, ctl, lead = '', extra = '') => `<div class="row ${extra}">${lead ? `<div class="lead">${I(lead)}</div>` : ''}<div class="text"><div class="label">${label}</div>${desc ? `<div class="t-desc">${desc}</div>` : ''}</div><div class="ctl">${ctl}</div></div>`;
  const sect = (title, body, aside = '') => `<section class="section"><div class="section-head"><span class="t-subtitle">${title}</span>${aside ? `<span class="t-desc">${aside}</span>` : ''}</div>${body}</section>`;
  const field = (inner, style = 'min-width:180px') => `<div class="field" style="${style}">${inner}</div>`;
  const nb = x => `<span class="nb">${x}</span>`;

  /* ---------------- SETTINGS › HISTORY & ADVANCED ---------------- */
  PO.pages.history = () => {
    const oc = {
      verified: PO.chip(t('Verified', '已验证'), 'success', 'check'),
      not_replaced: PO.chip(t('Not replaced', '未替换'), 'warning', 'warning'),
      unconfirmed: PO.chip(t('Unconfirmed', '未确认'), 'cyan', 'info'),
    };
    const item = (time, app, orig, res, o) => `<div class="hist-item"><div class="hist-meta"><span class="t-caption nb">${time}</span><span class="t-caption">·</span><span class="t-caption nb">${app}</span><span class="grow"></span>${oc[o]}</div>
      <div class="hist-text"><span class="o">${orig}</span>${I('chevron-right', 's14')}<span class="r">${res}</span></div>
      <div class="hist-acts"><button class="btn ghost sm">${I('copy')}${t('Copy result', '复制结果')}</button><button class="btn ghost sm">${I('trash')}${t('Delete', '删除')}</button></div></div>`;
    return head(t('History & Advanced', '历史与高级'), t('Local history, troubleshooting and compatibility. Everything here stays on this PC.', '本地历史、故障排查与兼容性选项。此处所有内容都只保存在本机。')) +
      sect(t('History', '历史'), `<div class="group">
        ${row(t('Keep history', '保留历史'), t('Saves each result on this PC. “Reopen last result” works for 10 minutes even when this is off.', '在本机保存每次结果。即使关闭，“重新打开上次结果”仍可在 10 分钟内使用。'), PO.toggle(true), 'history')}
        ${row(t('Keep for', '保留时长'), '', field(`<span>${t('30 days', '30 天')}</span><span class="grow"></span>${I('chevron-down')}`))}
        ${row(t('Result cache', '结果缓存'), t('Reuses a result when exactly the same text is optimized again with the same settings.', '使用相同设置再次优化完全相同的文本时，直接复用结果。'), PO.toggle(true), 'layers')}
      </div>
      <div class="group hist" style="margin-top:12px">
        <div class="hist-bar">${PO.seg([t('All', '全部'), t('Verified', '已验证'), t('Not replaced', '未替换'), t('Unconfirmed', '未确认')], 0)}<span class="grow"></span>${PO.chip(t('Example data', '示例数据'), 'sim')}</div>
        ${item(t('Today 14:32', '今天 14:32'), 'VS Code', t('refactor parseOrder so it’s easier to test…', '重构 parseOrder 让它更好测试…'), t('Refactor parseOrder() into small pure functions…', '将 parseOrder() 重构为若干小的纯函数…'), 'verified')}
        ${item(t('Today 11:05', '今天 11:05'), 'Chrome', t('summarize this thread for the team…', '把这个讨论串总结给团队…'), t('Summarize the thread in five bullets…', '用五个要点总结讨论串…'), 'unconfirmed')}
        ${item(t('Yesterday 17:48', '昨天 17:48'), t('Notepad', '记事本'), t('write a weekly status update…', '给团队写一份周报…'), t('Write a weekly status update with blockers…', '写一份包含受阻事项的周报…'), 'not_replaced')}
        <div class="hist-foot">${I('info', 's14')}<span class="grow">${t(`Success rate counts verified replacements only: ${nb('18 of 21')} this month. Copied, unconfirmed and not-replaced results stay in history but aren’t counted as successes.`, `成功率只统计已验证的替换：本月 ${nb('21 次中 18 次')}。已复制、未确认与未替换的结果会保留在历史中，但不计为成功。`)}</span></div>
      </div>
      <div style="display:flex; justify-content:flex-end; margin-top:10px"><button class="btn secondary sm">${I('trash')}${t('Clear history…', '清除历史…')}</button></div>`) +
      sect(t('Appearance & accessibility', '外观与辅助功能'), `<div class="group">
        ${row(t('Transparency', '透明效果'), t('Follows Windows “Transparency effects” (currently on). Reduce makes every surface solid while keeping the theme’s colours.', '跟随 Windows“透明效果”（当前开启）。选择“减少”后所有表面变为实色，主题配色保持不变。'), PO.seg([t('Follow Windows', '跟随 Windows'), t('Reduce', '减少')], 0), 'glass')}
        ${row(t('High contrast', '高对比度'), t('Used automatically when a Windows contrast theme is on. Glass, shadows and tints are replaced by system colours.', '开启 Windows 对比度主题时自动使用。玻璃、阴影与着色改为系统颜色。'), PO.chip(t('Off in Windows', 'Windows 中未开启'), 'neutral'), 'eye-off')}
      </div>`) +
      sect(t('Troubleshooting', '故障排查'), `<div class="group">
        ${row(t('Logs', '日志'), t('Counts, timings and app names only — never your text, results, clipboard or keys.', '只记录次数、耗时与应用名称，从不记录你的文本、结果、剪贴板或密钥。'), `<button class="btn secondary sm">${I('external')}${t('Open log folder', '打开日志文件夹')}</button>`, 'book')}
        ${row(t('Diagnostics', '诊断信息'), t('Version, settings and display info for a bug report. Prompts, results and keys are never included.', '用于问题反馈的版本、设置与显示信息。不包含提示词、结果或密钥。'), `<button class="btn secondary sm">${t('Export…', '导出…')}</button>`, 'shield')}
      </div>`) +
      sect(t('Compatibility', '兼容性'), `<div class="group">
        ${row(t('Interface', '界面'), t('Classic uses the previous interface. Switch if the standard one doesn’t work well on this PC; it applies after a restart.', '“经典”使用旧版界面。若标准界面在本机运行不佳可切换，重启后生效。'), PO.seg([`${t('Standard', '标准')}<span class="tag">${t('Default', '默认')}</span>`, t('Classic', '经典')], 0), 'window')}
        ${row(t('Legacy edge capsule', '旧版边缘胶囊'), t('Use the 2.2 capsule at the field edge instead of the tab. Floating entry in General is then unavailable.', '用 2.2 的输入框边缘胶囊代替标签。开启后，“通用”中的悬浮入口不可用。'), PO.toggle(false), 'dock-edge')}
        ${row(t('Show only on hover', '仅悬停时显示'), t('Applies to the legacy edge capsule.', '仅用于旧版边缘胶囊。'), PO.toggle(true, true), '', 'disabled')}
      </div>`) +
      sect(t('Reset', '重置'), `<div class="group">${row(t('Reset all settings', '重置所有设置'), t('Restores defaults. Keys, history and Memory Center data are kept unless you choose otherwise.', '恢复默认设置。除非你另行选择，否则保留密钥、历史与记忆中心数据。'), `<button class="btn secondary sm danger-text">${t('Reset…', '重置…')}</button>`, 'refresh')}</div>`);
  };

  /* ---------------- RESULT PANEL: STREAMING & ERROR STATES ----------------
     kinds: generating · partial · timeout · auth · ratelimit · offline · provider · copyfail
     Rules: no automatic retries; nothing is replaced while generating or after an error; keys are never shown. */
  const frame = (title, busy, body, foot, width) => `<div class="float glass-fx result" style="width:${width}px">
      <div class="result-head"><div class="brand">${busy ? '<span class="spinner" style="width:14px;height:14px;color:#fff"></span>' : I('sparkle-solo')}</div><span class="ttl">${title}</span>${PO.chip(t('Development', '日常开发'), 'accent', 'code')}<span class="grow"></span>${PO.chip(t('Simulated', '模拟'), 'sim')}<button class="icon-btn" aria-label="Expand">${I('external', 's16')}</button><button class="icon-btn" aria-label="Close">${I('close', 's16')}</button></div>
      <div class="original"><b>${t('Original', '原文')}</b><span>${PO.D.original}</span></div>${body}${foot}</div>`;
  const skel = (w = [92, 78, 54]) => `<div class="skel">${w.map(x => `<i style="width:${x}%"></i>`).join('')}</div>`;
  const slot = (i, inner, meta, cls = '') => `<div class="cand ${cls}"><span class="idx">${i}</span><div class="body">${inner}<div class="meta">${meta}</div></div></div>`;
  const errBlock = (icon, tone, title, desc, acts) => `<div class="rstate plate"><span class="rs-ico" style="color:var(--${tone})">${I(icon)}</span><div class="rs-text"><div class="rs-title">${title}</div><div class="rs-desc">${desc}</div></div>${acts ? `<div class="rs-acts">${acts}</div>` : ''}</div>`;
  const unchanged = t('Nothing was replaced; your text is unchanged.', '未替换任何内容，你的文本保持不变。');
  const retry = (primary = true, dis = '') => `<button class="btn ${primary ? 'primary' : 'secondary'} sm" ${dis}>${I('refresh')}${t('Retry', '重试')}</button>`;
  const provBtn = (primary) => `<button class="btn ${primary ? 'primary' : 'ghost'} sm">${I('providers')}${t('Providers', '供应商')}</button>`;
  PO.liveResult = { frame, slot, skel, retry, provBtn, errBlock };
  PO.resultState = (kind, { width = 456 } = {}) => {
    const C = PO.D.cands;
    const dimBar = PO.actbar({ guard: `<span class="guard neutral muted-g">${I('shield')}${t('Checking…', '检查中…')}</span>`, canReplace: false }).replace(/<button class="btn (primary|secondary) sm copy"/, '<button disabled class="btn secondary sm copy"');
    if (kind === 'generating') return frame(t('Optimizing · 1 of 3 ready', '优化中 · 3 个中已完成 1 个'), true, `<div class="cands plate">
        ${slot(1, `<div>${PO.code(C[0].text)}</div>`, `${PO.chip(PO.angleT(C[0].a), 'neutral')}<span class="t-caption mono" style="font-size:11px">· ${C[0].model}</span>`, 'on')}
        ${slot(2, `<div class="stream">${PO.code(C[1].text.slice(0, 118))}<span class="tcaret"></span></div>`, `<span class="t-caption">${t('Writing…', '生成中…')}</span><span class="t-caption mono" style="font-size:11px">· ${C[1].model}</span>`, 'pending')}
        ${slot(3, skel(), `<span class="t-caption">${t('Waiting for the model', '等待模型响应')}</span><span class="t-caption mono" style="font-size:11px">· ${C[2].model}</span>`, 'pending')}</div>
        <div class="target">${I('replace')}<span>${t('Replaces your selection in', '将替换此处的选中文本：')} <b>VS Code</b></span></div>`,
      `<div class="actbar"><div class="meta"><button class="btn ghost sm">${I('close')}${t('Stop', '停止')}</button></div><div class="acts">${PO.copyBtn(false)}<button class="btn primary sm" data-act="replace">${I('replace')}${t('Replace', '替换')}</button></div></div>`, width);
    if (kind === 'partial') return frame(t('2 candidates · 1 failed', '2 个候选 · 1 个失败'), false, `<div class="cands plate">
        ${slot(1, `<div style="display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical;overflow:hidden">${PO.code(C[0].text)}</div>`, `${PO.chip(PO.angleT(C[0].a), 'neutral')}<span class="t-caption mono" style="font-size:11px">· ${C[0].model}</span>`, 'on')}
        ${slot(2, `<div style="display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden">${PO.code(C[2].text)}</div>`, `${PO.chip(PO.angleT(C[2].a), 'neutral')}<span class="t-caption mono" style="font-size:11px">· ${C[2].model}</span>`)}
        <div class="cand failed"><span class="idx">${I('warning', 's14')}</span><div class="body"><div>${t('This candidate couldn’t be generated — the model didn’t reply in time.', '这一条候选未能生成：模型未在时限内响应。')}</div><div class="meta"><span class="t-caption mono" style="font-size:11px">${C[1].model}</span></div></div><div class="tools"><button class="btn ghost sm">${I('refresh')}${t('Retry', '重试')}</button></div></div></div>
        <div class="target">${I('replace')}<span>${t('Replaces your selection in', '将替换此处的选中文本：')} <b>VS Code</b></span></div>`,
      PO.actbar({ guard: `<span class="guard neutral">${I('shield')}${t('No issues found', '未发现问题')}${I('chevron-down', 's14')}</span>`, canReplace: true }), width);
    const E = {
      timeout: ['warning', 'warning', t('The model didn’t reply in time', '模型未在时限内响应'), `${t(`${nb('gpt-6-luna')} gave no answer within 60 s.`, `${nb('gpt-6-luna')} 在 60 秒内没有响应。`)} ${unchanged}`, retry() + provBtn(false)],
      auth: ['lock', 'danger', t('OpenCode Go didn’t accept the API key', 'OpenCode Go 未接受 API 密钥'), t('The key may be expired or revoked. Update it in Providers — it is never shown here.', '密钥可能已过期或被撤销。请在“供应商”中更新，此处不会显示密钥。'), provBtn(true)],
      ratelimit: ['info', 'cyan', t('Rate limit reached', '已达到速率限制'), t(`OpenCode Go asked to wait. You can retry in ${nb('38 s')}. ${unchanged}`, `OpenCode Go 要求稍候，${nb('38 秒')}后可重试。${unchanged}`), retry(true, 'disabled') ],
      offline: ['warning', 'warning', t('Can’t reach OpenCode Go', '无法连接 OpenCode Go'), t(`Check your internet connection or proxy. ${unchanged}`, `请检查网络连接或代理。${unchanged}`), retry()],
      provider: ['warning', 'danger', t('OpenCode Go returned an error', 'OpenCode Go 返回错误'), t(`${nb('HTTP 502')} · the service may be busy. ${unchanged}`, `${nb('HTTP 502')} · 服务可能繁忙。${unchanged}`), retry() + provBtn(false)],
    }[kind];
    if (E) return frame(t('Optimization failed', '优化失败'), false, errBlock(E[0], E[1], E[2], E[3], E[4]), '', width);
    if (kind === 'copyfail') return PO.result({ count: 1, width, marks: false, target: { app: 'Chrome' } })
      .replace(/<button class="btn secondary sm copy"[^>]*>[\s\S]*?<\/button>/, `<button class="btn secondary sm copy fail" aria-live="polite">${I('warning')}${t('Couldn’t copy · Try again', '无法复制 · 重试')}</button>`);
    return '';
  };

  /* ---------------- ONBOARDING (5 steps, normal activating window) ---------------- */
  const steps = [t('Welcome', '欢迎'), t('Scenario', '场景'), t('Results', '结果'), t('Model', '模型'), t('Try it', '试用')];
  const prog = (n) => `<div class="onb-prog">${steps.map((s, i) => `<span class="${i < n ? 'done' : i === n ? 'on' : ''}"><i></i>${s}</span>`).join('')}</div>`;
  const onbWin = (n, body, next = t('Next', '下一步'), back = true, skip = '') => `<div class="win onb glass-fx"><div class="onb-head"><div class="brand">${I('sparkle-solo')}</div><b>Prompt Optimizer</b><span class="grow"></span><button class="icon-btn" aria-label="Close">${I('close', 's16')}</button></div>
      ${prog(n)}<div class="onb-body">${body}</div>
      <div class="onb-foot">${back ? `<button class="btn ghost sm">${t('Back', '上一步')}</button>` : ''}<span class="grow"></span>${skip}<button class="btn primary">${next}</button></div></div>`;
  PO.onboarding = (n) => {
    if (n === 0) return onbWin(0, `<div class="onb-hero"><div class="orb-lg">${I('sparkle-solo')}</div><div class="t-title">${t('Better prompts, right where you type', '在输入的地方，写出更好的提示词')}</div><div class="t-desc" style="max-width:420px">${t('Select text in any app and get clearer, more complete versions in seconds. You decide what replaces your text.', '在任意应用中选中文本，几秒内得到更清晰、更完整的版本。替换与否由你决定。')}</div></div>
      <div class="onb-pick"><div class="t-overline">${t('Theme', '主题')}</div>${PO.seg([t('Dark', '深色'), t('Light', '浅色'), t('Liquid Glass', '液态玻璃')], { dark: 0, light: 1, glass: 2 }[PO.theme])}<div class="t-overline" style="margin-left:18px">${t('Language', '语言')}</div>${PO.seg(['English', '中文'], PO.lang === 'zh' ? 1 : 0)}</div>`, t('Get started', '开始使用'), false);
    if (n === 1) { const S = [['code', t('Development', '日常开发'), t('Coding, bug fixing, agent collaboration', '编码、修复缺陷、与智能体协作')], ['chat', t('Everyday', '日常问答'), t('Questions, discussion, organizing ideas', '提问、讨论、整理想法')], ['book', t('Learning', '学习理解'), t('Concepts, study and understanding', '学习概念与理解原理')], ['pen', t('Writing', '表达润色'), t('Emails, copy and natural expression', '邮件、文案与自然表达')], ['briefcase', t('Work & Planning', '工作与规划'), t('Plans, reports and decisions', '方案、计划、报告与决策')]];
      return onbWin(1, `<div class="t-subtitle">${t('What do you usually use AI for?', '你通常用 AI 做什么？')}</div><div class="t-desc">${t('Choose your most common scenario. You can change it later.', '选择最常用的场景，之后可以随时更改。')}</div>
        <div class="onb-cards">${S.map((s, i) => `<div class="scene ${i === 0 ? 'on' : ''}"><div class="ic">${I(s[0])}</div><b>${s[1]}</b><span>${s[2]}</span>${i === 0 ? `<span class="ck">${I('check', 's14')}</span>` : ''}</div>`).join('')}</div>`); }
    if (n === 2) return onbWin(2, `<div class="t-subtitle">${t('How should results open?', '结果以什么方式打开？')}</div><div class="t-desc">${t('You can expand any result later.', '之后可以随时展开任一结果。')}</div>
        <div class="onb-modes"><div class="mode on"><div class="mini">${['', '', ''].map(() => '<i></i>').join('')}</div><b>${t('Compact', '精简')}</b><span>${t('Start with one result. Expand it when you want to refine.', '先给一条结果，需要继续调整时可以展开。')}</span></div>
        <div class="mode"><div class="mini wide">${['', '', '', ''].map(() => '<i></i>').join('')}</div><b>${t('Expanded', '按需展开')}</b><span>${t('Open with feedback and rewrite controls ready.', '打开就能填写反馈并调整改写。')}</span></div></div>`);
    if (n === 3) return onbWin(3, `<div class="t-subtitle">${t('Connect a model', '连接模型')}</div><div class="t-desc">${t('Prompt Optimizer uses your own API key. It’s stored with Windows Credential Manager and never shown again.', 'Prompt Optimizer 使用你自己的 API 密钥。密钥保存在 Windows 凭据管理器中，之后不会再显示。')}</div>
        <div class="group" style="margin-top:14px"><div class="row"><div class="lead">${I('providers')}</div><div class="text"><div class="label">${t('Provider', '供应商')}</div></div><div class="ctl"><div class="field" style="min-width:220px"><span>OpenCode Go</span><span class="grow"></span>${I('chevron-down')}</div></div></div>
        <div class="row"><div class="lead">${I('lock')}</div><div class="text"><div class="label">${t('API key', 'API 密钥')}</div><div class="t-desc">${t('Paste it once. Checked with a tiny request.', '粘贴一次即可，会用一个很小的请求验证。')}</div></div><div class="ctl"><div class="field" style="min-width:220px"><span class="mono">••••••••••••••••</span><span class="grow"></span></div></div></div>
        <div class="row"><div class="lead">${I('check')}</div><div class="text"><div class="label">${t('Connection', '连接')}</div></div><div class="ctl">${PO.chip(t('Connected · 12 models', '已连接 · 12 个模型'), 'success', 'check')}</div></div></div>`, t('Next', '下一步'), true, `<button class="btn ghost sm">${t('Set up later', '稍后设置')}</button>`);
    return onbWin(4, `<div class="t-subtitle">${t('Try it', '试一试')}</div><div class="t-desc">${t('Select some text below. A small tab appears just outside the field — click it, or press the shortcut.', '在下方选中一些文字，输入框外侧会出现一个小标签。点击它，或按快捷键。')}</div>
        <div class="onb-try"><div class="try-field"><span class="sel">${t('write a weekly status update for the team', '给团队写一份周报')}</span><span class="caret"></span></div>${PO.tab({ style: 'position:absolute; right:0; top:-28px' })}<div class="tip top" style="position:absolute; right:-6px; top:-74px">${PO.tabTip().replace(/<span class="kbd">Ctrl<\/span><span class="kbd-sep">\+<\/span><span class="kbd">Shift<\/span><span class="kbd-sep">\+<\/span><span class="kbd">Alt<\/span><span class="kbd-sep">\+<\/span><span class="kbd">P<\/span>/, '<span class="kbd">Win</span><span class="kbd-sep">+</span><span class="kbd">Alt</span><span class="kbd-sep">+</span><span class="kbd">O</span>')}</div></div>
        <div class="onb-keys"><span>${PO.kbd(['Win', 'Alt', 'O'])} ${t('Optimize selection', '优化选中文本')}</span><span>${PO.kbd(['Win', 'Alt', 'Z'])} ${t('Reopen last result', '重新打开上次结果')}</span><span><span class="kbd">${t('Forward', '前进键')}</span> ${t('mouse button', '鼠标侧键')}</span></div>`, t('Finish', '完成'));
  };
}
