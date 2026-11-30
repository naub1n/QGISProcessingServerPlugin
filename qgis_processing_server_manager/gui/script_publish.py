"""Entrée « Publier le script sur le serveur ... » du menu contextuel des scripts (boîte à outils Processing)."""
import os

from qgis.core import QgsProcessingAlgorithm
from qgis.PyQt.QtWidgets import QFileDialog, QMessageBox
from qgis.utils import iface

from ..api.client import ApiClient
from ..core.settings import ServerSettings
from .widgets import process_exists, run_api

TITLE = "Publier le script"


def script_path(algorithm) -> str:
    """Chemin du fichier .py d'un script Processing (vide s'il est introuvable)."""
    try:
        from processing.script.ScriptUtils import findAlgorithmSource

        path = findAlgorithmSource(algorithm.name())
    except Exception:
        return ""
    return path if isinstance(path, str) and os.path.isfile(path) else ""


def scripts_folder() -> str:
    try:
        from processing.script.ScriptUtils import ScriptUtils

        folders = ScriptUtils.scriptsFolders()
        return folders[0] if folders else ""
    except Exception:
        return ""


def read_script(path: str) -> str:
    """Source d'un fichier de script. Lève OSError / UnicodeError."""
    with open(path, encoding="utf-8") as f:
        return f.read()


def publish_script(parent, algorithm: QgsProcessingAlgorithm) -> None:
    path = script_path(algorithm)
    if not path:
        path, _ = QFileDialog.getOpenFileName(
            parent,
            f"Fichier source du script « {algorithm.displayName()} »",
            scripts_folder(),
            "Scripts Python (*.py)",
        )
        if not path:
            return
    try:
        source = read_script(path)
    except (OSError, UnicodeError) as e:
        QMessageBox.critical(parent, TITLE, f"Lecture impossible : {e}")
        return

    client = ApiClient(ServerSettings.load())
    exists = process_exists(parent, client, algorithm.id(), TITLE)
    if exists is None:
        return
    if exists:
        answer = QMessageBox.question(
            parent,
            TITLE,
            f"Le script « {algorithm.displayName()} » existe déjà sur le serveur.\n\nLe remplacer ?",
        )
        if answer != QMessageBox.Yes:
            return

    # Le tuple distingue le succès (même sans corps de réponse) de l'échec (None)
    if run_api(parent, lambda: (client.publish_script(algorithm.id(), source, exists),)) is None:
        return
    QMessageBox.information(parent, TITLE, f"Script « {algorithm.displayName()} » publié sur le serveur.")


def make_context_action():
    """Crée l'action (import tardif : le plugin Processing peut ne pas être encore chargé)."""
    from processing.gui.ContextAction import ContextAction

    class PublishScriptAction(ContextAction):
        def __init__(self):
            super().__init__()
            self.name = "Publier le script sur le serveur ..."

        def isEnabled(self):
            return isinstance(self.itemData, QgsProcessingAlgorithm) and self.itemData.provider().id() == "script"

        def execute(self):
            publish_script(iface.mainWindow(), self.itemData)

    return PublishScriptAction()
