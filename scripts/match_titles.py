"""
match_titles.py
---------------
Compare une liste de titres (fichier annexe) avec les items d'un item set
Omeka S et retourne les o:id correspondants.

Toutes les comparaisons ignorent la casse, les accents, la ponctuation et les
mots grammaticaux (le, la, de, des, et...), afin que « le Centre National de
la Recherche Scientifique » corresponde à « Centre National de la Recherche
Scientifique ».

Trois niveaux de comparaison au choix :
  1. Strict   — correspondance exacte après normalisation
  2. Léger    — token_sort_ratio ≥ 95  (ordre des mots, légères variations)
  3. Souple   — moyenne token_set / token_sort ≥ 90 (proximité générale,
                sans confondre un titre avec sa version rallongée)

Une cellule peut contenir plusieurs titres séparés par "|". Chaque entrée est
comparée séparément et les résultats sont recomposés dans le même ordre, en
conservant les positions :
    "CNRS|TRUC INCONNU"  →  o:id = "4512|NON_TROUVE"

Deux modes de sortie au choix :
  1. Fichier unique — toutes les lignes dans l'ordre d'origine, colonnes
                      o:id / titre_omeka / score ajoutées ; les non-trouvés
                      sont marqués 'NON_TROUVE' dans la colonne o:id
  2. Deux fichiers  — <nom>_found.csv et <nom>_missing.csv, une ligne par
                      entrée, avec le n° de ligne source pour la traçabilité

Prérequis :
    pip install requests rapidfuzz --break-system-packages

Usage :
    OMEKA_API_BASE=https://…/api python3 match_titles.py
"""

import csv
import os
import sys
import time
import unicodedata
import re
from pathlib import Path

import requests
from rapidfuzz import fuzz

# ─── CONFIGURATION ────────────────────────────────────────────────────────────

# Adresse de l'API : OBLIGATOIREMENT fournie par la variable d'environnement
# OMEKA_API_BASE. La page web la transmet depuis ses « Paramètres » ; en
# console : OMEKA_API_BASE=https://…/api python3 match_titles.py
# Aucune adresse par défaut : le script ne doit jamais interroger une API sans
# qu'on la lui ait désignée.
API_BASE = os.environ.get("OMEKA_API_BASE", "").strip().rstrip("/")
DELAI    = 0.15   # secondes entre requêtes API (chargement item set)

# Seuils de correspondance
SEUIL_LEGER  = 95
SEUIL_SOUPLE = 90

# ─── CONSTANTES ───────────────────────────────────────────────────────────────

ENCODING          = "utf-8-sig"
MARQUEUR_MANQUANT = "NON_TROUVE"

# Délimiteur des fichiers produits.
#   None (défaut) — on réutilise celui du fichier source. Indispensable :
#                   écrire en ";" un fichier entré en "," retire les guillemets
#                   devenus inutiles, et la valeur
#                       "UNIV PARIS 8, VINCENNES"
#                   ressort sans protection. Relue en virgules par Excel ou un
#                   autre outil, elle se scinde en deux colonnes et tout décale.
#   ";" ou ","     — pour forcer un délimiteur donné, en acceptant ce risque.
#
# Cas particulier : si la source ne compte qu'une seule colonne, son délimiteur
# n'a pas pu être déterminé de façon fiable (aucun caractère ne découpe rien),
# donc on retombe sur DELIMITEUR_DEFAUT.
DELIMITEUR_SORTIE = None
DELIMITEUR_DEFAUT = ";"

# Mots grammaticaux ignorés lors de la comparaison.
# Objectif : "le Centre National..." == "Centre National...".
# Effet secondaire utile : les titres réellement différents voient leur score
# BAISSER, car les mots vides partagés ne gonflent plus la ressemblance.
#
# ATTENTION — cette liste exclut volontairement les tokens d'une ou deux
# lettres (a, l, d, un, une, the...). Ils sont ambigus : "un" est un article
# mais aussi le sigle des Nations Unies, "A" distingue "Zone A" de "Zone".
# Les inclure ferait fusionner des entités distinctes. Les élisions (l', d')
# sont traitées séparément, au niveau de la ponctuation.
STOPWORDS = {
    "le", "la", "les", "des", "du", "de",
    "et", "au", "aux", "en", "pour", "sur", "dans", "par",
}

# Élisions françaises : l', d', n', j', m', t', s', c', qu'
# Supprimées avant la ponctuation pour que "l'Institut" → "institut"
# sans avoir à mettre "l" dans les mots vides.
RE_ELISION = re.compile(r"\b(?:qu|[bcdjlmnstz])['’]")

# ─── CELLULES MULTI-ENTRÉES ───────────────────────────────────────────────────
#
# Une cellule peut contenir plusieurs titres séparés par "|".
SEPARATEUR_MULTI = "|"

# Faut-il découper sur un "|" entouré d'espaces ?
#   False (défaut) — on ne découpe que sur "|" SANS espace autour.
#                    Protège les titres qui contiennent le caractère dans leur
#                    nom, par exemple :
#                      "CGET | COMMISSARIAT GENERAL A L'EGALITE DES TERRITOIRES"
#                    reste une seule entrée, alors que
#                      "CNRS|INSERM"
#                    en fait deux.
#   True           — on découpe sur tout "|", espaces ou non.
#                    À activer si tes sources sont propres et que tes titres
#                    ne contiennent jamais ce caractère.
DECOUPER_AVEC_ESPACES = False


# ─── UTILITAIRES ──────────────────────────────────────────────────────────────

def detect_encoding(filepath):
    for enc in ("utf-8-sig", "utf-8", "latin-1", "cp1252"):
        try:
            with open(filepath, newline="", encoding=enc) as f:
                f.read()
            return enc
        except UnicodeDecodeError:
            continue
    return "latin-1"


def detect_delimiter(filepath, encoding, candidats=("\t", ";", ",")):
    """
    Détecte le séparateur de colonnes en tenant compte des guillemets.

    Un simple comptage de caractères se trompe dès qu'une cellule entre
    guillemets contient le caractère concurrent :

        "Nom, prenom, titre";autre      → 3 virgules, 1 point-virgule
                                          un comptage naïf élirait la virgule

    On essaie donc chaque candidat en le faisant parser par csv.reader (qui
    respecte les guillemets) et on retient celui qui produit le découpage le
    plus cohérent : plusieurs colonnes, et un nombre de champs identique d'une
    ligne à l'autre.
    """
    # Échantillon : les 10 premières lignes non vides
    echantillon = []
    with open(filepath, newline="", encoding=encoding) as f:
        for ligne in f:
            if ligne.strip():
                echantillon.append(ligne)
            if len(echantillon) >= 10:
                break

    if not echantillon:
        return ";"

    meilleur, meilleur_score = None, -1
    for cand in candidats:
        try:
            lignes = [l for l in csv.reader(echantillon, delimiter=cand) if l]
        except csv.Error:
            continue
        if not lignes:
            continue

        n_cols = len(lignes[0])
        if n_cols < 2:
            continue   # ce candidat ne découpe rien : ce n'est pas le séparateur

        # Cohérence : proportion de lignes ayant le même nombre de champs
        coherentes = sum(1 for l in lignes if len(l) == n_cols)
        score = (coherentes / len(lignes)) * 100 + n_cols

        if score > meilleur_score:      # ">" strict : à égalité, l'ordre de
            meilleur_score = score      # `candidats` tranche
            meilleur = cand

    if meilleur is not None:
        return meilleur

    # Aucun candidat ne découpe en plusieurs colonnes : fichier mono-colonne.
    # On renvoie celui qui est le plus ABSENT du fichier, pour qu'une cellule
    # contenant un point-virgule ou une virgule ne soit pas scindée à tort.
    texte = "".join(echantillon)
    return min(candidats, key=texte.count)


def normalize(text):
    """Normalise un titre : minuscules, sans accents, espaces réduits."""
    text = text.strip().lower()
    # Supprimer les accents
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    # Réduire les espaces multiples
    text = re.sub(r"\s+", " ", text)
    return text


def normalize_compare(text):
    """
    Forme utilisée pour la comparaison : normalize() + ponctuation retirée
    + mots grammaticaux supprimés.

    "L'Institut National d'Histoire de l'Art"  →  "institut national histoire art"
    """
    text = normalize(text)
    # Élisions d'abord : "l'institut" → "institut", sans toucher "aujourd'hui"
    text = RE_ELISION.sub(" ", text)
    # Puis la ponctuation restante (tirets, virgules, parenthèses...)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(m for m in text.split() if m not in STOPWORDS)


def split_entrees(cellule):
    """
    Découpe une cellule en entrées distinctes.

    Avec DECOUPER_AVEC_ESPACES = False, seul un "|" sans espace autour est un
    séparateur :
        "CNRS|INSERM"                  → ["CNRS", "INSERM"]
        "CGET | COMMISSARIAT GENERAL"  → ["CGET | COMMISSARIAT GENERAL"]
        "CNRS|INSERM | TRUC"           → ["CNRS", "INSERM | TRUC"]

    Retourne [] pour une cellule vide.
    """
    cellule = (cellule or "").strip()
    if not cellule:
        return []

    sep = re.escape(SEPARATEUR_MULTI)
    if DECOUPER_AVEC_ESPACES:
        motif = sep
    else:
        # "|" non précédé ET non suivi d'une espace
        motif = rf"(?<!\s){sep}(?!\s)"

    return [p.strip() for p in re.split(motif, cellule) if p.strip()]


def joindre_entrees(valeurs):
    """Recompose une cellule multi-entrées, en conservant les positions."""
    return SEPARATEUR_MULTI.join(str(v) for v in valeurs)


def ask(prompt, default=None):
    full = f"{prompt} [{default}] : " if default is not None else f"{prompt} : "
    while True:
        rep = input(full).strip()
        if rep:
            return rep
        if default is not None:
            return default
        print("  → La réponse ne peut pas être vide.")


def ask_int(prompt, choices):
    while True:
        rep = input(f"{prompt} : ").strip()
        if rep in choices:
            return rep
        print(f"  → Répondre parmi : {', '.join(choices)}")


# ─── CHARGEMENT ITEM SET ──────────────────────────────────────────────────────

def load_item_set(item_set_id):
    """
    Charge tous les items d'un item set Omeka S.
    Retourne une liste de dicts {oid, title, title_norm}.
    """
    items = []
    page  = 1
    print(f"\nChargement de l'item set {item_set_id}...")

    while True:
        try:
            r = requests.get(
                f"{API_BASE}/items",
                params={"item_set_id": item_set_id, "per_page": 100, "page": page},
                timeout=15
            )
            r.raise_for_status()
            data = r.json()
        except Exception as e:
            print(f"\n  [ERREUR API] page {page} : {e}")
            break

        if not data:
            break

        for item in data:
            oid   = item.get("o:id", "")
            title = item.get("o:title") or ""
            if title:
                items.append({
                    "oid":        str(oid),
                    "title":      title,
                    "title_norm": normalize(title),
                    "title_cmp":  normalize_compare(title),
                })

        print(f"  Page {page} — {len(items)} items chargés...", end="\r")
        page += 1
        time.sleep(DELAI)

    print(f"\n  ✓ {len(items)} items chargés depuis l'item set {item_set_id}.")
    return items


# ─── CORRESPONDANCE ───────────────────────────────────────────────────────────

def match_strict(query_norm, query_cmp, db_items):
    """
    Correspondance exacte, d'abord sur la forme normalisée, puis sur la forme
    débarrassée des mots grammaticaux et de la ponctuation.
    """
    for item in db_items:
        if query_norm == item["title_norm"]:
            return item, 100
    for item in db_items:
        if query_cmp and query_cmp == item["title_cmp"]:
            return item, 100
    return None, 0


def match_leger(query_norm, query_cmp, db_items):
    """
    token_sort_ratio ≥ SEUIL_LEGER — tolère l'ordre des mots et de légères
    variations d'orthographe.
    """
    best_item  = None
    best_score = 0
    for item in db_items:
        score = fuzz.token_sort_ratio(query_cmp, item["title_cmp"])
        if score > best_score:
            best_score = score
            best_item  = item
    if best_score >= SEUIL_LEGER:
        return best_item, round(best_score, 1)
    return None, round(best_score, 1)


def score_souple(a, b):
    """
    Moyenne de token_set_ratio et token_sort_ratio.

    token_set_ratio seul renvoie 100 dès qu'un titre est entièrement contenu
    dans un autre — « École des Hautes Études » vs « École des Hautes Études
    en Sciences Sociales » obtiendrait 100 alors que ce sont deux entités
    distinctes. token_sort_ratio, lui, pénalise les mots surnuméraires.
    La moyenne des deux garde la souplesse du premier sans sa cécité aux
    écarts de longueur.
    """
    return 0.5 * fuzz.token_set_ratio(a, b) + 0.5 * fuzz.token_sort_ratio(a, b)


def match_souple(query_norm, query_cmp, db_items):
    """score_souple ≥ SEUIL_SOUPLE (proximité générale)."""
    best_item  = None
    best_score = 0
    for item in db_items:
        score = score_souple(query_cmp, item["title_cmp"])
        if score > best_score:
            best_score = score
            best_item  = item
    if best_score >= SEUIL_SOUPLE:
        return best_item, round(best_score, 1)
    return None, round(best_score, 1)


# ─── PROGRAMME PRINCIPAL ──────────────────────────────────────────────────────

def main():
    if not API_BASE:
        print("[ERREUR] Adresse de l'API Omeka S non définie.")
        print("  Définir la variable d'environnement OMEKA_API_BASE, par exemple :")
        print(f"    OMEKA_API_BASE=https://exemple.org/api python3 {Path(sys.argv[0]).name}")
        sys.exit(1)

    print("=" * 55)
    print("  Correspondance titres → o:id Omeka S")
    print("=" * 55)

    # Item set
    item_set_id = ask("\nID de l'item set Omeka S")

    # Niveau de comparaison
    print("\nNiveaux de comparaison disponibles :")
    print("  1 — Strict  : correspondance exacte (casse, accents, ponctuation")
    print("                et mots grammaticaux ignorés)")
    print(f"  2 — Léger   : légères variations, ordre des mots (seuil {SEUIL_LEGER})")
    print(f"  3 — Souple  : proximité générale (seuil {SEUIL_SOUPLE})")
    niveau = ask_int("\nNiveau choisi (1/2/3)", choices=["1", "2", "3"])
    noms_niveaux = {"1": "strict", "2": "léger", "3": "souple"}
    print(f"  → Niveau sélectionné : {noms_niveaux[niveau]}")

    # Fichier source
    input_file = ask("\nFichier contenant les titres à rechercher", default="titres.csv")
    input_path = Path(input_file)
    if not input_path.exists():
        print(f"[ERREUR] Fichier introuvable : {input_path}")
        sys.exit(1)

    enc   = detect_encoding(input_path)
    delim = detect_delimiter(input_path, enc)
    print(f"  Encodage : {enc} | Séparateur : {repr(delim)}")

    # Lecture des colonnes
    with open(input_path, newline="", encoding=enc) as f:
        reader  = csv.reader(f, delimiter=delim)
        headers = next(reader)

    print(f"\n  Colonnes disponibles :")
    for i, h in enumerate(headers):
        letter = ""
        n = i + 1
        while n > 0:
            n, r = divmod(n - 1, 26)
            letter = chr(65 + r) + letter
        print(f"    {letter} ({i+1}) — {h}")

    col_input = ask("\nColonne contenant les titres (ex: A, B, 1, 2...)")
    col_input = col_input.strip().upper()
    if col_input.isdigit():
        col_index = int(col_input) - 1
    else:
        index = 0
        for char in col_input:
            index = index * 26 + (ord(char) - ord("A") + 1)
        col_index = index - 1

    if col_index < 0 or col_index >= len(headers):
        print(f"[ERREUR] Colonne '{col_input}' hors limites.")
        sys.exit(1)
    col_name = headers[col_index]
    print(f"  → Colonne sélectionnée : {col_name}")

    # Délimiteur de sortie : celui de la source, pour que l'aller-retour soit
    # neutre (voir le commentaire de DELIMITEUR_SORTIE en haut du fichier).
    if DELIMITEUR_SORTIE is not None:
        delim_out = DELIMITEUR_SORTIE
    elif len(headers) > 1:
        delim_out = delim
    else:
        delim_out = DELIMITEUR_DEFAUT

    # Mode de sortie
    print("\nModes de sortie disponibles :")
    print("  1 — Un seul fichier  : toutes les lignes dans l'ordre d'origine,")
    print(f"                         non-trouvés marqués '{MARQUEUR_MANQUANT}'")
    print("  2 — Deux fichiers    : trouvés d'un côté, manquants de l'autre")
    mode = ask_int("\nMode choisi (1/2)", choices=["1", "2"])
    noms_modes = {"1": "fichier unique", "2": "deux fichiers"}
    print(f"  → Mode sélectionné : {noms_modes[mode]}")

    # Nom de sortie
    default_out = f"match_{noms_niveaux[niveau]}"
    output_name = ask("Nom de base des fichiers de sortie (sans .csv)", default=default_out)
    output_name = output_name.removesuffix(".csv")

    if mode == "1":
        out_single = input_path.parent / f"{output_name}.csv"
        out_found = out_missing = None
    else:
        out_single  = None
        out_found   = input_path.parent / f"{output_name}_found.csv"
        out_missing = input_path.parent / f"{output_name}_missing.csv"

    print()
    print("─" * 55)
    print(f"  Item set          : {item_set_id}")
    print(f"  Niveau            : {noms_niveaux[niveau]}")
    print(f"  Mode de sortie    : {noms_modes[mode]}")
    print(f"  Fichier source    : {input_path.name}")
    print(f"  Colonne titres    : {col_name}")
    note = "" if delim_out == delim else "  ⚠ différent de la source"
    print(f"  Délimiteur sortie : {repr(delim_out)}{note}")
    if mode == "1":
        print(f"  Résultat → {out_single.name}")
    else:
        print(f"  Trouvés → {out_found.name}")
        print(f"  Manquants → {out_missing.name}")
    print("─" * 55)

    confirm = ask("\nLancer la correspondance ? [o/n]", default="o")
    if confirm.lower() not in ("o", "y", "oui", "yes"):
        print("Annulé.")
        sys.exit(0)

    # Chargement item set
    db_items = load_item_set(item_set_id)
    if not db_items:
        print("[ERREUR] Aucun item chargé depuis l'item set.")
        sys.exit(1)

    # Lecture titres source
    with open(input_path, newline="", encoding=enc) as f:
        reader = csv.reader(f, delimiter=delim)
        next(reader)  # sauter en-tête
        source_rows = []
        for raw in reader:
            if not any(cell.strip() for cell in raw):
                source_rows.append({k: "" for k in headers})
            else:
                row_dict = dict(zip(headers, raw))
                for k in headers:
                    if k not in row_dict:
                        row_dict[k] = ""
                source_rows.append(row_dict)

    total = len(source_rows)
    print(f"\nTraitement de {total} lignes...\n")

    # Noms des colonnes ajoutées — dédoublonnés si le fichier source
    # possède déjà une colonne du même nom (o:id, titre_omeka, score).
    ajouts = []
    pris   = list(headers)
    for nom in ("o:id", "titre_omeka", "score"):
        final = nom
        n = 2
        while final in pris:
            final = f"{nom}_{n}"
            n += 1
        pris.append(final)
        ajouts.append(final)
    COL_OID, COL_TITRE, COL_SCORE = ajouts

    if ajouts != ["o:id", "titre_omeka", "score"]:
        print(f"  ℹ Colonnes ajoutées renommées pour éviter une collision : "
              f"{', '.join(ajouts)}\n")

    found_rows   = []
    missing_rows = []
    all_rows     = []   # mode fichier unique : ordre d'origine préservé
    stats = {"trouve": 0, "manquant": 0, "vide": 0,
             "lignes_multi": 0, "entrees": 0}

    # Fonction de correspondance selon le niveau choisi
    matcher = {"1": match_strict, "2": match_leger, "3": match_souple}[niveau]

    for idx, row in enumerate(source_rows, 1):
        cellule  = (row.get(col_name) or "").strip()
        entrees  = split_entrees(cellule)

        apercu = cellule[:54] + (f"  ({len(entrees)})" if len(entrees) > 1 else "")
        print(f"[{idx}/{total}] {apercu:<62}", end="\r")

        new_row = dict(row)

        if not entrees:
            stats["vide"] += 1
            new_row[COL_OID]   = ""
            new_row[COL_TITRE] = ""
            new_row[COL_SCORE] = ""
            all_rows.append(new_row)
            continue

        if len(entrees) > 1:
            stats["lignes_multi"] += 1

        # Une correspondance par entrée. Les listes gardent la même longueur
        # que `entrees` pour que les positions restent alignées en sortie.
        oids, titres, scores = [], [], []

        for entree in entrees:
            stats["entrees"] += 1
            item, score = matcher(normalize(entree),
                                  normalize_compare(entree),
                                  db_items)

            if item:
                oids.append(item["oid"])
                titres.append(item["title"])
                scores.append(score)
                found_rows.append({
                    "ligne":        idx,
                    "titre_source": entree,
                    "o:id":         item["oid"],
                    "titre_omeka":  item["title"],
                    "score":        score,
                    "niveau":       noms_niveaux[niveau],
                })
                stats["trouve"] += 1
            else:
                oids.append(MARQUEUR_MANQUANT)
                titres.append("")
                scores.append(score)
                missing_rows.append({
                    "ligne":          idx,
                    "titre_source":   entree,
                    "meilleur_score": score,
                })
                stats["manquant"] += 1

        new_row[COL_OID]   = joindre_entrees(oids)
        new_row[COL_TITRE] = joindre_entrees(titres)
        new_row[COL_SCORE] = joindre_entrees(scores)
        all_rows.append(new_row)

    print()  # saut de ligne après \r

    if mode == "1":
        # Écriture fichier unique (ordre d'origine préservé)
        out_fieldnames = list(headers) + ajouts
        with open(out_single, "w", newline="", encoding=ENCODING) as f:
            writer = csv.DictWriter(f, fieldnames=out_fieldnames, delimiter=delim_out)
            writer.writeheader()
            writer.writerows(all_rows)
    else:
        # Écriture found
        with open(out_found, "w", newline="", encoding=ENCODING) as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["ligne", "titre_source", "o:id", "titre_omeka",
                            "score", "niveau"],
                delimiter=delim_out
            )
            writer.writeheader()
            writer.writerows(found_rows)

        # Écriture missing
        with open(out_missing, "w", newline="", encoding=ENCODING) as f:
            writer = csv.DictWriter(
                f,
                fieldnames=["ligne", "titre_source", "meilleur_score"],
                delimiter=delim_out
            )
            writer.writeheader()
            writer.writerows(missing_rows)

    # Résumé
    print(f"{'─'*55}")
    print(f"Lignes lues           : {total}")
    print(f"  dont multi-entrées  : {stats['lignes_multi']}")
    print(f"  dont vides          : {stats['vide']}")
    print(f"Titres comparés       : {stats['entrees']}")
    print(f"  Trouvés             : {stats['trouve']}")
    print(f"  Non trouvés         : {stats['manquant']}")
    print(f"\nFichier(s) généré(s) :")
    if mode == "1":
        print(f"  {out_single}   ({len(all_rows)} lignes)")
    else:
        print(f"  {out_found}")
        print(f"  {out_missing}")


if __name__ == "__main__":
    main()
