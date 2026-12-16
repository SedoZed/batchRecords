/* Worker Python (Pyodide) — partagé par les deux vues.
 *
 * Python tourne ici, hors du fil principal, pour que input() puisse BLOQUER
 * comme dans un vrai terminal : le worker s'endort sur Atomics.wait jusqu'à
 * ce que la page dépose la réponse dans une mémoire partagée. C'est ce qui
 * exige les en-têtes COOP/COEP côté serveur.
 *
 * Un worker endormi ne reçoit plus aucun message : les fichiers déposés
 * pendant une saisie voyagent donc dans la même mémoire partagée que la
 * réponse, et sont écrits sur le disque virtuel AVANT que input() ne rende
 * la main — le script trouve le fichier au moment où il lit son nom.
 *
 * Les scripts ne sont jamais modifiés : ils sont exécutés tels quels, comme
 * avec « python3 script.py ».
 */
import { loadPyodide } from './vendor/pyodide/pyodide.mjs';

const WORKDIR = '/work';
let py, ctrl, data;
// Fichiers déposés : non listés comme « produits », sauf si le script les réécrit.
const uploadSig = {};

const post = (type, extra = {}) => postMessage({ type, ...extra });

function sigOf(name) {
    const st = py.FS.stat(`${WORKDIR}/${name}`);
    return st.mtime.valueOf() + ':' + st.size;
}

function writeFile(name, bytes) {
    py.FS.writeFile(`${WORKDIR}/${name}`, bytes);
    uploadSig[name] = sigOf(name);
    post('file-stored', { name, size: bytes.length });
}

// Format d'un envoi : [4 octets longueur en-tête][en-tête JSON][octets des fichiers]
function decodePayload(len) {
    const bytes = data.slice(0, len);                 // copie hors mémoire partagée
    const hlen = new DataView(bytes.buffer).getUint32(0, true);
    const header = JSON.parse(new TextDecoder().decode(bytes.subarray(4, 4 + hlen)));
    let off = 4 + hlen;
    for (const f of header.files || []) {
        writeFile(f.name, bytes.subarray(off, off + f.size));
        off += f.size;
    }
    return header;
}

function stdin() {
    post('stdin');
    Atomics.wait(ctrl, 0, 0);                         // ← le « vrai » blocage
    const header = decodePayload(ctrl[1]);
    Atomics.store(ctrl, 0, 0);
    if (header.interrupt) py.checkInterrupt();       // Ctrl+C → KeyboardInterrupt
    if (header.eof) return undefined;                // Ctrl+D → EOFError
    return header.line;
}

function listWork() {
    const out = {};
    for (const f of py.FS.readdir(WORKDIR)) {
        if (f === '.' || f === '..') continue;
        if (py.FS.isFile(py.FS.stat(`${WORKDIR}/${f}`).mode)) out[f] = sigOf(f);
    }
    return out;
}

async function unpack(url, dest) {
    const r = await fetch(url);
    if (!r.ok) throw new Error(`${url} : HTTP ${r.status}`);
    py.FS.mkdirTree(dest);
    py.unpackArchive(await r.arrayBuffer(), 'zip', { extractDir: dest });
}

async function init({ sab, sabData, sabInterrupt }) {
    try {
        ctrl = new Int32Array(sab);
        data = new Uint8Array(sabData);
        py = await loadPyodide({ indexURL: new URL('vendor/pyodide/', location.href).href });
        py.setInterruptBuffer(new Uint8Array(sabInterrupt));
        const dec = new TextDecoder();
        const out = { write: b => { post('out', { text: dec.decode(b, { stream: true }) }); return b.length; } };
        py.setStdout(out);
        py.setStderr(out);
        py.setStdin({ stdin, isatty: false });

        // Bibliothèques embarquées (aucun CDN) :
        //  - rapidfuzz en pur Python : scores vérifiés identiques à la version C
        //  - requests + dépendances : passe par le navigateur, donc soumis aux
        //    règles d'origine — d'où l'hébergement sur le domaine d'Omeka
        await unpack('lib/rapidfuzz.zip', '/lib/vendor');
        await unpack('lib/requests.zip', '/lib/vendor');
        py.FS.mkdirTree(WORKDIR);
        py.runPython(`
import sys, os
sys.path.insert(0, '/lib/vendor')
os.chdir('${WORKDIR}')
`);
        post('ready', { version: py.version });
    } catch (e) {
        post('fatal', { message: e.message });
    }
}

async function run({ script, source, env = {} }) {
    py.FS.writeFile(`${WORKDIR}/${script}`, source);
    const before = listWork();
    py.globals.set('__script', script);
    // Variables d'environnement du script — dont OMEKA_API_BASE, réglée dans
    // « Paramètres » : c'est ainsi que le script apprend l'adresse de l'API.
    py.globals.set('__env', py.toPy(env));
    try {
        await py.runPythonAsync(`
import runpy, sys, os, traceback
os.chdir('${WORKDIR}')
# Variables de CETTE exécution uniquement : celles d'une exécution précédente
# sont retirées, pour qu'une adresse ne survive pas à un changement de réglage.
for _k in globals().get('__env_prev', ()):
    os.environ.pop(_k, None)
os.environ.update(__env)
__env_prev = list(__env)
sys.argv = [__script]
try:
    runpy.run_path(__script, run_name='__main__')
except SystemExit:
    pass
except BaseException as e:
    # Trace identique à « python3 script.py » : on masque les cadres internes
    # (runpy, exec) qui précèdent l'entrée dans le script.
    tb = e.__traceback__
    while tb is not None and tb.tb_frame.f_code.co_filename != __script:
        tb = tb.tb_next
    traceback.print_exception(type(e), e, tb or e.__traceback__)
finally:
    sys.stdout.flush(); sys.stderr.flush()
`);
    } catch (e) {
        post('out', { text: `\n[ERREUR INTERNE] ${e.message}\n` });
    }
    // Fichiers créés ou modifiés pendant l'exécution → proposés au téléchargement
    const after = listWork(), produced = [];
    for (const [f, sig] of Object.entries(after)) {
        if (f === script || before[f] === sig || uploadSig[f] === sig) continue;
        produced.push({ name: f, bytes: py.FS.readFile(`${WORKDIR}/${f}`) });
    }
    post('done', { produced });
}

/* Lecture des en-têtes d'un CSV pour la vue simplifiée, avec les fonctions
   de détection DU SCRIPT LUI-MÊME : les colonnes proposées sont exactement
   celles que le script verra. */
async function inspect({ id, script, source, file }) {
    try {
        py.FS.writeFile(`${WORKDIR}/${script}`, source);
        py.globals.set('__script', script);
        py.globals.set('__file', file);
        const res = py.runPython(`
import importlib.util, csv, json
from pathlib import Path
_spec = importlib.util.spec_from_file_location("__inspect_mod", __script)
_m = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(_m)
_p = Path(__file)
_enc = _m.detect_encoding(_p)
_delim = _m.detect_delimiter(_p, _enc)
with open(_p, newline="", encoding=_enc) as _f:
    _headers = next(csv.reader(_f, delimiter=_delim), [])
json.dumps({"encoding": _enc, "delimiter": _delim, "headers": _headers})
`);
        post('inspect-result', { id, ...JSON.parse(res) });
    } catch (e) {
        post('inspect-result', { id, error: e.message.split('\n').filter(Boolean).pop() });
    }
}

onmessage = ({ data: msg }) => {
    if (msg.type === 'init') return init(msg);
    if (msg.type === 'file') return writeFile(msg.name, new Uint8Array(msg.bytes));
    if (msg.type === 'run') return run(msg);
    if (msg.type === 'inspect') return inspect(msg);
};
