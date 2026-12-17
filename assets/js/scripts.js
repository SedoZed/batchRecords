/* Catalogue des scripts.
 *
 * AJOUTER UN SCRIPT :
 *   1. déposer le fichier .py dans scripts/ ;
 *   2. ajouter une entrée ci-dessous. Sans `steps`, le script n'est proposé
 *      qu'en vue terminal ; avec `steps`, il l'est aussi en vue simplifiée.
 *
 * `steps` décrit, DANS L'ORDRE, les questions que pose le script. Chaque
 * `expect` est un extrait du texte de la question : avant de répondre, la vue
 * simplifiée vérifie que le script pose bien cette question. Si le script a
 * changé et que le formulaire n'a pas suivi, l'exécution est interrompue au
 * lieu de donner une mauvaise réponse — la vue terminal reste utilisable.
 *
 * Types de champ :
 *   text      saisie libre ; vide = valeur par défaut du script
 *   choice    choix exclusif parmi `options` (valeur envoyée = value)
 *   file      fichier déposé ; la réponse est son nom
 *   column    colonne du fichier `of`, lue avec les fonctions du script
 *   property  propriété Omeka, suggérée depuis l'API (saisie libre possible)
 *   itemset   item set Omeka, suggéré depuis l'API (saisie libre possible)
 *   confirm   récapitulatif affiché par le script, puis Lancer / Annuler
 */

export const SCRIPTS = [
    {
        file: 'match_titles.py',
        icon: '🔎',
        label: 'Titres → o:id',
        summary: "Retrouve l'o:id des titres d'un CSV dans un item set Omeka S.",
        steps: [
            { expect: "ID de l'item set Omeka S", type: 'itemset', name: 'itemset',
              label: 'Item set Omeka S', required: true,
              hint: "Les titres du CSV sont comparés aux items de cet item set." },
            { expect: 'Niveau choisi', type: 'choice', name: 'niveau', label: 'Niveau de comparaison',
              required: true, options: [
                { value: '1', label: 'Strict', hint: 'Correspondance exacte (casse, accents, ponctuation et mots grammaticaux ignorés)' },
                { value: '2', label: 'Léger', hint: 'Légères variations, ordre des mots (seuil 95)' },
                { value: '3', label: 'Souple', hint: 'Proximité générale (seuil 90)' },
            ] },
            { expect: 'Fichier contenant les titres', type: 'file', name: 'fichier',
              label: 'Fichier CSV des titres', required: true },
            { expect: 'Colonne contenant les titres', type: 'column', of: 'fichier', name: 'colonne',
              label: 'Colonne des titres', required: true,
              hint: 'Plusieurs titres par cellule possibles, séparés par « | » sans espaces.' },
            { expect: 'Mode choisi', type: 'choice', name: 'mode', label: 'Fichier(s) produit(s)',
              required: true, options: [
                { value: '1', label: 'Un seul fichier', hint: "Toutes les lignes dans l'ordre d'origine, non-trouvés marqués NON_TROUVE" },
                { value: '2', label: 'Deux fichiers', hint: 'Trouvés d’un côté, manquants de l’autre' },
            ] },
            { expect: 'Nom de base des fichiers de sortie', type: 'text', name: 'sortie',
              label: 'Nom des fichiers produits', suffix: '.csv',
              placeholder: v => `match_${{ 1: 'strict', 2: 'léger', 3: 'souple' }[v.niveau] || 'strict'}` },
            { expect: 'Lancer la correspondance', type: 'confirm' },
        ],
    },
    {
        file: 'oid_vers_prop.py',
        icon: '🏷️',
        label: 'o:id → propriété',
        summary: "Récupère, pour chaque o:id d'un CSV, la valeur d'une propriété Omeka S.",
        steps: [
            { expect: 'Fichier CSV source', type: 'file', name: 'fichier',
              label: 'Fichier CSV source', required: true },
            { expect: 'Colonne contenant les o:id', type: 'column', of: 'fichier', name: 'colonne',
              label: 'Colonne des o:id', required: true,
              hint: 'Plusieurs o:id par cellule possibles, séparés par « | ».' },
            { expect: 'Propriété à récupérer', type: 'property', name: 'propriete',
              label: 'Propriété à récupérer', required: true, placeholder: () => 'ex : dcterms:title' },
            { expect: 'Nom de la colonne de sortie', type: 'text', name: 'colonneSortie',
              label: 'Nom de la colonne ajoutée', placeholder: v => v.propriete || '' },
            { expect: 'Nom du fichier de sortie', type: 'text', name: 'sortie',
              label: 'Nom du fichier produit', suffix: '.csv',
              placeholder: v => v.propriete ? `nOPE_${v.propriete.replaceAll(':', '_')}` : 'nOPE_…' },
            { expect: 'Lancer la récupération', type: 'confirm' },
        ],
    },
    {
        file: 'items_par_date.py',
        icon: '📅',
        label: 'Items par date',
        summary: 'Extrait les items créés ou modifiés avant / après une date, en CSV pour CSV Import.',
        steps: [
            { expect: "ID de l'item set Omeka S", type: 'itemset', name: 'itemset',
              label: 'Item set Omeka S', required: true,
              hint: "Lu sur l’API réglée dans ⚙ Paramètres : pour copier depuis une autre base, c’est là qu’on la choisit." },
            { expect: 'Type choisi', type: 'choice', name: 'type', label: 'Items à extraire',
              required: true, options: [
                { value: '1', label: 'Créés après la date', hint: 'Fichier « nouveaux » — CSV Import : action Créer' },
                { value: '2', label: 'Créés avant la date', hint: 'Fichier « crees_avant »' },
                { value: '3', label: 'Modifiés après la date, mais créés avant', hint: 'Fichier « modifies » — CSV Import : action Remplacer, identifiant o:id' },
                { value: '4', label: 'Synchronisation', hint: 'Nouveaux + modifiés après la date, en deux fichiers' },
            ] },
            { expect: 'Date, heure de Paris', type: 'datetime', name: 'date',
              label: 'Date (heure de Paris)', required: true,
              hint: '« Après » inclut cette date, « avant » l’exclut. Heure facultative (00:00 par défaut).' },
            { expect: 'Nom de base des fichiers de sortie', type: 'text', name: 'sortie',
              label: 'Nom des fichiers produits',
              placeholder: v => `items_${v.itemset || '…'}_${(v.date || '…').slice(0, 10)}` },
            { expect: "Lancer l'extraction", type: 'confirm' },
        ],
    },
];
