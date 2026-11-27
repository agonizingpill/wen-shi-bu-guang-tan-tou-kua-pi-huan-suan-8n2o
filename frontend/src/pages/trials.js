import {empty, modeOptions, plotHeader, probeOptions, status} from '../components/common.js';
import {modes, states} from '../constants.js';
import {clock, escape, minute, round} from '../utils/format.js';
import {formData, handle, inlineError} from '../utils/form.js';
import {api, notify, profile} from '../store.js';

const demoBatch = [
  [360, 372, 432], [370, 425, 494], [380, 488, 566],
  [390, 545, 632], [400, 590, 685], [410, 628, 728],
];

function batchEditor() {
  return `<fieldset class="pair-editor"><legend>封存实测批次</legend>
    <div class="pair-head" aria-hidden="true"><span>时间</span><span>探头 lx</span><span>基准 lx</span></div>
    ${demoBatch.map(([at, raw, reference], i) => `<div class="pair-row">
      <input aria-label="样本 ${i + 1} 的时间" type="time" name="minute" step="60" value="${clock(at)}" required>
      <input aria-label="样本 ${i + 1} 的探头亮度" type="number" name="raw_lux" min="0" max="100000" step="any" value="${raw}" required>
      <input aria-label="样本 ${i + 1} 的基准亮度" type="number" name="reference_lux" min="0" max="100000" step="any" value="${reference}" required>
    </div>`).join('')}</fieldset>`;
}

function batchValues(form) {
  return Array.from(form.querySelectorAll('.pair-row'), row => {
    const pair = Object.fromEntries(Array.from(row.querySelectorAll('input'), input => [input.name, input.value]));
    return {minute: minute(pair.minute), raw_lux: Number(pair.raw_lux), reference_lux: Number(pair.reference_lux)};
  });
}

function scoreboard(entries) {
  const ranked = [...entries].sort((a, b) =>
    (a.state === 'passed' ? 0 : 1) - (b.state === 'passed' ? 0 : 1) || (a.mae_lux ?? 1e9) - (b.mae_lux ?? 1e9));
  return `<div class="scroll-table"><table><caption>评比结果 · ${entries.length} 版</caption>
    <thead><tr><th>名次</th><th>版本</th><th>报名人</th><th>MAE lx</th><th>结果</th></tr></thead>
    <tbody>${ranked.map((entry, i) => `<tr>
      <td>${entry.state === 'passed' ? i + 1 : '—'}</td><td>${escape(entry.version)}</td>
      <td>${escape(entry.enrolled_by)}</td>
      <td>${entry.mae_lux == null ? '—' : `<strong>${round(entry.mae_lux)}</strong>`}</td>
      <td>${status(entry.state)}</td></tr>`).join('')}</tbody></table></div>`;
}

function roster(entries) {
  return `<div class="scroll-table"><table><caption>报名名单 · ${entries.length} 版</caption>
    <thead><tr><th>版本</th><th>报名人</th><th>评分</th></tr></thead>
    <tbody>${entries.map(entry => `<tr><td>${escape(entry.version)}</td>
      <td>${escape(entry.enrolled_by)}</td><td>${status(entry.state)}</td></tr>`).join('')}</tbody></table></div>`;
}

function batchTable(points) {
  return `<div class="scroll-table"><table><caption>揭封的封存实测 · ${points.length} 点</caption>
    <thead><tr><th>时间</th><th>探头 lx</th><th>基准 lx</th></tr></thead>
    <tbody>${points.map(p => `<tr><td>${clock(p.minute)}</td><td>${round(p.raw_lux)}</td>
      <td><strong>${round(p.reference_lux)}</strong></td></tr>`).join('')}</tbody></table></div>`;
}

function renderTrial(trial, probes, role, eligible) {
  if (!trial) return empty('还没有封存批次。班长登记批次后，采样岗可在揭封前报名。');
  const published = trial.state === 'published';
  const probe = probes.find(p => p.id === trial.probe_id);
  return `<article class="calibration-sheet" data-trial="${trial.id}">
    <header><div><p class="label">${escape(probe?.code || '—')} · ${escape(modes[trial.mode])}</p>
    <h2>${escape(trial.title)}</h2></div>${status(trial.state)}</header>
    <dl class="release-overview"><div><dt>封存实测</dt><dd>${trial.point_count} 点</dd></div>
      <div><dt>报名版本</dt><dd>${trial.entry_count} 版</dd></div>
      <div><dt>登记人</dt><dd>${escape(trial.created_by)}</dd></div>
      ${trial.unsealed_by ? `<div><dt>揭封人</dt><dd>${escape(trial.unsealed_by)}</dd></div>` : ''}</dl>
    ${published ? `${scoreboard(trial.entries)}${batchTable(trial.points)}` : roster(trial.entries)}
    ${trial.state === 'sealing' ? `<p>基准读数封存中，揭封前查不到；封存实测不进训练。</p>` : ''}
    ${trial.state === 'scoring' ? `<p>已揭封，后台按原名单与原实测评分中，全部评完后一起公布。请稍后刷新。</p>` : ''}
    ${trial.state === 'sealing' && role === 'technician' ? (eligible.length ? `<form id="enroll-form">
      <label>报名版本<select name="calibration_id">${eligible.map(v =>
        `<option value="${v.id}">${escape(v.version)} · ${escape(states[v.state] || v.state)}</option>`).join('')}</select></label>
      <button type="submit">报名参评</button>${inlineError}</form>`
      : '<p>该探头此档位暂无可报名的已拟合版本。</p>') : ''}
    ${trial.state === 'sealing' && role === 'supervisor' ? `<form id="unseal-form">
      <p>揭封后名单冻结为当前 ${trial.entry_count} 版，按整批 ${trial.point_count} 点实测算 MAE，有一点超出量程即判该版未通过。</p>
      <button type="submit" ${trial.entry_count ? '' : 'disabled'}>揭封并开始评分</button>${inlineError}</form>` : ''}
  </article>`;
}

export async function showTrials(root, context) {
  const [probes, trials] = await Promise.all([api().probes(), api().trials()]);
  const role = profile().role;
  const summary = trials.find(row => row.id === Number(context.query.get('trial'))) || trials[0];
  const trial = summary ? await api().trial(summary.id) : null;
  let eligible = [];
  if (trial && trial.state === 'sealing' && role === 'technician') {
    const enrolled = new Set(trial.entries.map(entry => entry.calibration_id));
    eligible = (await api().versions(trial.probe_id)).filter(v =>
      v.mode === trial.mode && ['ready', 'active', 'retired'].includes(v.state) && !enrolled.has(v.id));
  }
  root.innerHTML = `${plotHeader('封存实测', '盲测评比', '同探头同档的版本共用一批封存实测。揭封前报名且查不到基准读数，评完一起公布。')}
    <div class="calibration-desk">
      <section class="version-rail" aria-label="封存批次档案">
      <button type="button" class="secondary" id="refresh-trials">刷新批次</button>
      ${trials.map(row => `<a class="version-tab ${trial && row.id === trial.id ? 'selected' : ''}" href="#trials?trial=${row.id}">
       <strong>${escape(row.title)}</strong>${status(row.state)}
       <small>${escape(probes.find(p => p.id === row.probe_id)?.code || '—')} · ${escape(modes[row.mode])} · ${row.entry_count} 版</small></a>`).join('')}
      </section>
      <section>${renderTrial(trial, probes, role, eligible)}</section>
      ${role === 'supervisor' && probes.length ? `<aside class="paper-form"><h2>登记封存批次</h2>
        <form id="seal-form">
          <label>批次题名<input name="title" required minlength="2" maxlength="60" placeholder="11-27 早班封存批"></label>
          <label>探头<select name="probe_id">${probeOptions(probes)}</select></label>
          <label>亮暗档<select name="mode">${modeOptions()}</select></label>
          ${batchEditor()}
          <button type="submit">封存并开放报名</button>${inlineError}</form></aside>`
        : `<aside class="margin-note"><h2>盲测规则</h2><p>报名只在揭封前开放，揭封那一刻已报上的版本才进名单。封存实测不进训练；各版按整批实测算平均绝对误差，有一点超出量程即判未通过；出分中断后沿用原名单恢复，全部评完一起公布。</p></aside>`}
    </div>`;
  root.querySelector('#refresh-trials').addEventListener('click', context.refresh);
  handle(root.querySelector('#seal-form'), async form => {
    const data = formData(form, ['probe_id']);
    delete data.minute;
    delete data.raw_lux;
    delete data.reference_lux;
    data.points = batchValues(form);
    const row = await api().seal(data);
    notify(`已封存 ${row.title}，报名开放至揭封。`);
    location.hash = `trials?trial=${row.id}`;
  });
  handle(root.querySelector('#enroll-form'), async form => {
    const row = await api().enroll(trial.id, Number(formData(form).calibration_id));
    notify(`已报名，当前名单 ${row.entry_count} 版。`);
    context.refresh();
  });
  handle(root.querySelector('#unseal-form'), async () => {
    const row = await api().unseal(trial.id);
    notify(`已揭封，${row.entry_count} 版进入评分。`);
    context.refresh();
  });
}
