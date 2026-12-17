"""
items_par_date.py
-----------------
Extrait les items d'un item set Omeka S selon leur date de création ou de
modification, au format CSV attendu par le module CSV Import d'une autre base.

Usage typique : reporter dans une base B (ex. serveur interne) ce qui a changé
dans une base A (ex. Infomaniak) depuis une date, sans tout réexporter.

Types d'extraction :
  1. Créés après la date        → fichier « nouveaux »   (CSV Import : Créer)
  2. Créés avant la date
  3. Modifiés après la date,    → fichier « modifies »   (CSV Import : Remplacer,
     mais créés avant              identifiant = o:id / Internal ID)
  4. Synchronisation : 1 + 3, en deux fichiers

« Après » inclut la date donnée, « avant » l'exclut : « créés avant le
2026-12-01 » et « créés après le 2026-12-01 » se partagent tous les items sans
recouvrement. La date est comprise à l'heure de Paris.

L'API ne sait pas filtrer par date : les items sont lus triés par date (les
plus proches de la date d'abord) et la lecture s'arrête dès qu'on la dépasse.
Si le serveur ne respecte pas le tri, le script s'en aperçoit et relit tout.

Fichiers produits (à côté du dossier courant) :
  <nom>_nouveaux.csv / <nom>_modifies.csv / <nom>_crees_avant.csv
  <nom>_liens_a_verifier.csv  — valeurs « lien vers un item » qui pointent
                                vers un item NOUVEAU : son o:id sera différent
                                dans la base cible, le lien est à refaire.

Ce que le CSV NE transporte PAS : les fichiers des médias (seul leur nombre est
indiqué), la visibilité et les annotations de chaque valeur, et bien sûr les
suppressions (un item supprimé n'apparaît plus dans l'API).

Prérequis :
    pip install requests --break-system-packages

Usage :
    OMEKA_API_BASE=https://…/api python3 items_par_date.py
"""

import csv
import os
import re
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import requests

# ─── CONFIGURATION ────────────────────────────────────────────────────────────

# Adresse de l'API : OBLIGATOIREMENT fournie par la variable d'environnement
# OMEKA_API_BASE. La page web la transmet depuis ses « Paramètres » ; en
# console : OMEKA_API_BASE=https://…/api python3 items_par_date.py
# Aucune adresse par défaut : le script ne doit jamais interroger une API sans
# qu'on la lui ait désignée.
API_BASE = os.environ.get("OMEKA_API_BASE", "").strip().rstrip("/")
DELAI    = 0.15   # secondes entre requêtes API
PAR_PAGE = 100

# ─── CONSTANTES ───────────────────────────────────────────────────────────────

# UTF-8 SANS BOM : CSV Import (PHP) lirait le BOM comme faisant partie du
# premier en-tête, et la colonne « o:id » ne serait plus reconnue.
ENCODING   = "utf-8"
DELIMITEUR = ","          # délimiteur par défaut de CSV Import

# Valeurs multiples d'une même colonne : à déclarer comme « multivalue
# separator » dans CSV Import (onglet Basic Settings).
SEPARATEUR_MULTI = "|"

# Colonnes techniques (hors propriétés).
COL_ID        = "o:id"          # fichier « modifies » : identifiant pour CSV Import
COL_ID_SOURCE = "o:id_source"   # fichiers de créations : o:id dans la base A,
                                # à NE PAS mapper sur l'ID interne (traçabilité)

TYPES = {
    "1": "créés après la date",
    "2": "créés avant la date",
    "3": "modifiés après la date (créés avant)",
    "4": "synchronisation : nouveaux + modifiés après la date",
}


# ─── DATES (heure de Paris) ───────────────────────────────────────────────────
#
# Règle de l'heure légale française (UE, en vigueur depuis 1996) : UTC+2 du
# dernier dimanche de mars 01:00 UTC au dernier dimanche d'octobre 01:00 UTC,
# UTC+1 le reste de l'année. Appliquée directement plutôt que via zoneinfo,
# qui exige la base « tzdata » absente du navigateur et de Windows.

def _dernier_dimanche(annee, mois):
    d = datetime(annee, mois + 1, 1) - timedelta(days=1) if mois < 12 else datetime(annee, 12, 31)
    return d - timedelta(days=(d.weekday() + 1) % 7)


def paris_vers_utc(dt_local):
    """Heure de Paris (naïve) → datetime UTC."""
    a = dt_local.year
    # Bornes en heure locale. Les heures 02:xx de mars n'existent pas et celles
    # d'octobre existent deux fois : même convention que zoneinfo (heure d'hiver
    # pour les premières, première occurrence — heure d'été — pour les secondes).
    debut_ete = _dernier_dimanche(a, 3).replace(hour=3)    # 03:00 CEST (= 01:00 UTC)
    fin_ete   = _dernier_dimanche(a, 10).replace(hour=3)   # 03:00 CEST → 02:00 CET
    decalage = 2 if debut_ete <= dt_local < fin_ete else 1
    return (dt_local - timedelta(hours=decalage)).replace(tzinfo=timezone.utc)


def lire_date(texte):
    """« AAAA-MM-JJ » ou « AAAA-MM-JJ HH:MM » (heure de Paris) → datetime UTC.
    Retourne None si le format est invalide."""
    texte = texte.strip().replace("T", " ")
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return paris_vers_utc(datetime.strptime(texte, fmt))
        except ValueError:
            continue
    return None


def date_omeka(valeur):
    """{"@value": "2024-03-01T10:00:00+00:00"} → datetime UTC, ou None."""
    if not valeur:
        return None
    texte = valeur.get("@value") if isinstance(valeur, dict) else valeur
    if not texte:
        return None
    try:
        dt = datetime.fromisoformat(texte.replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def afficher(dt_utc):
    """datetime UTC → « AAAA-MM-JJ HH:MM » heure de Paris, pour l'affichage."""
    if dt_utc is None:
        return "—"
    naif = dt_utc.replace(tzinfo=None)
    # Conversion inverse : on essaie +1 puis +2 et on garde celui qui reboucle.
    for h in (2, 1):
        local = naif + timedelta(hours=h)
        if paris_vers_utc(local) == dt_utc:
            return local.strftime("%Y-%m-%d %H:%M")
    return (naif + timedelta(hours=1)).strftime("%Y-%m-%d %H:%M")


# ─── UTILITAIRES ──────────────────────────────────────────────────────────────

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


def get_json(url, params=None):
    r = requests.get(url, params=params, timeout=20)
    r.raise_for_status()
    return r.json()


# Libellés des modèles et termes des classes : une requête par identifiant,
# mises en cache (un item set n'en utilise en général que quelques-uns).
_cache = {}

def libelle_ref(ref, ressource, champ):
    """{"o:id": 3} → valeur du champ de /api/<ressource>/3, ou "" si absent."""
    if not ref or ref.get("o:id") is None:
        return ""
    cle = (ressource, ref["o:id"])
    if cle not in _cache:
        try:
            _cache[cle] = get_json(f"{API_BASE}/{ressource}/{ref['o:id']}").get(champ, "") or ""
        except Exception as e:
            print(f"\n  [AVERTISSEMENT] {ressource}/{ref['o:id']} illisible : {e}")
            _cache[cle] = str(ref["o:id"])
        time.sleep(DELAI)
    return _cache[cle]


# ─── LECTURE TRIÉE AVEC ARRÊT ANTICIPÉ ────────────────────────────────────────

def lire_items(item_set_id, champ, ordre, garder, arreter, etiquette):
    """
    Lit les items de l'item set triés par `champ` (created / modified) dans
    l'`ordre` donné (asc / desc), garde ceux pour lesquels garder(item) est
    vrai, et s'arrête au premier item pour lequel arreter(item) est vrai.

    Garde-fou : si l'ordre reçu n'est pas celui demandé (serveur qui ignore
    sort_by), l'arrêt anticipé est désactivé et tout l'item set est lu.
    Retourne (items gardés, nombre d'items lus, tri respecté ?).
    """
    cle_date = "o:created" if champ == "created" else "o:modified"
    gardes, lus, page = [], 0, 1
    precedent, tri_ok, fini = None, True, False
    print(f"\nLecture des items ({etiquette})...")
    while not fini:
        try:
            data = get_json(f"{API_BASE}/items", params={
                "item_set_id": item_set_id, "sort_by": champ, "sort_order": ordre,
                "per_page": PAR_PAGE, "page": page})
        except Exception as e:
            print(f"\n  [ERREUR API] page {page} : {e}")
            sys.exit(1)
        if not data:
            break
        # 1) Contrôle de l'ordre sur TOUTE la page avant toute décision d'arrêt :
        #    un serveur qui ignorerait le tri serait ainsi repéré avant qu'un
        #    arrêt prématuré ne fasse manquer des items. Les dates absentes sont
        #    classées à part par la base : seules les dates présentes comptent.
        if tri_ok:
            for item in data:
                d = date_omeka(item.get(cle_date))
                if d is None:
                    continue
                if precedent is not None and ((ordre == "desc" and d > precedent) or (ordre == "asc" and d < precedent)):
                    tri_ok = False
                    print(f"\n  ⚠ Le serveur ne trie pas par {champ} : lecture complète de l'item set.")
                    break
                precedent = d
        # 2) Sélection, et arrêt dès qu'on a dépassé la date (si le tri est fiable)
        for item in data:
            lus += 1
            if garder(item):
                gardes.append(item)
            elif tri_ok and arreter(item):
                fini = True
                break
        print(f"  Page {page} — {lus} items lus, {len(gardes)} retenus...", end="\r")
        page += 1
        time.sleep(DELAI)
    print(f"\n  ✓ {lus} items lus, {len(gardes)} retenus.")
    return gardes, lus, tri_ok


# ─── CONVERSION EN LIGNES CSV ─────────────────────────────────────────────────

def colonne_valeur(terme, v):
    """
    Nom de colonne et texte d'une valeur, selon son type :
      littéral       → « dcterms:title » ou « dcterms:title @fr » (langue)
      URI            → « dcterms:subject (uri) », texte « URI libellé »
                       (format compris par CSV Import pour le type URI)
      lien Omeka     → « dcterms:isPartOf (ressource) », texte = o:id lié
      autre type     → « terme (type) », texte = @value
    Une colonne par (propriété, type, langue) : CSV Import règle le type de
    données et la langue colonne par colonne.
    """
    vtype = v.get("type", "literal")
    if vtype == "literal":
        lang = v.get("@language")
        return (f"{terme} @{lang}" if lang else terme), v.get("@value", "")
    if vtype == "uri":
        uri, label = v.get("@id", ""), v.get("o:label") or ""
        return f"{terme} (uri)", f"{uri} {label}".strip()
    if vtype.startswith("resource"):
        return f"{terme} (ressource)", str(v.get("value_resource_id", ""))
    return f"{terme} ({vtype})", str(v.get("@value") or v.get("@id") or "")


def item_vers_ligne(item, col_id):
    ligne = {
        col_id: str(item.get("o:id", "")),
        "o:created":  afficher(date_omeka(item.get("o:created"))),
        "o:modified": afficher(date_omeka(item.get("o:modified"))),
        "o:is_public": "1" if item.get("o:is_public", True) else "0",
        "o:resource_class": libelle_ref(item.get("o:resource_class"), "resource_classes", "o:term"),
        "o:resource_template": libelle_ref(item.get("o:resource_template"), "resource_templates", "o:label"),
        "o:item_set": SEPARATEUR_MULTI.join(str(s.get("o:id")) for s in item.get("o:item_set") or []),
        "nb_medias": str(len(item.get("o:media") or [])),
    }
    liens, multi_suspects = [], 0
    valeurs = {}
    for terme, vals in item.items():
        if ":" not in terme or terme.startswith("o:") or not isinstance(vals, list):
            continue
        for v in vals:
            if not isinstance(v, dict) or "type" not in v:
                continue
            col, texte = colonne_valeur(terme, v)
            if SEPARATEUR_MULTI in texte:
                multi_suspects += 1
            valeurs.setdefault(col, []).append(texte)
            if col.endswith(" (ressource)") and texte:
                liens.append((terme, texte))
    for col, vs in valeurs.items():
        ligne[col] = SEPARATEUR_MULTI.join(vs)
    return ligne, liens, multi_suspects


COLONNES_FIXES = ["o:created", "o:modified", "o:is_public", "o:resource_class",
                  "o:resource_template", "o:item_set", "nb_medias"]


def ordre_colonnes(lignes, col_id):
    """Colonnes fixes d'abord, puis les propriétés par ordre alphabétique,
    « dcterms:title » en tête pour la lisibilité."""
    props = sorted({c for l in lignes for c in l} - set(COLONNES_FIXES) - {col_id},
                   key=lambda c: (not c.startswith("dcterms:title"), c))
    return [col_id] + COLONNES_FIXES + props


def ecrire_csv(chemin, lignes, col_id):
    colonnes = ordre_colonnes(lignes, col_id)
    with open(chemin, "w", newline="", encoding=ENCODING) as f:
        w = csv.DictWriter(f, fieldnames=colonnes, delimiter=DELIMITEUR, restval="")
        w.writeheader()
        w.writerows(lignes)
    return len(colonnes)


# ─── PROGRAMME PRINCIPAL ──────────────────────────────────────────────────────

def main():
    if not API_BASE:
        print("[ERREUR] Adresse de l'API Omeka S non définie.")
        print("  Définir la variable d'environnement OMEKA_API_BASE, par exemple :")
        print(f"    OMEKA_API_BASE=https://exemple.org/api python3 {Path(sys.argv[0]).name}")
        sys.exit(1)

    print("=" * 55)
    print("  Extraction d'items par date — Omeka S")
    print("=" * 55)

    item_set_id = ask("\nID de l'item set Omeka S")
    if not item_set_id.isdigit():
        print(f"[ERREUR] ID d'item set invalide : {item_set_id}")
        sys.exit(1)

    print("\nTypes d'extraction disponibles :")
    print("  1 — Créés après la date      (fichier « nouveaux »)")
    print("  2 — Créés avant la date")
    print("  3 — Modifiés après la date, mais créés avant  (fichier « modifies »)")
    print("  4 — Synchronisation : 1 + 3, en deux fichiers")
    type_ext = ask_int("\nType choisi (1/2/3/4)", choices=["1", "2", "3", "4"])
    print(f"  → {TYPES[type_ext]}")

    while True:
        texte = ask("\nDate, heure de Paris (AAAA-MM-JJ ou AAAA-MM-JJ HH:MM)")
        date_ref = lire_date(texte)
        if date_ref:
            break
        print("  → Format attendu : 2026-12-01 ou 2026-12-01 14:30")
    print(f"  → {afficher(date_ref)} (heure de Paris) — « après » inclut cette date, « avant » l'exclut")

    jour = texte.strip()[:10]
    defaut = f"items_{item_set_id}_{jour}"
    output_name = ask("Nom de base des fichiers de sortie (sans .csv)", default=defaut)
    output_name = output_name.removesuffix(".csv")
    dossier = Path(".")
    fichiers = {}
    if type_ext in ("1", "4"):
        fichiers["nouveaux"] = dossier / f"{output_name}_nouveaux.csv"
    if type_ext == "2":
        fichiers["crees_avant"] = dossier / f"{output_name}_crees_avant.csv"
    if type_ext in ("3", "4"):
        fichiers["modifies"] = dossier / f"{output_name}_modifies.csv"
    fichier_liens = dossier / f"{output_name}_liens_a_verifier.csv"

    print()
    print("─" * 55)
    print(f"  API source        : {API_BASE}")
    print(f"  Item set          : {item_set_id}")
    print(f"  Extraction        : {TYPES[type_ext]}")
    print(f"  Date              : {afficher(date_ref)} (heure de Paris)")
    for cle, chemin in fichiers.items():
        print(f"  Fichier           : {chemin.name}")
    print("─" * 55)

    confirm = ask("\nLancer l'extraction ? [o/n]", default="o")
    if confirm.lower() not in ("o", "y", "oui", "yes"):
        print("Annulé.")
        sys.exit(0)

    cree = lambda it: date_omeka(it.get("o:created"))
    modif = lambda it: date_omeka(it.get("o:modified"))
    resultats, lus_total, tri_ok_partout = {}, 0, True

    # Créés après (≥ date) : du plus récent au plus ancien, arrêt au premier
    # item créé avant la date.
    if "nouveaux" in fichiers:
        items, lus, ok = lire_items(
            item_set_id, "created", "desc",
            garder=lambda it: cree(it) is not None and cree(it) >= date_ref,
            arreter=lambda it: cree(it) is not None and cree(it) < date_ref,
            etiquette="créés après la date")
        resultats["nouveaux"] = sorted(items, key=lambda it: it["o:id"])
        lus_total += lus; tri_ok_partout &= ok

    # Créés avant (< date) : du plus ancien au plus récent, arrêt au premier
    # item créé à la date ou après.
    if "crees_avant" in fichiers:
        items, lus, ok = lire_items(
            item_set_id, "created", "asc",
            garder=lambda it: cree(it) is not None and cree(it) < date_ref,
            arreter=lambda it: cree(it) is not None and cree(it) >= date_ref,
            etiquette="créés avant la date")
        resultats["crees_avant"] = sorted(items, key=lambda it: it["o:id"])
        lus_total += lus; tri_ok_partout &= ok

    # Modifiés après (≥ date) mais créés avant : tri par date de modification
    # décroissante. Un item jamais modifié a o:modified vide : il ne peut pas
    # être « modifié après », et la base classe ces items en fin de liste,
    # donc l'arrêt se fait au premier item modifié avant la date OU sans date.
    if "modifies" in fichiers:
        items, lus, ok = lire_items(
            item_set_id, "modified", "desc",
            garder=lambda it: modif(it) is not None and modif(it) >= date_ref
                              and cree(it) is not None and cree(it) < date_ref,
            arreter=lambda it: modif(it) is None or modif(it) < date_ref,
            etiquette="modifiés après la date")
        resultats["modifies"] = sorted(items, key=lambda it: it["o:id"])
        lus_total += lus; tri_ok_partout &= ok

    # Conversion et écriture
    ids_nouveaux = {str(it["o:id"]) for it in resultats.get("nouveaux", [])}
    liens_a_verifier, multi_suspects_total, avec_medias = [], 0, 0
    print()
    for cle, chemin in fichiers.items():
        col_id = COL_ID if cle == "modifies" else COL_ID_SOURCE
        lignes = []
        for it in resultats[cle]:
            ligne, liens, multi = item_vers_ligne(it, col_id)
            lignes.append(ligne)
            multi_suspects_total += multi
            if ligne["nb_medias"] != "0":
                avec_medias += 1
            for terme, cible in liens:
                if cible in ids_nouveaux:
                    liens_a_verifier.append({"fichier": chemin.name, "o:id": ligne[col_id],
                                             "propriete": terme, "o:id_lie": cible})
        n_col = ecrire_csv(chemin, lignes, col_id)
        print(f"  {chemin.name:<45} {len(lignes):>5} items, {n_col} colonnes")

    if liens_a_verifier:
        with open(fichier_liens, "w", newline="", encoding=ENCODING) as f:
            w = csv.DictWriter(f, fieldnames=["fichier", "o:id", "propriete", "o:id_lie"], delimiter=DELIMITEUR)
            w.writeheader()
            w.writerows(liens_a_verifier)
        print(f"  {fichier_liens.name:<45} {len(liens_a_verifier):>5} liens")

    # Résumé
    print(f"\n{'─'*55}")
    print(f"Items lus             : {lus_total}")
    for cle in fichiers:
        libelle = {"nouveaux": "Nouveaux", "crees_avant": "Créés avant", "modifies": "Modifiés"}[cle]
        print(f"  {libelle:<20}: {len(resultats[cle])}")
    if not tri_ok_partout:
        print("⚠ Tri non respecté par le serveur : item set lu en entier (résultat correct, plus lent).")
    if avec_medias:
        print(f"⚠ Items avec médias   : {avec_medias} — les fichiers ne sont PAS dans le CSV.")
    if liens_a_verifier:
        print(f"⚠ Liens à refaire     : {len(liens_a_verifier)} (vers des items nouveaux, voir le fichier)")
    if multi_suspects_total:
        print(f"⚠ Valeurs contenant « {SEPARATEUR_MULTI} » : {multi_suspects_total} — CSV Import les découperait.")
    print("\nCSV Import : séparateur de valeurs multiples « | », encodage UTF-8.")
    if "modifies" in fichiers:
        print("  « modifies » : action Remplacer, identifiant = colonne o:id (Internal ID).")
    if "nouveaux" in fichiers:
        print("  « nouveaux » : action Créer, NE PAS mapper o:id_source sur l'ID interne.")


if __name__ == "__main__":
    main()
