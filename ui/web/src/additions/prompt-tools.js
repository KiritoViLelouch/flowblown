// Live-only additions to the kit's Profiles page. Raw values live in this surface
// and are discarded on navigation. No storage API, dynamic HTML or remote fetch.
import { parseTemplate, fillTemplate, literalChecks, literalContext, readTextAsset, writeTextAsset } from './prompt-text.js';
import { escape as esc, fragment } from '../surfaces/shared.js';

export function checkLabel(kind, t) {
  return ({
    engineering_missing: t('Missing or changed', '缺失或改动'),
    engineering_added: t('Only in this revision', '仅改写中出现'),
    engineering_polarity: t('Check use vs. exclusion', '核对使用与排除范围'),
    engineering_scope: t('Recheck this source constraint', '复核原文的限制或不确定项'),
    engineering_reference: t('Check the historical reference', '核对旧版或旧项目的归属'),
    engineering_language: t('Check the change of language', '核对语言变化'),
    engineering_action: t('Check how the quote is used', '核对引文的用途'),
    engineering_binding: t('Check the value assigned to this tag', '核对标记与数值的对应关系'),
    literal: t('Check the original value', '核对原值'),
    reversal: t('Possible reversal', '可能反转'),
    prohibition: t('Check the prohibition', '核对禁止项'),
    requirement: t('Check the requirement', '核对要求'),
    format: t('Check the format', '核对格式'),
    deliverable: t('Check the deliverable', '核对交付物'),
  })[kind] ?? kind;
}

const trigger = (key, label, style = 'secondary') =>
  `<button type="button" class="btn sm ${style}" data-tool="${key}">${label}</button>`;
const field = (key, label, max, lines = 0, hint = '') => {
  const attr = `id="fb-${key}" class="field" data-entry="${key}" maxlength="${max}" autocomplete="off" spellcheck="false" placeholder="${esc(hint)}"`;
  return `<label class="po-label">${label}${lines ? `<textarea ${attr} rows="${lines}"></textarea>` : `<input ${attr}>`}</label>`;
};
const heading = (title, controls = '') =>
  `<div class="section-head po-bar"><span class="t-subtitle">${title}</span><span class="grow"></span>${controls}</div>`;

export function promptTools({ t }, tools) {
  if (!tools) return '';
  const option = (v, label) => `<option value="${v}"${tools.mode === v ? ' selected' : ''}>${label}</option>`;
  const regression = '<section class="section po-data"><div class="section-head"><span class="t-subtitle">' +
    t('Professional regression cards', '专业模式回归卡') + '</span></div><div class="group fb-regression-cards">' +
    (tools.regression_cases || []).map(item => '<div class="row fb-regression-card" data-regression="' + item.id + '">' +
      '<div class="text"><div class="label">' + t(item.title, item.title_zh) + '</div><div class="t-desc">' + item.status +
      ' · ' + item.expected.join(', ') + '</div></div><div class="ctl"><button type="button" class="btn ghost sm" ' +
      'data-tool="professional-regression" data-id="' + item.id + '">' + t('Run locally', '本机运行') +
      '</button></div></div>').join('') + '</div></section>';
  const engineering = `<section class="section po-data">
    ${heading(t('Professional prompt modes', '专业提示词模式'))}
    <div class="group"><div class="row"><div class="text">
      <div class="label">${esc(tools.pack)} · ${t('Until exit', '仅本次运行')}</div>
      <div class="t-desc">${t('Industrial review, software terms, game effects and market terminology. While on, rewrites skip profiles, style and memory.',
      '工业约束、软件术语、游戏效果和市场量化表达。开启后改写不使用项目指令、风格和记忆。')}</div>
      <div class="t-desc" id="fb-brief-note" ${tools.mode === 'brief' ? '' : 'hidden'}>${t(
        'Experimental. Check the language, quotes and unresolved assumptions before use.',
        '简报仍在试验中，使用前请核对语言、引文和未确认的假设。')}</div></div>
      <div class="ctl"><select class="field" id="fb-mode" aria-label="${t('Professional prompt modes','专业提示词模式')}">
        ${option('off', t('Off', '关闭'))}${option('assist', t('Industrial · Preserve intent','工业 · 保留原意'))}${option('brief', t('Industrial · Task brief','工业 · 任务简报'))}${option('software', t('Software development','软件开发'))}${option('game', t('Game development','游戏开发'))}${option('quant', t('Markets & quant','交易与量化'))}
      </select></div></div></div></section>`;

  const customActions = `<section class="section po-data">
    ${heading(t('Local actions', '本地动作'), trigger('custom-new', t('New action', '新建动作'), 'primary'))}
    <div class="group"><div class="po-stack">
      <div class="po-bar"><input class="field fb-custom-search" id="fb-custom-search" autocomplete="off"
        aria-label="${t('Search local actions', '搜索本地动作')}" placeholder="${t('Search name, keyword or tag…', '搜索名称、关键词或标签…')}">
        <span class="t-caption">${t('Saved on this PC. Clicking an action only copies its feedback text.', '保存在本机。点击动作只复制反馈文字。')}</span></div>
      <div id="fb-custom-actions" class="fb-custom-actions"></div>
      <div id="fb-custom-editor" hidden>
        ${field('custom-name', t('Name', '名称'), 100)}
        ${field('custom-keyword', t('Keyword', '关键词'), 80, 0, '/polish')}
        ${field('custom-tags', t('Tags', '标签'), 300, 0, 'writing, professional')}
        ${field('custom-body', t('Feedback text', '反馈文字'), 4000, 4)}
        <div class="po-bar">${trigger('custom-save', t('Save action', '保存动作'), 'primary')}${trigger('custom-cancel', t('Cancel', '取消'), 'ghost')}</div>
      </div>
    </div></div>
  </section>`;  const library = `<section class="section po-data">
    ${heading(t('Reusable prompts','常用提示词'), trigger('new', t('New template','新建模板'), 'primary'))}
    <div class="group"><div class="po-stack">
      <div class="po-bar"><input class="field fb-search" type="search" id="fb-search" autocomplete="off" maxlength="120"
        aria-label="${t('Search templates','搜索模板')}" placeholder="${t('Search name or source…','搜索名称或来源…')}">
        <select id="fb-start" class="field" aria-label="${t('Start from an example','从示例开始')}">
          <option value="">${t('Try an example…','试用示例…')}</option>
          <option value="simulation">${t('Simulation review','仿真验收')}</option>
          <option value="document">${t('Document comparison','文档对照')}</option>
          <option value="code">${t('Coding task','编程委托')}</option>
          <option value="game-loop">${t('Game loop and playtest','游戏循环与试玩')}</option>
          <option value="quant-research">${t('Quant research check','量化研究核对')}</option>
        </select>
        ${trigger('import-template', t('Import JSON', '导入 JSON'), 'ghost')}
      </div>
      <div id="fb-list"></div>
      <div id="fb-editor" hidden>
        <div class="po-bar"><span class="t-subtitle" id="fb-editor-title"></span><span class="grow"></span>
          ${trigger('close-editor',t('Close','收起'),'ghost')}</div>
        ${field('name',t('Name','名称'),100)}
        ${field('description',t('Category or source note (optional)','分类或来源说明（可选）'),1000)}
        ${field('body',t('Template text','模板正文'),8000,4,t('Explain {{topic}} for {{reader}}.','面向{{读者}}解释{{主题}}。'))}
        <div class="t-desc">${t('Use {{name}} for a field. For literal braces use \\{{. Only the definition and source note are saved.', '用 {{名称}} 设置变量。要保留原样，写成 \\{{。仅保存模板定义与来源说明。')}</div>
        <div class="po-bar">${trigger('save',t('Save template','保存模板'),'primary')}
          ${trigger('duplicate',t('Save a copy','另存副本'))}
          ${trigger('export-template',t('Export JSON','导出 JSON'),'ghost')}
          <span class="grow"></span>${trigger('delete',t('Delete','删除'),'danger-ghost')}</div>
        <div id="fb-vars"></div>
        <div role="status" class="t-desc" id="fb-hint"></div>
        <label class="po-label">${t('Preview · local only','预览 · 仅本机')}
          <textarea id="fb-preview" class="field" rows="4" readonly spellcheck="false"></textarea></label>
        <div class="po-bar">${trigger('copy', t('Copy preview','复制预览'),'primary')}
          ${trigger('to-compare', t('Use as original','作为核对原文'))}
          ${trigger('to-a',t('Use as A','填入 A'),'ghost')}${trigger('to-b',t('Use as B','填入 B'),'ghost')}
          <span class="t-desc">${t('Copy replaces your clipboard.','复制会覆盖剪贴板。')}</span></div>
      </div>
    </div></div>
  </section>`;

  const comparison = `<section class="section po-data">
    ${heading(t('Local comparison','本地核对'),trigger('toggle', t('Compare prompts','对比提示词')))}
    <div class="group" id="fb-comparison" hidden><div class="po-stack">
      <div class="t-desc">${t('Compare prompts without sending them. Check the actual answers separately. Nothing here is saved automatically.',
        '不发送内容，仅对比提示词。下游回答需要另行判断。这里不会自动保存。')}</div>
      <div class="po-bar">${trigger('sample',t('Try an example','载入对照样例'))}
        ${trigger('import-comparison',t('Import case','导入用例'),'ghost')}
        ${trigger('export-comparison',t('Export case','导出用例'),'ghost')}</div>
      ${field('original',t('Original','原文'),8000,3)}
      <div class="fb-pair">${field('a',t('Rewrite A','改写 A'),8000,4)}${field('b',t('Rewrite B (optional)','改写 B（可选）'),8000,4)}</div>
      ${field('checks',t('Exact text checks (optional)','逐字核对（可选）'),2000,2,t('One substring per line. Prefix with ! to exclude.', '每行一个区分大小写的片段。以 ! 开头表示不应出现。'))}
      <div class="po-bar">${trigger('compare',t('Check locally','在本机核对'),'primary')}
        <span class="t-caption">${t('Checks are clues, not a quality score.','仅提供核对线索，不给质量打分。')}</span></div>
      <div id="fb-report" aria-live="polite"></div>
    </div></div>
  </section>`;
  return `<div class="fb-tools">${engineering}${regression}${customActions}${library}${comparison}
    <section id="fb-transfer" class="section po-data" hidden><div class="group"><div class="po-stack">
      <label class="po-label"><span id="fb-format"></span><textarea class="field" rows="5" id="fb-json"
        spellcheck="false" autocomplete="off" maxlength="160000"></textarea></label>
      <div class="t-desc">${t('Use your own or licensed text only. No URLs or import codes are fetched.', '仅使用自有或已获授权的文本。不会访问链接或解析远程导入码。')}</div>
      <div class="po-bar">${trigger('read-json',t('Preview import','预览导入'),'primary')}
        ${trigger('select-json',t('Select JSON','全选 JSON'))}${trigger('close-json',t('Close','关闭'),'ghost')}</div>
    </div></div></section>
    <div class="t-desc fb-status" role="status" id="fb-status"></div>
    <div class="po-bar" id="fb-discard" hidden>
      <span class="t-desc">${t('Discard current edits?', '放弃当前更改？')}</span>
      ${trigger('discard',t('Discard','放弃更改'),'danger-ghost')}${trigger('keep',t('Keep editing','继续编辑'))}
    </div></div>`;
}

const emptyTemplate = () => ({ id:'', revision:'', name:'', description:'', body:'' });
const emptyCase = () => ({ original:'', a:'', b:'', checks:'' });

function starters(t) {
  return {
    simulation: {
      name: t('Simulation acceptance table','仿真验收表'),
      body: t('For {{task}}, draft an offline simulation acceptance table. Known signals: {{signals}}. List each case, expected observation and evidence. Mark missing details as TBD. Do not select hardware or connect to equipment.',
              '为{{任务}}起草离线仿真验收表。已知信号为{{信号}}。逐条列出场景、预期现象和验证记录。缺失信息标为待确认，不选型，不连接设备。'),
    },
    document: {
      name: t('Compare document revisions','核对文档版本'),
      body: t('Compare {{older}} with {{current}} for {{scope}}. Use the older edition for reference only. Separate confirmed changes from items needing verification and cite the relevant sections.',
              '就{{范围}}核对{{旧版}}与{{当前版}}。旧版仅供对照。区分已确认的改动和待核实项，标明对应章节。'),
    },
    code: {
      name: t('Bounded code change','限定范围的代码改动'),
      body: t('In {{module}}, implement {{change}}. Preserve {{constraints}}. Run the relevant tests and explain any remaining gaps.',
              '在{{模块}}中实现{{改动}}。保留{{约束}}。运行相关测试并说明未验证的部分。'),
    },
    'game-loop': {
      name: t('Game loop and playtest brief','游戏循环与试玩简报'),
      body: t('For {{game idea}}, define the player verb, core loop, camera and animation feedback, VFX language, and a short playtest. Mark the engine and asset choices as TBD unless supplied.',
              '为{{游戏想法}}定义玩家动作、核心循环、镜头与动画反馈、特效语言和短试玩方案。未提供的引擎与资产选择标为待确认。'),
    },
    'quant-research': {
      name: t('Quant research checklist','量化研究核对清单'),
      body: t('Study {{strategy}} over {{period}} against {{benchmark}}. Check data timestamps, look-ahead and survivorship bias, fees, slippage, drawdown and out-of-sample behavior. Do not give a trading recommendation.',
              '研究{{策略}}在{{区间}}相对{{基准}}的表现。核对数据时间点、前视偏差、幸存者偏差、费用、滑点、回撤和样本外表现。不要给出交易建议。'),
    },
  };
}

function reportView(t, report, form) {
  const checks = literalChecks(form.checks, form.a, form.b);
  const cols = form.b.trim() ? ['a','b'] : ['a'];
  const list = (heading, items) => items.length ? `<div class="t-subtitle">${heading}</div>
    <ul>${items.map(item => `<li>${esc(item)}</li>`).join('')}</ul>` : '';
  const column = (key, n) => {
    const issues = report[key];
    const count = report.counts[n];
    const rows = checks.map(item => `<li><span class="${item[key] ? 'fb-ok' : 'fb-warn'}">${item[key] ? '✓' : '!'}</span> ${item.avoid ? t('Exclude','排除') : t('Keep','保留')} · <button type="button" class="fb-term" title="${t('Compare in context','对照上下文')}">${esc(item.text)}</button></li>`);
    const passed = checks.filter(item => item[key]).length;
    return `<div><div class="t-subtitle">${key.toUpperCase()} · ${t('Automatic flags','自动提示')} ${count}</div>
      ${rows.length ? `<div class="t-desc">${t('Text checks passed','逐字核对通过')} ${passed}/${checks.length}</div>` : ''}
      ${rows.length ? `<ul>${rows.join('')}</ul>` : ''}
      ${issues.length ? `<ul>${issues.map(item => `<li>${esc(checkLabel(item.kind,t))} · <bdi>${esc(item.message)}</bdi></li>`).join('')}</ul>` : ''}
      ${count > issues.length ? t('Showing the first 32 flags.','仅显示前 32 条。') : ''}</div>`;
  };
  return `<div class="fb-results"><div class="fb-pair">${cols.map(column).join('')}</div>
    <details id="fb-context">
      <summary>${t('Compare in context','对照上下文')}</summary>
      <label class="po-label">${t('Find exact text in each version','在各版本中查找相同片段')}
        <input class="field" maxlength="2000" autocomplete="off" spellcheck="false"
          placeholder="${t('Enter a word, number or phrase…','输入词语、数字或短句…')}"></label>
      <div class="t-desc">${t('Case-sensitive. Excerpts only. This does not change your checks.',
        '区分大小写，仅显示前后文。查找不改变核对结果。')}</div>
      <div class="fb-excerpts"></div>
    </details>
    <div class="t-desc">${t('Review the original scope even if no differences are flagged. Verify negations, uncertainty, references and conflicts yourself.',
      '即使没有提示，也请对照原文核实否定范围、未定信息、引用和冲突。')}</div>
    ${list(t('Check against the original','请对照原文'), report.cues)}
    ${report.anchors.length ? `<p class="t-desc">${t('Original terms and values','原文术语与数值')} · ${esc(report.anchors.join('  ·  '))}</p>` : ''}
    ${list(t('Glossary references · terminology only','术语来源 · 仅供辨认'), report.terms)}</div>`;
}

// This disclosure belongs to one rendered result. A new comparison, a draft
// edit or a surface change discards its search and every occurrence position.
function mountContext(report, t, form, jump) {
  const panel = report.querySelector('#fb-context');
  const query = panel.querySelector('input');
  const rows = panel.querySelector('.fb-excerpts');
  const render = () => {
    rows.replaceChildren();
    if (!query.value) return;
    for (const key of ['original', 'a', 'b']) {
      if (key === 'b' && !form.b.trim()) continue;
      const label = key === 'original' ? t('Original','原文') : key.toUpperCase();
      const hits = literalContext(form[key], query.value);
      const row = document.createElement('div');
      row.dataset.context = key;
      row.append(fragment(`<div class="po-bar">
        <span class="t-subtitle">${label}</span><span class="t-caption" aria-live="polite"></span>
        ${hits.count > 1 ? `<button type="button" class="btn sm ghost" aria-label="${label} · ${t('Previous match','上一处')}">${t('Previous','上一处')}</button>
          <button type="button" class="btn sm ghost" aria-label="${label} · ${t('Next match','下一处')}">${t('Next','下一处')}</button>` : ''}
      </div><div class="fb-excerpt" dir="auto"></div>`));
      const caption = row.querySelector('.t-caption');
      const excerpt = row.querySelector('.fb-excerpt');
      let position = 0;
      const display = step => {
        if (!hits.count) {
          caption.textContent = t('No match', '未找到');
          return;
        }
        position = (position + hits.count + step) % hits.count;
        const { before, match, after } = hits.at(position);
        const mark = document.createElement('mark');
        mark.textContent = match;
        excerpt.replaceChildren(before, mark, after);
        caption.textContent = (position + 1) + ' / ' + hits.count;
      };
      row.querySelectorAll('button').forEach((btn, i) =>
        btn.addEventListener('click', () => display(i ? 1 : -1)));
      display(0);
      rows.append(row);
    }
  };
  query.addEventListener('input', () => {
    render();
    // Keep short results visible as the first match expands the disclosure.
    // For long excerpts leave the search field in place while the user types.
    if (panel.offsetHeight + 28 <= panel.closest('.content-scroll')?.clientHeight) jump('context');
  });
  const terms = report.querySelectorAll('.fb-term');
  if (terms.length) query.value = terms[0].textContent;
  panel.addEventListener('toggle', () => {
    if (panel.open) {
      if (!rows.childElementCount) render();
      jump('context');
    }
  });
  report.querySelector('.fb-pair').addEventListener('click', event => {
    const term = event.target.closest('.fb-term');
    if (!term) return;
    query.value = term.textContent;
    panel.open = true;
    render();
    query.focus({preventScroll:true});
    jump('context');
  });
}

export function mountPromptTools(root, tools, lang, send, previous) {
  const host = root.querySelector('.fb-tools');
  if (!host || !tools) return;
  const t = (en, zh) => lang === 'zh' ? zh : en;
  const el = key => host.querySelector('#fb-' + key);
  const button = name => host.querySelector(`[data-tool="${name}"]`);
  const state = host.localPromptState = previous ?? {
    serial:-1, search:'', open:false, pristine:emptyTemplate(), form:emptyTemplate(), bindings:new Map(),
    compare:false, test:emptyCase(), report:null, request:0, pending:0, format:null, transfer:'', writing:false,
  };
  let ensureVisible;
  const jump = key => {
    ensureVisible = key;
    requestAnimationFrame(() => {
      if (host.isConnected && key === ensureVisible) el(key)?.scrollIntoView({ block:'nearest' });
    });
  };
  function status(message, warn = false, location = 'editor') {
    const node = el('status');
    node.textContent = message;
    node.classList.toggle('fb-warn', warn);
    if (location === 'editor' && !state.open) location = 'list';
    el(location).after(node);
    if (message) jump('status');
  }
  function load(data, open = true) {
    invalidateExport('template');
    state.open = open;
    state.form = { ...emptyTemplate(), ...data };
    state.pristine = { ...state.form };
    state.bindings = new Map();
  }
  function invalidate() {
    invalidateExport('comparison');
    state.report = null;
    state.request += 1;
    el('report').replaceChildren();
  }
  const dirty = () => state.open && (Object.keys(state.form).some(k => state.form[k] !== state.pristine[k]) ||
    [...state.bindings.values()].some(value => value !== ''));
  const changedCase = () => Object.values(state.test).some(value => value.trim());
  let discard;
  function safely(changed, next, area, replace = '') {
    el('discard').hidden = true;
    discard = null;
    if (!changed) { next(); return; }
    discard = next;
    el('discard').querySelector('span').textContent = replace
      ? t(`Replace ${replace}? Other fields stay the same.`, `要覆盖${replace}吗？其他栏位将保留。`)
      : t('Discard current edits?', '放弃当前更改？');
    button('discard').textContent = replace ? t('Replace','确认覆盖') : t('Discard','放弃更改');
    el(area).after(el('discard'));
    el('discard').hidden = false;
    jump('discard');
  }

  function list() {
    const query = state.search.toLocaleLowerCase().trim();
    const data = tools.items.filter(item => [item.name,item.description].some(x => x.toLocaleLowerCase().includes(query)));
    const controls = el('list');
    controls.replaceChildren();
    if (!tools.available || !data.length) {
      controls.className = 't-desc';
      controls.textContent = !tools.available ? t('Local templates unavailable. Saving disabled.', '无法读取本地模板，已停用保存。')
        : query ? t('No matching templates.', '没有匹配的模板。') :
          t('Start with an example or save a prompt from Review.', '可从示例开始，也可以在审阅结果时另存为模板。');
      return;
    }
    controls.className = 'fb-items';
    for (const item of data) {
      const row = document.createElement('button');
      row.className = 'fb-item';
      row.type = 'button';
      row.append(fragment(`<span>${esc(item.name)}</span><span class="t-caption">${esc(item.description)}</span>`));
      row.addEventListener('click', () => safely(dirty(), () =>
        send('template_open', { id:item.id, revision:item.revision }), 'list'));
      controls.append(row);
    }
  }

  const errors = {
    empty: t('Enter a template or an ordinary prompt.', '请输入模板或普通提示词。'),
    syntax: t('Use {{name}} with letters, digits, _ or -. Start with a letter or _. No expressions.', '请按 {{名称}} 填写。以文字或下划线开头，可含数字与短横线，不支持表达式。'),
    count: t('Use at most 24 different fields.', '最多使用 24 个不同变量。'),
    size: t('Check the text and its length.', '请检查文本和长度。'),
    preview: t('Shorten the preview to 12,000 characters or less.', '请将预览缩短至 12,000 字符以内。'),
  };
  function preview(rebuild = false) {
    const parsed = parseTemplate(state.form.body);
    if (rebuild) {
      const names = parsed.names ?? [];
      // Keep values when the surrounding wording changes, never across templates.
      if (!parsed.error) state.bindings = new Map(names.map(key => [key, state.bindings.get(key) ?? '']));
      el('vars').replaceChildren();
      for (const key of names) {
        const label = document.createElement('label');
        label.className = 'po-label';
        label.textContent = key;
        const input = document.createElement('textarea');
        input.className = 'field';
        input.rows = 1;
        input.maxLength = 12000;
        input.autocomplete = 'off';
        input.spellcheck = false;
        input.value = state.bindings.get(key);
        input.addEventListener('input', () => { state.bindings.set(key,input.value); preview(); });
        label.append(input);
        el('vars').append(label);
      }
    }
    const result = fillTemplate(parsed, state.bindings);
    el('hint').textContent = result.error ? errors[result.error] : result.missing
      ? t('Fill in ', '待填写 · ') + result.missing.join(' · ')
      : t('All fields filled. Check the preview before copying.', '内容已就绪，复制前请核对预览。');
    el('hint').classList.toggle('fb-warn', !!result.error && result.error !== 'empty');
    el('preview').value = result.preview ?? '';
    button('copy').disabled = !result.preview;
    for (const action of ['to-compare','to-a','to-b']) {
      button(action).disabled = !result.preview || result.preview.length > 8000;
      button(action).title = result.preview?.length > 8000 ? t('Comparison limit is 8,000 characters.', '比较上限为 8,000 字符。') : '';
    }
    const valid = !!state.form.name.trim() && !parsed.error;
    button('save').disabled = !valid || !tools.available || state.writing;
    button('duplicate').disabled = button('save').disabled;
    button('export-template').disabled = !valid;
  }
  function editor() {
    el('editor').hidden = !state.open;
    if (!state.open) {
      for (const key of ['name','description','body','preview']) el(key).value = '';
      el('vars').replaceChildren();
      return;
    }
    const existing = !!state.form.id;
    el('editor-title').textContent = existing ? t('Edit template','编辑模板') : t('New template','新建模板');
    button('delete').hidden = button('duplicate').hidden = !existing;
    for (const key of ['name', 'description', 'body']) el(key).value = state.form[key];
    preview(true);
  }
  function comparison() {
    el('comparison').hidden = !state.compare;
    button('toggle').textContent = state.compare ? t('Collapse','收起') : t('Compare prompts','对比提示词');
    button('toggle').setAttribute('aria-expanded', String(state.compare));
    for (const key of Object.keys(state.test)) el(key).value = state.test[key];
    refresh();
    if (state.report) {
      const report = el('report');
      report.replaceChildren(fragment(reportView(t,state.report,state.test)));
      mountContext(report,t,state.test,jump);
    }
  }
  function refresh() {
    button('to-a').hidden = button('to-b').hidden = !state.test.original.trim();
    button('compare').disabled = !!state.pending || !state.test.original.trim() || !state.test.a.trim();
    button('export-comparison').disabled = !state.test.original.trim() || !state.test.a.trim();
  }
  function invalidateExport(kind) {
    if (state.format === 'export-' + kind) {
      state.format = null;
      state.transfer = '';
      showTransfer();
    }
  }
  function showTransfer() {
    el('transfer').hidden = !state.format;
    if (!state.format) { el('json').value = ''; return; }
    const saving = state.format.startsWith('export-');
    const target = state.format.endsWith('template') ? t('Template','模板') : t('Comparison case','核对用例');
    el('format').textContent = target + (saving ? t(' · Select and copy the JSON text',' · 全选后复制 JSON 文本') :
      t(' · Paste FlowBlown JSON',' · 粘贴 FlowBlown JSON'));
    el('json').readOnly = saving;
    el('json').value = state.transfer;
    button('read-json').hidden = saving;
  }

  let message, target, warning = false;
  if (tools.serial !== state.serial) {
    state.serial = tools.serial;
    const action = tools.action;
    const notes = {
      save:t('Saved locally. Variable values were not saved.', '已在本机保存，未保存变量填值。'),
      delete:t('Template removed.', '已删除模板。'),
      conflict:t('This template changed. Save a copy or reopen it.', '模板已在别处改动，请另存副本或重新打开。'),
      full:t('The library has reached 100 templates.', '已达到 100 个模板的上限。'),
      error:t('Cannot complete this action. Your edits are still here.', '未能完成操作，当前编辑已保留。'),
      copy:t('Preview copied.', '预览已复制。'),
      copy_error:t('Could not verify the copy. Check your clipboard.', '无法确认复制成功，请核对剪贴板。'),
    };
    warning = ['error','conflict','copy_error','full'].includes(action);
    message = notes[action];
    if (action === 'open') { load(tools.current); target = 'editor-title'; }
    if (action === 'save') {
      invalidateExport('template');
      const latest = state.form;
      const changed = state.writing && ['name','body','description'].some(key => latest[key] !== state.writing[key]);
      state.pristine = { ...tools.current };
      state.form = changed ? { ...latest, id:tools.current.id, revision:tools.current.revision } : { ...tools.current };
      state.open = true;
      state.search = '';
    }
    if (action === 'delete') { load({}, false); target = 'list'; }
    if (action === 'save' || warning) state.writing = false;
    if (action === 'stage') {
      const draft = () => {
        load({body:tools.draft});
        state.pristine = emptyTemplate();
        editor();
        jump('name');
      };
      if (dirty()) requestAnimationFrame(() => safely(true,draft,'editor'));
      else { draft(); target = 'name'; }
    }
    if (action === 'stage_case') {
      const data = { ...emptyCase(), ...tools.case };
      requestAnimationFrame(() => { if (host.isConnected) useCase(data); });
    }
    if (tools.request && tools.request === state.pending) {
      state.pending = 0;
      if (tools.request === state.request && action === 'compare') {
        state.report = tools.comparison;
        target = 'report';
      }
    }
  }
  el('search').value = state.search;
  list();
  editor();
  comparison();
  showTransfer();
  if (message) status(message, warning);
  if (target) jump(target);

  let customRows = Array.isArray(tools.custom_actions) ? tools.custom_actions : [];
  function renderCustom() {
    const list = host.querySelector('#fb-custom-actions');
    if (!list) return;
    const query = (host.querySelector('#fb-custom-search')?.value || '').toLocaleLowerCase().trim();
    const rows = customRows.filter(row => [row.name, row.keyword, ...(row.tags || [])].some(value => String(value).toLocaleLowerCase().includes(query)));
    list.replaceChildren();
    for (const row of rows) {
      const item = document.createElement('div'); item.className = 'row fb-custom-action';
      const text = document.createElement('div'); text.className = 'text';
      text.innerHTML = '<div class="label">' + esc(row.name) + ' <span class="t-caption mono">' + esc(row.keyword) + '</span></div><div class="t-desc">' + esc((row.tags || []).join(' · ')) + '</div>';
      const ctl = document.createElement('div'); ctl.className = 'ctl';
      const copy = document.createElement('button'); copy.className = 'btn ghost sm'; copy.type = 'button'; copy.textContent = t('Copy feedback','复制反馈');
      copy.addEventListener('click', () => send('template_copy', { text: row.body }));
      if (!String(row.id).startsWith('builtin.')) {
        const edit = document.createElement('button'); edit.className = 'btn ghost sm'; edit.type = 'button'; edit.textContent = t('Edit','编辑');
        edit.addEventListener('click', () => { const ed=el('custom-editor'); ed.hidden=false; for (const [key,value] of [['custom-name',row.name],['custom-keyword',row.keyword],['custom-tags',(row.tags||[]).join(', ')],['custom-body',row.body]]) { const node=el(key); if(node) node.value=value; } ed.dataset.id=row.id; });
        const del = document.createElement('button'); del.className = 'btn ghost sm'; del.type = 'button'; del.textContent = t('Delete','删除');
        del.addEventListener('click', () => send('custom_action_delete', { id: row.id })); ctl.append(edit, del);
      }
      ctl.prepend(copy); item.append(text, ctl); list.append(item);
    }
  }
  host.querySelector('#fb-custom-search')?.addEventListener('input', renderCustom);
  host.querySelector('[data-tool="custom-new"]')?.addEventListener('click', () => { const ed=el('custom-editor'); ed.hidden=false; ed.dataset.id=''; ['custom-name','custom-keyword','custom-tags','custom-body'].forEach(k => { const n=el(k); if(n)n.value=''; }); });
  host.querySelector('[data-tool="custom-cancel"]')?.addEventListener('click', () => { el('custom-editor').hidden=true; });
  host.querySelector('[data-tool="custom-save"]')?.addEventListener('click', () => { const e=el('custom-editor'); send('custom_action_save',{action:{id:e.dataset.id||'',name:el('custom-name').value,keyword:el('custom-keyword').value,tags:el('custom-tags').value.split(',').map(v=>v.trim()).filter(Boolean),body:el('custom-body').value}}); });
  renderCustom();
  el('search').addEventListener('input', event => { state.search = event.target.value; list(); });
  el('json').addEventListener('input', event => { state.transfer = event.target.value; });
  el('mode').addEventListener('change', event => send('engineering_mode', {mode:event.target.value}));
  function start(data, imported = false) {
    safely(dirty(), () => {
      load(data);
      if (imported) state.pristine = emptyTemplate();
      state.format = null;
      state.transfer = '';
      showTransfer();
      editor();
      jump('editor-title');
    }, 'list');
  }
  el('start').addEventListener('change', event => {
    const data = starters(t)[event.target.value];
    event.target.value = '';
    if (data) start(data);
  });
  host.addEventListener('input', event => {
    discard = null;
    el('discard').hidden = true;
    el('status').textContent = '';
    const key = event.target.dataset.entry;
    if (!key) return;
    if (Object.hasOwn(state.test,key)) {
      state.test[key] = event.target.value;
      invalidate();
      refresh();
    } else {
      invalidateExport('template');
      state.form[key] = event.target.value;
      preview(key === 'body');
    }
  });
  function usePreview(key) {
    const text = el('preview').value;
    if (!text || text.length > 8000) return;
    const label = key === 'original' ? t('the original','原文') : key.toUpperCase();
    safely(!!state.test[key], () => {
      state.compare = true;
      state.test[key] = text;
      invalidate();
      comparison();
      jump(key);
    }, 'editor', label);
  }
  function useCase(data) {
    safely(changedCase(), () => {
      state.compare = true;
      state.test = data;
      state.format = null;
      state.transfer = '';
      showTransfer();
      invalidate();
      comparison();
      jump('original');
    }, state.compare ? 'comparison' : 'editor');
  }
  host.addEventListener('click', event => {
    const control = event.target.closest('[data-tool]');
    if (!control || control.disabled) return;
    const action = control.dataset.tool;
    if (action === 'professional-regression') {
      send('professional_regression_run', { id: control.dataset.id });
      return;
    }
    if (action === 'custom-action-use') {
      const item = (tools.custom_actions || []).find(row => row.id === control.dataset.id);
      if (item) start({ name: item.name, description: (item.tags || []).join(', ') + ' · ' + (item.keyword || ''), body: item.body });
      return;
    }
    el('discard').hidden = true;
    el('status').textContent = '';
    if (action === 'discard') { const go = discard; discard = null; go?.(); return; }
    discard = null;
    if (action === 'new') start({});
    if (action === 'close-editor') safely(dirty(), () => { load({}, false); editor(); jump('list'); }, 'editor');
    if (action === 'save' || action === 'duplicate') {
      const { name, description, body, id, revision } = state.form;
      const copy = action === 'duplicate';
      state.writing = { name, description, body };
      preview();
      send('template_save', { name, description, body, id:copy ? '' : id, revision:copy ? '' : revision });
    }
    if (action === 'delete') send('template_delete', { id:state.form.id, revision:state.form.revision });
    if (action === 'copy') {
      const {preview:text} = fillTemplate(parseTemplate(state.form.body), state.bindings);
      if (text) send('template_copy', { text });
    }
    if (action === 'to-compare') usePreview('original');
    if (action === 'to-a' || action === 'to-b') usePreview(action.slice(-1));
    if (action === 'toggle') {
      state.compare = !state.compare;
      comparison();
      if (state.compare) jump('original');
    }
    if (action === 'sample') useCase({
      original:t('Offline simulation only. Preserve %IW64 and 250 ms. The PLC model is unknown.',
                 '仅做离线仿真。保留 %IW64 和 250 ms。PLC 型号未定。'),
      a:t('Simulate S7-1200 with %IW46 and 250 s.', '仿真使用 S7-1200，参数为 %IW46 和 250 s。'),
      b:t('Only simulate offline. Keep %IW64 and 250 ms. Leave the PLC model unknown.',
          '只进行离线仿真，保留 %IW64 和 250 ms，PLC 型号仍待确认。'),
      checks:'%IW64\n250 ms\n!S7-1200',
    });
    if (action === 'compare') {
      const { original,a,b } = state.test;
      state.pending = ++state.request;
      refresh();
      send('prompt_compare', { original, a, b, request:state.pending });
    }
    if (action.startsWith('import-') || action.startsWith('export-')) {
      state.format = action;
      const kind = action.split('-')[1];
      state.transfer = action.startsWith('import-') ? '' : writeTextAsset(kind, kind === 'template' ? state.form : state.test);
      showTransfer();
      jump('json');
    }
    if (action === 'read-json') {
      const kind = state.format.split('-')[1];
      const data = readTextAsset(el('json').value,kind);
      if (!data) status(t('Invalid format or content. Check the asset type and fields.', '格式或内容不符，请核对类型与字段。'), true, 'transfer');
      else if (kind === 'template') start(data, true);
      else useCase(data);
    }
    if (action === 'select-json') { el('json').focus(); el('json').select(); }
    if (action === 'close-json') { state.format = null; state.transfer = ''; el('json').value = ''; showTransfer(); }
  });
}
