/* Paramètres : valeurs par défaut (config.js) + réglage du navigateur.
 *
 * Le réglage est transmis aux scripts par la variable d'environnement
 * OMEKA_API_BASE, que les scripts lisent à la place de leur valeur écrite
 * en dur (voir l'en-tête CONFIGURATION de chaque script).
 */
import { DEFAULTS } from '../../config.js';

const KEY = 'batchRecords.settings';
const DEMO = new URLSearchParams(location.search).has('demo');

export const normalizeApi = url => url.trim().replace(/\/+$/, '');

/** Adresse complète : un chemin « /… » est complété avec l'adresse du serveur
    qui sert la page. Les scripts reçoivent toujours une adresse complète. */
export const resolveApi = url => {
    url = normalizeApi(url || '');
    return url.startsWith('/') ? location.origin + url : url;
};

function load() {
    try { return JSON.parse(localStorage.getItem(KEY)) || {}; } catch { return {}; }
}

export const settings = {
    demo: DEMO,
    get saved() { return load(); },
    get apiBase() {
        // Mode démo : la fausse API servie par serve.py, quel que soit le réglage
        if (DEMO) return `${location.origin}/demo-api`;
        return resolveApi(load().apiBase || DEFAULTS.apiBase || '');
    },
    get isDefault() { return !load().apiBase; },
    defaults: DEFAULTS,
    save(values) {
        const v = { ...load(), ...values };
        for (const k of Object.keys(v)) if (v[k] === '' || v[k] == null) delete v[k];
        try { localStorage.setItem(KEY, JSON.stringify(v)); return true; } catch { return false; }
    },
    /** Variables d'environnement à transmettre aux scripts. */
    env() { return this.apiBase ? { OMEKA_API_BASE: this.apiBase } : {}; },
};

/** Vérifie qu'une adresse répond comme une API Omeka S, depuis CETTE page.
    Retourne { ok, message }. */
export async function testApi(url) {
    url = resolveApi(url);
    let u;
    try { u = new URL(url); } catch { return { ok: false, message: 'Adresse invalide : elle doit commencer par https://, http:// ou / (chemin sur ce serveur).' }; }
    if (!/^https?:$/.test(u.protocol)) return { ok: false, message: 'Adresse invalide : elle doit commencer par https:// (ou http://).' };
    if (location.protocol === 'https:' && u.protocol === 'http:')
        return { ok: false, message: 'Une page en https ne peut pas appeler une API en http.' };
    let r;
    try {
        r = await fetch(`${url}/items?per_page=1`, { headers: { Accept: 'application/json' } });
    } catch {
        return { ok: false, message: u.origin === location.origin
            ? 'Aucune réponse : l’adresse est injoignable.'
            : `Appel bloqué ou injoignable. ${u.host} n’est pas le domaine de cette page : `
              + 'le navigateur refuse l’appel tant que le serveur Omeka ne l’autorise pas (en-têtes CORS).' };
    }
    if (!r.ok) return { ok: false, message: `Le serveur répond, mais avec une erreur HTTP ${r.status}. Vérifie le chemin (il se termine en général par /api).` };
    let data;
    try { data = await r.json(); } catch { return { ok: false, message: 'Le serveur répond, mais pas en JSON : ce n’est sans doute pas l’API Omeka S (le chemin se termine en général par /api).' }; }
    if (!Array.isArray(data)) return { ok: false, message: 'Le serveur répond en JSON, mais pas comme une API Omeka S.' };
    return { ok: true, message: `✓ L’API répond${data[0]?.['o:id'] != null ? ' et renvoie des items' : ''}.` };
}
