/* Optimization-flow builders (result panel, review window, voice). Shared by artboards and the prototype.
   ALL candidate / model / Intent Guard content here is SIMULATED sample data. */
export default function install(PO) {
  const { I, t } = PO;
  const code = s => s.replace(/`([^`]+)`/g, '<code class="i">$1</code>');

  const D = {
    original: t('refactor parseOrder so it’s easier to test, keep the signature, no new dependencies, add unit tests',
      '重构 parseOrder 让它更好测试，保持签名不变，不要加新依赖，补上单元测试'),
    cands: [
      { v: 'Concise', a: 'concise', model: 'gpt-6-luna', text: t('Refactor `parseOrder()` into small pure functions so each step can be tested in isolation. Keep its public signature unchanged and add no new dependencies. Add pytest unit tests for empty, malformed and multi-currency input.',
        '将 `parseOrder()` 重构为若干小的纯函数，使每一步都能单独测试。保持公共签名不变，不引入新依赖。为空输入、格式错误和多币种输入补充 pytest 单元测试。') },
      { v: 'Detailed', a: 'brief', model: 'gpt-6-luna', text: t('Goal: make `parseOrder()` easy to test without changing behaviour. Constraints: keep the public signature; you may add a lightweight validation library. Steps: 1) extract parsing, validation and currency handling into pure helpers; 2) keep `parseOrder()` as a thin wrapper. Deliver: the refactor plus pytest tests for empty, malformed and multi-currency input.',
        '目标：在不改变行为的前提下让 `parseOrder()` 易于测试。约束：保持公共签名；可以引入一个轻量校验库。步骤：1）将解析、校验与币种处理拆为纯函数；2）`parseOrder()` 仅作为薄封装。交付：重构代码以及覆盖空输入、格式错误和多币种输入的 pytest 测试。') },
      { v: 'Concise', a: 'action', model: 'gemini-3.1-flash-lite', text: t('Split `parseOrder()` into testable pure helpers, keep the signature and dependencies unchanged, and cover edge cases with unit tests.',
        '将 `parseOrder()` 拆分为可测试的纯函数，保持签名与依赖不变，并用单元测试覆盖边界情况。') },
    ],
  };
  const vT = v => (v === 'Concise' ? t('Concise', '简略') : t('Detailed', '详细'));
  PO.D = D; PO.code = code;

  /* ---------- compact result panel (floating, anchored under the capsule) ----------
     PROPOSED parts (dashed marker): P1 target row · P2 reopened state.  “What’s applied” (P3) is deferred — applied:false by default.
     target: { app } = selection captured in that app · 'none' = no verified target (clipboard draft or reopened) · { app, fresh:'…' } = fresh explicit selection
     styleF / detailF: candidate filters (style = the slot’s angle, detail = Concise | Detailed) */
  const angleT = a => ({ concise: t('Concise', '简洁'), brief: t('Complete brief', '完整需求'), action: t('Action-first', '行动优先') }[a]);
  PO.angleT = angleT; PO.vT = vT;
  PO.appliedChip = (marks = true) => `<span class="applied ${marks ? 'prop' : ''}" role="button" aria-haspopup="dialog">${I('layers')}<b>${t('Development', '日常开发')}</b>· ${t('+2 applied', '+2 项')}${I('chevron-down', 's14')}</span>`;
  PO.targetRow = (target, marks = true) => {
    const tag = marks ? PO.propTag() : '';
    if (target === 'none') return `<div class="target ${marks ? 'prop' : ''}">${tag}${I('caret')}<span>${t('No target yet — select text, then', '尚无目标 — 先选中文本，再')}</span><span class="grow"></span><button class="btn secondary sm" data-act="use-selection">${t('Use selection', '使用选中文本')}</button></div>`;
    if (target && target.fail) return `<div class="target warn ${marks ? 'prop' : ''}">${tag}<span class="lead" style="color:var(--warning)">${I('warning')}</span><span>${t(`Couldn’t read the selection in ${target.app}.`, `无法读取 ${target.app} 中的选区。`)}</span><span class="grow"></span><button class="btn secondary sm" data-act="use-selection">${t('Try again', '重试')}</button></div>`;
    if (target && target.fresh) return `<div class="target ${marks ? 'prop' : ''}">${tag}${I('replace')}<span>${t('Replaces', '将替换')} <b>“${target.fresh}”</b> ${t('in', '于')} <b>${target.app}</b></span><span class="grow"></span><button class="btn ghost sm" data-act="use-selection">${t('Change', '更换')}</button></div>`;
    return `<div class="target ${marks ? 'prop' : ''}">${tag}${I('replace')}<span>${t('Replaces your selection in', '将替换此处的选中文本：')} <b>${target.app}</b></span></div>`;
  };
  PO.filterBar = (styleF = 'all', detailF = 'all', count = 3) => {
    const list = D.cands.slice(0, count);
    const styles = [...new Set(list.map(c => c.a))], details = [...new Set(list.map(c => c.v))];
    return `<div class="result-bar">${styles.length > 1 ? `<button class="fsel" data-act="style-menu" aria-haspopup="menu">${t('Style', '风格')}: <b>${styleF === 'all' ? t('All', '全部') : angleT(styleF)}</b>${I('chevron-down', 's14')}</button>` : ''}
      ${details.length > 1 ? PO.seg([t('Any detail', '任意详略'), t('Concise', '简略'), t('Detailed', '详细')], ['all', 'Concise', 'Detailed'].indexOf(detailF), 'detail-seg') : ''}
      <span class="grow"></span><button class="icon-btn" aria-label="Regenerate" title="${t('Regenerate all', '全部重新生成')}" data-act="regenerate">${I('refresh', 's16')}</button></div>`;
  };
  PO.styleMenu = (styleF = 'all', count = 3) => { const styles = [...new Set(D.cands.slice(0, count).map(c => c.a))];
    return `<div class="float menu glass-fx" style="width:200px">${[['all', t('All styles', '全部风格')], ...styles.map(a => [a, angleT(a)])].map(([k, l]) => `<div class="mi ${k === styleF ? 'on' : ''}" data-style="${k}">${k === styleF ? I('check') : `<span style="width:18px"></span>`}<span class="grow">${l}</span></div>`).join('')}</div>`; };
  PO.result = ({ sel = 0, count = 3, guard = 'ok', style = '', width = 456, styleF = 'all', detailF = 'all', marks = true, target = { app: 'Chrome' }, applied = false, reopened = false, copied = false, chips = true } = {}) => {
    const all = D.cands.slice(0, count).map((c, i) => ({ ...c, n: i }));
    const list = all.filter(c => (styleF === 'all' || c.a === styleF) && (detailF === 'all' || c.v === detailF));
    const g = { ok: `<span class="guard neutral" title="${t('Rule-based check of constraints, negations, identifiers, format and deliverables. Not a guarantee.', '基于规则检查约束、否定、标识符、格式与交付物，并非保证。')}">${I('shield')}${t('No issues found', '未发现问题')}${I('chevron-down', 's14')}</span>`,
      warn: `<span class="guard warn">${I('shield')}${t('Review intent · 1', '核对意图 · 1')}${I('chevron-down', 's14')}</span>` }[guard];
    const single = count === 1;
    const canReplace = target && target !== 'none' && !target.fail;
    return `<div class="float glass-fx result" style="width:${width}px; ${style}">
      <div class="result-head"><div class="brand">${I('sparkle-solo')}</div><span class="ttl">${single ? t('Optimized', '优化结果') : t(`${count} candidates`, `${count} 个候选`)}</span>${applied ? PO.appliedChip(marks) : PO.chip(t('Development', '日常开发'), 'accent', 'code')}<span class="grow"></span>${PO.chip(t('Simulated', '模拟'), 'sim')}<button class="icon-btn" aria-label="Expand">${I('external', 's16')}</button><button class="icon-btn" aria-label="Close">${I('close', 's16')}</button></div>
      ${reopened ? PO.reopenedLine(reopened === true ? 2 : reopened, marks) : ''}
      ${single ? '' : PO.filterBar(styleF, detailF, count)}
      <div class="original"><b>${t('Original', '原文')}</b><span>${D.original}</span></div>
      ${single ? `<div class="rtext plate">${code(list[0].text)}</div>`
        : list.length ? `<div class="cands plate">${list.map((c) => { const i = c.n; return `<div class="cand ${i === sel ? 'on' : ''}" data-cand="${i}"><span class="idx">${i + 1}</span><div class="body"><div style="display:-webkit-box;-webkit-line-clamp:${i === sel ? 4 : 2};-webkit-box-orient:vertical;overflow:hidden">${code(c.text)}</div><div class="meta">${PO.chip(angleT(c.a), 'neutral')}<span class="t-caption" style="font-size:11.5px">${t('Detail', '详略')}: ${vT(c.v)}</span><span class="t-caption mono" style="font-size:11px">· ${c.model}</span></div></div><div class="tools">${I('copy')}</div></div>`; }).join('')}</div>`
        : `<div class="t-caption" style="padding:14px; text-align:center">${t('No candidate matches these filters.', '没有符合筛选条件的候选。')} <button class="link" data-act="clear-filters">${t('Clear filters', '清除筛选')}</button></div>`}
      ${target ? PO.targetRow(target, marks) : ''}
      ${PO.actbar({ guard: g, canReplace, copied })}
    </div>`;
  };

  /* Action bar contract (review 3). Same order on every result surface: [meta …] ……… [Copy] [Replace].
     Copy is never only in a menu. When Replace can't run (no verified target), Copy takes the primary style.
     copied: true → "Copied" (shown only after the clipboard check confirms it, for --copied-hold).          */
  PO.copyBtn = (primary, copied) => copied
    ? `<button class="btn secondary sm copy done" aria-live="polite">${I('check')}${t('Copied', '已复制')}</button>`
    : `<button class="btn ${primary ? 'primary' : 'secondary'} sm copy" title="${t('Copy · Ctrl+C', '复制 · Ctrl+C')}">${I('copy')}${t('Copy', '复制')}</button>`;
  PO.actbar = ({ guard = '', canReplace = true, copied = false, edit = true } = {}) => `<div class="actbar">
      <div class="meta">${guard}${edit ? `<button class="btn ghost sm" aria-label="Edit" title="${t('Edit before using', '使用前编辑')}">${I('edit')}<span class="lbl-opt">${t('Edit', '编辑')}</span></button>` : ''}</div>
      <div class="acts">${PO.copyBtn(!canReplace, copied)}<button class="btn ${canReplace ? 'primary' : 'secondary'} sm" data-act="replace" ${canReplace ? `title="${t('Replace · Enter', '替换 · Enter')}"` : 'disabled aria-disabled="true" title="' + t('Select text and click Use selection first', '请先选中文本并点击“使用选中文本”') + '"'}>${I('replace')}${t('Replace', '替换')}</button></div></div>`;

  /* Reopened line (review 3): short and structured; the long explanation moves to the tooltip. */
  PO.reopenedLine = (m = 2, marks = false) => `<div class="reopened ${marks ? 'prop' : ''}" title="${t('Candidates, versions and feedback restored', '候选、版本与反馈已恢复')}">${marks ? PO.propTag() : ''}${I('history')}<span>${t('Reopened', '已重新打开')} · <span class="nb">${t(`${m} min ago`, `${m} 分钟前`)}</span></span>${PO.chip(t('No model call', '未调用模型'), 'neutral')}</div>`;

  /* P1 · clipboard-fallback gate — shown BEFORE anything is sent */
  PO.clipGate = ({ app = 'Chrome', width = 456, style = '', marks = true } = {}) => `<div class="float glass-fx result ${marks ? 'prop' : ''}" style="width:${width}px; ${style}">${marks ? `<span class="prop-tag pin-tr">${t('Proposed', '提议')}</span>` : ''}
    <div class="result-head"><div class="brand">${I('sparkle-solo')}</div><span class="ttl">${t('Use clipboard text?', '使用剪贴板文本？')}</span><span class="grow"></span><button class="icon-btn" aria-label="Close">${I('close', 's16')}</button></div>
    <div class="gate-msg">${I('warning')}<span>${t(`The selection in <b>${app}</b> couldn’t be read. The text below is from your clipboard and <b>has not been sent</b>.`, `无法读取 <b>${app}</b> 中的选区。以下文本来自剪贴板，<b>尚未发送</b>。`)}</span></div>
    <div class="gate-text">${t('write a weekly status update for the team with blockers and next steps', '给团队写一份周报，包含受阻事项和下一步')}<span class="t-caption" style="display:block; margin-top:6px">${t('71 characters · from clipboard', '71 个字符 · 来自剪贴板')}</span></div>
    <div class="target" style="border-top:0">${I('info')}<span>${t('Results can be copied. Replace needs a fresh selection.', '结果可复制；替换需要重新选中文本。')}</span></div>
    <div class="result-foot"><button class="btn ghost sm" data-act="retry-copy">${I('refresh')}${t('Read selection again', '重新读取选区')}</button><span class="grow"></span><button class="btn secondary sm" data-act="gate-cancel">${t('Cancel', '取消')}</button><button class="btn primary sm" data-act="gate-send">${I('sparkle-solo')}${t('Optimize this text', '优化此文本')}</button></div></div>`;

  /* P1 · Replace outcome toasts. Readback decides: verified (log `applied`) · not replaced (editor unchanged after the
     bounded readback window) · unconfirmed (readback unavailable or inconclusive, log `paste_unconfirmed`).
     "Result copied" only when the clipboard check confirms it (copied=false → Reopen to copy). */
  PO.outcome = (kind, app = 'Chrome', marks = true, copied = true) => {
    // review 3: when the clipboard check fails, the toast offers Copy directly instead of "Reopen to copy".
    const reopen = `<button class="btn ${copied ? 'secondary' : 'ghost'} sm" data-act="reopen">${I('history')}${t('Reopen', '重新打开')}</button>`;
    const acts = copied ? reopen : `<button class="btn primary sm" data-act="copy">${I('copy')}${t('Copy result', '复制结果')}</button>${reopen}`;
    const nb = x => `<span class="nb">${x}</span>`; app = nb(app);
    const tail = copied ? t(`Result copied; paste with ${nb('Ctrl+V')}.`, `结果已复制，可按 ${nb('Ctrl+V')} 粘贴。`) : t('The result wasn’t copied.', '结果未复制。');
    const T = {
      verified: ['success', 'check', t(`Replaced in ${app} · verified`, `已在 ${app} 中替换 · 已验证`), `<button class="btn ghost sm" data-act="undo">${I('undo')}${t('Undo', '撤销')}</button><span class="t-caption" data-undo-t>30 s</span>`],
      notreplaced: ['warning', 'warning', t(`Not replaced — the paste didn’t reach ${app}. ${tail}`, `未替换 — 粘贴未到达 ${app}。${tail}`), acts],
      unconfirmed: ['cyan', 'info', t(`Paste sent; result unconfirmed. Check the text in ${app}.`, `已发送粘贴；结果未确认。请在 ${app} 中检查文本。`), reopen],
      copyonly: ['warning', 'warning', t(`Not replaced — couldn’t confirm the selection in ${app}. ${tail}`, `未替换 — 无法确认 ${app} 中的选区。${tail}`), acts],
      failed: ['danger', 'warning', t(`Couldn’t paste the result. ${tail}`, `无法粘贴结果。${tail}`), acts],
    }[kind];
    return `<div class="float toast glass-fx ${kind === 'verified' ? 'inline' : ''} ${marks && kind !== 'verified' ? 'prop' : ''}">${marks && kind !== 'verified' ? PO.propTag() : ''}<span class="t-ico" style="color:var(--${T[0]})">${I(T[1])}</span><span class="msg">${T[2]}</span><span class="acts">${T[3]}</span></div>`;
  };

  /* (P3) "Applied to this request" popover */
  PO.appliedPop = (style = '') => `<div class="float glass-fx pop" style="${style}"><h5>${I('layers', 's14')}${t('Applied to this request', '本次请求使用的设置')}<span class="grow"></span>${PO.chip(t('Simulated', '模拟'), 'sim')}</h5>
    ${[['code', t('Scenario · Development', '场景 · 日常开发'), t('Shapes wording only', '仅影响措辞方式'), 'local', t('Built-in', '内置')],
       ['profiles', t('Prompt Profile · Payments service', '提示词档案 · 支付服务'), t('4 instructions', '4 条指令'), 'sent', t('Sent to OpenCode Go', '已发送到 OpenCode Go')],
       ['memory', t('Memory · 3 rules, 1 example', '记忆 · 3 条规则、1 条示例'), t('Matched “Development” scope', '匹配“日常开发”范围'), 'sent', t('Sent to OpenCode Go', '已发送到 OpenCode Go')],
       ['pen', t('Personal Style · 2 preferences', '个人表达偏好 · 2 条'), t('Will move into Memory as “Rules you wrote”', '将并入记忆中心，作为“你写的规则”'), 'local', t('Paused', '已暂停')]]
      .map(r => `<div class="ai"><div class="lead">${I(r[0])}</div><div><div class="n">${r[1]}</div><div class="d">${r[2]} · <span class="${r[3]}">${r[4]}</span></div></div>${PO.toggle(r[4] !== t('Paused', '已暂停'))}</div>`).join('')}
    <div class="foot">${I('info', 's14')}<span class="grow">${t('Switching one off applies to Regenerate in this panel only.', '关闭某项仅影响本面板中的重新生成。')}</span><button class="link">${t('Manage', '管理')}${I('chevron-right')}</button></div></div>`;

  /* ---------- review window (expanded comparison / refinement / Intent Guard) ---------- */
  const rail = (sel) => `<aside class="rail"><div class="t-overline">${t('Source', '来源')}</div>
      <div class="rc orig ${sel === -1 ? 'on' : ''}"><span class="idx">${I('pen', 's14')}</span><div><div class="txt">${D.original}</div><div class="tags">${PO.chip(t('Original', '原文'), 'neutral')}</div></div></div>
      <div class="t-overline" style="margin-top:8px">${t('Candidates', '候选')}</div>
      ${D.cands.map((c, i) => `<div class="rc ${i === sel ? 'on' : ''}"><span class="idx">${i + 1}</span><div><div class="txt">${c.text.replace(/`/g, '')}</div><div class="tags">${PO.chip(vT(c.v), 'neutral')}${i === 1 ? PO.chip('!', 'warning') : ''}</div></div></div>`).join('')}
      <span style="flex:1"></span><button class="btn ghost sm">${I('refresh')}${t('Regenerate all', '全部重新生成')}</button></aside>`;
  const head = (mode) => `<div class="rwin-head"><div class="brand">${I('sparkle-solo')}</div><span class="ttl">${t('Review', '查看')}</span>${PO.chip(t('Development', '日常开发'), 'accent', 'code')}${PO.chip(t('Profile: Payments service', '档案：支付服务'), 'neutral', 'profiles')}${PO.chip(t('Simulated', '模拟'), 'sim')}<span class="grow"></span>
      ${PO.seg([t('Compare', '对比'), t('Refine', '继续调整'), t('Intent Guard', '意图守护')], ['compare', 'refine', 'guard'].indexOf(mode))}
      <div class="winctl" style="margin-left:10px"><button>${I('win-min')}</button><button class="close">${I('win-close')}</button></div></div>`;
  /* expanded target row. The expanded picker takes focus, so it can't read a fresh selection itself:
     with no valid target it sends the user back to the compact (passive) picker, where Use selection lives. */
  const rTarget = (target, marks) => {
    if (!target) return '';
    const ok = target !== 'none' && !target.fail;
    if (ok) return `<div class="target rwin-target ${marks ? 'prop' : ''}">${marks ? PO.propTag() : ''}${I('replace')}<span>${target.fresh ? `${t('Replaces', '将替换')} <b>“${target.fresh}”</b> ${t('in', '于')} <b>${target.app}</b>` : `${t('Replaces your selection in', '将替换此处的选中文本：')} <b>${target.app}</b>`}</span></div>`;
    return `<div class="target rwin-target warn ${marks ? 'prop' : ''}">${marks ? PO.propTag() : ''}<span class="lead" style="color:var(--warning)">${I('caret')}</span><span>${t('Replace needs a fresh selection. Go back to compact, select the text, then click <b>Use selection</b>.', '替换需要重新选中文本。请返回精简视图，选中文本后点击<b>使用选中文本</b>。')}</span><span class="grow"></span><button class="btn secondary sm" data-act="to-compact">${t('Back to compact', '返回精简')}</button></div>`;
  };
  const foot = (warn, target = { app: 'VS Code' }, marks = true) => { const ok = target && target !== 'none' && !target.fail;
    return `${rTarget(target, marks)}<div class="rwin-foot">${warn ? `<span class="guard warn">${I('shield')}${t('Review intent · 1', '核对意图 · 1')}</span>` : `<span class="guard neutral">${I('shield')}${t('No issues found · 5 checks', '未发现问题 · 5 项检查')}</span>`}<span class="t-caption" style="margin-left:8px">${ok ? `${PO.kbd(['Enter'])} ${t('replace', '替换')} · ` : ''}${PO.kbd(['Esc'])} ${t('back to compact', '返回精简')}</span><span class="grow"></span>
      <button class="btn ghost sm">${I('edit')}${t('Edit', '编辑')}</button>${PO.copyBtn(!ok)}<button class="btn ${ok ? 'primary' : 'secondary'} sm" data-act="replace" ${ok ? '' : 'disabled aria-disabled="true"'}>${I('replace')}${t('Replace selection', '替换选中文本')}</button></div>`; };

  PO.reviewFoot = (target, marks = true, warn = false) => foot(warn, target, marks);
  PO.review = (mode = 'compare', { target = { app: 'VS Code' }, marks = true } = {}) => {
    const foot2 = (warn) => foot(warn, target, marks);
    if (mode === 'compare') {
      const c1 = t('Refactor `parseOrder()` <ins class="d">into small pure functions so each step can be tested in isolation</ins>. Keep its <ins class="d">public</ins> signature unchanged and add no new dependencies. Add <ins class="d">pytest</ins> unit tests <ins class="d">for empty, malformed and multi-currency input</ins>.',
        '将 `parseOrder()` 重构为<ins class="d">若干小的纯函数，使每一步都能单独测试</ins>。保持<ins class="d">公共</ins>签名不变，不引入新依赖。为<ins class="d">空输入、格式错误和多币种输入</ins>补充 <ins class="d">pytest</ins> 单元测试。');
      return `<div class="rwin">${head('compare')}<div class="rwin-body">${rail(0)}
        <div class="main"><div class="main-bar"><span class="t-subtitle">${t('Compare', '对比')}</span>
          <div class="field" style="min-width:150px">${I('pen')}<span>${t('Original', '原文')}</span><span class="grow"></span>${I('chevron-down')}</div><span style="color:var(--text-3)">${I('replace')}</span>
          <div class="field" style="min-width:170px"><span class="idx" style="width:18px;height:18px;border-radius:5px;display:grid;place-items:center;font-size:11px;background:var(--accent-fill);color:#fff">1</span><span>${t('Candidate 1', '候选 1')}</span><span class="grow"></span>${I('chevron-down')}</div>
          <span class="grow"></span><span class="toggle-wrap">${t('Show changes', '显示改动')}${PO.toggle(true)}</span></div>
          <div class="cmp">
            <div class="pane orig"><div class="pane-head">${I('pen', 's16')}${t('Original — what you selected', '原文 — 你选中的内容')}<span class="grow"></span><span class="t-caption">VS Code</span></div><div class="pane-body">${D.original}</div></div>
            <div class="pane"><div class="pane-head"><span class="idx" style="width:20px;height:20px;border-radius:6px;display:grid;place-items:center;font-size:11px;background:var(--accent-fill);color:#fff">1</span>${t('Candidate 1', '候选 1')} ${PO.chip(t('Concise', '简略'), 'neutral')}<span class="grow"></span><span class="t-caption mono">gpt-6-luna</span></div><div class="pane-body">${code(c1)}</div></div>
          </div>
          <div class="t-caption" style="display:flex; gap:14px; align-items:center"><span><ins class="d">${t('added', '新增')}</ins> ${t('new wording', '新内容')}</span><span><del class="d">${t('removed', '删除')}</del> ${t('dropped wording', '删除内容')}</span><span>${t('Compare any two: Original, candidates or earlier versions.', '可任选两项对比：原文、候选或历史版本。')}</span></div>
        </div></div>${foot2(false)}</div>`;
    }
    if (mode === 'refine') {
      const v3 = t('Refactor `parseOrder()` into small pure functions so each step can be tested in isolation. Keep its public signature unchanged and add no new dependencies. <ins class="d">Treat money as `Decimal`, never `float`.</ins> Add pytest unit tests for empty, malformed and multi-currency input.',
        '将 `parseOrder()` 重构为若干小的纯函数，使每一步都能单独测试。保持公共签名不变，不引入新依赖。<ins class="d">金额一律使用 `Decimal`，禁止 `float`。</ins>为空输入、格式错误和多币种输入补充 pytest 单元测试。');
      return `<div class="rwin wide">${head('refine')}<div class="rwin-body three">${rail(0)}
        <div class="main"><div class="main-bar"><span class="t-subtitle">${t('Candidate 1', '候选 1')}</span>${PO.chip('v3', 'accent')}<span class="t-caption">${t('changes from v2 highlighted', '已标出相对 v2 的改动')}</span><span class="grow"></span><button class="btn ghost sm">${I('undo')}${t('Back to v2', '回到 v2')}</button></div>
          <div class="pane"><div class="pane-body" style="font-size:13.5px; line-height:22px">${code(v3)}</div></div>
          <div><div class="field-label">${t('What should change?', '哪里需要调整？')}<span>${t('Applies to candidate 1 → creates v4', '作用于候选 1 → 生成 v4')}</span></div>
            <div class="composer"><div class="ph">${t('Also ask for a short summary of what changed at the end', '最后再加一段简短的改动总结')}<span class="ps-caret" style="height:16px"></span></div>
              <div class="bar">${[t('More concise', '更简洁'), t('More detailed', '更详细'), t('Add steps', '补充步骤'), t('Keep my wording', '保留我的措辞')].map(x => `<span class="fchip">${x}</span>`).join('')}<span class="grow"></span>
                <button class="icon-btn" aria-disabled="true" title="${t('Voice — planned', '语音 — 规划中')}" style="color:var(--text-disabled)">${I('mic', 's18')}</button><button class="btn primary sm">${I('sparkle-solo')}${t('Refine', '调整')}</button></div></div></div>
        </div>
        <aside class="rside"><div class="t-overline">${t('Versions · candidate 1', '版本 · 候选 1')}</div><div class="vers">
          <div class="ver on"><span class="node"></span><div><div class="vt">v3 ${PO.chip(t('Current', '当前'), 'accent')}</div><div class="vd">${t('Just now · gpt-6-luna', '刚刚 · gpt-6-luna')}</div><div class="fb">“${t('mention that money must be Decimal', '说明金额必须用 Decimal')}”</div></div></div>
          <div class="ver"><span class="node"></span><div><div class="vt">v2</div><div class="vd">${t('2 min ago', '2 分钟前')}</div><div class="fb">${t('More concise', '更简洁')}</div></div></div>
          <div class="ver"><span class="node"></span><div><div class="vt">v1</div><div class="vd">${t('3 min ago · first result', '3 分钟前 · 首次结果')}</div></div></div>
        </div>
        <div class="t-caption" style="margin-top:auto">${t('Every version is kept until you close the result. Alt + ← / → to switch.', '关闭结果前保留所有版本。Alt + ← / → 切换。')}</div></aside>
        </div>${foot2(false)}</div>`;
    }
    // guard
    const c2 = t('Goal: make `parseOrder()` easy to test without changing behaviour. Constraints: <mark class="g-ok">keep the public signature</mark>; <mark class="g-warn">you may add a lightweight validation library</mark>. Steps: 1) extract parsing, validation and currency handling into pure helpers; 2) keep `parseOrder()` as a thin wrapper. Deliver: the refactor plus <mark class="g-ok">pytest tests</mark> for empty, malformed and multi-currency input.',
      '目标：在不改变行为的前提下让 `parseOrder()` 易于测试。约束：<mark class="g-ok">保持公共签名</mark>；<mark class="g-warn">可以引入一个轻量校验库</mark>。步骤：1）将解析、校验与币种处理拆为纯函数；2）`parseOrder()` 仅作为薄封装。交付：重构代码以及覆盖空输入、格式错误和多币种输入的 <mark class="g-ok">pytest 测试</mark>。');
    const chk = (st, type, title, desc, q) => `<div class="chk"><span class="st ${st}">${I(st === 'ok' ? 'check' : st === 'warn' ? 'warning' : 'close')}</span><div><div class="ct">${title}<span class="t-caption" style="font-weight:400">${type}</span></div><div class="cd">${desc}</div>${q ? `<div class="quote"><b>${t('You', '原文')}</b><span>“${q[0]}”</span><b>${t('Result', '结果')}</b><span>${q[1]}</span></div>` : ''}</div></div>`;
    return `<div class="rwin wide">${head('guard')}<div class="rwin-body three">${rail(1)}
      <div class="main"><div class="main-bar"><span class="t-subtitle">${t('Candidate 2', '候选 2')}</span>${PO.chip(t('Detailed', '详细'), 'neutral')}<span class="t-caption mono">gpt-6-luna</span><span class="grow"></span><span class="t-caption" style="display:flex;gap:10px"><span><mark class="g-ok">${t('kept', '已保留')}</mark></span><span><mark class="g-warn">${t('needs attention', '需注意')}</mark></span></span></div>
        <div class="pane"><div class="pane-body" style="font-size:13.5px; line-height:22px">${code(c2)}</div></div>
        <div class="banner warn">${I('warning')}<span class="grow" style="flex-basis:calc(100% - 40px)">${t('You asked for <b>no new dependencies</b>; this candidate allows one.', '你要求<b>不要加新依赖</b>，但该候选允许引入依赖。')}</span><span style="width:18px"></span><button class="btn secondary sm">${t('Fix with refinement', '通过调整修复')}</button><button class="btn ghost sm">${t('Use candidate 1', '改用候选 1')}</button></div>
      </div>
      <aside class="rside" style="gap:0"><div style="display:flex; align-items:center; gap:8px; margin-bottom:6px">${I('shield')}<span class="t-subtitle">${t('Intent Guard', '意图守护')}</span><span class="grow" style="flex:1"></span>${PO.chip(t('4 kept · 1 attention', '4 保留 · 1 注意'), 'warning')}</div>
        ${chk('warn', t('Negation', '否定'), t('“No new dependencies”', '“不要加新依赖”'), t('Contradicted — the candidate permits a library.', '被违背 — 候选允许引入库。'), [t('no new dependencies', '不要加新依赖'), t('“you may add a … library”', '“可以引入一个…库”')])}
        ${chk('ok', t('Constraint', '约束'), t('Keep the signature', '保持签名'), t('Present as “keep the public signature”.', '以“保持公共签名”的形式保留。'))}
        ${chk('ok', t('Identifier', '标识符'), '<code class="i">parseOrder()</code>', t('Name kept exactly, 2 mentions.', '名称完全保留，出现 2 次。'))}
        ${chk('ok', t('Deliverable', '交付物'), t('Unit tests', '单元测试'), t('Requested and present (pytest).', '已要求且存在 (pytest)。'))}
        ${chk('ok', t('Formatting', '格式'), t('No format requested', '未要求格式'), t('Numbered steps added — allowed.', '新增编号步骤 — 允许。'))}
      </aside></div>${foot2(true)}</div>`;
  };
}
