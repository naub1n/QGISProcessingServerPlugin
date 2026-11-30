"""Entrée « Publier le modèle sur le serveur ... » du menu contextuel des modèles (boîte à outils Processing)."""
import functools
import os
import tempfile

from qgis.core import QgsApplication, QgsProcessingAlgorithm, QgsProcessingModelAlgorithm
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.utils import iface

from ..api.client import ApiClient
from ..core.settings import ServerSettings
from .script_publish import read_script, script_path
from .widgets import process_exists, run_api

TITLE = "Publier le modèle"


def model_to_xml(model: QgsProcessingModelAlgorithm) -> str:
    """Sérialise le modèle au format .model3 (XML)."""
    handle, path = tempfile.mkstemp(suffix=".model3")
    os.close(handle)
    try:
        if not model.toFile(path):
            raise RuntimeError("Impossible de sérialiser le modèle.")
        with open(path, encoding="utf-8") as f:
            return f.read()
    finally:
        os.remove(path)


def is_hidden_native(algorithm_id: str) -> bool:
    """Algorithme natif masqué de la boîte à outils (FlagHideFromToolbox)."""
    if not algorithm_id.startswith("native:"):
        return False
    algorithm = QgsApplication.processingRegistry().algorithmById(algorithm_id)
    return algorithm is not None and bool(algorithm.flags() & QgsProcessingAlgorithm.FlagHideFromToolbox)


def missing_algorithms(model: QgsProcessingModelAlgorithm, available: set) -> list:
    """Identifiants des algorithmes utilisés par le modèle et absents du worker.

    Les algorithmes natifs masqués de la boîte à outils ne sont pas vérifiés.
    """
    used = {child.algorithmId() for child in model.childAlgorithms().values()}
    return sorted(alg_id for alg_id in used - available if not is_hidden_native(alg_id))


def plan_dependencies(model: QgsProcessingModelAlgorithm, available: set) -> tuple:
    """Prépare l'envoi des scripts et modèles utilisés par le modèle et absents du serveur.

    Retourne (dépendances, bloquants) : les dépendances sont des tuples (identifiant, type, contenu),
    ordonnés pour qu'un sous-modèle soit publié après ce qu'il utilise ; les bloquants sont les
    algorithmes absents qui ne peuvent pas être envoyés.
    """
    dependencies, blocking = [], []
    seen = {model.id()}

    def visit(current):
        for alg_id in missing_algorithms(current, available):
            if alg_id in seen:
                continue
            seen.add(alg_id)
            kind = alg_id.split(":", 1)[0]
            algorithm = None
            if kind in ("script", "model"):
                algorithm = QgsApplication.processingRegistry().algorithmById(alg_id)
            if algorithm is None:
                blocking.append(alg_id)
                continue
            try:
                if kind == "model":
                    visit(algorithm)
                    dependencies.append((alg_id, kind, model_to_xml(algorithm)))
                else:
                    path = script_path(algorithm)
                    if path:
                        dependencies.append((alg_id, kind, read_script(path)))
                    else:
                        blocking.append(f"{alg_id} (fichier source introuvable)")
            except Exception as e:
                blocking.append(f"{alg_id} ({e})")

    visit(model)
    return dependencies, blocking


def server_model_id(model: QgsProcessingModelAlgorithm) -> str:
    """Identifiant du modèle sur le serveur (y compris pour un modèle enregistré dans le projet)."""
    return f"model:{model.name()}"


def publish_model(parent, model: QgsProcessingModelAlgorithm) -> None:
    client = ApiClient(ServerSettings.load())
    model_id = server_model_id(model)

    exists = process_exists(parent, client, model_id, TITLE)
    if exists is None:
        return
    if exists:
        answer = QMessageBox.question(
            parent,
            TITLE,
            f"Le modèle « {model.displayName()} » existe déjà sur le serveur.\n\nLe remplacer ?",
        )
        if answer != QMessageBox.Yes:
            return

    available = run_api(parent, client.list_algorithm_ids)
    if available is None:
        return
    dependencies, blocking = plan_dependencies(model, available)
    if blocking:
        QMessageBox.critical(
            parent,
            TITLE,
            "Algorithmes absents du serveur et impossibles à envoyer :\n- "
            + "\n- ".join(blocking)
            + "\n\nPublication annulée, rien n'a été envoyé.",
        )
        return

    # La liste des algorithmes peut être incomplète : chaque dépendance est vérifiée avant tout envoi,
    # et celles qui existent déjà sur le serveur ne sont pas renvoyées
    to_send = []
    for dependency in dependencies:
        present = process_exists(parent, client, dependency[0], TITLE)
        if present is None:
            return
        if not present:
            to_send.append(dependency)
    dependencies = to_send

    try:
        xml = model_to_xml(model)
    except Exception as e:
        QMessageBox.critical(parent, TITLE, str(e))
        return

    published = []
    for alg_id, kind, content in dependencies + [(model_id, "model", xml)]:
        # Les dépendances à envoyer sont absentes du serveur : seul le modèle lui-même peut être à remplacer
        replace = exists and alg_id == model_id
        publish = client.publish_model if kind == "model" else client.publish_script
        send = functools.partial(publish, alg_id, content, replace)
        # Le tuple distingue le succès (même sans corps de réponse) de l'échec (None)
        if run_api(parent, lambda: (send(),)) is None:
            if published:
                QMessageBox.warning(
                    parent,
                    TITLE,
                    "Publication interrompue. Déjà envoyés sur le serveur :\n- " + "\n- ".join(published),
                )
            return
        published.append(alg_id)

    message = f"Modèle « {model.displayName()} » publié sur le serveur."
    if dependencies:
        message += "\n\nDépendances envoyées :\n- " + "\n- ".join(published[:-1])
    QMessageBox.information(parent, TITLE, message)


def make_context_action():
    """Crée l'action (import tardif : le plugin Processing peut ne pas être encore chargé)."""
    from processing.gui.ContextAction import ContextAction

    class PublishModelAction(ContextAction):
        def __init__(self):
            super().__init__()
            self.name = "Publier le modèle sur le serveur ..."

        def isEnabled(self):
            return isinstance(self.itemData, QgsProcessingAlgorithm) and self.itemData.provider().id() in (
                "model",
                "project",
            )

        def execute(self):
            publish_model(iface.mainWindow(), self.itemData)

    return PublishModelAction()
