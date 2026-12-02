# QGIS Processing Server Manager (plugin)

Plugin QGIS pour gérer, depuis une interface graphique, les **jobs** et **planifications**
d'un serveur QGIS Processing exposé en OGC API Processes. Il permet aussi d'envoyer sur le serveur
l'exécution d'un algorithme depuis la fenêtre Processing, et de publier des modèles.

- QGIS 3.28 minimum, compatible Qt6 (`supportsQt6=True`). Plugin marqué expérimental.
- Serveur compatible : le plugin **0.4** fonctionne avec le service côté serveur
  [QGISProcessingServer_Test](https://github.com/naub1n/QGISProcessingServer_Test) **en version 0.4**.
- Code du plugin : [qgis_processing_server_manager/](qgis_processing_server_manager/).

## Version 0.3 : nouveau serveur

**La version 0.3 change complètement le fonctionnement côté serveur** : pygeoapi, qui posait trop de
difficultés (redémarrage nécessaire pour voir un modèle publié, cloisonnement des utilisateurs obtenu en
le modifiant à l'exécution...), est remplacé par un service FastAPI sur mesure. Le plugin 0.3 **n'est pas
compatible** avec les serveurs 0.1 et 0.2, et réciproquement : mettez les deux à jour ensemble.

Ce que cela change pour l'utilisateur du plugin :

- un modèle ou un script publié est disponible **immédiatement** ;
- la publication est ouverte à tout utilisateur authentifié, sauf si le serveur la réserve aux
  administrateurs ; la suppression devient possible ;
- les planifications ont un nouveau format et peuvent être modifiées ; celles du serveur 0.2 sont à recréer ;
- leurs dates sont en **heure locale du serveur** (et non plus en UTC) ;
- le processus générique `qgis` n'existe plus : un processus par algorithme ;
- le serveur ne valide plus lui-même les jetons Bearer : voir [Authentification](#authentification).

Le détail est dans le README du serveur.

## Fonctionnalités

### Fenêtre principale

Ouverte par l'entrée de menu **Extensions ▸ QGIS Processing Server Manager** ou par le bouton de la
barre d'outils. Elle contient trois onglets. À l'ouverture, l'onglet **Connexion** est affiché tant
qu'aucune URL de serveur n'est configurée.

**Onglet Jobs**
- Liste (`GET /oapi/jobs`) : identifiant, process, propriétaire (`owner`), identifiant de planification (`scheduleID`), statut, dates de
  création et de fin, durée d'exécution (temps écoulé pour un job `running`), progression. Triée par défaut
  sur la date de création, du plus récent au plus ancien.
- Filtres par colonne (texte contenu, insensible à la casse) : une ligne de champs alignée sur les colonnes,
  présente aussi dans l'onglet Planifications.
- Sous la liste, deux onglets remplis à la sélection d'un job :
  - **Informations** : détail JSON (`GET /oapi/jobs/{jobId}`) ;
  - **Résultat** : résultat du job (`GET /oapi/jobs/{jobId}/results`). Si le job est en attente, en cours,
    annulé ou en erreur, cet onglet l'indique (avec le message du serveur en cas d'erreur).
  - **Journal** : journal d'exécution complet (`GET /oapi/jobs/{jobId}/logs`), positionné sur la fin ; pour un
    job en cours, il est relu à chaque actualisation. Le texte peut être sélectionné et copié.
- **Actualiser** et case **Actualisation auto** (toutes les 10 s ; elle se désactive en cas d'erreur
  et à la fermeture de la fenêtre). La sélection est conservée lors d'une actualisation.
- **Nouveau job…** : saisie de l'algorithme (ex. `native:httprequest`, `model:<nom>`), bouton
  **Vérifier sur le serveur**, paramètres au format JSON et case **Mode debug (journal détaillé)**.

  Création par `POST /oapi/processes/{algorithme}/execution`, le corps étant `{"inputs": <paramètres>}`.
  En mode debug, le corps contient en plus `"debug": true`.
  L'exécution est toujours asynchrone ; l'identifiant du job créé est affiché lorsque le serveur le renvoie.

**Onglet Planifications**
- Liste (`GET /schedules?limit=100&offset=N`, toutes les pages sont lues) : identifiant, titre, process,
  propriétaire (`owner`), planification, état activé, prochaine et dernière exécution. Un administrateur voit
  les planifications de tous les utilisateurs et peut filtrer la colonne Propriétaire.
  Détail JSON (`GET /schedules/{id}`).
- Boutons par ligne : **Activer** et **Désactiver** (la planification est relue puis renvoyée en entier par
  `PUT /schedules/{id}`), **Modifier** (`PUT /schedules/{id}`) et **Supprimer** (`DELETE /schedules/{id}`,
  avec confirmation).
- **Nouvelle planification…** (`POST /schedules`, l'identifiant est attribué par le serveur) :
  - titre facultatif,
  - type **Cron** (5 champs), **Intervalle** (secondes) ou **Date unique** (ISO 8601), en heure locale du serveur,
  - case **Activée**, algorithme, paramètres JSON (sorties facultatives, en chemins du serveur), case **Mode debug** et bouton
    **Vérifier sur le serveur**.
- Corps de création et de modification :

  ```json
  {
    "title": "Tampon hebdomadaire",
    "processId": "native:buffer",
    "inputs": {"INPUT": "/data/communes.gpkg", "DISTANCE": 100},
    "schedule": {"cron": "0 6 * * 1"},
    "enabled": true
  }
  ```

  `schedule` contient exactement une clé parmi `cron`, `everySeconds` et `at`.
- Enregistrer ou réactiver une date unique passée provoque une exécution immédiate : une confirmation est
  demandée.
- Actualisation manuelle ou automatique, comme pour les jobs.

**Onglet Connexion**
- URL du serveur, préfixe OGC API (`/oapi` par défaut), préfixe des planifications (`/schedules`
  par défaut), configuration d'authentification QGIS, en-têtes additionnels (un par ligne,
  `Nom: valeur`), délai d'attente (30 s par défaut) et nombre maximal d'algorithmes listés (1000 par défaut,
  paramètre `limit` de `GET /oapi/processes`).
- **Enregistrer** (réglages stockés dans `QgsSettings`, clé `QGISProcessingServerManager/`) et
  **Tester la connexion** (enregistre puis interroge la liste des jobs).

### Intégration à Processing

- **Fenêtre d'exécution d'un algorithme** : un bouton « Exécuter sur le serveur ... », à droite de
  « Exécuter comme processus de lot ... », ouvre un menu **Exécuter une seule fois** (crée un job),
  **Exécuter une seule fois en mode debug** ou **Planifier** (ouvre la création de planification pré-remplie avec l'algorithme et ses
  paramètres). Les couches sont transmises par leur source : elle doit être accessible depuis le
  serveur. Un chemin de sortie saisi dans la fenêtre est envoyé tel quel : il doit désigner un **chemin du
  serveur**, dans un dossier qu'il autorise (`OUTPUT_DIRS`). Les sorties laissées temporaires, les paramètres
  masqués et les valeurs non renseignées ne sont pas envoyés. Le bouton n'apparaît pas dans les fenêtres « en place ».
- **Publication d'un modèle** : dans la boîte à outils Processing, le menu contextuel d'un modèle
  (fournisseurs « Modèles » et « Projet ») propose **Publier le modèle sur le serveur ...**. Le plugin
  vérifie si le modèle existe déjà (demande de confirmation avant remplacement) et contrôle que tous
  ses algorithmes sont disponibles sur le serveur (`GET /oapi/processes?limit=1000`, valeur réglable dans
  l'onglet Connexion ; les algorithmes natifs masqués de la boîte à outils, `FlagHideFromToolbox`,
  ne sont pas vérifiés). Les scripts (`script:`) et modèles (`model:`) manquants sont envoyés automatiquement
  avant le modèle, y compris ceux qu'utilisent les sous-modèles manquants. Si un autre algorithme manque,
  ou si la source d'un script est introuvable, la publication est annulée sans rien envoyer. Le fichier
  `.model3` est ensuite envoyé (`POST /oapi/processes` pour une création,
  `PUT /oapi/processes/model:<nom>` pour une modification). Le modèle est alors
  exécutable via `model:<nom>`.
- **Publication d'un script** : le menu contextuel d'un script Processing (fournisseur « Scripts »)
  propose **Publier le script sur le serveur ...**. Le plugin vérifie si le script existe déjà
  (confirmation avant remplacement) puis envoie le fichier `.py` (`POST /oapi/processes` pour une création,
  `PUT /oapi/processes/script:<nom>` pour une modification). Le fichier source est
  retrouvé via `ScriptUtils.findAlgorithmSource` ; s'il est introuvable, un sélecteur de fichier est proposé.
- **Corps de publication** (création et modification), en `Content-Type: application/ogcapppkg+json` :

  ```json
  {
    "processDescription": {"id": "script:mon_script"},
    "executionUnit": {"value": "<contenu du fichier .py ou .model3>"}
  }
  ```
- **Suppression** : le même menu contextuel propose **Supprimer le modèle du serveur ...** ou
  **Supprimer le script du serveur ...** (`DELETE /oapi/processes/{id}`, avec confirmation). Le fichier
  local est conservé.
- Avant tout `POST` ou `PUT`, la présence de chaque élément à envoyer (dépendances comprises) est vérifiée
  par `GET /oapi/processes/{id}` ; une dépendance déjà présente n'est pas renvoyée.
- Si la présence sur le serveur ne peut pas être vérifiée, la publication ou la suppression est annulée.

### Process et vérifications serveur

- Le process d'un job est l'identifiant de l'algorithme (ex. `native:buffer`, `model:<nom>`).
- **Vérification avant création** d'un job ou d'une planification : `GET /oapi/processes/{algorithme}`.
  `200` = présent, `404` = absent (envoi bloqué), autre erreur = vérification indisponible
  (confirmation demandée). Voir [docs/server-checks.md](docs/server-checks.md).

### Authentification

L'authentification dépend du déploiement du serveur, pas du plugin. Celui-ci s'appuie sur une configuration d'authentification QGIS
(OAuth2 ou jeton Bearer), avec en secours des en-têtes personnalisés (`Authorization`, `Cookie`).
Une redirection vers le fournisseur d'identité, ou une page HTML renvoyée à la place du JSON, est
détectée et signalée.

Le serveur 0.3 identifie l'utilisateur par les en-têtes que pose son reverse proxy. Un jeton Bearer envoyé
par le plugin doit donc être validé **par le proxy** ; le serveur ne le lit pas.

## Installation (développement)

Lier ou copier le dossier `qgis_processing_server_manager/` dans le dossier des plugins du profil QGIS
(`%APPDATA%\QGIS\QGIS3\profiles\default\python\plugins\` sous Windows), puis activer le plugin.
L'URL du serveur et l'authentification se règlent dans l'onglet **Connexion**.
