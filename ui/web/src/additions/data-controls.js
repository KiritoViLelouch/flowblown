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
  const attr = `class="field" name="${name}" maxlength="${max}" autocomplete="off" ${required ? 'required' : ''}`;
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
    row(t('Local learning','本机学习'), `<span class='t-caption'>${policyState(memoryOn, p.learn)}</span>`, t('Needs memory and learning','需本机记忆和学习')) +
    row(t('Used in optimization','用于优化'), `<span class='t-caption'>${policyState(applyOn, p.apply)}</span>`, t('Needs local memory and rule application.','需开启本机记忆和应用规则。')) +
    row(t('Cloud learning for selected drafts','选中草稿的云学习'), `<span class='t-caption'>${cloudState}</span>`, t('Also needs cloud learning, source consent and budget.','还需开启云学习、授权相应来源并设置预算。'));
  const liveResume = data.live_revoked ? row(
    t('Recording edits and feedback is off on this PC','已停用本机编辑与反馈记录'),
    button('memory_source', t('Restore this source','恢复此来源'), { id: 'optimizer:live', operation: 'resume_local' }),
    t('Only new edits and feedback can be saved locally. Cloud learning stays off for this source.','仅在本机记录今后的编辑与反馈，不会开启云端学习。')
  ) : '';
  const permissions =
    policyGroup(t('What stays on this PC?','在本机记住什么？'), t('Local learning looks for preferences in eligible edits and choices.','本机学习会从符合条件的编辑和选择中提取偏好。')) +
    policyFlag('enabled', t('Remember on this PC','在本机记住'), t('Turning it off keeps saved data.','关闭不清空已存内容。')) +
    policyFlag('learn', t('Learn from my choices','从我的选择学习'), t('Needs local memory.','需先开启本机记忆。')) +
    policyFlag('learn_selected', t('Learn from selected drafts','从选中草稿学习'), t('Needs memory and learning. Eligible drafts only.','需本机记忆和学习，仅限符合条件的草稿。')) +
    policyFlag('personal_examples', t('Keep personal examples here','在本机保留个人示例'), t('Keeping examples here does not send them. Turning it off and saving deletes them and withdraws send permission.','在本机保留示例不等于发送。关闭并保存会删除所留示例并撤销其发送授权。')) +
    liveResume +
    policyGroup(t('What is used for optimization?','优化时使用什么？'), t('Optimization can send authorized rules with your text. Continue writing also needs learning on and uses only confirmed preferences.','优化时可将已授权的规则随原文发给所选模型。接着写还需开启学习，且只使用已确认的相关偏好。')) +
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
    area(t('Current status','当前生效状态'), policySummary) +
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

export function memory({t, chip}, data) {
  const { state, preferences = [], examples = [], scopes = [], templates = [], suppressed = [] } = data;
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
    area(t('Learning','学习'),row(data.local ? chip(t('Local learning on','本地学习已开启'),'success') : chip(t('Local learning off','本地学习已关闭')),
      button('settings',t('Permissions','权限'),{page:'privacy'}),data.consented?t('Cloud learning authorized','已授权云端学习'):'')) +
    (data.report ? area(t('Details','详情'),row(esc(data.report),'')) : '') + tabs + (state==='examples'?shots:rules) +
    area(t('Preview applied memory','预览应用的记忆'),stack(entry('text',t('Sample query','示例问题'),'',2000,true,true) + bar(save('memory_preview',t('Preview','预览')))));
}
