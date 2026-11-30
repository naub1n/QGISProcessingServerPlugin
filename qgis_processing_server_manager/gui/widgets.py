import json
from typing import Any, Callable

from qgis.PyQt.QtCore import QPoint, Qt, pyqtSignal
from qgis.PyQt.QtGui import QFontDatabase
from qgis.PyQt.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
)

from ..api.client import ApiClient, ApiError

STATUS_LABEL = {"ok": "✔", "missing": "✘", "unknown": "?"}


class JsonEdit(QPlainTextEdit):
    def __init__(self, text: str = "", read_only: bool = False, parent: QWidget = None):
        super().__init__(parent)
        self.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
        self.setReadOnly(read_only)
        self.setLineWrapMode(QPlainTextEdit.NoWrap)
        self.setPlainText(text)

    def set_json(self, data: Any) -> None:
        self.setPlainText(data if isinstance(data, str) else json.dumps(data, indent=2, ensure_ascii=False))

    def value(self, label: str, expect=dict):
        """Parse le contenu. Lève ValueError avec un message lisible."""
        text = self.toPlainText().strip()
        if not text:
            raise ValueError(f"{label} : champ vide.")
        try:
            data = json.loads(text)
        except ValueError as e:
            raise ValueError(f"{label} : JSON invalide ({e}).") from e
        if not isinstance(data, expect):
            raise ValueError(f"{label} : un objet JSON est attendu.")
        return data


def make_table(headers: list, sortable: bool = True) -> QTableWidget:
    table = QTableWidget(0, len(headers))
    table.setHorizontalHeaderLabels(headers)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    table.verticalHeader().setVisible(False)
    table.horizontalHeader().setStretchLastSection(True)
    table.setSortingEnabled(sortable)
    return table


class FilterBar(QWidget):
    """Une ligne de champs de filtre alignée sur les colonnes d'un tableau (suit largeur, ordre et défilement)."""

    changed = pyqtSignal()

    def __init__(self, table: QTableWidget, headers: list, parent: QWidget = None):
        super().__init__(parent)
        self.table = table
        self.header = table.horizontalHeader()
        self.edits = []
        for title in headers:
            box = QLineEdit(self)
            box.setPlaceholderText(f"Filtrer : {title}")
            box.setClearButtonEnabled(True)
            box.textChanged.connect(self.changed)
            self.edits.append(box)
        self.setFixedHeight(self.edits[0].sizeHint().height() if self.edits else 24)
        self.header.sectionResized.connect(self.align)
        self.header.sectionMoved.connect(self.align)
        self.header.geometriesChanged.connect(self.align)
        table.horizontalScrollBar().valueChanged.connect(self.align)

    def texts(self) -> list:
        return [e.text().strip().lower() for e in self.edits]

    def align(self, *_args) -> None:
        # mapTo exigerait que la barre soit un ancêtre de l'en-tête (crash sinon) : passage par les coordonnées globales
        if not (self.isVisible() and self.header.isVisible()):
            return
        origin = self.mapFromGlobal(self.header.mapToGlobal(QPoint(0, 0))).x()
        for logical, box in enumerate(self.edits):
            x = self.header.sectionViewportPosition(logical)
            width = self.header.sectionSize(logical)
            box.setGeometry(origin + x, 0, max(width, 0), self.height())
            box.setVisible(not self.header.isSectionHidden(logical) and 0 <= x < self.header.viewport().width())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.align()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self.align()


class SortableItem(QTableWidgetItem):
    """Cellule triée sur une clé (ex. durée en secondes) plutôt que sur son texte."""

    def __init__(self, text: str, key: float):
        super().__init__(text)
        self.key = key

    def __lt__(self, other) -> bool:
        if isinstance(other, SortableItem):
            return self.key < other.key
        return super().__lt__(other)


def fill_table(table: QTableWidget, rows: list) -> None:
    """rows : liste de listes de valeurs. La 1re colonne reçoit les données brutes en UserRole.

    Une valeur peut être un tuple (texte, clé de tri) pour un tri non alphabétique.
    """
    sorting = table.isSortingEnabled()
    table.setSortingEnabled(False)
    table.setRowCount(len(rows))
    for r, (cells, raw) in enumerate(rows):
        for c, value in enumerate(cells):
            if isinstance(value, tuple):
                item = SortableItem(*value)
            else:
                item = QTableWidgetItem("" if value is None else str(value))
            if c == 0:
                item.setData(Qt.UserRole, raw)
            table.setItem(r, c, item)
    table.setSortingEnabled(sorting)
    table.resizeColumnsToContents()
    # resizeColumnsToContents fixe la largeur de la dernière colonne à son contenu : on réactive l'étirement
    header = table.horizontalHeader()
    header.setStretchLastSection(False)
    header.setStretchLastSection(True)


def first(d: dict, *keys, default=None):
    for k in keys:
        if d.get(k) not in (None, ""):
            return d[k]
    return default


def run_api(parent: QWidget, func: Callable, *args, **kwargs):
    """Exécute un appel API avec curseur d'attente ; affiche l'erreur et retourne None en cas d'échec."""
    QApplication.setOverrideCursor(Qt.WaitCursor)
    try:
        return func(*args, **kwargs)
    except ApiError as e:
        QMessageBox.critical(parent, "QGIS Processing Server Manager", str(e))
        return None
    finally:
        QApplication.restoreOverrideCursor()


def format_checks(results: list) -> str:
    return "\n".join(f"{STATUS_LABEL[r.status]} {r.label} — {r.message}" for r in results)


def process_exists(parent: QWidget, client: ApiClient, process_id: str, title: str):
    """True / False selon la présence sur le serveur ; None (message affiché) si on ne peut pas le savoir."""
    result = run_api(parent, client.check_algorithm, process_id)
    if result is None:
        return None
    if result.status == "unknown":
        QMessageBox.critical(parent, title, format_checks([result]) + "\n\nOpération annulée.")
        return None
    return result.status == "ok"


def confirm_prerequisites(parent: QWidget, client: ApiClient, algorithm: str) -> bool:
    """Vérifie algorithme / .model3 côté serveur. Retourne True si l'envoi peut continuer."""
    results = run_api(parent, client.check_prerequisites, algorithm)
    if results is None:
        return False
    if any(r.status == "missing" for r in results):
        QMessageBox.critical(
            parent, "Éléments manquants sur le serveur", format_checks(results) + "\n\nEnvoi annulé."
        )
        return False
    if any(r.status == "unknown" for r in results):
        answer = QMessageBox.question(
            parent,
            "Vérification impossible",
            format_checks(results) + "\n\nEnvoyer quand même ?",
        )
        return answer == QMessageBox.Yes
    return True
