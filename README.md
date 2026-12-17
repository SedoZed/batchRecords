# batchRecords — Traitements par lot

Outil web de la suite Paris 8 (cleanKeywords, validExpertises, ValoVizu) qui
lance dans le navigateur les scripts Python de traitement de CSV sur Omeka S,
**sans les réécrire** : ils sont exécutés tels quels par Python compilé en
WebAssembly ([Pyodide](https://pyodide.org)).

Deux vues, un seul moteur :

- **Vue simplifiée** : un formulaire pas à pas répond aux questions du script,
  puis affiche le récapitulatif imprimé par le script avant de lancer ;
- **Terminal** : le script comme dans une console, réponses au clavier.

Les fichiers ne quittent pas le navigateur. Seuls les appels à l'API Omeka
(lecture) partent sur le réseau, exactement comme avec le script en console.

## Scripts disponibles

| Script | Rôle |
|---|---|
| `match_titles.py` | Retrouve l'o:id des titres d'un CSV dans un item set (3 niveaux de comparaison). |
| `oid_vers_prop.py` | Récupère, pour chaque o:id d'un CSV, la valeur d'une propriété. |
| `items_par_date.py` | Extrait les items d'un item set créés ou modifiés avant / après une date, en CSV pour CSV Import. |

Les deux fonctionnent aussi en console (prérequis : `pip install requests rapidfuzz`) :

    OMEKA_API_BASE=https://<serveur>/api python3 scripts/match_titles.py

Aucune adresse n'est écrite dans les scripts : sans `OMEKA_API_BASE`, ils
s'arrêtent avec un message d'erreur au lieu d'interroger une API par défaut.

### Reporter des changements d'une base Omeka à une autre (`items_par_date.py`)

1. Dans ⚙ Paramètres, régler l'URL de l'API de la base **source** (l'API doit
   autoriser les appels de cette page : en-tête CORS, voir plus bas).
2. Lancer le script, type « Synchronisation », avec la date de la dernière
   synchronisation. Il produit :
   - `…_nouveaux.csv` — items **créés** depuis : CSV Import, action **Créer**.
     Ne pas mapper `o:id_source` sur l'ID interne : ces items recevront un
     nouvel o:id dans la base cible.
   - `…_modifies.csv` — items **modifiés** depuis mais créés avant : CSV Import,
     action **Remplacer**, colonne identifiante `o:id`, propriété « Internal ID ».
     Suppose que les deux bases partagent ces o:id (base cible copiée de la
     source) et que la base cible n'a pas été corrigée de son côté.
   - `…_liens_a_verifier.csv` — liens vers des items nouveaux, dont l'o:id
     sera différent dans la base cible : à refaire à la main.
3. Dans CSV Import : séparateur de valeurs multiples `|` (Basic Settings), à
   cocher sur chaque colonne concernée ; une colonne par propriété, par type de
   valeur (`(uri)`, `(ressource)`) et par langue (`@fr`) ; importer
   `nouveaux` avant `modifies`. Faire un premier essai sur quelques items :
   les actions de mise à jour sont irréversibles.

Non transportés : fichiers des médias (leur nombre est indiqué), visibilité et
annotations de chaque valeur, suppressions. La date est comprise à l'heure de
Paris ; « après » inclut la date, « avant » l'exclut.

## Paramètres

Bouton **⚙ Paramètres** du bandeau :

- **URL de l'API** Omeka S. Valeur par défaut : `config.js`. Le réglage fait
  dans la page est mémorisé dans le navigateur et passe avant le défaut. Le
  bouton « Tester » vérifie que l'adresse répond comme une API Omeka S.

Une adresse commençant par `/` (ex. `/api`, la valeur par défaut) est
complétée avec l'adresse du serveur qui sert la page : `https://<serveur>/api`.
C'est la forme à privilégier quand Omeka et l'outil sont sur le même serveur :
aucune adresse de serveur n'apparaît dans le dépôt, et rien n'est à modifier si
elle change.

L'adresse est transmise aux scripts par la variable d'environnement
`OMEKA_API_BASE`, leur seule source d'adresse (voir ci-dessus pour la console).

**Limite** : l'API doit être sur le **même domaine** que la page. Pour une
instance Omeka sur un autre domaine, son serveur doit autoriser les appels
(en-têtes CORS) ; sinon le navigateur les bloque, et « Tester » l'indique.

> Ne jamais mettre de clé d'API dans `config.js` ni ailleurs dans le dépôt.
> Les motifs `*.local.js`, `.env` et `secrets*` sont ignorés par git.

## Déploiement

1. Cloner le dépôt à côté des autres outils, sur le **même domaine qu'Omeka** :

       git clone <url-du-dépôt> batchRecords

2. Vérifier que le `.htaccess` est pris en compte. Il ajoute les deux en-têtes
   **indispensables** :

       Cross-Origin-Opener-Policy: same-origin
       Cross-Origin-Embedder-Policy: require-corp

   Sans eux, la page affiche un avertissement et ne lance rien. Ils ne
   s'appliquent qu'à ce dossier. Prérequis Apache : `mod_headers` activé et
   `AllowOverride` autorisant `FileInfo`. Avec Nginx, ajouter les deux
   `add_header` dans le `location` du dossier.
3. Ajouter le lien dans le menu ☰ des autres outils
   (`docs/menu-validExpertises.patch` ; même bloc pour cleanKeywords et ValoVizu).

**Mise à jour** : `git pull` dans le dossier. Le `.htaccess` fait revalider
chaque fichier à chaque visite : les utilisateurs ont la nouvelle version au
rechargement suivant, sans vider leur cache.

Rien n'est chargé depuis un CDN : moteur Python, bibliothèques et terminal sont
dans `vendor/` et `lib/` (voir `THIRD_PARTY_NOTICES.md`).

## Ajouter un script

1. Déposer le `.py` dans `scripts/`.
2. Le déclarer dans `assets/js/scripts.js`.
   - Sans `steps` : disponible en vue terminal uniquement.
   - Avec `steps` : aussi en vue simplifiée. Chaque étape reprend, dans l'ordre,
     un extrait du texte de la question posée par le script (`expect`). Si le
     script change et que le formulaire n'a pas suivi, la vue simplifiée
     s'arrête au lieu de répondre à côté.
3. Lire l'adresse de l'API par `os.environ.get("OMEKA_API_BASE", "")`, sans
   valeur par défaut, et s'arrêter avec un message clair si elle est vide,
   comme les deux scripts actuels : elle suit ainsi les Paramètres.
4. Bibliothèques : uniquement du pur Python. Une bibliothèque compilée (C) doit
   être fournie par Pyodide ou avoir un équivalent pur Python, comme RapidFuzz.

Le script doit poser ses questions avec `input()` et écrire ses fichiers dans
le dossier courant (ou à côté du fichier source).

## Tester en local

    python3 serve.py        puis   http://127.0.0.1:8765/?demo=1

`serve.py` envoie les en-têtes requis et simule une API Omeka (240 items
fictifs, `demo/fixture.json`) sous `/demo-api/` et sous `/api/`, le
chemin par défaut : la page fonctionne donc aussi sans `?demo=1`, qui force
la fausse API quel que soit le réglage.

## Ce qui a été vérifié

- RapidFuzz pur Python : 102 000 comparaisons, scores identiques à la version C.
- Les deux scripts, dans les deux vues : CSV produits identiques à l'octet près
  à ceux de `python3` en console (3 niveaux × 2 modes pour `match_titles`).
- Terminal : saisie bloquante, valeurs par défaut, Ctrl+C, fichier déposé
  pendant une question.
- Paramètres : adresse transmise aux scripts, diagnostic du test (adresse
  invalide, mauvais chemin, autre domaine sans CORS).
- `items_par_date.py` : sélections identiques à un calcul de référence sur des
  cas limites (pile à la date, une seconde avant, jamais modifié), même
  résultat quand le serveur ignore le tri ; conversion heure de Paris → UTC
  identique à la base des fuseaux horaires sur 1997-2039, changements d'heure
  compris.

## Limites connues

- **Vitesse** : RapidFuzz en pur Python est environ 15 fois plus lent que la
  version compilée. Niveau souple, item set de 2 000 items : environ 90 ms par
  titre (≈ 1 min 30 pour 1 000 titres) contre 5 ms en console.
- **Premier chargement** : environ 13 Mo.
- **Taille d'un fichier déposé pendant une question** : 64 Mo maximum.
- Testé sous Chrome uniquement. Firefox et Safari récents prennent en charge les
  mêmes mécanismes, mais restent à vérifier.

## Arborescence

    index.html            page
    config.js             valeurs par défaut du déploiement (chemin de l'API)
    worker.js             moteur Python (Pyodide) en arrière-plan
    assets/js/            runner, vues, paramètres, catalogue des scripts
    scripts/              les scripts Python
    lib/                  RapidFuzz (pur Python), requests et dépendances
    vendor/               Pyodide, xterm.js
    licenses/             licences des composants embarqués
    demo/, serve.py       test local avec fausse API
    docs/                 patch du menu des autres outils
    .htaccess             en-têtes, types MIME, cache

## Licence

Non définie pour l'instant. Les composants tiers restent sous leurs propres
licences (`THIRD_PARTY_NOTICES.md`).
