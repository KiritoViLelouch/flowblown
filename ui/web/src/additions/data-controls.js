import { escape as esc } from '../surfaces/shared.js';
import { promptTools } from './prompt-tools.js';

// Form values stay in the page until an explicit action. Dynamic text is always escaped.
const button = (name, text, args = {}, style = 'secondary', form = false) =>
  `<button type="button" class="btn sm ${style}" data-act="${name}" data-args="${esc(JSON.stringify(args))}" ${form ? 'data-fields' : ''}>${text}</button>`;
const save = (name, text, args) => button(name, text, args, 'primary', true);
const remove = (name, text, args) => button(name, text, args, 'danger-ghost');
const area = (title, body) => `<section class="section po-data"><div class="section-head"><span class="t-subtitle">${title}</span></div><div class="group">${body}</div></section>`;
const head = (title, note) => `<header class="page-head"><div class="t-title">${title}</div><div class="t-desc">${note}</div></header>`;
const row = (title, ctl, note = '') => `<div class="row"><div class="text"><div class="label">${title}</div><div class="t-desc">${note}</div></div><div class="ctl">${ctl}</div></div>`;
const stack = body => `<div class="po-stack" data-form>${body}</div>`;
const bar = body => `<div class="po-bar">${body}</div>`;
const entry = (name, label, value, max, multiline = false, required = false) => {
  const attr = `class="field" name="${name}" ${max ? `maxlength="${max}"` : ''} autocomplete="off" ${required ? 'required' : ''}`;
  return `<label class="po-label">${label}${multiline ? `<textarea ${attr} rows="4">${esc(value)}</textarea>` : `<input ${attr} value="${esc(value)}">`}</label>`;
};
const check = (name, label, checked) => `<label class="po-check"><input type="checkbox" name="${name}" ${checked ? 'checked' : ''}>${label}</label>`;
const number = (key, label, value, min, max) => row(label, `<input class="field" aria-label="${label}" type="number" required min="${min}" max="${max}" name="${key}" value="${value}">`);
const select = (name, label, options, current) => `<label class="po-label">${label}<select class="field" name="${name}" required>${options.map(({ id, label }) =>
  `<option value="${esc(id)}" ${id === current ? 'selected' : ''}>${esc(label)}</option>`).join('')}</select></label>`;
const fold = (label, body) => `<details><summary>${label}</summary>${body}</details>`;

export function profiles({ t, chip }, data) {
  const form = (p = {}) => `<div data-profile-draft="${esc(p.id || 'new')}">` + stack(
    entry('name', t('Name','名称'), p.name, 100, false, true) +
    entry('description', t('Description','说明'), p.description, 1000) +
    entry('instructions', t('Instructions','项目指令'), p.instructions, 8000, true, true) +
    check('enabled', t('Enabled','启用'), p.enabled ?? true) +
    bar(save('profile_save', t('Save profile','保存配置'), { id: p.id ?? '' }) +
      (p.id ? remove('profile_delete', t('Delete','删除'), { id: p.id }) : ''))) + '</div>';
  const list = data.profiles.map(p => row(esc(p.name), p.active
    ? chip(t('Active','使用中'), 'success', 'check') + button('profile_clear', t('Deselect','取消选择'))
    : p.enabled ? button('profile_select', t('Select','选择'), { id: p.id }) : chip(t('Disabled','已停用')),
    esc(p.description)) +
    (p.instructions === undefined ? bar(button('profile_edit', t('Edit','编辑'), {id:p.id})) : form(p))).join('');
  return head(t('Prompt Profiles','提示档案'), t('Reuse a prompt, compare revisions or choose project instructions.', '复用提示词、核对改写，或选择项目指令。')) +
    promptTools({t}, data.prompt_tools) +
    area(t('Project profiles','项目配置'), list + fold(t('New profile','新建项目配置'), form())) +
    area(t('Expression preferences','表达偏好'), '<div data-profile-draft="style">' + stack(check('enabled', t('Use my saved preferences','应用已保存的偏好'), data.style_enabled) +
      entry('text', t('One preference per line','每行一条偏好'), data.style_entries.join('\n'), 26000, true) +
      bar(save('style_save', t('Save','保存'))) +
      (data.legacy_style ? fold(t('Existing style profile','现有风格档案'), `<p class="t-desc">${esc(data.legacy_style)}</p>`) : '')) + '</div>');
}

export function privacy({ t, chip }, { privacy: data }) {
  const title = t('Privacy','隐私');
  if (!data) return head(title, t('Local storage unavailable.','本地存储不可用。'));
  const p = data.policy, cloud = data.cloud;
  const policyFlag = (name, label, note) =>
    `<div class='fb-policy-option'>${check(name, label, p[name])}<div class='t-caption'>${note}</div></div>`;
  const policyGroup = (title, note) =>
    `<div class='t-subtitle fb-policy-group'>${title}</div><div class='t-desc'>${note}</div>`;
  const memoryOn = Boolean(p.enabled && p.learn);
  const applyOn = Boolean(p.enabled && p.apply);
  const cloudOn = Boolean(memoryOn && p.cloud_selected && cloud && cloud.enabled && data && Array.isArray(data.sources) && data.sources.some(s => s && s.allowed));
  const policyState = (on, checked) => on
    ? t('On','已开启')
    : checked ? t('Not active','未生效') : t('Off','未开启');
  const cloudState = cloudOn
    ? t('Allowed','已允许')
    : p.cloud_selected ? t('Not active','未生效') : t('Off','未开启');
  const policySummary =
    row(t('Rule learning','规则学习'), `<span class='t-caption'>${policyState(memoryOn, p.learn)}</span>`, t('Needs memory and rule learning','需开启本机记忆和规则学习')) +
    row(t('Rules used in optimization','优化时应用规则'), `<span class='t-caption'>${policyState(applyOn, p.apply)}</span>`, t('Needs local memory and rule application.','需开启本机记忆和应用规则。')) +
    row(t('Cloud learning for selected drafts','选中草稿的云学习'), `<span class='t-caption'>${cloudState}</span>`, t('Also needs cloud learning, source consent and budget.','还需开启云学习、授权相应来源并设置预算。'));
  const portraitLink = row(t('Self-portrait and writing habits','自画像与发言习惯'),
    button('settings', t('Memory Center','记忆中心'), {page:'memory'}),
    t('Manage portrait learning and application separately in Memory Center.', '画像学习与应用请在记忆中心单独管理。'));
  const liveResume = data.live_revoked ? row(
    t('Recording edits and feedback is off on this PC','已停用本机编辑与反馈记录'),
    button('memory_source', t('Restore this source','恢复此来源'), { id: 'optimizer:live', operation: 'resume_local' }),
    t('Only new edits and feedback can be saved locally. Cloud learning stays off for this source.','仅在本机记录今后的编辑与反馈，不会开启云端学习。')
  ) : '';
  const permissions =
    policyGroup(t('What stays on this PC?','在本机记住什么？'), t('Rule learning looks for preferences in eligible edits and choices.','规则学习会从符合条件的编辑和选择中提取偏好。')) +
    policyFlag('enabled', t('Remember on this PC','在本机记住'), t('Turning it off keeps saved data.','关闭不清空已存内容。')) +
    policyFlag('learn', t('Learn from my choices','从我的选择学习'), t('Needs local memory.','需先开启本机记忆。')) +
    policyFlag('learn_selected', t('Learn from selected drafts','从选中草稿学习'), t('Needs memory and learning. Eligible drafts only.','需本机记忆和学习，仅限符合条件的草稿。')) +
    policyFlag('personal_examples', t('Keep personal examples here','在本机保留个人示例'), t('Keeping examples here does not send them. Turning it off and saving deletes them and withdraws send permission.','在本机保留示例不等于发送。关闭并保存会删除所留示例并撤销其发送授权。')) +
    liveResume +
    policyGroup(t('What is used for optimization?','优化时使用什么？'), t('Optimization can send authorized rules with your text. Continue writing uses these rules only when rule learning is on and the rules are confirmed.','优化时可将已授权的规则随原文发给所选模型。接着写使用这组规则时也需开启规则学习，并且只使用已确认的规则。')) +
    policyFlag('apply', t('Apply learned rules','应用已学规则'), t('Keep using existing rules even when learning is paused.','需开启本机记忆。暂停学习后，普通优化仍可应用已有规则。')) +
    entry('target_ai', t('Preference target (optional)','偏好适用对象（可选）'), p.target_ai, 160) +
    `<div class='t-caption'>${t('For example ChatGPT. Blank matches by context and project. Used for preference learning and matching. It does not switch the optimization model.','例如 ChatGPT，留空会按场景和项目匹配。用于偏好学习和匹配，不切换实际优化模型。')}</div>` +
    policyGroup(t('What can be shared with models?','哪些内容可发给模型？'), t('Sharing switches are separate. Approved items only.','发送授权彼此独立，只发出已批准的符合条件内容。')) +
    policyFlag('personal_send', t('Send eligible personal examples','发送符合条件的个人示例'), t('Save with local examples enabled. Sending also needs approved examples and rule application.','须先保留个人示例才能保存此项。发送时还需允许已批准示例并应用规则。')) +
    policyFlag('external_examples', t('Send approved examples','发送已批准示例'), t('Approved eligible examples only.','仅限已批准的符合条件示例。')) +
    policyFlag('cloud_selected', t('Cloud learning for selected drafts','选中草稿的云学习'), t('Requires memory, learning, an authorized cloud source and budget. Cloud learning may incur charges.','需开启本机记忆和学习，在下方授权云学习和数据来源，并设置预算。云学习可能收费。')) +
    policyGroup(t('How long is it kept and how is it cleared?','保存多久，怎么清除？'), t('Use Clear memory in Local data below.','在下方的“本地数据”中可以清空记忆。')) +
    policyFlag('retain_full', t('Keep full memory text','留存记忆全文'), t('Turning this off and saving deletes full text kept for memory.','关闭并保存会删除记忆事件已留存的全文。')) +
    number('retain_days', t('Keep memory events (days)','记忆事件保留（天）'), p.retain_days, 7, 365) +
    `<div class='t-caption'>${t('While memory is on, events and any retained full text expire after this period.','启用本机记忆时按此天数清理过期的记忆事件，包括留存的全文。')}</div>` +
    fold(t('More details','补充说明'),
      `<div class='t-desc'>${t('Rules, app history and provider records have separate retention policies. Excerpts kept for personal examples can remain after full text is turned off.','此期限不清除偏好规则、应用历史或供应商记录。如果单独授权保留个人示例，关闭全文留存后，示例所需的片段仍会保留。')}</div>`);
  const file = (kind, label) => button('memory_file', label, { kind }, 'secondary', true);
  const files = stack(
    check('generalize', t('Generalize imports without an active project','无当前项目时允许导入内容跨项目使用'), false) +
    check('attested', t('I wrote the drafts in my local history','我确认本地历史草稿是本人撰写'), false) +
    check('local_time', t('History timestamps use local time','历史时间戳为本地时间'), false) +
    bar(file('legacy', t('Import history','导入历史')) + file('file', t('Choose JSON file','选择 JSON 文件')) + file('directory', t('Choose folder','选择文件夹'))) +
    bar(file('export', t('Export rules','导出规则')) + file('backup', t('Back up database','备份数据库')) + remove('memory_clear', t('Clear memory','清空记忆'))));
  const sources = data.sources.map(s => row(esc(s.label), button('memory_source', s.allowed ? t('Block','禁止') : t('Allow','允许'),
    { id: s.id, operation: s.allowed ? 'block' : 'permit' }) + remove('memory_source', t('Remove','移除'), { id: s.id, operation: 'revoke' }),
    s.allowed ? t('Cloud allowed','已授权云端学习') : t('Cloud blocked','未授权云端学习'))).join('');
  const costs = [['requests',t('Request limit','请求上限'),100],['tokens',t('Token limit','Token 上限'),10000000],
    ['cost_limit',t('Budget (micro-USD)','预算（微美元）')],['input_price',t('Input per million tokens (micro-USD)','每百万输入 Token（微美元）')],
    ['output_price',t('Output per million tokens (micro-USD)','每百万输出 Token（微美元）')]];
  return head(title, t('Permissions are separate. Choose Save permissions to apply changes.','各项权限分别授权。修改后请点击“保存权限”。')) +
    area(t('Current status','当前生效状态'), policySummary + portraitLink) +
    area(t('Permissions','权限设置'), stack(permissions +
      bar(save('memory_policy', t('Save permissions','保存权限')) + button('settings', t('Memory Center','记忆中心'), {page:'memory'}) + `<span class='t-caption' data-policy-status role='status'></span>`))) +
    area(t('Local data','本地数据'), row(t('Activity','使用情况'), button('memory_learn', t('Learn now','立即学习')), esc(data.summary)) + files) +
    area(t('Cloud learning','云端学习'), row(cloud.enabled ? chip(t('Enabled','已开启'), 'success') : chip(t('Off','关闭')),
      cloud.enabled ? button('memory_pause',t('Pause','暂停')) + button('memory_run',t('Run now','立即运行')) : '', esc(cloud.status)) + sources +
      fold(t('Model, source permissions and limits','模型、来源权限与限额'), stack(
        `<div class="t-desc">${t('Only authorize sources and prices you have checked. Cloud learning can incur provider charges.', '请核实来源与价格后再授权。云端学习可能产生供应商费用。')}</div>` +
        select('model',t('Model','模型'), [{id:'',label:t('Select model','选择模型')}, ...data.choices.map(id => ({id,label:id}))],cloud.model) +
        costs.map(([key,label,max]) => number(key,label,cloud[key],1,max ?? 100000000)).join('') +
        bar(save('memory_authorize',t('Authorize cloud learning','授权云端学习'))))));
}


const impressionProviders = { chatgpt: 'ChatGPT', claude: 'Claude' };
const impressionFields = t => ({
  identity: t('Identity or role', '身份或角色'),
  domain: t('Area of work', '领域'),
  goal: t('Ongoing work or goal', '长期工作或目标'),
  avoid: t('Something to avoid', '想避免的事'),
  style: t('Writing habit', '发言习惯'),
  preference: t('Long-term preference', '长期偏好'),
});
const impressionCategories = (t, field) => select('field', t('Category', '类别'),
  Object.entries(impressionFields(t)).map(([id, label]) => ({ id, label })), field);

export function impressionRows(root) {
  return Array.from(root.querySelectorAll('[data-impression-preview]'))
    .filter(row => row.querySelector('[data-impression-include]').checked)
    .map(row => ({
      id: row.dataset.impressionPreview,
      text: row.querySelector('[name=text]').value,
      field: row.querySelector('[name=field]').value,
    }));
}

function impressionImport(t, stage, context) {
  const token = stage.token;
  const title = t('Import impressions from ChatGPT / Claude', '从 ChatGPT / Claude 导入印象');
  const cancel = () => button('portrait_import_cancel', t('Cancel import', '取消导入'), {token});
  if (stage.stage === 'paste') {
    const questions = Object.entries(impressionProviders).map(([source, provider]) =>
      '<div>' + row(provider, button('portrait_import_copy', t('Copy question for ' + provider, '复制 ' + provider + ' 提问'),
        {source, token}), '') + fold(t('Read the question for ' + provider, '查看 ' + provider + ' 提问'),
        `<div class="t-desc fb-impression-question">${esc(stage.prompts[source])}</div>`) + '</div>').join('');
    return `<div data-portrait-import="paste">` + head(title, esc(context)) +
      area(t('Ask in your own app', '在你自己的应用中提问'), `<div class="fb-impression-providers">${questions}</div>` +
        stack(`<div class="t-desc">${t('Copy a question and ask it in your own ChatGPT or Claude. Then paste only the answer you want to review. Avoid names, contact details, and credentials.',
          '复制一条问题，自行在 ChatGPT 或 Claude 中提问。只粘贴希望审核的回复，请先去除真实姓名、联系方式和凭据。')}</div>`)) +
      area(t('Preview on this PC', '在本机预览'), stack(
        select('source', t('Source of this answer', '这份回复的来源'),
          [{id:'', label:t('Choose a source','选择来源')},
            ...Object.entries(impressionProviders).map(([id, label]) => ({id, label}))], '') +
        entry('text', t('Paste the answer (up to 6,000 characters)', '粘贴回复（最多 6000 字）'), '', null, true, true) +
        bar(save('portrait_import_preview', t('Preview impressions', '预览印象'), {token}) + cancel()) +
        `<div class="t-caption">${t('FlowBlown reads only what you paste here and saves only the items you confirm.', 'FlowBlown 只读取你粘贴到此处的内容，仅保存你确认的条目。')}</div>`)) + '</div>';
  }
  const rows = stage.rows.map(item => `<fieldset class="fb-impression-row" data-impression-preview="${esc(item.id)}">
    <legend>${t('Impression', '印象')} ${esc(item.id)}</legend>${stack(
      impressionCategories(t, item.field) + entry('text', t('Observation', '观察内容'), item.text, null, true, true) +
      bar(`<label class="po-check"><input type="checkbox" data-impression-include checked>${t('Include when saving', '纳入保存')}</label>` +
        `<button type="button" class="btn sm danger-ghost" data-impression-remove>${t('Remove from preview', '从预览移除')}</button>`))}</fieldset>`).join('');
  const blocked = stage.blocked ? stack(`<p class="t-desc" role="status">${t(
    `${stage.blocked} lines were excluded for sensitive content or invalid text. You can save the remaining observations.`,
    `有 ${stage.blocked} 行含敏感内容或格式无效，已排除。可继续保存其余印象。`)}</p>`) : '';
  return `<div data-portrait-import="review">` + head(t('Review AI impressions', '审核 AI 印象'), esc(context)) +
    area(t('AI impressions may be inaccurate', 'AI 印象，可能有偏差'), stack(
      `<p class="t-desc">${esc(impressionProviders[stage.source])} · ${t(
        'Edit, remove, or uncheck observations before saving. Saving keeps them local and does not apply a style.',
        '保存前可编辑、移除或取消勾选。保存的印象仅留在本机，不会启用风格。')}</p>`) +
      blocked + rows + stack(bar(button('portrait_import_save', t('Save selected to this PC', '将所选保存到本机'), {token}, 'primary') + cancel()))) +
    '</div>';
}

function impressionList(t, data, rows, styles = [], labels = {}) {
  return rows.map(item => {
    const id = item.id;
    const act = (operation, label, kind = 'secondary') =>
      button('portrait_impression', label, {id, revision:data.revision, operation}, kind);
    const edit = (operation, label, kind = 'primary') =>
      button('portrait_impression', label, {id, revision:data.revision, operation}, kind, true);
    const source = Object.entries(item.sources).map(([name, date]) =>
      `${impressionProviders[name]} · ${date.slice(0, 16).replace('T', ' ')} UTC`).join(' / ');
    const status = item.confirmed ? t('Confirmed by you', '本人确认属实') : t('AI impression, may be inaccurate', 'AI 印象，可能有偏差');
    const detail = [status, source, item.paused ? t('Paused', '已暂停') : '',
      item.style ? `${t('Approved style', '已授权风格')} · ${labels[item.style]}` : ''].filter(Boolean).join(' · ');
    const correction = stack(impressionCategories(t, item.field) +
      entry('text', t('Correct the observation', '纠正观察内容'), item.text, null, true, true) +
      `<div class="t-caption">${t('Changes need fresh confirmation and withdraw any style approval for this item.',
        '改动后需重新确认，并撤回此条原有的风格授权。')}</div>` +
      bar(edit('edit', t('Save correction', '保存纠正'))));
    const styleChoices = item.confirmed && !item.paused && item.field === 'style' ? fold(
      t('Choose a matching style', '选用对应风格'), stack(
        select('style', t('Approved wording for requests', '可授权发送的风格'),
          [{id:'', label:t('Choose a matching style','选择对应风格')},
            ...styles.map(key => ({id:key, label:labels[key]}))], item.style) +
        bar(edit('adopt', t('Review style approval', '查看并授权风格')) +
          (item.style ? act('unapprove', t('Withdraw style approval', '撤回风格授权')) : '')))) : '';
    return `<div data-impression-id="${esc(id)}">` + row(esc(item.text),
      (!item.confirmed ? act('confirm', t('Confirm as true', '确认属实')) : '') +
      act(item.paused ? 'resume' : 'pause', item.paused ? t('Resume', '恢复') : t('Pause', '暂停')) +
      act('forget', t('Forget', '忘记'), 'danger-ghost'), esc(detail)) +
      fold(t('Edit impression', '编辑印象'), correction) + styleChoices + '</div>';
  }).join('');
}

function portraitPanels({t, chip}, data, canDraft) {
  if (!data) return '';
  const {policy, samples, sources, habits, notes, latest, source_revoked: revoked, impressions = []} = data;
  const fields = {
    identity: t('How I describe myself', '我的自述'), preference: t('Long-term preferences', '长期偏好'),
    domain: t('Common situations or fields', '常用场景或领域'), goal: t('Communication goals', '沟通目标'),
    avoid: t('What I prefer to avoid', '我想避免的事'),
  };
  const labels = {
    concise: t('Concise wording', '措辞简明'), short_sentences: t('Short sentences', '偏用短句'),
    connected_sentences: t('Connected sentences', '连贯句式'), natural: t('Conversational register', '自然口语'),
    formal: t('Formal register', '正式措辞'), direct: t('Direct requests', '直接表达请求'),
    courteous: t('Courteous wording', '礼貌措辞'), keep_terms: t('Mixed Chinese and English', '中英混写'),
    safety: t('Clear about uncertainty', '明确不确定性'), first_person: t('First person', '常用第一人称'),
    question: t('Question phrasing', '常用问句'), punctuation: t('Closing punctuation', '常有句末标点'),
    planning: t('Planning and checklists', '计划与清单'), correspondence: t('Messages and replies', '消息与回复'),
    learning_goal: t('Learning and practice', '学习与练习'),
  };
  const styleKeys = ['concise','short_sentences','connected_sentences','natural','formal','direct','courteous','keep_terms','safety'];
  const topics = new Set(['planning','correspondence','learning_goal']);
  const localStatus = {
    recent: t('Recent observation', '近期观察'), suggested: t('Repeated pattern', '重复趋势'),
    approved: t('Approved', '已确认'), manual: t('Set by you', '本人设置'),
    needs_review: t('Evidence changed · inactive', '依据变化 · 已停用'),
  };
  const sourceLabel = {edit:t('Saved edits','已保存编辑'), feedback:t('Submitted feedback','已提交反馈'), draft:t('Own drafts','本人草稿')};
  const countSources = counts => Object.keys(sourceLabel).filter(key => counts[key])
    .map(key => `${sourceLabel[key]} ${counts[key]}`).join(' · ');
  const summary = samples < 3
    ? t(`${samples} independent samples. At least 3 are needed to suggest a repeated pattern.`, `${samples} 份独立样本。至少 3 份才能提出重复趋势。`)
    : t(`${samples} independent samples. A pattern needs at least 3 supporting samples and two thirds of those seen.`, `${samples} 份独立样本。形成趋势需至少 3 份支持，且占比达到三分之二。`);
  const pending = habits.filter(item => item.state === 'suggested' && styleKeys.includes(item.key)).length;
  const confidence = `<div class="t-desc">${summary}${latest ? ` · ${t('Latest sample','最近样本')} ${esc(latest)}` : ''}</div>` +
    (samples ? `<div class="t-caption">${esc(countSources(sources))}</div>` : '') +
    `<div class="t-caption" role="status">${t(`${pending} style suggestions to review`, `待确认的风格建议 ${pending} 条`)}</div>`;
  const toggles = [
    ['portrait_learn', t('Learn from my submitted edits and feedback', '从本人提交的编辑和反馈学习')],
    ['portrait_drafts', t('Include drafts I mark as my own', '也学习我认领的本人草稿')],
    ['portrait_apply', t('Apply approved styles to future requests', '在后续请求中应用已确认风格')],
  ].map(([key, label]) => `<label class="po-check"><input type="checkbox" name="${key}" data-field="${key}" ${policy[key] ? 'checked' : ''}>${label}</label>`).join('');
  const status = (label, enabled) => {
    const current = revoked ? t('Paused','已暂停') : enabled ? t('On','已开启') : t('Off','已关闭');
    return chip(`${label} · ${current}`, !revoked && enabled ? 'success' : undefined);
  };
  const permissions = area(t('Portrait permissions','画像权限'), stack(
    bar(status(t('Portrait learning','画像学习'),policy.portrait_learn) +
      status(t('Apply approved styles','应用已确认风格'),policy.portrait_apply)) +
    `<div class="t-desc">${t('These switches apply to all scenarios and projects on this PC. Summaries and approved styles are kept separate for each scenario and project.', '开关适用于此配置的所有场景与项目。画像和已确认风格按场景与项目分别保留。')}</div>` +
    toggles + `<div class="t-caption">${t('Withdrawing draft permission removes its samples in all contexts and requires fresh approval for learned styles.', '撤回本人草稿许可会删除所有范围内的草稿样本，并要求重新确认习得的风格。')}</div>` +
    `<div class="t-desc">${t('With application on, FlowBlown can send up to three approved style instructions with each request to the model provider. Your self-description and sample evidence stay on this PC.', '开启应用后，每次请求最多向模型供应商发送三条已确认的风格提示。自述和样本依据保留在本机。')}</div>` +
    (revoked ? `<p class="t-desc">${t('The local source is revoked or unavailable for this project. Learning and application are suspended here.', '本机来源已撤回或不适用于此项目。此处的学习和应用暂停。')}</p>` : '') +
    bar(save('portrait_policy',t('Save choices','保存选择')) + (canDraft ? button('settings',t('Write draft','写草稿'),{page:'draft'}) : ''))));
  const notesRows = Object.entries(fields).map(([key, label]) => `<div data-portrait-note="${key}">` +
    (notes[key] ? row(label, '', esc(notes[key])) : '') + fold(notes[key] ? t('Edit','编辑') : label,
      stack(entry('text',label,notes[key] ?? '',200,false,true) + bar(save('portrait_save',t('Save','保存'),{key}) +
        (notes[key] ? remove('portrait_forget',t('Forget','忘记'),{key}) : '')))) + '</div>').join('');
  const habit = item => {
    const key = item.key;
    const support = item.count ? t(`${item.count} samples`,`${item.count} 份样本`) : '';
    const sources = countSources(item.sources);
    const approve = item.state === 'suggested' && styleKeys.includes(key)
      ? button('portrait_approve',t('Approve','确认'),{key},'primary') : '';
    return `<div data-portrait-key="${esc(key)}">${row(labels[key] ?? esc(key), approve + remove('portrait_forget',t('Forget','忘记'),{key}),
      esc([localStatus[item.state], support, sources].filter(Boolean).join(' · ')))}</div>`;
  };
  const portraitTopics = habits.filter(item => topics.has(item.key));
  const stable = habits.filter(item => !topics.has(item.key) && item.state !== 'recent');
  const recent = habits.filter(item => !topics.has(item.key) && item.state === 'recent');
  const manual = fold(t('Set or correct a style','手动设置或纠正风格'), stack(
    select('key',t('Style','风格'),styleKeys.map(key => ({id:key,label:labels[key]})),styleKeys[0]) +
    bar(save('portrait_manual',t('Review and confirm','查看并确认')))));
  const exportFile = button('memory_file',t('Export local JSON','导出本地 JSON'),
    {kind:'portrait_export',generalize:false,attested:false,local_time:false});
  return permissions +
    area(t('Self-portrait','自画像'), row(t('Your own notes','本人填写'), '',
      t('Identity, goals and boundaries are yours to describe. These notes stay local.', '身份、目标和边界由本人填写，始终保留在本机。')) + notesRows +
    impressionList(t, data, impressions.filter(item => item.field !== 'style')) +
      (portraitTopics.length ? fold(t('Observed contexts','观察到的场景'),portraitTopics.map(habit).join('')) : '')) +
    area(t('Writing habits','发言习惯'), stack(confidence) + stable.map(habit).join('') +
      impressionList(t, data, impressions.filter(item => item.field === 'style'), styleKeys, labels) +
      (recent.length ? fold(t('Recent observations','近期观察'),recent.map(habit).join('')) : '') + manual) +
    area(t('Portrait data','画像数据'), row(t('Export this context or clear all contexts','导出当前范围或清空所有范围'),
      exportFile + remove('portrait_clear', t('Clear portrait data','清空画像数据')),
      t('The export includes your notes and counts by source. One-off instructions and other people’s drafts are excluded from learning.', '导出含本人填写内容和各来源计数。一次性指令和第三方草稿不参与学习。')));
}

export function memory({t, chip}, data) {
  const { state, preferences = [], examples = [], scopes = [], templates = [], suppressed = [] } = data;
  if (data.portrait_import) return impressionImport(t, data.portrait_import, data.portrait?.context ?? '');
  const scope = select('scope', t('Scope','作用域'), scopes);
  const rule = r => {
    const act = (op, label) => button('memory_rule',label,{id:r.id,operation:op},['forget','delete'].includes(op)?'danger-ghost':'secondary');
    return row(esc(r.title), button('memory_evidence', t('Evidence','证据'), {id:r.id}), esc(r.detail)) +
      fold(t('Manage rule','管理规则'), stack(entry('text',t('Rule','规则'),r.title,200,false,true) +
        bar(save('memory_edit', t('Save','保存'), {id:r.id,scope:'existing'}) +
        act('pin', r.pinned ? t('Unpin','取消置顶') : t('Pin','置顶')) +
        act(r.paused?'restore':'pause', r.paused?t('Restore','恢复'):t('Pause','暂停')) +
        act('forget',t('Forget','遗忘')) + act('delete',t('Delete','删除')))));
  };
  const empty = row(t('Nothing learned yet','还没有学到任何内容'), '', t('Review learning permissions in Privacy.','可在隐私中检查学习权限。'));
  const tabs = `<div class="tabs"><span class="${state==='prefs'?'on':''}">${t('Learned preferences','已学习偏好')}<span class="count">${preferences.length}</span></span><span class="${state==='examples'?'on':''}">${t('Personal examples','个人示例')}</span></div>`;
  if (!data.scopes) return head(t('Memory Center','记忆中心'),esc(data.report));
  const list = preferences.map((r, i) => `<div class="li ${i ? '' : 'on'}" data-rule="${i}" role="button" tabindex="0">
    <div class="grow"><div class="ttl" style="white-space:normal">${esc(r.title)}</div>
    <div class="sub">${t('Evidence','证据')} · ${r.evidence_count}</div></div></div>`).join('');
  const detail = preferences.map((r, i) => `<div data-rule-detail="${i}" ${i ? 'hidden' : ''}>${rule(r)}</div>`).join('');
  const rules = (list ? `<div class="split po-data" style="grid-template-columns:300px 1fr"><div class="list">${list}</div>
    <div class="detail">${detail}</div></div>` : area(t('Preferences','偏好'), empty)) +
    area(t('New rule','添加规则'), stack(scope + entry('text',t('Rule','规则'),'',200,false,true)+bar(save('memory_edit',t('Add rule','添加规则'),{id:''})))) +
    (suppressed.length ? area(t('Suppressed','已抑制'), suppressed.map(r => row(esc(r.label), button('memory_rule', t('Allow relearning','允许重新学习'), {id:r.id,operation:'relearn'}))).join('')) : '');
  const shots = area(t('Personal examples','个人示例'), examples.map(e => row(esc(e.label),remove('memory_remove',t('Delete','删除'),{id:e.id}))).join('') || empty) +
    area(t('Add a safe example','添加安全示例'),stack(scope + select('template',t('Template','模板'),templates) + bar(save('memory_example',t('Add example','添加示例')))));
  return head(t('Memory Center','记忆中心'),t('Review the preferences used for optimization.','查看优化时使用的偏好。')) +
    (data.portrait ? area(t('Your AI impressions','你的 AI 印象'), row(t('Review and save impressions in the current context',
      '在当前范围内审核和保存印象'), button('portrait_import_open',
      t('Import impressions from ChatGPT / Claude','从 ChatGPT / Claude 导入印象'), {}, 'primary'),
      t('Imported text stays on this PC. Only separately approved preset styles can be used in requests.',
        '导入的文字留在本机。只有单独授权的预设风格可用于请求。'))) : '') +
    area(t('Preference rules','偏好规则'),row(data.local ? chip(t('Rule learning is on','规则学习已开启'),'success') : chip(t('Rule learning is off','规则学习已关闭')),
      button('settings',t('Permissions','权限'),{page:'privacy'}),data.consented?t('Cloud learning authorized','已授权云端学习'):'')) +
    portraitPanels({t, chip}, data.portrait, data.manual_available) +
    (data.report ? area(t('Details','详情'),row(esc(data.report),'')) : '') + tabs + (state==='examples'?shots:rules) +
    area(t('Preview applied memory','预览应用的记忆'),stack(entry('text',t('Sample query','示例问题'),'',2000,true,true) + bar(save('memory_preview',t('Preview','预览')))));
}
