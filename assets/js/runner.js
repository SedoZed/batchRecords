/* Pilote du worker Python, commun aux deux vues.
 *
 * Une seule exécution à la fois. La vue active reçoit les événements :
 *   ready, fatal, out(text), stdin, file-stored(name,size), done(produced)
 * et répond aux demandes de saisie par answer(), interrupt() ou eof().
 */
const DATA_SIZE = 64 * 1024 * 1024;   // taille max d'un envoi (réponse + fichiers)

export class Runner extends EventTarget {
    constructor() {
        super();
        this.sab = new SharedArrayBuffer(8);
        this.ctrl = new Int32Array(this.sab);
        this.sabData = new SharedArrayBuffer(DATA_SIZE);
        this.data = new Uint8Array(this.sabData);
        this.sabInterrupt = new SharedArrayBuffer(1);
        this.interruptFlag = new Uint8Array(this.sabInterrupt);

        this.ready = false;
        this.whenReady = new Promise(r => { this.resolveReady = r; });
        this.running = false;
        this.waiting = false;        // Python attend une saisie
        this.queue = [];             // réponses envoyées avant la demande
        this.pendingFiles = [];      // fichiers à livrer avec la prochaine réponse
        this.inspects = new Map();
        this.seq = 0;

        this.worker = new Worker(new URL('../../worker.js', import.meta.url), { type: 'module' });
        this.worker.onmessage = ({ data: msg }) => this.#onMessage(msg);
        this.worker.postMessage({ type: 'init', sab: this.sab, sabData: this.sabData,
                                  sabInterrupt: this.sabInterrupt });
    }

    #emit(type, detail = {}) { this.dispatchEvent(new CustomEvent(type, { detail })); }

    #onMessage(msg) {
        switch (msg.type) {
            case 'ready': this.ready = true; this.resolveReady(); this.#emit('ready', msg); break;
            case 'fatal': this.#emit('fatal', msg); break;
            case 'out': this.#emit('out', msg); break;
            case 'file-stored': this.#emit('file-stored', msg); break;
            case 'stdin':
                this.waiting = true;
                if (this.queue.length) this.#deliver(this.queue.shift());
                else this.#emit('stdin');
                break;
            case 'done':
                this.running = this.waiting = false;
                this.queue.length = 0;
                // Fichiers déposés après la dernière saisie : livrés maintenant.
                for (const f of this.pendingFiles.splice(0)) this.#postFile(f);
                this.#emit('done', msg);
                break;
            case 'inspect-result': {
                const cb = this.inspects.get(msg.id);
                this.inspects.delete(msg.id);
                cb?.(msg);
                break;
            }
        }
    }

    #postFile({ name, bytes }) {
        this.worker.postMessage({ type: 'file', name, bytes: bytes.buffer }, [bytes.buffer]);
    }

    #deliver(header) {
        const enc = new TextEncoder();
        header.files = this.pendingFiles.map(f => ({ name: f.name, size: f.bytes.length }));
        const h = enc.encode(JSON.stringify(header));
        const total = 4 + h.length + this.pendingFiles.reduce((n, f) => n + f.bytes.length, 0);
        if (total > DATA_SIZE) throw new Error('Fichier trop volumineux (64 Mo maximum).');
        new DataView(this.sabData).setUint32(0, h.length, true);
        this.data.set(h, 4);
        let off = 4 + h.length;
        for (const f of this.pendingFiles) { this.data.set(f.bytes, off); off += f.bytes.length; }
        this.pendingFiles = [];
        this.waiting = false;
        Atomics.store(this.ctrl, 1, total);
        Atomics.store(this.ctrl, 0, 1);
        Atomics.notify(this.ctrl, 0);
    }

    #submit(header) {
        if (!this.running) return;
        if (this.waiting) this.#deliver(header); else this.queue.push(header);
    }

    answer(line) { this.#submit({ line }); }
    eof() { this.#submit({ eof: true }); }
    interrupt() {
        if (!this.running) return;
        this.interruptFlag[0] = 2;                   // SIGINT
        this.queue.length = 0;
        if (this.waiting) this.#deliver({ line: '', interrupt: true });
    }

    /** Ajoute des fichiers au dossier de travail. Retourne true s'ils seront
        livrés avec la prochaine réponse (exécution en cours). */
    async addFiles(fileList) {
        await this.whenReady;
        let deferred = false;
        for (const file of fileList) {
            const bytes = new Uint8Array(await file.arrayBuffer());
            if (this.running) { this.pendingFiles.push({ name: file.name, bytes }); deferred = true; }
            else this.#postFile({ name: file.name, bytes });
        }
        return deferred;
    }

    async #source(script) {
        const r = await fetch(`scripts/${script}`, { cache: 'no-store' });
        if (!r.ok) throw new Error(`scripts/${script} : HTTP ${r.status}`);
        return new Uint8Array(await r.arrayBuffer());
    }

    /** env : variables d'environnement transmises au script (OMEKA_API_BASE…). */
    async run(script, env = {}) {
        if (this.running) throw new Error('Une exécution est déjà en cours.');
        await this.whenReady;
        const source = await this.#source(script);
        this.running = true;
        this.waiting = false;
        this.queue.length = 0;
        this.interruptFlag[0] = 0;
        this.worker.postMessage({ type: 'run', script, source, env }, [source.buffer]);
    }

    /** Encodage, séparateur et en-têtes d'un CSV, détectés par le script. */
    async inspect(script, file) {
        if (this.running) throw new Error('Une exécution est en cours.');
        await this.whenReady;
        const source = await this.#source(script);
        const id = ++this.seq;
        return new Promise(resolve => {
            this.inspects.set(id, resolve);
            this.worker.postMessage({ type: 'inspect', id, script, source, file }, [source.buffer]);
        });
    }
}
