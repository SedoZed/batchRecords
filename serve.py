"""Serveur de test local.

- Sert le dossier avec les en-têtes d'isolation cross-origin (COOP/COEP)
  qu'exige la mémoire partagée du terminal. Sur le serveur Omeka, ce sont
  ces deux mêmes en-têtes à ajouter (.htaccess du dossier de l'outil).
- Simule une petite API Omeka S (240 items fictifs de demo/fixture.json)
  sous /demo-api/ (utilisée avec ?demo=1) et sous /omeka-s/api/, le chemin
  par défaut de config.js : la page fonctionne donc aussi sans ?demo=1.

Usage : python3 serve.py [port]   puis http://127.0.0.1:8765/?demo=1
"""
import http.server, json, os, re, sys
from urllib.parse import urlparse, parse_qs

ICI = os.path.dirname(os.path.abspath(__file__))
ITEMS = json.load(open(os.path.join(ICI, "demo", "fixture.json"), encoding="utf-8"))
PROPRIETES = [{"o:id": i, "o:term": t, "o:label": l} for i, (t, l) in enumerate([
    ("dcterms:title", "Title"), ("dcterms:subject", "Subject"), ("dcterms:creator", "Creator"),
    ("dcterms:date", "Date"), ("dcterms:identifier", "Identifier"), ("skos:hasTopConcept", "has top concept"),
    ("valo:Laboratoire", "Laboratoire"), ("valo:expertise", "expertise")], 1)]


class H(http.server.SimpleHTTPRequestHandler):
    extensions_map = {**http.server.SimpleHTTPRequestHandler.extensions_map,
                      ".wasm": "application/wasm", ".mjs": "text/javascript"}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=ICI, **k)

    def end_headers(self):
        self.send_header("Cross-Origin-Opener-Policy", "same-origin")
        self.send_header("Cross-Origin-Embedder-Policy", "require-corp")
        super().end_headers()

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path)
        for prefixe in ("/omeka-s/api/", "/demo-api/"):
            if u.path.startswith(prefixe):
                u = u._replace(path="/demo-api/" + u.path[len(prefixe):])
                break
        else:
            return super().do_GET()
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        page, per = int(q.get("page", 1)), int(q.get("per_page", 25))
        if u.path == "/demo-api/items":
            return self._json(ITEMS[(page - 1) * per: page * per])
        if u.path == "/demo-api/item_sets":
            return self._json([{"o:id": 42, "o:title": "Organismes (démo)"}][(page - 1) * per: page * per])
        if u.path == "/demo-api/properties":
            return self._json(PROPRIETES[(page - 1) * per: page * per])
        m = re.fullmatch(r"/demo-api/items/(\d+)", u.path)
        if m:
            it = next((i for i in ITEMS if str(i["o:id"]) == m[1]), None)
            return self._json(it) if it else self._json({"errors": {"error": "Not found"}}, 404)
        self._json({"errors": {"error": "Not found"}}, 404)

    def log_message(self, *a):
        pass


port = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
print(f"http://127.0.0.1:{port}/?demo=1")
http.server.ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
