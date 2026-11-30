"""Entrées « Supprimer ... du serveur ... » du menu contextuel des modèles et des scripts."""
from qgis.core import QgsProcessingAlgorithm
from qgis.PyQt.QtWidgets import QMessageBox
from qgis.utils import iface

from ..api.client import ApiClient
from ..core.settings import ServerSettings
from .model_publish import server_model_id
from .widgets import process_exists, run_api


def delete_from_server(parent, algorithm: QgsProcessingAlgorithm, kind: str) -> None:
    """kind : « modèle » ou « script »."""
    title = f"Supprimer le {kind} du serveur"
    process_id = algorithm.id() if kind == "script" else server_model_id(algorithm)
    client = ApiClient(ServerSettings.load())
    exists = process_exists(parent, client, process_id, title)
    if exists is None:
        return
    if not exists:
        QMessageBox.information(parent, title, f"« {process_id} » est absent du serveur.")
        return
    answer = QMessageBox.question(
        parent,
        title,
        f"Supprimer définitivement « {process_id} » du serveur ?\n\nLe {kind} local est conservé.",
    )
    if answer != QMessageBox.Yes:
        return
    # Le tuple distingue le succès (même sans corps de réponse) de l'échec (None)
    if run_api(parent, lambda: (client.delete_process(process_id),)) is None:
        return
    QMessageBox.information(parent, title, f"« {process_id} » supprimé du serveur.")


def make_context_actions() -> list:
    """Crée les actions (import tardif : le plugin Processing peut ne pas être encore chargé)."""
    from processing.gui.ContextAction import ContextAction

    class DeleteAction(ContextAction):
        def __init__(self, kind: str, providers: tuple):
            super().__init__()
            self.kind = kind
            self.providers = providers
            self.name = f"Supprimer le {kind} du serveur ..."

        def isEnabled(self):
            return isinstance(self.itemData, QgsProcessingAlgorithm) and self.itemData.provider().id() in self.providers

        def execute(self):
            delete_from_server(iface.mainWindow(), self.itemData, self.kind)

    return [DeleteAction("modèle", ("model", "project")), DeleteAction("script", ("script",))]
