const form = document.querySelector('#analysis-form');
const canvas = document.querySelector('#canvas');
const ctx = canvas ? canvas.getContext('2d') : null;
const imageInput = document.querySelector('#thermal');
const corners = document.querySelector('#corners');
const result = document.querySelector('#result');
const page = document.body.dataset.page;
let image = null, points = [];

if (imageInput) imageInput.onchange = () => {
  const file = imageInput.files[0]; if (!file) return;
  image = new Image();
  image.onload = () => { ctx.drawImage(image, 0, 0, canvas.width, canvas.height); points = []; corners.value = '{}'; };
  image.src = URL.createObjectURL(file);
};
if (canvas) canvas.addEventListener('pointerup', (event) => {
  if (!image || points.length >= 4) return;
  const rect = canvas.getBoundingClientRect();
  points.push({x: (event.clientX - rect.left) / rect.width, y: (event.clientY - rect.top) / rect.height});
  ctx.drawImage(image, 0, 0, canvas.width, canvas.height);
  ctx.strokeStyle = '#f97316'; ctx.lineWidth = 3; ctx.beginPath();
  points.forEach((p, i) => { const x = p.x * canvas.width, y = p.y * canvas.height; i ? ctx.lineTo(x, y) : ctx.moveTo(x, y); ctx.arc(x, y, 5, 0, 2 * Math.PI); });
  if (points.length === 4) { ctx.closePath(); corners.value = JSON.stringify({points}); } ctx.stroke();
});

function metric(value, suffix = '') { return value == null ? '—' : `${Number(value).toFixed(2)}${suffix}`; }
function render(a, healthy = null) {
  const faults = (a.faults || []).map(f => `<tr><td>R${f.row}C${f.col}</td><td>${f.temperature.toFixed(1)} °C</td><td>${f.delta.toFixed(1)} °C</td><td class="${f.severity}">${f.severity}</td><td>${f.type}</td></tr>`).join('');
  const faulty = (a.faults || []).length > 0;
  const locations = faulty ? a.faults.map(f => `<span class="fault-chip ${f.delta > 0 ? 'hot' : 'cold'}">R${f.row}C${f.col} · ${f.type}</span>`).join('') : '';
  const j = a.jv ? `<h3>Faulty J-V</h3><span class="stat">Pmpp ${metric(a.jv.pmpp, ' W')}</span><span class="stat">Voc ${metric(a.jv.voc, ' V')}</span><span class="stat">Isc ${metric(a.jv.isc, ' A')}</span><span class="stat">FF ${metric(a.jv.ff * 100, '%')}</span>` : '<p>Faulty J-V not supplied.</p>';
  const loss = a.loss_percent == null ? 'healthy reference needed' : `${Number(a.loss_percent).toFixed(2)}%`;
  result.classList.remove('hidden');
  result.innerHTML = `<h2>Analysis result</h2><div class="status ${faulty ? 'faulty' : 'healthy'}">${faulty ? 'Panel fault detected' : 'No fault detected'}</div><p class="result-summary">${faulty ? `${a.faults.length} faulty location${a.faults.length === 1 ? '' : 's'} found.` : 'No hot or cold cell exceeded the detection threshold.'}</p>${faulty ? `<h3>Fault locations</h3><div class="fault-list">${locations}</div>` : ''}<img class="overlay" src="/api/analyses/${a.id}/image"><span class="stat">Power loss ${loss}</span>${j}<h3>Cell details</h3>${faults ? `<table><tr><th>Cell</th><th>Temp</th><th>ΔT</th><th>Severity</th><th>Type</th></tr>${faults}</table>` : '<p>No faulty cells to list.</p>'}<div id="plots"></div>`;
  if (a.curve) {
    const traces = [{x: a.curve.voltage, y: a.curve.current, name: 'Faulty I-V'}, {x: a.curve.voltage, y: a.curve.power, name: 'Faulty P-V', yaxis: 'y2'}];
    if (healthy && healthy.curve) { traces.push({x: healthy.curve.voltage, y: healthy.curve.current, name: 'Healthy I-V'}); traces.push({x: healthy.curve.voltage, y: healthy.curve.power, name: 'Healthy P-V', yaxis: 'y2'}); }
    if (window.Plotly) Plotly.newPlot('plots', traces, {margin:{t:20}, xaxis:{title:'Voltage (V)'}, yaxis:{title:'Current (A)'}, yaxis2:{title:'Power (W)', overlaying:'y', side:'right'}, responsive:true});
  }
}
if (form) form.onsubmit = async e => {
  e.preventDefault(); result.classList.remove('hidden'); result.innerHTML = '<p>Analyzing…</p>';
  const response = await fetch('/api/analyses', {method:'POST', body:new FormData(form)});
  const data = await response.json(); if (!response.ok) { result.innerHTML = `<p class="severe">${data.detail || 'Analysis failed'}</p>`; return; }
  render(data);
  window.scrollTo({top: result.offsetTop - 12, behavior: 'smooth'});
};
if (page === 'history') {
  document.querySelectorAll('.history-item').forEach(button => button.onclick = async () => render(await (await fetch(`/api/analyses/${button.dataset.id}`)).json()));
}
const historyPanel = document.querySelector('#history-panel');
if (historyPanel) historyPanel.onchange = async event => {
  const query = event.target.value ? `?panel_id=${event.target.value}` : '';
  const response = await fetch(`/api/analyses${query}`);
  const analyses = await response.json();
  document.querySelector('#history').innerHTML = analyses.map(a => `<div class="history-row"><button class="history-item" data-id="${a.id}"><span><strong>#${a.id} · ${a.panel_name || 'Unassigned'} · ${a.thermal_filename}</strong><small>${a.created_at || ''}</small></span><strong class="history-status ${a.fault_count ? 'history-faulty' : 'history-healthy'}">${a.fault_count ? 'Fault detected' : 'No fault'}</strong></button></div>`).join('') || '<p>No analyses for this panel.</p>';
  document.querySelectorAll('.history-item').forEach(button => button.onclick = async () => render(await (await fetch(`/api/analyses/${button.dataset.id}`)).json()));
};
const compareButton = document.querySelector('#compare');
if (compareButton) compareButton.onclick = async () => {
  const ids = [...document.querySelectorAll('.compare-check:checked')].map(x => x.value);
  if (ids.length !== 2) { alert('Select exactly two analyses'); return; }
  const data = await (await fetch(`/api/analyses/compare?ids=${ids.join(',')}`)).json();
  result.classList.remove('hidden');
  result.innerHTML = `<div class="result-heading"><div><p class="eyebrow">Side-by-side review</p><h2>Analysis comparison</h2></div><span class="compare-badge">2 saved analyses</span></div>${data.analyses.map(a => {
    const faults = a.faults || [];
    const cells = faults.length ? faults.map(f => `<span class="fault-chip ${f.delta > 0 ? 'hot' : 'cold'}">R${f.row}C${f.col} · ${f.type}</span>`).join('') : '<span class="muted">No faulty cells</span>';
    return `<article class="compare-card"><div class="compare-title"><h3>#${a.id} · ${a.thermal_filename || 'Thermal image'}</h3><span class="status-dot ${faults.length ? 'dot-faulty' : 'dot-healthy'}">${faults.length ? 'Fault detected' : 'No fault detected'}</span></div><img class="overlay" src="/api/analyses/${a.id}/image"><p>${faults.length} faulty location${faults.length === 1 ? '' : 's'}</p><div class="fault-list">${cells}</div><p class="compare-loss">Power loss: <strong>${a.loss_percent == null ? 'healthy reference needed' : `${Number(a.loss_percent).toFixed(2)}%`}</strong></p></article>`;
  }).join('')}<div id="plots"></div>`;
  const [a,b] = data.analyses;
  if (a.curve || b.curve) Plotly.newPlot('plots', [a,b].filter(x=>x.curve).flatMap((x,i)=>[{x:x.curve.voltage,y:x.curve.current,name:`${i?'B':'A'} I-V`},{x:x.curve.voltage,y:x.curve.power,name:`${i?'B':'A'} P-V`,yaxis:'y2'}]), {responsive:true, xaxis:{title:'Voltage (V)'}, yaxis:{title:'Current (A)'}, yaxis2:{title:'Power (W)',overlaying:'y',side:'right'}});
};
const newPanel = document.querySelector('#new-panel');
if (newPanel) newPanel.onclick = () => document.querySelector('#panel-dialog').showModal();
const panelForm = document.querySelector('#panel-form');
if (panelForm) panelForm.onsubmit = async e => { e.preventDefault(); await fetch('/api/panels', {method:'POST', body:new FormData(e.target)}); location.reload(); };
