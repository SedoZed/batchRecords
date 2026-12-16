/* Vue terminal : le script tel qu'on le lance dans une console.
   Chaque caractère affiché vient du script ; chaque réponse est tapée au clavier. */

import { settings } from './settings.js';

export class TerminalView {
    constructor({ runner, mount, onStart, onEnd }) {
        this.runner = runner;
        this.onStart = onStart;
        this.onEnd = onEnd;
        this.active = false;
        this.line = '';

        this.term = new Terminal({
            convertEol: true, cursorBlink: true, fontSize: 14, scrollback: 5000,
            fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace',
            theme: { background: '#1A1418', foreground: '#EDE6EA', cursor: '#F2A3BE',
                     selectionBackground: '#AE164E80' },
        });
        this.fit = new FitAddon.FitAddon();
        this.term.loadAddon(this.fit);
        this.term.open(mount);
        new ResizeObserver(() => { if (mount.offsetParent) this.fit.fit(); }).observe(mount);
        this.term.write('\x1b[2mChoisis un script puis « Exécuter ». Les fichiers se déposent sur ce terminal.\x1b[0m\r\n');

        this.term.onData(chunk => this.#onKeys(chunk));
        runner.addEventListener('out', e => this.active && this.term.write(e.detail.text));
        runner.addEventListener('done', () => {
            if (!this.active) return;
            this.term.write('\r\n\x1b[2m[processus terminé]\x1b[0m\r\n');
            this.active = false;
            this.onEnd?.();
        });
    }

    #onKeys(chunk) {
        if (!this.active) return;
        for (const ch of chunk) {
            if (ch === '\r') {                         // Entrée
                this.term.write('\r\n'); this.runner.answer(this.line); this.line = '';
            } else if (ch === '\x7f') {                // Retour arrière
                if (this.line) { this.line = [...this.line].slice(0, -1).join(''); this.term.write('\b \b'); }
            } else if (ch === '\x03') {                // Ctrl+C
                this.term.write('^C\r\n'); this.line = ''; this.runner.interrupt();
            } else if (ch === '\x04') {                // Ctrl+D
                if (!this.line) this.runner.eof();
            } else if (ch >= ' ' || ch === '\t') {
                this.line += ch; this.term.write(ch);
            }
        }
    }

    async run(script) {
        this.line = '';
        this.active = true;
        this.onStart?.();
        // Comme en console : une adresse d'API non par défaut apparaît en préfixe
        const env = settings.isDefault && !settings.demo ? '' : `OMEKA_API_BASE=${settings.apiBase} `;
        this.term.write(`\r\n\x1b[38;5;211m$\x1b[0m \x1b[2m${env}\x1b[0mpython3 ${script}\r\n`);
        this.term.focus();
        try { await this.runner.run(script, settings.env()); }
        catch (e) { this.term.write(`\x1b[31m${e.message}\x1b[0m\r\n`); this.active = false; this.onEnd?.(); }
    }

    show() { requestAnimationFrame(() => { this.fit.fit(); this.term.focus(); }); }
    text() {                                       // pour les tests
        const b = this.term.buffer.active, o = [];
        for (let i = 0; i < b.length; i++) o.push(b.getLine(i).translateToString(true));
        return o.join('\n');
    }
}
