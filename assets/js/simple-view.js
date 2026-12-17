/* Vue simplifiée : un formulaire qui répond, dans l'ordre, aux questions du
 * MÊME script que la vue terminal. Aucune logique de traitement ici : le
 * formulaire ne fait que fournir les réponses, et chaque réponse n'est donnée
 * qu'après avoir vérifié que le script pose bien la question attendue.
 */
import { settings } from './settings.js';

const el = (tag, attrs = {}, ...children) => {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
        if (k === 'class') n.className = v;
        else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
        else if (v !== undefined && v !== null && v !== false) n.setAttribute(k, v === true ? '' : v);
    }
    for (const c of children.flat()) if (c != null) n.append(c);
    return n;
};
const colLetter = i => { let s = '', n = i + 1; while (n > 0) { const r = (n - 1) % 26; s = String.fromCharCode(65 + r) + s; n = Math.floor((n - 1) / 26); } return s; };
const delimName = d => ({ ';': 'point-virgule', ',': 'virgule', '\t': 'tabulation' }[d] || JSON.stringify(d));

export class SimpleView {
    constructor({ runner, mount, onStart, onEnd }) {
        this.runner = runner;
        this.mount = mount;
        this.onStart = onStart;
        this.onEnd = onEnd;
        this.active = false;
        this.suggestions = {};

        runner.addEventListener('out', e => this.active && this.#feed(e.detail.text));
        runner.addEventListener('stdin', () => this.active && this.#onStdin());
        runner.addEventListener('done', e => this.active && this.#onDone(e.detail.produced));
    }

    /* ── Formulaire pas à pas ────────────────────────────────────────────
     * Une question ouverte à la fois ; les étapes faites restent visibles,
     * repliées en une ligne avec « Modifier ». Les réponses ne partent au
     * script qu'au lancement : on peut donc revenir sur n'importe quelle étape.
     */

    setScript(spec) {
        this.spec = spec;
        this.values = {};
        this.visited = new Set();     // étapes déjà validées au moins une fois
        this.current = 0;
        this.autoStart = true;        // 1er parcours : la dernière étape lance
        this.mount.replaceChildren();
        if (!spec.steps) {
            this.mount.append(el('div', { class: 'card notice' },
                'Ce script n’a pas encore de formulaire : utilise la vue terminal.'));
            return;
        }
        this.order = spec.steps.filter(st => st.type !== 'confirm');
        this.fields = {};
        this.form = el('form', { class: 'card form stepper', novalidate: true, onsubmit: e => e.preventDefault() });
        this.form.append(el('div', { class: 'stepper-progress' },
            this.progressLabel = el('span', { class: 'form-hint' }),
            this.progressTrack = el('div', { class: 'steps-track' },
                this.order.map(() => el('span')))));
        this.order.forEach((step, i) => this.form.append(this.#step(step, i)));
        this.launchBar = el('div', { class: 'launch-bar' },
            el('span', { class: 'form-hint' }, 'Toutes les étapes sont remplies.'),
            el('button', { class: 'btn btn-primary', type: 'button', id: 'btnSimpleRun',
                           onclick: () => this.#start() }, '▶ Lancer le traitement'));
        this.form.append(this.launchBar);
        this.result = el('div', { class: 'result' });
        this.mount.append(this.form, this.result);
        this.#refresh();
        this.#render();
    }

    #step(step, i) {
        const box = el('section', { class: 'step', 'data-name': step.name });
        const head = el('div', { class: 'step-head' },
            el('span', { class: 'step-num' }, String(i + 1)),
            el('span', { class: 'step-title' }, step.label),
            el('span', { class: 'step-value' }),
            el('button', { class: 'step-edit', type: 'button', onclick: () => this.#goto(i) }, 'Modifier'));
        const field = this.#field(step, i);
        const nav = el('div', { class: 'step-nav' },
            i > 0 ? el('button', { class: 'btn btn-outline btn-sm', type: 'button', onclick: () => this.#goto(i - 1) }, '← Précédent') : el('span'),
            el('button', { class: 'btn btn-primary btn-next', type: 'button', onclick: () => this.#next(i) }, 'Suivant →'));
        // Entrée = Suivant, dans les champs texte
        field.addEventListener('keydown', e => {
            if (e.key === 'Enter' && e.target.tagName === 'INPUT' && ['text', 'date', 'time'].includes(e.target.type)) { e.preventDefault(); this.#next(i); }
        });
        box.append(head, el('div', { class: 'step-body' }, field, nav));
        this.fields[step.name].box = box;
        return box;
    }

    #field(step, i) {
        const id = `f_${step.name}`;
        const wrap = el('div', { class: 'form-group' });
        let input;
        const set = (v, advance = false) => {
            this.values[step.name] = v;
            this.#refresh();
            this.#render();
            if (advance) this.#next(i);
        };

        switch (step.type) {
            case 'choice':
                // Un clic suffit : le choix fait avancer
                input = el('div', { class: 'choices', role: 'radiogroup', id },
                    step.options.map(o => el('label', { class: 'choice' },
                        el('input', { type: 'radio', name: id, value: o.value, onchange: () => set(o.value, true) }),
                        el('span', {}, el('strong', {}, o.label), el('small', {}, o.hint)))));
                break;
            case 'file': {
                const info = el('div', { class: 'form-hint file-info' });
                const pick = el('input', { type: 'file', accept: '.csv,.tsv,.txt,text/csv', hidden: true,
                    onchange: e => { if (e.target.files[0]) this.#pickFile(step, i, e.target.files[0], info); e.target.value = ''; } });
                input = el('label', { class: 'dropzone', id,
                        ondragover: e => { e.preventDefault(); e.currentTarget.classList.add('drag'); },
                        ondragleave: e => e.currentTarget.classList.remove('drag'),
                        ondrop: e => { e.preventDefault(); e.currentTarget.classList.remove('drag');
                                       if (e.dataTransfer.files[0]) this.#pickFile(step, i, e.dataTransfer.files[0], info); } },
                    pick, el('span', { class: 'dz-text' }, '📄 Déposer le fichier ici ou cliquer pour le choisir'));
                wrap.append(input, info);
                this.fields[step.name] = { wrap, input, step, info };
                return wrap;
            }
            case 'datetime': {
                // Réponse envoyée au script : « AAAA-MM-JJ » ou « AAAA-MM-JJ HH:MM »
                const d = el('input', { id, type: 'date' }), h = el('input', { id: `${id}_heure`, type: 'time' });
                const upd = () => set(d.value ? (h.value ? `${d.value} ${h.value}` : d.value) : '');
                d.addEventListener('input', upd); h.addEventListener('input', upd);
                input = el('div', { class: 'date-time' }, d, el('span', { class: 'muted' }, 'à'), h);
                break;
            }
            case 'column':
                input = el('select', { id, disabled: true, onchange: e => set(e.target.value) },
                    el('option', { value: '' }, '— choisir d’abord le fichier —'));
                break;
            case 'itemset':
            case 'property': {
                const listId = `${id}_list`;
                input = el('input', { id, type: 'text', list: listId, autocomplete: 'off',
                                      oninput: e => set(e.target.value.trim()),
                                      onfocus: () => this.#suggest(step.type, listId) });
                wrap.append(input, el('datalist', { id: listId }));
                if (step.hint) wrap.append(el('div', { class: 'form-hint' }, step.hint));
                this.fields[step.name] = { wrap, input, step };
                return wrap;
            }
            default:
                input = el('input', { id, type: 'text', autocomplete: 'off', oninput: e => set(e.target.value.trim()) });
                if (step.suffix) input = el('div', { class: 'with-suffix' }, input, el('span', {}, step.suffix));
        }
        wrap.append(input);
        if (step.hint) wrap.append(el('div', { class: 'form-hint' }, step.hint));
        this.fields[step.name] = { wrap, input, step };
        return wrap;
    }

    #refresh() {                                   // valeurs par défaut dépendantes
        for (const { input, step } of Object.values(this.fields)) {
            if (!step.placeholder) continue;
            const target = input.tagName === 'DIV' ? input.querySelector('input') : input;
            target.placeholder = step.placeholder(this.values);
        }
    }

    #valid(step) { return !step.required || Boolean(this.values[step.name]); }

    #stepSummary(step) {
        const v = this.values[step.name];
        const f = this.fields[step.name];
        switch (step.type) {
            case 'choice': return step.options.find(o => o.value === v)?.label ?? '';
            case 'column': return v ? f.input.selectedOptions[0]?.textContent ?? v : '';
            case 'datetime': return v ? `${v.replace(/^(\d{4})-(\d{2})-(\d{2})/, '$3/$2/$1')}${v.length > 10 ? '' : ' (00:00)'} — heure de Paris` : '';
            case 'itemset': {
                const t = v && [...document.querySelectorAll(`#${f.input.id}_list option`)].find(o => o.value === v)?.textContent;
                return v ? (t ? `${v} — ${t}` : v) : '';
            }
            case 'text': default: {
                if (v) return v + (step.suffix || '');
                const def = step.placeholder?.(this.values);
                return def ? `${def}${step.suffix || ''} (par défaut)` : '(par défaut)';
            }
        }
    }

    #render() {
        const n = this.order.length;
        const end = this.current >= n;
        this.order.forEach((step, i) => {
            const { box } = this.fields[step.name];
            const state = i === this.current ? 'current' : this.visited.has(i) ? 'done' : 'todo';
            box.dataset.state = state;
            box.querySelector('.step-value').textContent = state === 'done' ? this.#stepSummary(step) : '';
            const next = box.querySelector('.btn-next');
            next.disabled = !this.#valid(step);
            const isLast = i === n - 1 && this.autoStart;
            next.textContent = isLast ? '▶ Voir le récapitulatif' :
                (!step.required && !this.values[step.name] ? 'Suivant (valeur par défaut) →' : 'Suivant →');
            this.progressTrack.children[i].className = this.visited.has(i) && this.#valid(step) ? 'ok' : i === this.current ? 'cur' : '';
        });
        this.progressLabel.textContent = end ? 'Prêt à lancer' : `Étape ${this.current + 1} sur ${n}`;
        this.launchBar.hidden = !end;
    }

    #goto(i) {
        if (this.runner.running) return;
        this.current = i;
        this.#render();
        const { box } = this.fields[this.order[i].name];
        requestAnimationFrame(() => {
            box.querySelector('input:not([type=file]):not([type=radio]), select, input:checked, input[type=radio]')?.focus({ preventScroll: true });
            box.scrollIntoView({ block: 'nearest', behavior: 'smooth' });
        });
    }

    #next(i) {
        const step = this.order[i];
        if (!this.#valid(step)) { this.#render(); return; }
        this.visited.add(i);
        // Étape suivante : la première jamais validée ou devenue invalide
        // (ex. la colonne, après un changement de fichier).
        const j = this.order.findIndex((st, k) => k > i && (!this.visited.has(k) || !this.#valid(st)));
        if (j !== -1) return this.#goto(j);
        const back = this.order.findIndex((st, k) => !this.visited.has(k) || !this.#valid(st));
        if (back !== -1) return this.#goto(back);
        this.current = this.order.length;
        this.#render();
        if (this.autoStart) { this.autoStart = false; this.#start(); }
    }

    async #pickFile(step, i, file, info) {
        if (this.runner.running) return;
        const f = this.fields[step.name];
        f.input.querySelector('.dz-text').textContent = `📄 ${file.name}`;
        f.input.classList.add('filled');
        info.classList.remove('err');
        info.textContent = 'Lecture du fichier…';
        delete this.values[step.name];
        this.#render();
        await this.runner.addFiles([file]);
        const res = await this.runner.inspect(this.spec.file, file.name);
        if (res.error) { info.textContent = `Lecture impossible : ${res.error}`; info.classList.add('err'); return; }
        this.values[step.name] = file.name;
        info.textContent = `Encodage : ${res.encoding} · Séparateur : ${delimName(res.delimiter)} · ${res.headers.length} colonne(s)`;
        // Colonnes proposées : lues avec les fonctions du script lui-même.
        // Un nouveau fichier invalide la colonne choisie pour l'ancien.
        for (const c of Object.values(this.fields).filter(c => c.step.type === 'column' && c.step.of === step.name)) {
            const sel = c.input;
            sel.replaceChildren(el('option', { value: '' }, '— choisir —'),
                ...res.headers.map((h, k) => el('option', { value: String(k + 1) }, `${colLetter(k)} (${k + 1}) — ${h}`)));
            sel.disabled = false;
            delete this.values[c.step.name];
            if (res.headers.length === 1) { sel.value = '1'; this.values[c.step.name] = '1'; }
        }
        this.#next(i);                             // le dépôt du fichier fait avancer
    }

    /** Après un changement d'API : les suggestions seront rechargées. */
    resetSuggestions() {
        this.suggestions = {};
        for (const d of this.mount.querySelectorAll('datalist')) d.replaceChildren();
    }

    async #suggest(kind, listId) {
        if (this.suggestions[kind]) return;
        this.suggestions[kind] = 'loading';
        const path = kind === 'itemset' ? 'item_sets' : 'properties';
        const opts = [];
        try {
            for (let page = 1; page < 50; page++) {
                const r = await fetch(`${settings.apiBase}/${path}?per_page=100&page=${page}`);
                if (!r.ok) break;
                const rows = await r.json();
                if (!rows.length) break;
                for (const x of rows) opts.push(kind === 'itemset'
                    ? el('option', { value: String(x['o:id']) }, x['o:title'] || '')
                    : el('option', { value: x['o:term'] }, x['o:label'] || ''));
            }
        } catch { /* pas de suggestions : la saisie libre reste possible */ }
        document.getElementById(listId)?.replaceChildren(...opts);
        this.suggestions[kind] = 'done';
    }

    #answerFor(step) {
        return this.values[step.name] ?? '';       // '' = valeur par défaut du script
    }

    #validate() {
        const bad = this.order.findIndex(st => !this.#valid(st));
        if (bad !== -1) { this.#goto(bad); return false; }
        return true;
    }

    /* ── Exécution ──────────────────────────────────────────────────────── */

    async #start() {
        if (!this.#validate()) return;
        this.stepIndex = 0;
        this.lines = [''];
        this.cr = false;
        this.sinceAnswer = '';
        this.mismatch = null;
        this.form.inert = true;
        this.form.classList.add('locked');
        this.active = true;
        this.onStart?.();
        this.result.replaceChildren(
            this.progress = el('div', { class: 'card progress-card' },
                this.phase = el('div', { class: 'phase' }, 'Démarrage du script…'),
                el('div', { class: 'bar' }, this.barFill = el('span')),
                this.counter = el('div', { class: 'form-hint' }, '')));
        try { await this.runner.run(this.spec.file, settings.env()); }
        catch (e) { this.#fail(e.message); }
    }

    #feed(text) {
        this.sinceAnswer += text;
        for (const ch of text) {
            if (ch === '\n') { this.lines.push(''); this.cr = false; }
            else if (ch === '\r') this.cr = true;
            else {
                if (this.cr) { this.lines[this.lines.length - 1] = ''; this.cr = false; }
                this.lines[this.lines.length - 1] += ch;
            }
        }
        const cur = this.lines[this.lines.length - 1].trim() || this.lines[this.lines.length - 2]?.trim() || '';
        const m = cur.match(/^\[(\d+)\/(\d+)\]/);
        if (m) {
            this.barFill.style.width = `${(100 * m[1] / m[2]).toFixed(1)}%`;
            this.counter.textContent = `Ligne ${m[1]} sur ${m[2]}`;
            this.phase.textContent = 'Traitement des lignes…';
        } else if (cur && this.stepIndex >= this.spec.steps.length) {
            this.phase.textContent = cur.replace(/\.\.\.$/, '…');
        }
    }

    #onStdin() {
        const prompt = this.lines[this.lines.length - 1];
        const step = this.spec.steps[this.stepIndex];
        if (!step || !prompt.includes(step.expect)) {
            // Le script ne pose pas la question attendue : on s'arrête plutôt
            // que de répondre à côté.
            this.mismatch = { prompt: prompt.trim(), expected: step?.expect };
            this.runner.interrupt();
            return;
        }
        this.stepIndex++;
        if (step.type === 'confirm') return this.#confirm();
        this.#reply(this.#answerFor(step));
    }

    #reply(line) {
        // Comme un terminal : la réponse et le retour à la ligne apparaissent
        // dans le journal, sinon la sortie suivante se collerait à la question.
        this.#feed(line + '\n');
        this.sinceAnswer = '';
        this.runner.answer(line);
    }

    #confirm() {
        // Le récapitulatif est celui qu'imprime le script, pas une reconstitution.
        const recap = this.sinceAnswer.split('\n').slice(0, -1).join('\n').replace(/^\n+|\s+$/g, '');
        this.sinceAnswer = '';
        this.phase.textContent = 'Vérifie le récapitulatif avant de lancer.';
        const box = el('div', { class: 'card recap' },
            el('h3', {}, 'Récapitulatif du script'),
            el('pre', {}, recap),
            el('div', { class: 'form-actions' },
                el('button', { class: 'btn btn-outline', type: 'button', onclick: () => { box.remove(); this.#reply('n'); } }, 'Annuler'),
                el('button', { class: 'btn btn-primary', type: 'button', id: 'btnConfirm',
                               onclick: () => { box.remove(); this.phase.textContent = 'Lancement…'; this.#reply('o'); } }, '▶ Lancer')));
        this.result.prepend(box);
        box.querySelector('#btnConfirm').focus();
    }

    #summary() {
        // Bilan = ce que le script imprime après son dernier filet ───
        const lines = this.lines.map(l => l.replace(/\s+$/, ''));
        let i = lines.length - 1;
        while (i >= 0 && !/^─{10,}$/.test(lines[i].trim())) i--;
        return i >= 0 ? lines.slice(i + 1).join('\n').trim() : '';
    }

    #onDone(produced) {
        this.active = false;
        const log = this.lines.join('\n').trim();
        const err = /Traceback \(most recent call last\)|\[ERREUR/.test(log);
        const cancelled = /\nAnnulé\.?\s*$/.test('\n' + log);
        this.result.replaceChildren();

        if (this.mismatch) {
            this.result.append(el('div', { class: 'card alert' },
                el('strong', {}, 'Le formulaire n’est plus à jour avec le script.'),
                el('p', {}, `Question attendue : « ${this.mismatch.expected ?? '(aucune)'} »`),
                el('p', {}, `Question posée : « ${this.mismatch.prompt} »`),
                el('p', {}, 'Rien n’a été répondu à cette question. Utilise la vue terminal, et signale-le pour que le formulaire soit mis à jour.')));
        } else if (cancelled) {
            this.result.append(el('div', { class: 'card notice' }, 'Traitement annulé.'));
        } else {
            const card = el('div', { class: `card done ${err ? 'alert' : ''}` },
                el('h3', {}, err ? '⚠ Le script s’est arrêté sur une erreur' : '✓ Traitement terminé'));
            const sum = this.#summary();
            if (sum && !err) card.append(el('pre', { class: 'summary' }, sum));
            if (err) card.append(el('pre', { class: 'summary' },
                log.split('\n').filter(l => /ERREUR|Error|Exception|Traceback/.test(l)).slice(-6).join('\n')));
            if (produced.length) card.append(el('div', { class: 'downloads' },
                produced.map(f => el('a', { class: 'btn btn-primary', download: f.name,
                    href: URL.createObjectURL(new Blob([f.bytes], { type: 'text/csv' })) }, `⬇ ${f.name}`))));
            this.result.append(card);
        }
        this.result.append(el('details', { class: 'card log' }, el('summary', {}, 'Journal complet du script'), el('pre', {}, log)));
        this.#unlock();
    }

    #unlock() {
        this.form.inert = false;
        this.form.classList.remove('locked');
        this.current = this.order.length;
        this.#render();
        this.onEnd?.();
    }

    #fail(message) {
        this.active = false;
        this.result.replaceChildren(el('div', { class: 'card alert' }, message));
        this.#unlock();
    }
}
