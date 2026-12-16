# Composants tiers embarqués

batchRecords redistribue les composants suivants, sans modification, pour
fonctionner sans CDN. Leurs licences s'appliquent à leurs fichiers ; le texte
complet de chacune est dans `licenses/`.

| Composant | Version | Licence | Emplacement | Texte |
|---|---|---|---|---|
| Pyodide (CPython compilé en WebAssembly) | 314.0.8 | MPL-2.0 | `vendor/pyodide/` | `licenses/MPL-2.0.txt` |
| CPython (bibliothèque standard incluse dans Pyodide) | 3.14 | PSF License | `vendor/pyodide/python_stdlib.zip` | `licenses/Python-PSF.txt` |
| xterm.js | 6.0.0 | MIT | `vendor/xterm/` | `licenses/xterm.js.txt` |
| @xterm/addon-fit | 0.11.0 | MIT | `vendor/fit/` | `licenses/xterm-addon-fit.txt` |
| RapidFuzz (implémentation pur Python) | 3.14.7 | MIT | `lib/rapidfuzz.zip` | `licenses/rapidfuzz.txt` |
| requests | 2.34.2 | Apache-2.0 | `lib/requests.zip` | `licenses/requests-Apache-2.0.txt`, `licenses/requests-NOTICE.txt` |
| urllib3 | 2.8.1 | MIT | `lib/requests.zip` | `licenses/urllib3.txt` |
| idna | 3.22 | BSD-3-Clause | `lib/requests.zip` | `licenses/idna.txt` |
| charset-normalizer | 3.5.3 | MIT | `lib/requests.zip` | `licenses/charset-normalizer.txt` |
| certifi | 2026.11.20 | MPL-2.0 | `lib/requests.zip` | `licenses/certifi.txt`, `licenses/MPL-2.0.txt` |

Les composants sous MPL-2.0 (Pyodide, certifi) sont redistribués sans
modification ; leur code source est disponible auprès de leurs projets
respectifs (github.com/pyodide/pyodide, github.com/certifi/python-certifi).
