import { escape, fragment } from '../surfaces/shared.js';

export function tutorialLessons(kit, model) {
  const { t } = kit;
  const status = model.offline
    ? t('Offline demo uses fixed samples.', '离线演示返回固定样例。')
    : model.model_connected
      ? t('Sending uses the selected provider and may incur charges.', '发送会使用所选供应商，可能产生费用。')
      : t('The active model has no saved key yet. Configure it in Providers before sending.', '当前模型尚未保存密钥。发送前请在供应商页面设置。');
  const capsule = model.capsule ? '' : t('The capsule is unavailable in the current setup. Check Shortcuts for active options.', '当前设置不可用胶囊。请在快捷键页查看可用入口。');
  const sample = t('Review this sample weekly update. Flag any unclear risks.', '审阅这份示例周报，指出哪些风险还没说清楚。');
  const links = {
    appearance: t('Appearance', '外观'), draft: t('Draft & voice', '草稿与语音'),
    general: t('General', '通用'), history: t('History & Advanced', '历史与高级'), language: t('Language', '语言'),
    memory: t('Memory Center', '记忆中心'), models: t('Models', '模型'),
    privacy: t('Privacy', '隐私'), profiles: t('Prompt Profiles', '提示档案'),
    providers: t('Providers', '供应商'), shortcuts: t('Shortcuts', '快捷键'),
  };
  const binding = name => model.shortcuts[name] || t('Unavailable', '未启用');
  const cards = [
    {
      title: t('Optimize a selection', '优化选中文字'),
      sample,
      steps: [
        t('Type the sample in an unsaved document in a supported editor. Select just the sample, then choose Optimize in the capsule or use the active shortcut.', '在支持的编辑器里新建未保存文档，输入示例。只选中示例，再点胶囊里的「优化」或按当前快捷键。'),
        model.manual && t('You can also open Draft & voice, type the sample, check the selected model and choose Send & optimize yourself.', '也可打开「草稿与语音」，输入示例，核对所选模型后亲自点「发送并优化」。'),
      ],
      notes: [t('Optimize selection · ', '优化选文 · ') + binding('optimize'), status],
      links: [model.manual && 'draft', 'providers', 'shortcuts'],
      checks: [['selection', t('Receive a candidate from a selection', '选文优化成功')],
        ...(model.manual || model.completed.includes('manual') ? [['manual', t('Receive a candidate from Draft & voice', '草稿窗口优化成功')]] : [])],
    },
    {
      title: t('Optimize without a selection', '没有选区时优化'),
      sample,
      steps: [
        t('Click inside the sample without selecting anything, then choose Optimize in the capsule. Try I’ll select the text first to return to the editor without sending.', '在示例里点一下，不选中文字，再点胶囊里的「优化」。先选「让我自己选」，可以回到编辑器。'),
        t('Open Optimize again. Choose Select entire field, review the character count, then click Optimize selection to send.', '再开一次「优化」。选「全选当前输入框」，核对选中字数，再点「优化所选文字」发送。'),
      ],
      notes: [capsule, status], links: ['shortcuts'],
      checks: [['whole_field', t('Receive a candidate after Select all and confirmation', '全选并确认后获得候选')]],
    },
    {
      title: t('Continue the whole draft', '接着写整框草稿'),
      sample: t('Could you review this sample update', '你能帮我检查这份示例周报吗'),
      steps: [
        t('Choose Continue from the capsule. Check the whole field appears as the original even when some words are selected. Review the route and choose Generate continuation yourself.', '在胶囊点「接着写」。即使选了一部分，也检查预览原文是否来自整个输入框。核对发送目标，再主动点「生成续写」。'),
        t('Copy continuation copies only the new text. Confirm and append writes after the original when the editor still matches. Use a disposable editor to try it.', '「复制续写」只复制新增内容。原编辑器仍可确认时，可点「确认追加」。请在可丢弃的示例文档中练习。'),
      ],
      notes: [capsule, status], links: ['shortcuts'],
      checks: [['continuation', t('Receive a continuation for the whole field', '整框续写成功')],
        ['suffix_copy', t('Copy only the continuation', '只复制续写')],
        ['append', t('Verify the append', '追加已核实')]],
    },
    {
      title: t('Work with candidates', '比较和调整候选'),
      steps: [
        t('In expanded results, choose Compare, then select another candidate to see that version alongside the original. With one candidate, choose Open local check and run the comparison.', '在展开的结果里点「对比」，切换选中的候选来对照原文。只有一条候选时，可点「带入本地核对」并运行对比。'),
        t('In the result, open the model menu for the next single generation and pick a different model. Choose Regenerate this to rewrite just that candidate. Read any provider confirmation before sending.', '在结果里打开「本窗口 · 下次单条生成」的模型菜单，选择其他模型。点「重写此条」只改这一条。若需确认切换供应商，先阅读提示再发送。'),
      ],
      notes: [model.candidates < 2 && t('Only one candidate is configured. To try switching candidates, choose two in General.', '当前只配置一条候选。要练习切换，请在通用里选两条。'), status],
      links: ['general', 'models'],
      checks: [['selection_choice', t('Select a different candidate', '选择另一条候选')],
        ['compare', t('Compare a candidate with the original', '核对候选和原文')],
        ['result_model', t('Change the model in results', '在结果里换模型')],
        ['rewrite', t('Receive a single-candidate rewrite', '单条重写成功')]],
    },
    {
      title: t('Copy, replace, and undo', '复制、替换和撤销'),
      steps: [
        t('For any candidate, choose Copy and paste it manually where you want. For a candidate generated from a valid selection in your disposable editor, choose Replace and verify that only the selection changes.', '任何候选都可点「复制」，然后手动粘贴。对可丢弃文档里的有效选区，点「替换」并核对只改了选区。'),
        t('Use Undo from the outcome. With a fresh selection and result, double-click the candidate text itself to use the same guarded replacement. If the editor or selection changed, use Copy instead.', '在结果提示里点「撤销」。重新选文并获得候选后，双击候选正文即可执行同样的安全替换。编辑器或选区变了时，请用「复制」。'),
      ],
      notes: [t('Results from the draft window can be copied. Replacement and undo require a supported external editor.', '草稿窗口的结果可复制。替换和撤销需要支持的外部编辑器。')],
      links: [],
      checks: [['copy', t('Verify a candidate was copied', '候选复制成功')],
        ['replace', t('Verify a replacement', '写回已核实')],
        ['double_replace', t('Verify replacement by double-click', '双击写回已核实')],
        ['undo', t('Restore the original with Undo', '撤销已还原原文')]],
    },
    {
      title: t('Find your controls', '找回常用操作'),
      steps: [
        t('Close a completed result and reopen it using the active shortcut or the capsule. In a supported editor, right-click the dot, then click Settings in the quick guide. Try the registered Settings shortcut separately.', '关闭一条已完成结果，再用当前快捷键或胶囊重新打开。在支持的编辑器里右击圆点，直接点速查表里的「设置」。再单独试一次设置快捷键。'),
        t('In Appearance, select a different theme. For Liquid Glass, check the reported transparency status and try the FlowBlown transparency control.', '在外观里切换主题。选液态玻璃时，查看透明状态并试用应用内透明开关。'),
      ],
      notes: [t('Open Settings · ', '打开设置 · ') + binding('settings'),
        t('Reopen result · ', '重开结果 · ') + binding('reopen'),
        t('Show capsule · ', '展开胶囊 · ') + binding('capsule'),
        !model.dot && t('The right-click dot is unavailable in the current entry mode.', '当前入口模式没有可右击的圆点。')],
      links: ['shortcuts', 'appearance'],
      checks: [['reopen', t('Reopen a saved result', '重新打开暂存结果')],
        ['dot_action', t('Run an action from the dot’s quick guide', '从圆点速查执行一项')],
        ['shortcut', t('Open settings with its shortcut', '用快捷键打开设置')],
        ['theme', t('Switch theme', '主题已切换')],
        ['glass', t('Change the FlowBlown transparency setting', '应用内透明效果已切换')]],
    },
    {
      title: t('Refine a candidate by voice', '用语音调整候选'),
      sample: t('Make the sample clearer. Keep the original tone.', '把示例说清楚一些，保留原来的语气。'),
      steps: [
        t('Open the microphone control on a completed candidate. Start recording, read the sample and stop to see the locally transcribed text.', '在已完成候选上打开麦克风，开始录音，读出示例，然后停止，核对本机转写出的文字。'),
        t('Check the feedback and selected model. Explicitly choose Send & refine. When the new version arrives, copy it or replace the valid selection in your disposable editor.', '核对修改要求和所选模型，亲自点「发送并调整」。新版本返回后，复制候选，或在可丢弃的文档里替换有效选区。'),
      ],
      notes: [model.voice
        ? t('Requires a working microphone. Audio stays local and the chosen model only receives text when you send.', '需要可用麦克风。录音留在本机，发送后模型才收到文字。')
        : t('The optional offline voice pack is unavailable. Open Draft & voice for installation options where available.', '可选离线语音包不可用。若有「草稿与语音」入口，可在该页查看安装选项。'), status],
      links: [model.manual && 'draft'],
      checks: [['voice_transcript', t('Transcribe candidate feedback', '候选语音已转写')],
        ['voice_rewrite', t('Receive a voice-based revision', '语音调整成功')],
        ['voice_result', t('Copy or replace using that revision', '已复制或写回该版')]],
    },
    {
      title: t('Review and control memory', '查看和管理记忆'),
      steps: [
        t('Open Memory Center and read Self-portrait and Writing habits. In a test profile, correct a note using sample information, or confirm a manually chosen writing habit.', '打开记忆中心，查看「自画像」和「发言习惯」。用测试配置改正一条示例备注，或确认手动选定的表达习惯。'),
        t('If portrait learning or application is enabled, turn it off and save. Privacy shows separate controls for learning and sending. Leave permissions off if you don’t want them.', '如果画像学习或应用已开启，取消勾选并保存。隐私页有独立的学习和发送授权。无需为练习打开权限。'),
      ],
      notes: [], links: ['memory', 'privacy'],
      checks: [['portrait_correct', t('Save a portrait correction', '画像纠正已保存')],
        ['portrait_pause', t('Pause portrait learning or application', '已暂停画像学习或应用')]],
    },
    {
      title: t('Explore settings and industrial tools', '探索设置与工业辅助'),
      sample: t('Example only. 4–20 mA represents 0–200 cm. What does 12 mA represent? Do not diagnose equipment.', '仅用示例。4–20 mA 对应 0–200 cm。12 mA 对应多少？不要诊断设备。'),
      steps: [
        t('If History is on, open History & Advanced and change its outcome filter. Use the page links to find model slots, provider setup, language, profiles and privacy.', '若已开启历史，在「历史与高级」里切换结果筛选。用页面链接找到模型槽、供应商、语言、提示档案和隐私。'),
        t('In Prompt Profiles, choose Industrial assistance and use Local comparison to check a sample prompt and a revision. Look for preserved units, limits and negation. Leave equipment disconnected.', '在提示档案中选「工业工程辅助」，用「本地核对」检查示例提示词和一份改写，核对单位、限制和否定条件。练习时不连接设备。'),
      ],
      notes: [!model.history && t('History is off. You can inspect the page and leave saving off.', '历史记录已关闭，可查看页面并保持关闭。')],
      links: ['history', 'profiles', 'providers', 'models', 'language', 'privacy', 'general'],
      checks: [['history_filter', t('Change the history filter', '已筛选历史')],
        ['industrial', t('Select an industrial mode', '已切换工业模式')],
        ['local_check', t('Run the local comparison', '本地核对已完成')]],
    },
  ];
  return cards.map(card => ({
    ...card,
    links: card.links.filter(Boolean).map(page => [page, links[page]]),
    steps: card.steps.filter(Boolean),
    notes: card.notes.filter(Boolean),
  }));
}

function button(label, command, { page, css = 'ghost sm', disabled = false, attribute = '' } = {}) {
  const args = escape(JSON.stringify({ command, ...(page && { page }) }));
  return `<button type="button" class="btn ${css}" data-act="tutorial" data-args="${args}" ${attribute}${disabled ? ' disabled' : ''}>${label}</button>`;
}

export function mountTutorial(kit, root, model, title) {
  const { t } = kit;
  const lessons = tutorialLessons(kit, model);
  const { step, completed, viewed } = model;
  const lesson = lessons[step];
  const last = step === lessons.length - 1;
  const count = lesson.checks.filter(([id]) => completed.includes(id)).length;
  const track = lessons.map(({ checks }, index) => {
    const finished = checks.every(([id]) => completed.includes(id));
    return `<span class="${index === step ? 'on' : finished ? 'done' : viewed.includes(index) ? 'viewed' : ''}"><i></i></span>`;
  }).join('');
  root.querySelector('.onb').classList.add('fb-tutorial');
  root.querySelector('.onb-head button').setAttribute('aria-label', t('Close practice guide', '关闭练习中心'));
  root.querySelector('.onb-prog').replaceChildren(fragment(track));
  root.querySelector('.onb-prog').setAttribute('aria-hidden', 'true');
  root.querySelector('.onb-body').replaceChildren(fragment(`
    <section data-tutorial-step="${step}" aria-labelledby="fb-tutorial-title">
      <div class="t-caption">${title} · ${step + 1}/${lessons.length}</div>
      <h2 class="t-subtitle fb-tutorial-title" id="fb-tutorial-title" tabindex="-1">${lesson.title}</h2>
      ${lesson.sample ? `<div class="fb-tutorial-sample" tabindex="0" aria-label="${t('Practice text', '练习文字')}">${lesson.sample}</div>` : ''}
      <ol class="fb-tutorial-instructions">${lesson.steps.map(item => `<li>${item}</li>`).join('')}</ol>
      ${lesson.notes.length ? `<div class="fb-tutorial-notes t-caption">${lesson.notes.map(note => `<div>${escape(note)}</div>`).join('')}</div>` : ''}
      ${lesson.links.length ? `<div class="fb-tutorial-links">${lesson.links.map(([page, label]) =>
        button(label, 'start', { page, css: 'secondary sm', attribute: `data-tutorial-page="${page}"` })).join('')}</div>` : ''}
      <div class="fb-tutorial-checks group" aria-label="${t('Practice progress', '练习进度')}">
        <div class="t-caption">${count === lesson.checks.length ? t('Practiced', '已练习')
          : count ? t('Partially practiced', '部分已练习') : t('Viewed', '已查看')} · ${count}/${lesson.checks.length}</div>
        ${lesson.checks.map(([id, label]) => {
          const done = completed.includes(id);
          return `<div data-tutorial-check="${id}" data-complete="${done}">
            <span aria-hidden="true">${done ? kit.I('check', 's14') : '○'}</span>${label}
            <span class="t-caption">${done ? t('Done', '已完成') : t('To try', '待操作')}</span>
          </div>`;
        }).join('')}
      </div>
      <p class="t-caption fb-tutorial-return">${t('Reopen from Settings → General → Practice guide.', '练习后可从「设置 → 通用 → 练习中心」回来查看进度。')}</p>
    </section>`));
  root.querySelector('.onb-foot').replaceChildren(fragment(`
    ${button(t('Back', '上一步'), 'back', { disabled: step === 0 })}
    ${button(t('Restart', '重新开始'), 'reset')}
    <span class="grow"></span>
    ${last ? `<button type="button" class="btn ghost sm" data-act="dismiss">${t('Close', '关闭')}</button>`
      : button(count ? t('Next', '下一步') : t('Skip for now', '暂时跳过'), 'next')}
    ${button(t('Hide guide & practice', '收起引导去练习'), 'start', { css: 'primary' })}`));
  const heading = root.querySelector('#fb-tutorial-title');
  queueMicrotask(() => {
    if (heading.isConnected) heading.focus({ preventScroll: true });
  });
}
