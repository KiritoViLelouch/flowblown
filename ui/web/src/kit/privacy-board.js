export default function privacyBoard(PO) {
  const { I, t } = PO;
  const permRow = (state) => {
    const S = {
      auth: [PO.toggle(false), PO.chip(t('Authorization required', '需要授权'), 'warning'), `<button class="btn secondary sm">${I('shield')}${t('Review & authorize…', '查看并授权…')}</button>`, ''],
      pending: [PO.toggle(true), PO.chip(t('Pending verification', '等待验证'), 'cyan'), '', `<div class="req"><span class="spinner" style="width:12px;height:12px;color:var(--cyan)"></span>${t('Waiting for the first verified sync. Nothing has been learned in the cloud yet.', '等待首次验证同步，云端尚未学习任何内容。')}</div>`],
      failed: [PO.toggle(false), PO.chip(t('Validation failed', '验证失败'), 'danger'), `<button class="btn secondary sm">${I('refresh')}${t('Retry', '重试')}</button>`, `<div class="req" style="color:var(--danger)">${I('warning')}${t('The provider rejected the learning request (HTTP 403). Nothing was uploaded.', '供应商拒绝了学习请求 (HTTP 403)，未上传任何内容。')}</div>`],
      revoked: [PO.toggle(false), PO.chip(t('Revoked', '已撤销'), 'neutral'), '', `<div class="req">${I('check')}${t('Revoked today. Cloud copy deletion requested — confirmation pending from the provider.', '今天已撤销，已请求删除云端副本，等待供应商确认。')}</div>`],
    }[state];
    return `<div class="perm"><div class="lead">${I('language')}</div><div><div class="title">${t('Allow cloud semantic learning', '允许云端语义学习')}</div><div class="t-desc" style="margin-top:3px">${t('Lets a cloud service generalize preferences from your examples.', '允许云端服务从你的示例中归纳偏好。')}</div>${S[3]}${S[2] ? `<div style="margin-top:10px">${S[2]}</div>` : ''}</div><div class="side">${S[0]}${S[1]}</div></div>`;
  };

  PO.memoryPermission = permRow;
  PO.emptyMemory = () => `<div class="group"><div class="empty"><div class="art">${I('memory')}</div><div class="t-subtitle">${t('Nothing learned yet', '还没有学到任何内容')}</div><div class="t-desc" style="max-width:340px">${t('As you pick and edit candidates, preferences appear here with the edits that support them. Learning stays on this PC.', '当你选择并修改候选时，偏好会连同支持它的修改一起显示在这里。学习仅在本机进行。')}</div><div style="display:flex; gap:8px; margin-top:6px">${PO.chip(t('Local learning: on', '本地学习：开启'), 'success', 'check')}</div></div></div>`;
  PO.revokeDialog = () => `<div class="float dialog glass-fx"><h3>${I('warning')}${t('Stop keeping personal examples?', '停止保留个人示例？')}</h3><p>${t('New examples won’t be saved. Choose what happens to the 14 already on this PC.', '将不再保存新的示例。请选择如何处理本机已有的 14 条示例。')}</p>
        <div class="opts"><div class="opt on"><span class="radio on"></span><div><b>${t('Keep existing examples', '保留已有示例')}</b><div class="t-caption">${t('You can delete them later in Memory Center.', '之后可在记忆中心删除。')}</div></div></div>
        <div class="opt"><span class="radio"></span><div><b>${t('Delete all 14 examples', '删除全部 14 条示例')}</b><div class="t-caption">${t('Can’t be undone. “Send externally” also turns off.', '无法撤销，“发送到外部”也会同时关闭。')}</div></div></div></div>
        <div class="acts"><button class="btn secondary">${t('Cancel', '取消')}</button><button class="btn primary">${t('Turn off', '关闭')}</button></div></div>`;
  PO.revokeToast = () => `<div class="float toast glass-fx">${I('check')}<span>${t('Personal examples turned off · 14 kept on this PC', '已关闭个人示例 · 本机保留 14 条')}</span><button class="btn ghost sm">${I('undo')}${t('Undo', '撤销')}</button></div>`;
}
