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
      summary: t('Choose exactly what to send and see the returned candidate.', '选定发送范围，再查看模型返回的候选。'),
      icon: 'caret',
      sample,
      steps: [
        t('Type the sample in an unsaved document in a supported editor. Select just the sample, then choose Optimize in the capsule or use the active shortcut.', '在支持的编辑器里新建未保存文档，输入示例。只选中示例，再点胶囊里的「优化」或按当前快捷键。'),
        model.manual && t('You can also open Draft & voice, type the sample, check the selected model and choose Send & optimize yourself.', '也可打开「草稿与语音」，输入示例，核对所选模型后亲自点「发送并优化」。'),
      ],
      notes: [t('Optimize selection · ', '优化选文 · ') + binding('optimize'), status,
        !model.manual && t('Draft & voice is unavailable in the current view. You can try it from ordinary Settings.', '当前界面无法打开「草稿与语音」，可回到普通设置后练习。')],
      links: [model.manual && 'draft', 'providers', 'shortcuts'],
      checks: [['selection', t('Receive a candidate from a selection', '选文优化成功')],
        ['manual', t('Receive a candidate from Draft & voice', '草稿窗口优化成功')]],
    },
    {
      title: t('Optimize without a selection', '没有选区时优化'),
      summary: t('Review what a whole-field request will send and confirm it.', '核对整框选文和字数，再决定是否发送。'),
      icon: 'general',
      sample,
      steps: [
        t('Click inside the sample without selecting anything, then choose Optimize in the capsule. Try “I’ll select the text” to return to the editor without sending.', '在示例里点一下，不选中文字，再点胶囊里的「优化」。先选「让我自己选」，可以回到编辑器。'),
        t('Open Optimize again. Choose Select entire field, review the character count, then click Optimize selection to send.', '再开一次「优化」。选「全选当前输入框」，核对选中字数，再点「优化所选文字」发送。'),
      ],
      notes: [capsule, status], links: ['shortcuts'],
      checks: [['whole_field', t('Receive a candidate after Select all and confirmation', '全选并确认后获得候选')]],
    },
    {
      title: t('Continue the whole draft', '接着写整框草稿'),
      summary: t('Check the prefilled draft and append only the continuation.', '核对预填的整框草稿，只追加新增内容。'),
      icon: 'pen',
      sample: t('Could you review this sample update', '你能帮我检查这份示例周报吗'),
      steps: [
        t('Choose Continue from the capsule. Check the whole field appears as the original even when some words are selected. Review the route and choose Generate continuation yourself.', '在胶囊点「接着写」。即使选了一部分，也检查预览原文是否来自整个输入框。核对发送目标，再主动点「生成续写」。'),
        t('Copy continuation copies only the new text. Confirm and append writes after the original when the editor still matches. Use a disposable editor to try it.', '「复制续写」只复制新增内容。原编辑器仍可确认时，可点「确认追加」。请在可丢弃的示例文档中练习。'),
      ],
      notes: [capsule, status], links: ['shortcuts'],
      checks: [['continuation_prefill', t('Open a continuation with its original prefilled', '续写已预填整框原文')],
        ['continuation', t('Receive a continuation for the whole field', '整框续写成功')],
        ['suffix_copy', t('Copy only the continuation', '只复制续写')],
        ['append', t('Verify the append', '追加已核实')]],
    },
    {
      title: t('Work with candidates', '比较和调整候选'),
      summary: t('Choose, compare and regenerate one candidate with the next model.', '选择、对比候选，为下次单条重写换模型。'),
      icon: 'layers',
      steps: [
        t('In expanded results, choose Compare, then select another candidate to see that version alongside the original. With one candidate, choose Open local check and run the comparison.', '在展开的结果里点「对比」，切换选中的候选来对照原文。只有一条候选时，可点「带入本地核对」并运行对比。'),
        t('In the result, open “Model for single generations in this window” and pick a different model. Choose “Regenerate this” to rewrite just that candidate. Read any provider confirmation before sending.', '在结果里打开「本窗口 · 下次单条生成」的模型菜单，选择其他模型。点「重写此条」只改这一条。若需确认切换供应商，先阅读提示再发送。'),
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
      summary: t('Write into a valid selection or keep a candidate to copy later.', '在有效选区写回，遇到失效时保留候选供复制。'),
      icon: 'replace',
      steps: [
        t('For any candidate, choose Copy and paste it manually where you want. For a candidate generated from a valid selection in your disposable editor, choose Replace and verify that only the selection changes.', '任何候选都可点「复制」，然后手动粘贴。对可丢弃文档里的有效选区，点「替换」并核对只改了选区。'),
        t('Use Undo from the outcome. With a fresh selection and result, double-click the candidate text itself to use the same guarded replacement.', '在结果提示里点「撤销」。重新选文并获得候选后，双击候选正文即可执行同样的安全替换。'),
        t('In a disposable editor, change the original selection before attempting Replace. If FlowBlown refuses the write, use Copy on the retained candidate. If the result was closed, reopen it from the capsule or the shortcut in the next lesson.', '在可丢弃文档里先改变原选区，再试「替换」。若 FlowBlown 拒绝写回，可在保留的候选上点「复制」。结果若已关闭，可用下一课介绍的胶囊或快捷键重开。'),
      ],
      notes: [t('Results from the draft window can be copied. Replacement and undo require a supported external editor.', '草稿窗口的结果可复制。替换和撤销需要支持的外部编辑器。')],
      links: [],
      checks: [['copy', t('Verify a candidate was copied', '候选复制成功')],
        ['replace', t('Verify a replacement', '写回已核实')],
        ['replace_button', t('Verify a replacement using the Replace button', '用替换按钮写回已核实')],
        ['double_replace', t('Verify replacement by double-click', '双击写回已核实')],
        ['copy_fallback', t('Copy explicitly after a refused write', '拒绝写回后已手动复制')],
        ['undo', t('Restore the original with Undo', '撤销已还原原文')]],
    },
    {
      title: t('Find your controls', '找回常用操作'),
      summary: t('Use the dot guide and active shortcuts, then check appearance.', '操作圆点速查和实际快捷键，检查外观回退。'),
      icon: 'keyboard',
      steps: [
        t('In a supported editor, right-click the dot to open the shortcut guide. Try “Expand capsule” and “Open Settings” first. Open the guide again each time. Try the registered Settings shortcut separately.', '在支持的编辑器里右击圆点打开「快捷键速查」。先试「展开胶囊」和「打开设置」，每次使用前重新打开速查。再单独试一次设置快捷键。'),
        t('Select synthetic text before using “Optimize selection.” That action can send the selection to your active model. Close a completed result and use “Reopen result” in the guide. It is available when FlowBlown has kept a result.', '选中合成文字后再点「优化选中文本」，这会把选文发送给当前模型。关闭一条已完成的结果，再从速查点「重开上次结果」。暂存了结果才可重开。'),
        t('In Appearance, select another theme. For Liquid Glass, read the reported reason if transparency falls back to a solid background. Try “Transparency in FlowBlown.”', '在「外观」切换主题。选「液态玻璃」时，若回退为不透明底色，查看界面说明的原因，再试「FlowBlown 应用内透明」。'),
        t('Save your work, close the tutorial, and leave “Quit FlowBlown” until last. Click that row for a normal exit. Restart FlowBlown to check progress.', '保存工作并关闭教程，最后再试「退出 FlowBlown」。点击速查里的该行可正常退出，重新启动后可查看进度。'),
      ],
      notes: [t('Open Settings · ', '打开设置 · ') + binding('settings'),
        t('Reopen result · ', '重开结果 · ') + binding('reopen'),
        t('Show capsule · ', '展开胶囊 · ') + binding('capsule'),
        !model.dot && t('The right-click dot is unavailable in the current entry mode.', '当前入口模式没有可右击的圆点。'), status],
      links: ['shortcuts', 'appearance'],
      checks: [['reopen', t('Reopen a saved result', '重新打开暂存结果')],
        ['dot_action', t('Run an action from the dot’s quick guide', '从圆点速查执行一项')],
        ['dot_capsule', t('Expand the capsule from the guide', '从速查展开胶囊')],
        ['dot_settings', t('Open Settings from the guide', '从速查打开设置')],
        ['dot_optimize', t('Open Optimize from the guide', '从速查打开优化')],
        ['dot_reopen', t('Reopen a result from the guide', '从速查重开结果')],
        ['dot_quit', t('Exit normally from the guide', '从速查正常退出')],
        ['shortcut', t('Open settings with its shortcut', '用快捷键打开设置')],
        ['theme', t('Switch theme', '主题已切换')],
        ['glass', t('Change the FlowBlown transparency setting', '应用内透明效果已切换')]],
    },
    {
      title: t('Refine a candidate by voice', '用语音调整候选'),
      summary: t('Transcribe locally and decide whether to send feedback to the model.', '先在本机转写，再决定是否把反馈发送给模型。'),
      icon: 'mic',
      sample: t('Make the sample clearer. Keep the original tone.', '把示例说清楚一些，保留原来的语气。'),
      steps: [
        t('Open “Voice supplement” on a completed candidate. Start recording, read the sample and stop to see the locally transcribed text.', '在已完成候选上打开「语音补充」。主动开始录音，念出示例再停止，核对本机转写出的文字。'),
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
      summary: t('Correct a portrait and control portrait learning and application.', '纠正画像，分别控制画像学习与应用。'),
      icon: 'memory',
      steps: [
        t('Open “Memory Center” and read “Self-portrait” and “Writing habits.” In a test profile, edit a sample note, or use “Set or correct a style” and “Review and confirm.”', '打开「记忆中心」，查看「自画像」和「发言习惯」。在测试配置里编辑一条示例备注，或通过「手动设置或纠正风格」点击「查看并确认」。'),
        t('If portrait learning or application is enabled, uncheck it under “Portrait permissions” and choose “Save choices.” Leave permissions off if you prefer. The Privacy page has separate controls for learning and sending.', '如果画像学习或应用已开启，可在「画像权限」取消勾选，再点「保存选择」。可以保持关闭。隐私页也有单独的学习和发送控制。'),
      ],
      notes: [], links: ['memory', 'privacy'],
      checks: [['portrait_correct', t('Save a portrait correction', '画像纠正已保存')],
        ['portrait_pause', t('Pause portrait learning or application', '已暂停画像学习或应用')]],
    },
    {
      title: t('Explore settings and industrial tools', '探索设置与工业辅助'),
      summary: t('Find saved outcomes and compare facts and units locally.', '筛选历史结果，在本机核对工业样例的事实和单位。'),
      icon: 'briefcase',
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
    {
      title: t('Append speech to the original selection', '把语音追加到原选区'),
      summary: t('Preview a transcript, confirm a local append and undo it.', '预览本机转写，确认原位追加，再练习撤销。'),
      icon: 'mic',
      sample: t('Please also flag any unclear dates.', '也请指出日期不清楚的地方。'),
      steps: [
        t('In a disposable editor, optimize a selection and open “Voice supplement” on the ready candidate while the original selection is still valid. Start and stop recording yourself, then check the highlighted addition.', '在可丢弃文档里优化一段选文。保留原选区，在已完成候选上打开「语音补充」，自行开始和停止录音，检查高亮的新增文字。'),
        t('Choose “Confirm append” to add the transcript after the original selection. Click “Undo” in the outcome to restore the original. If the origin cannot be verified, choose “Copy transcript.”', '点「确认追加」把转写接在原选区末尾，再点结果提示里的「撤销」恢复原文。若原选区无法核验，可点「复制转写」。'),
        t('“Send & refine” is a separate route. It sends the transcript to the chosen model as feedback and requests a new candidate.', '「发送并调整」会把转写作为反馈发送给所选模型，生成新候选。'),
      ],
      notes: [model.voice ? t('Requires an available microphone. Recording and appending use local audio transcription.', '需要可用麦克风。录音转写和确认追加在本机完成。')
        : t('Requires the optional offline voice pack and a microphone. You can skip this exercise.', '需要可选离线语音包和麦克风，可以跳过本节练习。'), status],
      links: [model.manual && 'draft', 'shortcuts'],
      checks: [['voice_append', t('Confirm a verified direct append', '语音原位追加已核实')],
        ['voice_append_undo', t('Undo that direct append', '已撤销这次语音追加')]],
    },
    {
      title: t('Import ChatGPT or Claude impressions', '导入 ChatGPT 或 Claude 印象'),
      summary: t('Review an impression locally, then correct, pause or forget it.', '在本机审核印象，再试纠正、暂停或忘记。'),
      icon: 'profiles',
      sample: t('Writing style: Uses short summaries for sample reviews.', '表达习惯：审阅示例时常先写简短摘要。'),
      steps: [
        t('In Memory Center, open “Import impressions from ChatGPT / Claude.” For practice, choose a source and type the synthetic answer above into the answer box, then choose “Preview impressions.” There is no need to ask a provider for this exercise.', '在「记忆中心」点「从 ChatGPT / Claude 导入印象」。练习时选一个来源，在回复框输入上方合成示例，再点「预览印象」。本节练习无需访问供应商。'),
        t('Review, edit or remove observations. Choose “Save selected to this PC” and confirm. On the saved item, try “Edit impression,” “Pause,” or “Forget” in the test profile.', '审核、编辑或移除印象，再点「将所选保存到本机」并确认。在测试配置里对保存的项目试用「编辑印象」「暂停」或「忘记」。'),
        t('When using real impressions, ask in your own ChatGPT or Claude, remove private details and paste only what you choose to review. Check the current scenario and project. Using a preset writing style in requests requires separate approval.', '实际使用时，请自行在 ChatGPT 或 Claude 提问，去除私人信息后只粘贴要审核的部分。留意当前场景和项目。允许请求使用预设风格仍需另行授权。'),
      ],
      notes: [], links: ['memory', 'privacy'],
      checks: [['impression_import', t('Confirm saving an impression to this PC', '印象已确认保存在本机')],
        ['impression_control', t('Manage a saved impression', '已管理保存的印象')]],
    },
  ];
  return cards.map(card => ({
    ...card,
    links: card.links.filter(Boolean).map(page => [page, links[page]]),
    steps: card.steps.filter(Boolean),
    notes: card.notes.filter(Boolean),
  }));
}

function intentAttrs(command, args = {}) {
  return `data-act="tutorial" data-tutorial-command="${command}" data-args="${escape(JSON.stringify({ command, ...args }))}"`;
}

function button(label, command, { page, css = 'ghost sm', disabled = false } = {}) {
  return `<button type="button" class="btn ${css}" ${intentAttrs(command, page ? { page } : {})}
    ${page ? `data-tutorial-page="${page}"` : ''}${disabled ? ' disabled' : ''}>${label}</button>`;
}

function progress(kit, lesson, model, index) {
  const { t } = kit;
  const done = lesson.checks.filter(([id]) => model.completed.includes(id)).length;
  const total = lesson.checks.length;
  const read = model.viewed.includes(index);
  return {
    state: done === total ? 'practiced' : done ? 'started' : read ? 'read' : 'unread',
    label: done === total ? t('Practiced', '已练习') : done ? t('Practice started', '已练习部分操作')
      : read ? t('Read', '已查看') : t('Unread', '未查看'),
    actions: t(`${done}/${total} actions complete`, `${done}/${total} 项操作已完成`),
  };
}

export function tutorialDirectory(kit, model, lessons) {
  const { t, I } = kit;
  return `<section data-tutorial-directory aria-labelledby="fb-tutorial-title">
    <h1 class="t-title fb-tutorial-title" id="fb-tutorial-title" tabindex="-1">${t('Tutorials', '功能教程')}</h1>
    <p class="t-desc fb-tutorial-intro">${t(
      'Pick any topic. Use synthetic text to practice. Only actions FlowBlown verifies count as practice.',
      '任选一个主题，用合成文字练习。只有 FlowBlown 核实的操作才计入练习进度。')}</p>
    <p class="t-caption fb-tutorial-disclosure">${I('info', 's14')}<span>${t(
      'You choose when to send to a provider, use a microphone, or change permissions. Sending may incur charges. Every exercise can be skipped.',
      '模型发送、麦克风录音和修改权限都由你主动操作。发送可能产生费用，每项练习都可跳过。')}</span></p>
    <div class="fb-tutorial-directory">
      ${lessons.map((lesson, index) => {
        const info = progress(kit, lesson, model, index);
        return `<button type="button" class="fb-tutorial-topic" ${intentAttrs('select', { lesson: index })}
          data-tutorial-topic="${index}" data-tutorial-state="${info.state}">
          <span class="fb-tutorial-topic-icon" aria-hidden="true">${I(lesson.icon, 's16')}</span>
          <span class="fb-tutorial-topic-main">
            <strong>${lesson.title}</strong><span class="t-desc">${lesson.summary}</span>
            <span class="fb-tutorial-status t-caption">${info.label} · ${info.actions}</span>
          </span>
          <span class="fb-tutorial-arrow" aria-hidden="true">${I('chevron-right', 's14')}</span>
        </button>`;
      }).join('')}
    </div>
  </section>`;
}

function lessonBody(kit, model, lesson) {
  const { t } = kit;
  const { step, completed } = model;
  const info = progress(kit, lesson, model, step);
  return `<section data-tutorial-step="${step}" aria-labelledby="fb-tutorial-title">
      <h1 class="t-title fb-tutorial-title" id="fb-tutorial-title" tabindex="-1">${lesson.title}</h1>
      <p class="t-desc fb-tutorial-intro">${lesson.summary}</p>
      ${lesson.notes.length ? `<div class="fb-tutorial-notes t-caption">${lesson.notes.map(note => `<div>${escape(note)}</div>`).join('')}</div>` : ''}
      ${lesson.sample ? `<div class="fb-tutorial-sample" tabindex="0" aria-label="${t('Synthetic practice text', '合成练习文字')}">${escape(lesson.sample)}</div>` : ''}
      <ol class="fb-tutorial-instructions">${lesson.steps.map(item => `<li>${item}</li>`).join('')}</ol>
      ${lesson.links.length ? `<div class="fb-tutorial-links">${lesson.links.map(([page, label]) =>
        button(label, 'start', { page, css: 'secondary sm' })).join('')}</div>` : ''}
      <div class="fb-tutorial-checks group" aria-label="${t('Practice progress', '练习进度')}">
        <div class="t-caption">${info.label} · ${info.actions}</div>
        ${lesson.checks.map(([id, label]) => {
          const done = completed.includes(id);
          return `<div data-tutorial-check="${id}" data-complete="${done}">
            <span aria-hidden="true">${done ? kit.I('check', 's14') : '○'}</span><span>${label}</span>
            <span class="t-caption">${done ? t('Done', '已完成') : t('To try', '待操作')}</span>
          </div>`;
        }).join('')}
      </div>
      <p class="t-caption fb-tutorial-return">${t('Return to the guide from Settings → Tutorials.', '练习后可从「设置 → 功能教程」回来查看进度。')}</p>
    </section>`;
}

export function mountTutorial(kit, root, model) {
  const { t } = kit;
  const lessons = tutorialLessons(kit, model);
  const { directory, step, viewed } = model;
  root.querySelector('.onb').classList.add('fb-tutorial');
  root.querySelector('.onb-head button').setAttribute('aria-label', t('Close tutorials', '关闭功能教程'));
  root.querySelector('.onb-prog').remove();
  const body = root.querySelector('.onb-body');
  body.replaceChildren(fragment(directory ? tutorialDirectory(kit, model, lessons) : lessonBody(kit, model, lessons[step])));
  const last = step === lessons.length - 1;
  root.querySelector('.onb-foot').replaceChildren(fragment(directory ? `
    ${viewed.length ? button(t('Replay from the start', '从头再看'), 'replay') : ''}
    ${viewed.length || model.completed.length ? button(t('Reset progress', '重置进度'), 'reset') : ''}
    <span class="grow"></span>
    ${button(t('Exit tutorials', '退出教程'), 'exit', { css: 'secondary sm' })}
  ` : `
    ${button(t('All topics', '返回目录'), 'directory')}
    ${button(t('Previous', '上一课'), 'back', { disabled: step === 0 })}
    ${button(t('Next', '下一课'), 'next', { disabled: last })}
    ${button(t('Skip practice', '跳过练习'), 'skip')}
    <span class="grow"></span>
    ${button(t('Start practice', '开始练习'), 'start', { css: 'primary sm' })}
  `));
  const heading = root.querySelector('#fb-tutorial-title');
  queueMicrotask(() => {
    if (heading.isConnected) heading.focus({ preventScroll: true });
  });
}
