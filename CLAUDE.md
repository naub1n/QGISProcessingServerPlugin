# CLAUDE.md

Contexte du projet pour Claude Code. Le README décrit les fonctionnalités côté utilisateur.

## Objectif

Plugin QGIS (Python, PyQt via `qgis.PyQt`, QGIS >= 3.28, compatible Qt6) qui pilote un **serveur QGIS
Processing exposé en OGC API Processes** : consultation et création de jobs, de planifications, envoi
de l'exécution d'un algorithme depuis la fenêtre Processing, publication de modèles `.model3`.
Les textes de l'interface, les commentaires et la documentation sont en **français**.

Il n'y a ni build, ni tests automatisés, ni linter configuré. Le plugin se teste dans QGIS en liant
`qgis_processing_server_manager/` dans le dossier des plugins du profil.

## Structure

```
qgis_processing_server_manager/
  plugin.py                      Classe du plugin : menu, bouton de barre d'outils, installation/retrait de l'intégration Processing
  metadata.txt                   Métadonnées QGIS (version, auteur, etc.)
  core/settings.py               ServerSettings (dataclass) lue/écrite dans QgsSettings, clé QGISProcessingServerManager/
  api/client.py                  ApiClient : tout le HTTP (QgsBlockingNetworkRequest), ApiError, CheckResult
  gui/main_dialog.py             Fenêtre principale : onglets Jobs, Planifications, Connexion (ListDetailTab générique)
  gui/job_dialog.py              Création de job + AlgorithmParametersForm (algorithme + paramètres JSON, partagé avec les planifications)
  gui/schedule_dialog.py         Création de planification
  gui/processing_integration.py  Bouton « Exécuter sur le serveur ... » ajouté à processing.gui.AlgorithmDialog
  gui/model_publish.py           Action « Publier le modèle sur le serveur ... » du menu contextuel des modèles
  gui/script_publish.py          Action « Publier le script sur le serveur ... » du menu contextuel des scripts
  gui/widgets.py                 JsonEdit, make_table/fill_table (cellule `(texte, clé de tri)` possible), FilterBar, run_api, confirm_prerequisites, format_checks
docs/server-checks.md            Contrat des vérifications côté serveur
```

## API serveur (état actuel)

Préfixe OGC API configurable (`/oapi` par défaut) ; préfixe des planifications séparé (`/schedules`).

| Usage | Appel |
|-------|-------|
| Liste / détail des jobs | `GET /oapi/jobs`, `GET /oapi/jobs/{jobId}` |
| Créer un job | `POST /oapi/processes/{algorithme}/execution`, corps `{"inputs": <paramètres>, "outputs"?, "response"?, "subscriber"?}` |
| Liste des algorithmes | `GET /oapi/processes` → `{"processes": [{"id": ...}, ...]}` (contient aussi le process `qgis` et les modèles `model:<nom>`) |
| Un algorithme existe-t-il ? | `GET /oapi/processes/{algorithme}` : 200 présent, 404 absent |
| Publier un modèle | `POST /oapi/worker/models`, corps `{"name", "model3"}` (XML du modèle) |
| Publier un script | `POST /oapi/worker/scripts`, corps `{"name", "script"}` (source .py) (validé en usage, mais absent du README du serveur ; source retrouvée par `ScriptUtils.findAlgorithmSource(algorithm.name())`) |
| Planifications | `GET/POST /schedules`, `GET/DELETE /schedules/{id}`, `POST /schedules/{id}/enable` et `/disable` |

Points d'attention :
- **Ancienne API abandonnée** : un process unique `qgis` avec `inputs: {algorithm, parameters}`, et les endpoints
  `/oapi/worker/algorithms` (liste et vérification avec `exists`). Ne pas les réintroduire.
- Le process d'un job est l'identifiant de l'algorithme. Il contient `:` (laissé non encodé via
  `quote(..., safe=':')`) et peut contenir espaces et accents (ex. `model:Importer un référentiel`).
- Planifications : `create_schedule` envoie `process_id = <algorithme>` et `inputs = <paramètres>`. Ce contrat
  a été aligné sur celui des jobs **sans confirmation du serveur** : à revérifier si la création échoue.
- Pagination de `GET /oapi/processes` non vérifiée : si le serveur tronque la liste, la détection des
  algorithmes manquants à la publication d'un modèle sera faussée (prévoir `limit` ou le lien `next`).
- Les clés de réponse sont lues de façon tolérante (`first(job, "jobID", "jobId", "id")`, `processID`/`process_id`, etc.).

## Conventions et pièges

- Tous les appels réseau passent par `ApiClient._request` : synchrone, authentification via `auth_cfg` QGIS et
  en-têtes additionnels. Il lève `ApiError` (avec `.status`) pour HTTP >= 400, pour une redirection (Traefik OIDC)
  ou pour du HTML renvoyé à la place de JSON. Côté GUI, appeler l'API via `run_api` (curseur d'attente et boîte d'erreur).
- Vérification `CheckResult.status` : `ok`, `missing` (bloque l'envoi), `unknown` (confirmation demandée) — voir `confirm_prerequisites`.
- `AlgorithmDialogIntegration` **remplace** `AlgorithmDialog.__init__` de Processing : l'original est restauré dans `uninstall()`.
  L'installation est retentée sur `iface.initializationCompleted` si Processing n'est pas encore chargé. Toute erreur du
  bouton doit être journalisée, jamais empêcher l'ouverture de la fenêtre.
- `serialize_parameters` convertit les paramètres Processing en JSON (couches → source), donc la source doit être accessible du serveur.
- `FilterBar` (filtres par colonne) s'aligne sur l'en-tête du tableau via coordonnées globales : ne pas utiliser
  `mapTo` (la barre n'est pas un ancêtre de l'en-tête, crash QGIS). `fill_table` réactive `setStretchLastSection`
  après `resizeColumnsToContents`, sinon la dernière colonne rétrécit.
- Jobs : colonne Durée = fin - création (ou temps écoulé si `running`), tri par défaut sur Créé décroissant.
- Serveur compatible : https://github.com/naub1n/QGISProcessingServer_Test
- Le tableau des planifications n'est pas triable : les boutons de la colonne Actions sont des widgets de cellule.
- Identifiant de planification : `[A-Za-z0-9_-]+` uniquement.
- Style : annotations de type légères, dataclass pour les réglages, messages utilisateur en français.
- Le commit se fait sans push sauf demande explicite. Messages de commit en français, comme l'historique.
