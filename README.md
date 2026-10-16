# QGIS Processing Server Manager (plugin)

Plugin QGIS pour gérer, depuis une interface graphique, les **jobs** et **planifications**
d'un serveur QGIS Processing exposé en OGC API Processes. Il permet aussi d'envoyer sur le serveur
l'exécution d'un algorithme depuis la fenêtre Processing, et de publier des modèles.

- QGIS 3.28 minimum, compatible Qt6 (`supportsQt6=True`). Plugin marqué expérimental.
- Serveur compatible : le plugin fonctionne avec le service côté serveur
  [QGISProcessingServer_Test](https://github.com/naub1n/QGISProcessingServer_Test).
- Code du plugin : [qgis_processing_server_manager/](qgis_processing_server_manager/).

## Fonctionnalités

### Fenêtre principale

Ouverte par l'entrée de menu **Extensions ▸ QGIS Processing Server Manager** ou par le bouton de la
barre d'outils. Elle contient trois onglets. À l'ouverture, l'onglet **Connexion** est affiché tant
qu'aucune URL de serveur n'est configurée.

**Onglet Jobs**
- Liste (`GET /oapi/jobs`) : identifiant, process, identifiant de planification (`scheduleID`), statut, dates de
  création et de fin, durée d'exécution (temps écoulé pour un job `running`), progression. Triée par défaut
  sur la date de création, du plus récent au plus ancien.
- Filtres par colonne (texte contenu, insensible à la casse) : une ligne de champs alignée sur les colonnes,
  présente aussi dans l'onglet Planifications.
- Détail JSON d'un job sélectionné (`GET /oapi/jobs/{jobId}`), dont son résultat.
- **Actualiser** et case **Actualisation auto** (toutes les 10 s ; elle se désactive en cas d'erreur
  et à la fermeture de la fenêtre). La sélection est conservée lors d'une actualisation.
- **Nouveau job…** : saisie de l'algorithme (ex. `native:httprequest`, `model:<nom>`), bouton
  **Vérifier sur le serveur**, paramètres au format JSON et options avancées (repliées) :
  - `outputs` (JSON),
  - `response` (`raw` ou `document`, sinon défaut du serveur),
  - `subscriber` : `successUri`, `inProgressUri`, `failedUri`.

  Création par `POST /oapi/processes/{algorithme}/execution`, le corps étant `{"inputs": <paramètres>}`
  (plus `outputs`, `response`, `subscriber` s'ils sont renseignés). L'identifiant du job créé est
  affiché lorsque le serveur le renvoie.

**Onglet Planifications**
- Liste (`GET /schedules`) : identifiant, process, déclencheur, arguments, état activé, prochaine
  exécution. Détail JSON (`GET /schedules/{id}`).
- Boutons par ligne : **Activer** (`POST /schedules/{id}/enable`), **Désactiver**
  (`POST /schedules/{id}/disable`) et **Supprimer** (`DELETE /schedules/{id}`, avec confirmation).
- **Nouvelle planification…** (`POST /schedules`) :
  - identifiant limité aux lettres, chiffres, `_` et `-`,
  - déclencheur `cron`, `interval` ou `date` (types APScheduler), avec un modèle de `trigger_args`
    pré-rempli qui suit le type choisi tant que l'utilisateur ne l'a pas modifié,
  - case **Activée**, algorithme, paramètres JSON et bouton **Vérifier sur le serveur**.
- Actualisation manuelle ou automatique, comme pour les jobs.

**Onglet Connexion**
- URL du serveur, préfixe OGC API (`/oapi` par défaut), préfixe des planifications (`/schedules`
  par défaut), configuration d'authentification QGIS, en-têtes additionnels (un par ligne,
  `Nom: valeur`) et délai d'attente (30 s par défaut).
- **Enregistrer** (réglages stockés dans `QgsSettings`, clé `QGISProcessingServerManager/`) et
  **Tester la connexion** (enregistre puis interroge la liste des jobs).

### Intégration à Processing

- **Fenêtre d'exécution d'un algorithme** : un bouton « Exécuter sur le serveur ... », à droite de
  « Exécuter comme processus de lot ... », ouvre un menu **Exécuter une seule fois** (crée un job)
  ou **Planifier** (ouvre la création de planification pré-remplie avec l'algorithme et ses
  paramètres). Les couches sont transmises par leur source : elle doit être accessible depuis le
  serveur. Le bouton n'apparaît pas dans les fenêtres « en place ».
- **Publication d'un modèle** : dans la boîte à outils Processing, le menu contextuel d'un modèle
  (fournisseurs « Modèles » et « Projet ») propose **Publier le modèle sur le serveur ...**. Le plugin
  vérifie si le modèle existe déjà (demande de confirmation avant remplacement), contrôle que tous
  ses algorithmes sont disponibles sur le serveur (`GET /oapi/processes`, sinon la publication est
  annulée), puis envoie le fichier `.model3` (`POST /oapi/worker/models`). Le modèle est ensuite
  exécutable via `model:<nom>`.
- **Publication d'un script** : le menu contextuel d'un script Processing (fournisseur « Scripts »)
  propose **Publier le script sur le serveur ...**. Le plugin vérifie si le script existe déjà
  (confirmation avant remplacement) puis envoie le fichier `.py` (`POST /oapi/worker/scripts`, corps
  `{"name", "script"}`). Le fichier source est retrouvé via `ScriptUtils.findAlgorithmSource` ;
  s'il est introuvable, un sélecteur de fichier est proposé.

### Process et vérifications serveur

- Le process d'un job est l'identifiant de l'algorithme (ex. `native:buffer`, `model:<nom>`).
- **Vérification avant création** d'un job ou d'une planification : `GET /oapi/processes/{algorithme}`.
  `200` = présent, `404` = absent (envoi bloqué), autre erreur = vérification indisponible
  (confirmation demandée). Voir [docs/server-checks.md](docs/server-checks.md).

### Authentification

Traefik (OIDC) protège l'API. Le plugin s'appuie sur une configuration d'authentification QGIS
(OAuth2 ou jeton Bearer), avec en secours des en-têtes personnalisés (`Authorization`, `Cookie`).
Une redirection vers le fournisseur d'identité, ou une page HTML renvoyée à la place du JSON, est
détectée et signalée.

## Installation (développement)

Lier ou copier le dossier `qgis_processing_server_manager/` dans le dossier des plugins du profil QGIS
(`%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\` sous Windows), puis activer le plugin.
L'URL du serveur et l'authentification se règlent dans l'onglet **Connexion**.
