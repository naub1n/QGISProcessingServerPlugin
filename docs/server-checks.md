# Vérification côté serveur

Le plugin interroge le serveur avant de créer un job ou une planification, pour
s'assurer que l'algorithme (y compris un modèle `model:<nom>`) est bien disponible.

Les endpoints sont sous le préfixe OGC API (`/oapi` par défaut) et soumis à la
même authentification que le reste de l'API.

| Méthode | Chemin | Rôle |
|---------|--------|------|
| GET | `/oapi/processes` | Liste des algorithmes disponibles (`{"processes": [{"id": ...}, ...]}`) |
| GET | `/oapi/processes/{algorithm_id}` | Description d'un algorithme ; `404` s'il n'existe pas |

## Règles appliquées par le plugin

1. `GET /processes/{algorithm}` (le `:` n'est pas encodé). Les modèles
   (`model:<nom>`) sont vérifiés par ce même appel.
2. `200` → présent. `404` → absent, envoi bloqué.
3. Toute autre erreur (réseau, 5xx, authentification) → vérification indisponible,
   confirmation demandée à l'utilisateur.
