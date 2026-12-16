/* Valeurs par défaut de ce déploiement.
 *
 * Chaque utilisateur peut les remplacer dans « ⚙ Paramètres » : son réglage
 * est mémorisé dans son navigateur et passe avant celui-ci.
 *
 * NE JAMAIS mettre de clé d'API ici : ce fichier est versionné sur GitHub.
 */
export const DEFAULTS = {
    // Adresse de l'API Omeka S.
    //  - Chemin commençant par « / » : complété avec l'adresse du serveur qui
    //    sert la page (ex. https://10.10.10.10 + /omeka-s/api). À privilégier :
    //    aucune adresse de serveur dans le dépôt, rien à changer si elle change.
    //  - Adresse complète (https://…/api) : pour une API sur un autre serveur,
    //    qui doit alors autoriser les appels de cette page (CORS).
    apiBase: '/omeka-s/api',
};
