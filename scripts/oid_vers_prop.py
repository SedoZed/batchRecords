"""
fetch_property.py
-----------------
Pour chaque o:id contenu dans une colonne d'un fichier CSV,
interroge l'API Omeka S et récupère la valeur d'une propriété choisie.

Si la valeur est une Resource Omeka (lien vers un autre item),
retourne le o:title de cet item plutôt que son o:id.

Fichier généré :
    <titre_choisi>.csv   — fichier source enrichi de la colonne récupérée

Prérequis :
    pip install requests --break-system-packages

Usage :
    OMEKA_API_BASE=https://…/api python3 oid_vers_prop.py
"""

import csv
import os
import sys
import time
from pathlib import Path

import requests

# ─── CONFIGURATION ────────────────────────────────────────────────────────────

# Adresse de l'API : OBLIGATOIREMENT fournie par la variable d'environnement
# OMEKA_API_BASE. La page web la transmet depuis ses « Paramètres » ; en
# console : OMEKA_API_BASE=https://…/api python3 oid_vers_prop.py
# Aucune adresse par défaut : le script ne doit jamais interroger une API sans
# qu'on la lui ait désignée.
API_BASE = os.environ.get("OMEKA_API_BASE", "").strip().rstrip("/")
DELAI    = 0.15   # secondes entre requêtes API

# ─── CONSTANTES ───────────────────────────────────────────────────────────────

ENCODING = "utf-8-sig"

# Délimiteur des fichiers produits — même règle que match_titles.py.
#   None (défaut) — on réutilise celui du fichier source. Écrire en ";" un
#                   fichier entré en "," retire les guillemets devenus
#                   inutiles : "UNIV PARIS 8, VINCENNES" ressortirait sans
#                   protection et se scinderait à la relecture en virgules.
#   ";" ou ","     — pour forcer un délimiteur donné, en acceptant ce risque.
# Source mono-colonne : délimiteur indéterminable, on retombe sur
# DELIMITEUR_DEFAUT.
DELIMITEUR_SORTIE = None
DELIMITEUR_DEFAUT = ";"

# ─── CELLULES MULTI-O:ID ──────────────────────────────────────────────────────
#
# Une cellule "12|999|34" produit UNE position par o:id, dans le même ordre,
# comme match_titles.py :
#     "12|999|34"  →  "Paris 8|NON_TROUVE|Lab A ; Lab B"
#   - NON_TROUVE : aucun item (o:id inconnu d'Omeka, ou partie non numérique
#                  comme le NON_TROUVE laissé par match_titles.py)
#   - vide       : l'item existe mais n'a pas cette propriété
#   - " ; "      : sépare les valeurs multiples d'une même propriété
# Une cellule sans aucun o:id numérique reste vide, comme avant.
MARQUEUR_MANQUANT  = "NON_TROUVE"
SEPARATEUR_MULTI   = "|"
SEPARATEUR_VALEURS = " ; "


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
    Copie conforme de match_titles.py : chaque candidat est essayé avec
    csv.reader, et on retient celui qui produit plusieurs colonnes avec un
    nombre de champs constant d'une ligne à l'autre.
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

        coherentes = sum(1 for l in lignes if len(l) == n_cols)
        score = (coherentes / len(lignes)) * 100 + n_cols

        if score > meilleur_score:      # ">" strict : à égalité, l'ordre de
            meilleur_score = score      # `candidats` tranche
            meilleur = cand

    if meilleur is not None:
        return meilleur

    # Fichier mono-colonne : on renvoie le candidat le plus ABSENT du fichier,
    # pour qu'une cellule contenant ";" ou "," ne soit pas scindée à tort.
    texte = "".join(echantillon)
    return min(candidats, key=texte.count)


def col_to_index(col):
    """
    Convertit une lettre (A, B, C...) ou un chiffre ("1", "2"...)
    en index 0-based.
    """
    col = col.strip().upper()
    if col.isdigit():
        return int(col) - 1
    # Lettres style Excel : A=0, B=1, ..., Z=25, AA=26, etc.
    index = 0
    for char in col:
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index - 1


def ask(prompt, default=None):
    full = f"{prompt} [{default}] : " if default is not None else f"{prompt} : "
    while True:
        rep = input(full).strip()
        if rep:
            return rep
        if default is not None:
            return default
        print("  → La réponse ne peut pas être vide.")


# ─── APPELS API ───────────────────────────────────────────────────────────────

def get_item(oid):
    """Récupère un item Omeka S par son o:id. Retourne le JSON ou None."""
    try:
        r = requests.get(f"{API_BASE}/items/{oid}", timeout=10)
        if r.status_code == 404:
            return None
        r.raise_for_status()
        return r.json()
    except Exception as e:
        print(f"\n  [ERREUR API] o:id {oid} : {e}")
        return None


def extract_property_value(item, property_term):
    """
    Extrait la valeur d'une propriété depuis un item Omeka S.
    - Valeur littérale  → retourne @value
    - Valeur Resource   → retourne display_title (o:title de l'item lié)
    - Valeur URI        → retourne @id
    - Plusieurs valeurs → concaténées avec SEPARATEUR_VALEURS (" ; ")
      Le "|" est réservé aux positions des o:id dans la cellule.
    """
    values = item.get(property_term, [])
    if not values:
        return ""

    results = []
    for v in values:
        vtype = v.get("type", "")
        if vtype == "literal":
            results.append(v.get("@value", ""))
        elif vtype.startswith("resource"):
            title = v.get("display_title") or v.get("value_resource_name", "")
            results.append(title)
        elif vtype == "uri":
            results.append(v.get("@id", ""))
        else:
            results.append(v.get("@value") or v.get("display_title") or "")

    return SEPARATEUR_VALEURS.join(r for r in results if r)


# ─── PROGRAMME PRINCIPAL ──────────────────────────────────────────────────────

def main():
    if not API_BASE:
        print("[ERREUR] Adresse de l'API Omeka S non définie.")
        print("  Définir la variable d'environnement OMEKA_API_BASE, par exemple :")
        print(f"    OMEKA_API_BASE=https://exemple.org/api python3 {Path(sys.argv[0]).name}")
        sys.exit(1)

    print("=" * 50)
    print("  Récupération de propriété Omeka S")
    print("=" * 50)

    # Fichier source
    input_file = ask("\nFichier CSV source", default="ope_list.csv")
    input_path = Path(input_file)
    if not input_path.exists():
        print(f"[ERREUR] Fichier introuvable : {input_path}")
        sys.exit(1)

    # Détection encodage et séparateur
    enc   = detect_encoding(input_path)
    delim = detect_delimiter(input_path, enc)

    # Lecture du fichier pour afficher les colonnes disponibles
    with open(input_path, newline="", encoding=enc) as f:
        reader  = csv.reader(f, delimiter=delim)
        headers = next(reader)

    print(f"\n  Encodage : {enc} | Séparateur : {repr(delim)}")
    print(f"\n  Colonnes disponibles :")
    for i, h in enumerate(headers):
        # Conversion index → lettre Excel
        letter = ""
        n = i + 1
        while n > 0:
            n, r = divmod(n - 1, 26)
            letter = chr(65 + r) + letter
        print(f"    {letter} ({i+1}) — {h}")

    # Colonne contenant les o:id
    col_input = ask("\nColonne contenant les o:id (ex: A, B, 1, 2...)")
    col_index = col_to_index(col_input)
    if col_index < 0 or col_index >= len(headers):
        print(f"[ERREUR] Colonne '{col_input}' hors limites (1–{len(headers)}).")
        sys.exit(1)
    col_name = headers[col_index]
    print(f"  → Colonne sélectionnée : {col_name}")

    # Propriété à récupérer
    property_term = ask("\nPropriété à récupérer (ex: dcterms:title, dcterms:subject...)")

    # Nom de la colonne de sortie
    col_out_name = ask("Nom de la colonne de sortie", default=property_term)

    # Nom du fichier de sortie
    default_name = f"nOPE_{property_term.replace(':', '_')}"
    output_name  = ask("Nom du fichier de sortie (sans .csv, recommandé : nOPE_...)",
                       default=default_name)
    output_name  = output_name.removesuffix(".csv")
    output_path  = input_path.parent / f"{output_name}.csv"

    # Délimiteur de sortie : celui de la source (voir DELIMITEUR_SORTIE).
    if DELIMITEUR_SORTIE is not None:
        delim_out = DELIMITEUR_SORTIE
    elif len(headers) > 1:
        delim_out = delim
    else:
        delim_out = DELIMITEUR_DEFAUT

    # Colonne de sortie dédoublonnée, comme dans match_titles.py : si la source
    # possède déjà une colonne de ce nom (fréquent : "dcterms:title" dans un
    # export Omeka), l'écraser détruirait la donnée d'origine.
    col_out_demande = col_out_name
    n = 2
    while col_out_name in headers:
        col_out_name = f"{col_out_demande}_{n}"
        n += 1

    print()
    print("─" * 50)
    print(f"  Fichier source    : {input_path.name}")
    print(f"  Colonne o:id      : {col_name} ({col_input.upper()})")
    print(f"  Propriété         : {property_term}")
    print(f"  Colonne de sortie : {col_out_name}")
    if col_out_name != col_out_demande:
        print(f"                      ℹ renommée : '{col_out_demande}' existe déjà")
    note = "" if delim_out == delim else "  ⚠ différent de la source"
    print(f"  Délimiteur sortie : {repr(delim_out)}{note}")
    print(f"  Fichier généré    : {output_path.name}")
    print("─" * 50)

    confirm = ask("\nLancer la récupération ? [o/n]", default="o")
    if confirm.lower() not in ("o", "y", "oui", "yes"):
        print("Annulé.")
        sys.exit(0)

    print()

    # En-têtes : ceux déjà lus plus haut (comme match_titles.py). DictReader,
    # utilisé auparavant, sautait une éventuelle ligne vide initiale alors que
    # la boucle ci-dessous ne le fait pas : les deux lectures se décalaient.
    fieldnames = list(headers)

    # Lecture ligne par ligne pour préserver les lignes vides
    rows = []
    with open(input_path, newline="", encoding=enc) as f:
        reader = csv.reader(f, delimiter=delim)
        next(reader)  # sauter l'en-tête
        for raw in reader:
            if not any(cell.strip() for cell in raw):
                # Ligne vide : créer un dict vide
                rows.append({k: "" for k in fieldnames})
            else:
                row_dict = dict(zip(fieldnames, raw))
                # Compléter si moins de colonnes que prévu
                for k in fieldnames:
                    if k not in row_dict:
                        row_dict[k] = ""
                rows.append(row_dict)

    out_fieldnames = fieldnames + [col_out_name]
    final_rows = []
    # Deux unités distinctes : les LIGNES sans o:id exploitable, et les O:ID
    # interrogés (une cellule "12|34" en compte deux).
    stats = {"lignes_sans_oid": 0, "oids": 0,
             "ok": 0, "vide": 0, "introuvable": 0}

    total = len(rows)
    print(f"Traitement de {total} lignes...\n")

    for idx, row in enumerate(rows, 1):
        oid_raw = (row.get(col_name) or "").strip()
        print(f"[{idx}/{total}] o:id={oid_raw:<10}", end="\r")

        new_row = dict(row)

        # Plusieurs o:id possibles dans la cellule (séparés par |)
        oid_parts = [p.strip() for p in oid_raw.split("|") if p.strip()]

        if not oid_parts or not any(p.isdigit() for p in oid_parts):
            new_row[col_out_name] = ""
            stats["lignes_sans_oid"] += 1
            final_rows.append(new_row)
            continue

        # Une position par partie, pour rester aligné sur la cellule source.
        cell_values = []
        for oid in oid_parts:
            if not oid.isdigit():
                cell_values.append(MARQUEUR_MANQUANT)
                continue
            stats["oids"] += 1
            item = get_item(oid)
            if item is None:
                cell_values.append(MARQUEUR_MANQUANT)
                stats["introuvable"] += 1
            else:
                value = extract_property_value(item, property_term)
                cell_values.append(value)
                if value:
                    stats["ok"] += 1
                else:
                    stats["vide"] += 1
            time.sleep(DELAI)

        new_row[col_out_name] = SEPARATEUR_MULTI.join(cell_values)

        final_rows.append(new_row)

    print()  # saut de ligne après \r

    # Écriture
    with open(output_path, "w", newline="", encoding=ENCODING) as f:
        writer = csv.DictWriter(f, fieldnames=out_fieldnames, delimiter=delim_out)
        writer.writeheader()
        writer.writerows(final_rows)

    # Résumé
    print(f"{'─'*50}")
    print(f"Lignes traitées       : {total}")
    print(f"  dont sans o:id      : {stats['lignes_sans_oid']}")
    print(f"o:id interrogés       : {stats['oids']}")
    print(f"  Valeur récupérée    : {stats['ok']}")
    print(f"  Propriété vide      : {stats['vide']}")
    print(f"  Item introuvable    : {stats['introuvable']}")
    print(f"\nFichier généré : {output_path}")


if __name__ == "__main__":
    main()
