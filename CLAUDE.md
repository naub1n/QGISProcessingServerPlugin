# CLAUDE.md

Contexte du projet pour Claude Code. Le README décrit les fonctionnalités côté utilisateur.

## Objectif

Plugin QGIS (Python, PyQt via `qgis.PyQt`, QGIS >= 3.28, compatible Qt6) qui pilote un **serveur QGIS
Processing exposé en OGC API Processes** : consultation et création de jobs, de planifications, envoi
de l'exécution d'un algorithme depuis la fenêtre Processing, publication de modèles `.model3`.
Les textes de l'interface, les commentaires et la documentation sont en **français**.

Il n'y a ni build, ni tests automatisés, ni linter configuré. Le plugin se teste dans QGIS en liant
`qgis_processing_server_manager/` dans le dossier des plugins du profil.

## Version 0.3 et projet lié

Serveur : https://github.com/naub1n/QGISProcessingServer_Test (son propre `CLAUDE.md`).

**La version 0.3 change complètement le fonctionnement côté serveur** : réécriture en FastAPI à la place de
pygeoapi, qui posait trop de difficultés (catalogue figé au démarrage, cloisonnement par monkeypatch...).
Le plugin vise le serveur de même version mineure (0.4 avec 0.4) : pas de compatibilité avec 0.1/0.2 à maintenir.

- **Le serveur fait foi** pour le contrat d'API (`/oapi/api`, `/schedules/api`, son `CLAUDE.md`) : tout
  changement côté serveur est répercuté dans le tableau « API serveur » ci-dessous.
- Les deux dépôts portent le même numéro de version mineure ; la version est dans `metadata.txt`.

## Structure

```
qgis_processing_server_manager/
  plugin.py                      Classe du plugin : menu, bouton de barre d'outils, installation/retrait de l'intégration Processing
  metadata.txt                   Métadonnées QGIS (version, auteur, etc.)
  core/settings.py               ServerSettings (dataclass) lue/écrite dans QgsSettings, clé QGISProcessingServerManager/
  api/client.py                  ApiClient : tout le HTTP (QgsBlockingNetworkRequest), ApiError, CheckResult
  gui/main_dialog.py             Fenêtre principale : onglets Jobs, Planifications, Connexion (ListDetailTab générique)
  gui/job_dialog.py              Création de job + AlgorithmParametersForm (algorithme + paramètres JSON, partagé avec les planifications)
  gui/schedule_dialog.py         Création et modification de planification (ScheduleDialog)
  gui/processing_integration.py  Bouton « Exécuter sur le serveur ... » ajouté à processing.gui.AlgorithmDialog
  gui/model_publish.py           Action « Publier le modèle sur le serveur ... » du menu contextuel des modèles
  gui/server_delete.py           Actions « Supprimer le modèle / script du serveur ... » du menu contextuel
  gui/script_publish.py          Action « Publier le script sur le serveur ... » du menu contextuel des scripts
  gui/widgets.py                 JsonEdit, make_table/fill_table (cellule `(texte, clé de tri)` possible), FilterBar, run_api, confirm_prerequisites, format_checks
docs/server-checks.md            Contrat des vérifications côté serveur
```

## API serveur (état actuel)

Préfixe OGC API configurable (`/oapi` par défaut) ; préfixe des planifications séparé (`/schedules`).

| Usage | Appel |
|-------|-------|
| Liste / détail des jobs | `GET /oapi/jobs`, `GET /oapi/jobs/{jobId}` |
| Résultat d'un job | `GET /oapi/jobs/{jobId}/results` (404 si pas encore prêt, 500 si le job a échoué) |
| Journal d'un job | `GET /oapi/jobs/{jobId}/logs` : texte brut, secrets masqués par le serveur (404 s'il n'existe pas) |
| Créer un job | `POST /oapi/processes/{algorithme}/execution`, corps `{"inputs": <paramètres>, "debug"?: true}` → toujours 201 + `Location`. Ne pas envoyer `outputs`, `response`, `subscriber` : le serveur 0.3 les ignore sans erreur (options retirées du plugin) |
| Liste des algorithmes | `GET /oapi/processes?limit=N` (réglage `processes_limit`, 1000 par défaut) → `{"processes": [{"id": ...}, ...]}` (modèles `model:<nom>` et scripts `script:<nom>` inclus) |
| Un algorithme existe-t-il ? | `GET /oapi/processes/{algorithme}` : 200 présent, 404 absent |
| Créer un modèle / script | `POST /oapi/processes`, `Content-Type: application/ogcapppkg+json`, corps `{"processDescription": {"id"}, "executionUnit": {"value"}}` ; `id` = `model:<nom>` ou `script:<nom>`, `value` = XML .model3 ou source .py (retrouvée par `ScriptUtils.findAlgorithmSource(algorithm.name())`) |
| Modifier un modèle / script | `PUT /oapi/processes/{id}`, même corps |
| Supprimer un modèle / script | `DELETE /oapi/processes/{id}` |
| Planifications | `GET /schedules?limit&offset&owner` (10 par défaut, `owner` pour les admins, lien `next`) → `{"schedules": [...]}` ; `POST /schedules` (201, `Location`) ; `GET/PUT/DELETE /schedules/{id}` (DELETE : 204) ; `GET /schedules/api` (OpenAPI public, non utilisé) |
| Corps d'une planification | `{"title"?, "processId", "inputs", "schedule": {"cron" \| "everySeconds" \| "at"}, "enabled"?, "debug"?}` ; réponse : mêmes champs plus `scheduleId`, `owner`, `nextRun`, `lastRun`, `lastError` |

Points d'attention :
- Dates des planifications et des jobs : **heure locale du serveur**, renvoyées avec leur décalage. Une date `at`
  saisie sans fuseau est locale au serveur ; `confirm_past_date` suppose le même fuseau sur le poste.
- Identité : le serveur lit les en-têtes posés par son reverse proxy et ne valide pas de jeton Bearer.
- **Ancienne API abandonnée** : un process unique `qgis` avec `inputs: {algorithm, parameters}`, et les endpoints
  `/oapi/worker/algorithms` (liste et vérification avec `exists`), `/oapi/worker/models` et `/oapi/worker/scripts`.
  Ne pas les réintroduire.
- Le process d'un job est l'identifiant de l'algorithme. Il contient `:` (laissé non encodé via
  `quote(..., safe=':')`) et peut contenir espaces et accents (ex. `model:Importer un référentiel`).
- Planifications : pas de route `enable`/`disable`. `set_schedule_enabled` relit puis renvoie tout le corps en `PUT`,
  ce qui recalcule la prochaine exécution (une date `at` passée s'exécute aussitôt, d'où `confirm_past_date`).
- `inputs` (jobs et planifications) : le serveur refuse les entrées inconnues, donc jamais de paramètres masqués.
  Une **destination** n'est envoyée que si l'utilisateur a saisi un chemin (pas `TEMPORARY_OUTPUT` ni `memory:`) :
  c'est un chemin du serveur, accepté seulement sous ses dossiers `OUTPUT_DIRS` (400 sinon).
- Le lien `next` de `GET /oapi/processes` n'est pas suivi : au-delà de `processes_limit`, la détection des
  algorithmes manquants à la publication d'un modèle sera faussée.
- Les clés de réponse sont lues de façon tolérante (`first(job, "jobID", "jobId", "id")`, `processID`/`process_id`, etc.).

## Conventions et pièges

- Tous les appels réseau passent par `ApiClient._request` : synchrone, authentification via `auth_cfg` QGIS et
  en-têtes additionnels. Il lève `ApiError` (avec `.status`) pour HTTP >= 400, pour une redirection (page de connexion)
  ou pour du HTML renvoyé à la place de JSON. Côté GUI, appeler l'API via `run_api` (curseur d'attente et boîte d'erreur).
- Vérification `CheckResult.status` : `ok`, `missing` (bloque l'envoi), `unknown` (confirmation demandée) — voir `confirm_prerequisites`.
- `AlgorithmDialogIntegration` **remplace** `AlgorithmDialog.__init__` de Processing : l'original est restauré dans `uninstall()`.
  L'installation est retentée sur `iface.initializationCompleted` si Processing n'est pas encore chargé. Toute erreur du
  bouton doit être journalisée, jamais empêcher l'ouverture de la fenêtre.
- Publication d'un modèle : les dépendances `script:` / `model:` absentes du serveur sont envoyées avant lui
  (récursivement, `plan_dependencies`) ; tout autre algorithme absent annule la publication.
  Les algorithmes `native:` marqués `FlagHideFromToolbox` ne sont pas vérifiés.
- `serialize_parameters` convertit les paramètres Processing en JSON (couches → source), donc la source doit être accessible du serveur.
  Un champ laissé vide peut valoir `NULL` (QVariant nul) et non `None` : il doit être retiré aussi, sinon
  `json.dumps(default=str)` envoie le texte `"NULL"`, que le serveur prend pour une valeur.
- `FilterBar` (filtres par colonne) s'aligne sur l'en-tête du tableau via coordonnées globales : ne pas utiliser
  `mapTo` (la barre n'est pas un ancêtre de l'en-tête, crash QGIS). `fill_table` réactive `setStretchLastSection`
  après `resizeColumnsToContents`, sinon la dernière colonne rétrécit.
- Jobs : colonne Durée = fin - création (ou temps écoulé si `running`), tri par défaut sur Créé décroissant.
- Serveur compatible : https://github.com/naub1n/QGISProcessingServer_Test
- Le tableau des planifications n'est pas triable : les boutons de la colonne Actions sont des widgets de cellule.
- L'identifiant de planification (`scheduleId`) est attribué par le serveur.
- Style : annotations de type légères, dataclass pour les réglages, messages utilisateur en français.
- Le commit se fait sans push sauf demande explicite. Messages de commit en français, comme l'historique.
