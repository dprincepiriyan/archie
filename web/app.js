{
const $ = id => document.getElementById(id);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const usd = n => '$' + Math.round(n).toLocaleString('en-US');
const num = n => n >= 1e6 ? (n/1e6).toFixed(1)+'M' : n >= 1e3 ? (n/1e3).toFixed(n >= 1e4 ? 0 : 1)+'k' : n.toFixed(n < 10 ? 1 : 0);

const REQ = ['dau','req_per_user','peak_multiplier','read_write_ratio','p95_ms','uptime','mrr','budget_pct','mb_per_user_month','team_size','cloud'];
const FEAT = {realtime:'Realtime / live updates', files_media:'Files or media', payments:'Payments', search:'Search',
  background_jobs:'Emails / background jobs', health_data:'Health data', eu_users:'EU users', multi_region_users:'Users on several continents'};
const PRESETS = {
  prototype: {dau:200, req_per_user:50, peak_multiplier:3, mrr:0, team_size:1, uptime:'99'},
  launch: {dau:5000, req_per_user:80, peak_multiplier:4, mrr:3000, team_size:2, uptime:'99.5'},
  growing: {dau:100000, req_per_user:120, peak_multiplier:4, mrr:60000, team_size:6, uptime:'99.9'},
};
const DEFAULT = {mode:'founder',
  description:'A food delivery app for one city: customers order and pay, track the rider live on a map. Restaurants get an order dashboard; riders get a mobile app with push notifications.',
  current_stack:'', current:[], details:null, stale:false,
  requirements:{dau:20000, req_per_user:100, peak_multiplier:4, read_write_ratio:10, p95_ms:300, uptime:99.9, mrr:15000, budget_pct:10, mb_per_user_month:2, team_size:3, cloud:'aws'},
  features:{realtime:true, files_media:true, payments:true, background_jobs:true, region:'India'}};

let S;
try { S = JSON.parse(localStorage.getItem('archie')) || DEFAULT; } catch { S = DEFAULT; }
S.edited ??= []; // ids of inputs the user set, which Claude's guesses must not replace
const save = () => { try { localStorage.setItem('archie', JSON.stringify(S)); } catch {} };

$('checks').innerHTML = Object.entries(FEAT).map(([k, t]) => `<label><input type="checkbox" id="${k}"> ${t}</label>`).join('');

function fill() {
  document.body.dataset.mode = S.mode;
  document.querySelectorAll('[data-mode]').forEach(b => b.setAttribute('aria-checked', b.dataset.mode === S.mode));
  $('descLabel').textContent = S.mode === 'cto' ? 'What does your system do?' : 'What are you building?';
  $('description').value = S.description; $('current_stack').value = S.current_stack;
  REQ.forEach(k => $(k).value = S.requirements[k]);
  Object.keys(FEAT).forEach(k => $(k).checked = !!S.features[k]);
  $('region').value = S.features.region || '';
}

function read() {
  S.description = $('description').value; S.current_stack = $('current_stack').value;
  REQ.forEach(k => { const e = $(k); S.requirements[k] = e.type !== 'number' ? e.value : e.value === '' && k !== 'mrr' ? null : +e.value; }); // null is rejected; no MRR just means none yet
  Object.keys(FEAT).forEach(k => S.features[k] = $(k).checked);
  S.features.region = $('region').value;
}

async function post(path, body) {
  const r = await fetch(path, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : 'Check the numbers: one of them is empty, out of range, or should be a whole number.');
  return j;
}
const payload = () => ({mode:S.mode, description:S.description, current_stack:S.current_stack,
  requirements:S.requirements, features:S.features, current:S.current, details:S.stale ? null : S.details});

let seq = 0, base = null, growing = false; // base: the design at the user's own numbers
async function refresh() {
  const mine = ++seq;
  try {
    const {design, prompt, llm} = await post('/api/design', payload());
    if (mine !== seq) return;
    document.body.dataset.llm = llm; // shows or hides everything that needs Claude
    if (!llm && S.mode === 'cto') return setMode('founder');
    base = design;
    growing ? preview() : resetGrowth();
    renderDetails();
    $('prompt').textContent = prompt;
  } catch (e) { if (mine === seq) showError(e); }
}
const showError = e => $('warnings').innerHTML = `<li role="alert">${esc(e.message)}</li>`;

const users = n => n.toLocaleString('en-US') + ' daily users';
function label(text) { $('growthLabel').textContent = text; $('growth').setAttribute('aria-valuetext', text); }

function resetGrowth() {
  growing = false;
  const at = Math.log10(S.requirements.dau), g = $('growth');
  g.min = Math.floor(Math.min(2, at)); g.max = Math.ceil(Math.max(6, at)); g.value = at;
  label(users(S.requirements.dau)); $('growthReset').hidden = true; $('growthDiff').innerHTML = '';
  render(base);
}

let inflight = false;
// one request at a time, always ending on the latest position, so the page keeps updating during a drag
async function preview() {
  if (inflight || !base) return;
  inflight = true;
  let mine, v;
  try {
    do {
      mine = seq; v = $('growth').value;
      const r = S.requirements, dau = +(10 ** v).toPrecision(2);
      const {design} = await post('/api/design', {...payload(), requirements:{...r, dau, mrr:Math.min(1e10, r.mrr * dau / (r.dau || dau))}});
      if (growing && mine === seq) renderGrowth(design, dau);
    } while (growing && (mine !== seq || v !== $('growth').value));
  } catch (e) { if (growing) showError(e); } finally { inflight = false; }
}

function renderGrowth(d, dau) {
  const had = base.components.map(c => c.key), has = d.components.map(c => c.key);
  const chips = (cs, other, cls, sign) => cs.filter(c => !other.includes(c.key)).map(c => `<span class="chip ${cls}">${sign} ${esc(c.name)}</span>`).join('');
  label(users(dau)); $('growthReset').hidden = false;
  $('growthDiff').innerHTML = `<b>${usd(base.total_usd)} → ${usd(d.total_usd)}/month</b>`
    + (chips(d.components, had, 'add', '+') + chips(base.components, has, 'remove', '−') || '<span class="note">same components as today</span>');
  render(d, had);
}

function render(d, had) {
  const m = d.metrics;
  $('figs').innerHTML = [
    [num(m.peak_rps), 'peak requests / sec'], [num(m.peak_reads)+' / '+num(m.peak_writes), 'reads / writes per sec'],
    [num(m.storage_gb_year)+' GB', 'new data in year 1'], [usd(d.total_usd), 'estimated / month'],
    [m.budget ? usd(m.budget) : '—', 'budget / month'],
  ].map(([b, s]) => `<div><b>${esc(b)}</b><span>${esc(s)}</span></div>`).join('');
  $('warnings').innerHTML = d.warnings.map(w => `<li>${esc(w)}</li>`).join('');
  const chips = (ks, cls) => ks.map(k => `<span class="chip ${cls}">${esc(k.replace(/_/g, ' '))}</span>`).join('') || '<span class="note">none</span>';
  $('diff').innerHTML = S.current.length ? `<div><b>Add</b> <span class="chips">${chips(d.add,'add')}</span></div>
    <div><b>Keep</b> <span class="chips">${chips(d.keep,'')}</span></div><div><b>Remove</b> <span class="chips">${chips(d.remove,'remove')}</span></div>`
    : '<p class="note">Click "Read my description" to map your current stack and see what changes.</p>';

  const layers = {};
  d.components.forEach(c => (layers[c.layer] ??= []).push(c));
  $('arch').innerHTML = Object.entries(layers).map(([l, cs]) => `<div class="layer"><h3>${esc(l)}</h3><div class="boxes">${cs.map(c =>
    `<div class="box${had && !had.includes(c.key) ? ' new' : ''}"><h3>${esc(c.name)}</h3><span class="chips"><span class="chip">${esc(c.product)}</span></span><p>${esc(c.why)}</p>
     <div class="meta"><span>${esc(c.rule === 'base' ? 'always' : c.rule)}</span><span>${c.monthly_usd ? usd(c.monthly_usd) + '/mo' : 'no fixed cost'}</span></div></div>`).join('')}</div></div>`).join('');

  const paid = d.components.filter(c => c.monthly_usd >= 1).sort((a, b) => b.monthly_usd - a.monthly_usd);
  const max = Math.max(m.budget, d.total_usd, 1);
  $('costTitle').textContent = `Monthly cost: ${usd(d.total_usd)}` + (m.budget ? ` of ${usd(m.budget)} budget` : '');
  $('costs').innerHTML = paid.map(c => `<div class="row"><span>${esc(c.name)}</span><div class="bar"><i style="width:${c.monthly_usd / max * 100}%"></i></div><b>${usd(c.monthly_usd)}</b></div>`).join('')
    + `<div class="row ${m.budget && d.total_usd > m.budget ? 'over' : ''}"><strong>Total</strong><div class="bar"><i style="width:${d.total_usd / max * 100}%"></i></div><b>${usd(d.total_usd)}</b></div>`;
}

function renderDetails() {
  const x = S.details;
  if (!x) { $('details').innerHTML = '<p class="note">Archie writes the summary, data model, API and a ' + (S.mode === 'cto' ? 'migration' : 'build') + ' plan around the architecture above.</p>'; return; }
  const li = a => a.map(s => `<li>${esc(s)}</li>`).join('');
  $('details').innerHTML = (S.stale ? '<p class="stale">Your inputs changed since this plan was written. Write it again to update it.</p>' : '') + `
    <p>${esc(x.summary)}</p>
    ${x.suggestions.length ? `<h3>Archie would also change</h3><ul>${li(x.suggestions)}</ul>` : ''}
    <h3>${S.mode === 'cto' ? 'Migration plan' : 'Build plan'}</h3>
    <div class="cols">${x.phases.map(p => `<div><h3>${esc(p.name)}</h3><ul>${li(p.steps)}</ul></div>`).join('')}</div>
    <h3>Data model</h3><div class="scroll"><table><tr><th>Entity</th><th>Store</th><th>Fields</th></tr>${x.data_model.map(e => `<tr><td>${esc(e.name)}</td><td>${esc(e.store)}</td><td>${esc(e.fields)}</td></tr>`).join('')}</table></div>
    <h3>API</h3><div class="scroll"><table><tr><th>Method</th><th>Path</th><th>Purpose</th></tr>${x.api.map(a => `<tr><td>${esc(a.method)}</td><td><code>${esc(a.path)}</code></td><td>${esc(a.purpose)}</td></tr>`).join('')}</table></div>
    <h3>Risks</h3><ul>${li(x.risks)}</ul>`;
}

let timer;
function changed() {
  read(); growing = false;
  if (S.details) S.stale = true;
  save();
  clearTimeout(timer); timer = setTimeout(refresh, 150);
}

async function busy(btn, status, label, fn) {
  const old = btn.textContent; btn.disabled = true; btn.textContent = label; status.textContent = '';
  try { await fn(); } catch (e) { status.textContent = e.message; } finally { btn.disabled = false; btn.textContent = old; }
}

// clearing a box hands it back to Claude
function pin(id, on) { S.edited = S.edited.filter(k => k !== id).concat(on ? id : []); }
$('f').addEventListener('input', e => {
  if (REQ.includes(e.target.id) || e.target.id in FEAT || e.target.id === 'region') pin(e.target.id, e.target.value !== '');
  changed();
});
function setMode(mode) { S.mode = mode; S.details = null; S.stale = false; save(); fill(); refresh(); }
document.querySelectorAll('[data-mode]').forEach(b => b.addEventListener('click', () => setMode(b.dataset.mode)));
document.querySelectorAll('[data-preset]').forEach(b => b.addEventListener('click', () => {
  const p = PRESETS[b.dataset.preset];
  Object.assign(S.requirements, p); Object.keys(p).forEach(k => pin(k, true)); fill(); changed();
}));
$('growth').addEventListener('input', () => { growing = true; preview(); });
$('growthReset').addEventListener('click', () => { resetGrowth(); $('growth').focus(); });
$('analyze').addEventListener('click', () => busy($('analyze'), $('analyzeStatus'), 'Reading…', async () => {
  read();
  if (S.description.trim().length < 10) throw new Error('Describe your app in a sentence or two first.');
  const a = await post('/api/analyze', {mode:S.mode, description:S.description, current_stack:S.current_stack});
  S.edited.forEach(k => { const g = REQ.includes(k) ? 'requirements' : 'features'; a[g][k] = S[g][k]; });
  if (S.edited.length) a.assumptions.unshift('Kept the values you set, whatever the guesses below say: ' + S.edited.map(k => FEAT[k] || k.replace(/_/g, ' ')).join(', '));
  S.requirements = a.requirements; S.features = a.features; S.current = a.current;
  if (S.details) S.stale = true;
  $('assumptions').innerHTML = a.assumptions.map(s => `<li>${esc(s)}</li>`).join('');
  save(); fill(); refresh();
}));
$('plan').addEventListener('click', () => busy($('plan'), $('status'), 'Writing… (about a minute)', async () => {
  read();
  const inputs = () => JSON.stringify({...payload(), details:null}), sent = inputs(), mode = S.mode;
  const plan = await post('/api/details', JSON.parse(sent));
  if (S.mode !== mode) throw new Error('You switched mode while this plan was being written, so it was dropped. Write it again.');
  S.details = plan; S.stale = inputs() !== sent;
  save(); refresh();
}));
$('copy').addEventListener('click', async () => {
  try { await navigator.clipboard.writeText($('prompt').textContent); $('copy').textContent = 'Copied'; }
  catch { $('copy').textContent = 'Select the text to copy'; }
  setTimeout(() => $('copy').textContent = 'Copy prompt', 1800);
});

fill(); refresh();
}
