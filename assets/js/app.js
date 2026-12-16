import { Runner } from './runner.js';
import { SCRIPTS } from './scripts.js';
import { settings, testApi, normalizeApi } from './settings.js';
import { TerminalView } from './terminal-view.js';
import { SimpleView } from './simple-view.js';

const $ = s => document.querySelector(s);
const params = new URLSearchParams(location.search);
const DEMO = settings.demo;

function status(text, kind = '') { const s = $('#status'); s.textContent = text; s.dataset.kind = kind; }

// ── Menu des outils de la suite ──────────────────────────────────────────────
const appSwitcher = $('#appSwitcher'), appDropdown = $('#appDropdown');
appSwitcher.addEventListener('click', e => {
    e.stopPropagation();
    const open = appDropdown.classList.toggle('app-dropdown--open');
    appSwitcher.setAttribute('aria-expanded', open);
});
document.addEventListener('click', () => { appDropdown.classList.remove('app-dropdown--open'); appSwitcher.setAttribute('aria-expanded', false); });

// ── Paramètres ───────────────────────────────────────────────────────────────
function applySettings() {
    const api = settings.apiBase;
    $('#linkOmeka').href = api.replace(/\/api$/, '') || '#';
    const badge = $('#apiBadge');
    badge.textContent = api ? `API : ${api.replace(/^https?:\/\//, '')}` : 'API : non réglée';
    badge.classList.toggle('custom', !settings.isDefault || DEMO);
}
applySettings();

const overlay = $('#settingsOverlay'), apiInput = $('#cfgApiBase'), testBox = $('#cfgApiTest');
function showTest(kind, message) { testBox.hidden = false; testBox.className = `test-result ${kind}`; testBox.textContent = message; }
function openSettings() {
    apiInput.value = settings.saved.apiBase || '';
    apiInput.placeholder = settings.defaults.apiBase || 'https://…/api';
    const def = settings.defaults.apiBase;
    $('#cfgApiHint').textContent = !def ? 'Aucune valeur par défaut : à renseigner.'
        : `Vide = valeur par défaut de ce déploiement : ${def}${def.startsWith('/') ? ` (soit ${location.origin}${def})` : ''}. `
          + 'Un chemin commençant par « / » est complété avec l’adresse de ce serveur.';
    $('#cfgDemoNote').hidden = !DEMO;
    testBox.hidden = true;
    overlay.hidden = false;
    apiInput.focus();
}
const closeSettings = () => { overlay.hidden = true; };
$('#btnSettings').addEventListener('click', openSettings);
$('#btnCancelSettings').addEventListener('click', closeSettings);
overlay.addEventListener('mousedown', e => { if (e.target === overlay) closeSettings(); });
document.addEventListener('keydown', e => { if (e.key === 'Escape' && !overlay.hidden) closeSettings(); });
$('#btnResetSettings').addEventListener('click', () => { apiInput.value = ''; testBox.hidden = true; apiInput.focus(); });
$('#btnTestApi').addEventListener('click', async () => {
    const url = normalizeApi(apiInput.value) || settings.defaults.apiBase || '';
    if (!url) return showTest('err', 'Aucune adresse à tester.');
    showTest('wait', `Test de ${url}…`);
    const r = await testApi(url);
    showTest(r.ok ? 'ok' : 'err', r.message);
});
$('#settingsForm').addEventListener('submit', e => {
    e.preventDefault();
    const url = normalizeApi(apiInput.value);
    if (url && !/^(https?:\/\/[^/]+|\/)/.test(url))
        return showTest('err', 'Adresse invalide : elle doit commencer par https://, http:// ou / (chemin sur ce serveur).');
    if (!settings.save({ apiBase: url }))
        return showTest('err', 'Impossible d’enregistrer : le navigateur bloque le stockage local pour cette page.');
    applySettings();
    window.__batch?.simple.resetSuggestions();   // absent si la page est inutilisable (en-têtes)
    closeSettings();
    status(`Paramètres enregistrés — API : ${settings.apiBase}`, 'ok');
});

// ── Garde-fou : sans isolation cross-origin, pas de saisie bloquante ─────────
if (!self.crossOriginIsolated) {
    $('#isolationAlert').hidden = false;
    status('Indisponible : en-têtes serveur manquants.', 'err');
    throw new Error('crossOriginIsolated = false');
}
if (DEMO) $('#demoBadge').hidden = false;

// ── Moteur ───────────────────────────────────────────────────────────────────
const runner = new Runner();
let current = SCRIPTS[0];
let view = 'simple';

const lock = on => {
    document.body.classList.toggle('running', on);
    for (const b of document.querySelectorAll('.view-tab, .script-card, #btnSettings')) b.disabled = on;
    $('#btnRun').disabled = on || !runner.ready;
    $('#btnStop').hidden = !on || view !== 'terminal';
    status(on ? `Exécution de ${current.file}…` : 'Prêt.', on ? '' : 'ok');
};
const terminal = new TerminalView({ runner, mount: $('#termMount'), onStart: () => lock(true), onEnd: () => lock(false) });
const simple = new SimpleView({ runner, mount: $('#simpleMount'), onStart: () => lock(true), onEnd: () => lock(false) });
window.__batch = { runner, terminal, simple };   // pour les tests

runner.addEventListener('ready', e => {
    status(`Prêt (Python ${e.detail.version}).`, 'ok');
    document.body.classList.remove('loading');
    $('#btnRun').disabled = false;
    $('#btnSimpleRun')?.removeAttribute('disabled');
});
runner.addEventListener('fatal', e => status(`Python n’a pas pu démarrer : ${e.detail.message}`, 'err'));
status('Chargement de Python… (plus rapide aux visites suivantes)');

// ── Dossier de travail partagé ───────────────────────────────────────────────
function workFile(name, size, note) {
    const ul = $('#workFiles');
    ul.querySelector('.empty')?.remove();
    let li = [...ul.children].find(l => l.dataset.name === name);
    if (!li) { li = document.createElement('li'); li.dataset.name = name; ul.append(li); }
    li.replaceChildren(Object.assign(document.createElement('code'), { textContent: name }),
        Object.assign(document.createElement('span'), { className: 'muted', textContent: note ?? `${(size / 1024).toFixed(1)} Ko` }));
}
runner.addEventListener('file-stored', e => workFile(e.detail.name, e.detail.size));
runner.addEventListener('done', e => {
    for (const f of e.detail.produced) {
        workFile(f.name, f.bytes.length);
        const a = Object.assign(document.createElement('a'), {
            className: 'btn btn-primary btn-sm', download: f.name, textContent: `⬇ ${f.name}`,
            href: URL.createObjectURL(new Blob([f.bytes], { type: 'text/csv' })) });
        $('#downloads').querySelector('.empty')?.remove();
        $('#downloads').prepend(a);
    }
});

async function addFiles(list) {
    const deferred = await runner.addFiles(list);
    if (deferred) for (const f of list) workFile(f.name, f.size, '(livré à la prochaine saisie)');
}
$('#fileInput').addEventListener('change', e => { addFiles([...e.target.files]); e.target.value = ''; });
const zone = $('#terminal');
zone.addEventListener('dragover', e => { e.preventDefault(); zone.classList.add('drag'); });
zone.addEventListener('dragleave', () => zone.classList.remove('drag'));
zone.addEventListener('drop', e => { e.preventDefault(); zone.classList.remove('drag'); addFiles([...e.dataTransfer.files]); });

// ── Choix du script ──────────────────────────────────────────────────────────
const cards = $('#scriptCards');
for (const s of SCRIPTS) {
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'script-card'; b.dataset.file = s.file;
    b.innerHTML = `<span class="sc-icon"></span><span class="sc-body"><strong></strong><small></small><code></code></span>`;
    b.querySelector('.sc-icon').textContent = s.icon;
    b.querySelector('strong').textContent = s.label;
    b.querySelector('small').textContent = s.summary;
    b.querySelector('code').textContent = s.file;
    b.addEventListener('click', () => selectScript(s));
    cards.append(b);
}
function selectScript(s) {
    current = s;
    for (const c of cards.children) c.classList.toggle('selected', c.dataset.file === s.file);
    $('#termScript').textContent = s.file;
    simple.setScript(s);
    if (!runner.ready) $('#btnSimpleRun')?.setAttribute('disabled', '');
    try { localStorage.setItem('batchRecords.script', s.file); } catch {}
}

// ── Vues ─────────────────────────────────────────────────────────────────────
function setView(v) {
    view = v;
    for (const t of document.querySelectorAll('.view-tab')) t.setAttribute('aria-selected', t.dataset.view === v);
    $('#viewSimple').hidden = v !== 'simple';
    $('#viewTerminal').hidden = v !== 'terminal';
    if (v === 'terminal') terminal.show();
    try { localStorage.setItem('batchRecords.view', v); } catch {}
}
for (const t of document.querySelectorAll('.view-tab')) t.addEventListener('click', () => setView(t.dataset.view));

$('#btnRun').addEventListener('click', () => terminal.run(current.file));
$('#btnStop').addEventListener('click', () => { terminal.term.write('^C\r\n'); runner.interrupt(); });

let saved = {};
try { saved = { script: localStorage.getItem('batchRecords.script'), view: localStorage.getItem('batchRecords.view') }; } catch {}
selectScript(SCRIPTS.find(s => s.file === (params.get('script') || saved.script)) || SCRIPTS[0]);
setView(params.get('vue') || saved.view || 'simple');
