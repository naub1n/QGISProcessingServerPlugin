import json

from qgis.gui import QgsAuthConfigSelect
from qgis.PyQt.QtCore import QDateTime, Qt, QTimer
from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from ..api.client import ApiClient, ApiError
from ..core.settings import ServerSettings
from .job_dialog import JobCreateDialog
from .schedule_dialog import ScheduleDialog, confirm_past_date
from .widgets import FilterBar, JsonEdit, fill_table, first, make_table, run_api

AUTO_REFRESH_MS = 10_000


class ListDetailTab(QWidget):
    """Onglet générique : barre d'actions, tableau et panneau de détail JSON."""

    def __init__(self, headers: list, new_label: str, main: "MainDialog", sortable: bool = True):
        super().__init__()
        self.main = main
        layout = QVBoxLayout(self)

        bar = QHBoxLayout()
        self.refresh_button = QPushButton("Actualiser")
        self.refresh_button.clicked.connect(self.refresh)
        self.new_button = QPushButton(new_label)
        self.new_button.clicked.connect(self.create)
        self.auto = QCheckBox(f"Actualisation auto ({AUTO_REFRESH_MS // 1000} s)")
        self.auto.toggled.connect(self.toggle_auto)
        bar.addWidget(self.refresh_button)
        bar.addWidget(self.new_button)
        bar.addStretch()
        bar.addWidget(self.auto)
        layout.addLayout(bar)

        self.table = make_table(headers, sortable)
        self.table.itemSelectionChanged.connect(self.show_detail)
        self.filter_bar = FilterBar(self.table, headers)
        self.filter_bar.changed.connect(self.apply_filters)
        layout.addWidget(self.filter_bar)
        self.detail = JsonEdit(read_only=True)
        split = QSplitter(Qt.Vertical)
        split.addWidget(self.table)
        split.addWidget(self.make_detail_panel())
        split.setSizes([300, 200])
        layout.addWidget(split)

        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self.refresh(silent=True))

    def toggle_auto(self, on: bool) -> None:
        self.timer.start(AUTO_REFRESH_MS) if on else self.timer.stop()

    def apply_filters(self) -> None:
        """Masque les lignes dont une cellule ne contient pas le texte saisi (insensible à la casse)."""
        needles = [(c, n) for c, n in enumerate(self.filter_bar.texts()) if n]
        for r in range(self.table.rowCount()):
            visible = True
            for c, needle in needles:
                item = self.table.item(r, c)
                if item is None or needle not in item.text().lower():
                    visible = False
                    break
            self.table.setRowHidden(r, not visible)

    def selected_raw(self):
        rows = self.table.selectionModel().selectedRows()
        return self.table.item(rows[0].row(), 0).data(Qt.UserRole) if rows else None

    def selected_key(self):
        raw = self.selected_raw()
        return self.key_of(raw) if raw else None

    def refresh(self, silent: bool = False) -> None:
        previous = self.selected_key()
        try:
            items = self.fetch(silent)
        except ApiError as e:
            if silent:
                self.auto.setChecked(False)
            QMessageBox.critical(self, "QGIS Processing Server Manager", str(e))
            return
        self.table.blockSignals(True)
        fill_table(self.table, [(self.cells(i), i) for i in items])
        self.table.blockSignals(False)
        for r in range(self.table.rowCount()):
            self.decorate_row(r, self.table.item(r, 0).data(Qt.UserRole))
        self.apply_filters()
        if previous is not None:
            for r in range(self.table.rowCount()):
                raw = self.table.item(r, 0).data(Qt.UserRole)
                if self.key_of(raw) == previous:
                    self.table.selectRow(r)
                    break

    def make_detail_panel(self) -> QWidget:
        """Point d'extension : widget affiché sous le tableau."""
        return self.detail

    def decorate_row(self, row: int, item: dict) -> None:
        """Point d'extension : ajoute des widgets (boutons) à une ligne."""

    # À surcharger
    def fetch(self, silent: bool) -> list:
        raise NotImplementedError

    def cells(self, item: dict) -> list:
        raise NotImplementedError

    def key_of(self, item: dict):
        raise NotImplementedError

    def show_detail(self) -> None:
        raise NotImplementedError

    def create(self) -> None:
        raise NotImplementedError


def parse_datetime(value) -> QDateTime:
    return QDateTime.fromString(str(value), Qt.ISODate) if value else QDateTime()


def format_duration(seconds: int) -> str:
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours} h {minutes:02d} min {secs:02d} s"
    if minutes:
        return f"{minutes} min {secs:02d} s"
    return f"{secs} s"


class JobsTab(ListDetailTab):
    CREATED_COLUMN = 5

    def __init__(self, main):
        # (identifiant, statut) du job affiché dans le panneau de détail
        self.shown_state = None
        super().__init__(
            ["ID", "Process", "Propriétaire", "Planification", "Statut", "Créé", "Terminé", "Durée", "Progression"],
            "Nouveau job…",
            main,
        )
        # Tri par défaut : création la plus récente en premier
        self.table.horizontalHeader().setSortIndicator(self.CREATED_COLUMN, Qt.DescendingOrder)

    def make_detail_panel(self):
        self.result_view = JsonEdit(read_only=True)
        tabs = QTabWidget()
        tabs.addTab(self.detail, "Informations")
        tabs.addTab(self.result_view, "Résultat")
        self.log_view = JsonEdit(read_only=True)  # texte brut, police à chasse fixe
        tabs.addTab(self.log_view, "Journal")
        return tabs

    def refresh(self, silent: bool = False) -> None:
        super().refresh(silent)
        # La sélection conservée ne réémet pas de signal : on recharge le panneau si le job a changé
        job = self.selected_raw()
        if job and (str(self.key_of(job)), job.get("status")) != self.shown_state:
            self.show_detail()
        elif job and job.get("status") == "running":
            self.show_log(self.main.client(), str(self.key_of(job)))

    def show_log(self, client, job_id: str) -> None:
        try:
            text = client.get_job_logs(job_id) or "Journal vide."
        except ApiError as e:
            text = "Aucun journal disponible pour ce job." if e.status == 404 else str(e)
        if text != self.log_view.toPlainText():
            self.log_view.setPlainText(text)
            # La fin du journal (l'erreur) est affichée
            bar = self.log_view.verticalScrollBar()
            bar.setValue(bar.maximum())

    def fetch(self, silent):
        return self.main.client().list_jobs()

    def key_of(self, job):
        return first(job, "jobID", "jobId", "id")

    def duration(self, job):
        """Durée (texte, secondes) : fin - création, ou temps écoulé si le job est en cours."""
        start = parse_datetime(first(job, "created", "created_at"))
        if not start.isValid():
            return ""
        end = parse_datetime(first(job, "finished", "finished_at"))
        if not end.isValid():
            if job.get("status") != "running":
                return ""
            end = QDateTime.currentDateTime()
        seconds = max(0, start.secsTo(end))
        return format_duration(seconds), seconds

    def cells(self, job):
        return [
            self.key_of(job),
            first(job, "processID", "process_id"),
            job.get("owner"),
            first(job, "scheduleID", "scheduleId", "schedule_id"),
            job.get("status"),
            first(job, "created", "created_at"),
            first(job, "finished", "finished_at"),
            self.duration(job),
            job.get("progress"),
        ]

    def show_detail(self):
        job = self.selected_raw()
        if not job:
            return
        job_id = str(self.key_of(job))
        self.shown_state = (job_id, job.get("status"))
        client = self.main.client()
        data = run_api(self, client.get_job, job_id)
        if data is None:
            self.detail.clear()
            self.result_view.clear()
            self.log_view.clear()
            return
        self.detail.set_json(data)
        info = data if isinstance(data, dict) else {}
        self.result_view.set_json(run_api(self, self.job_result, client, job_id, info, job.get("status")))
        self.show_log(client, job_id)

    def job_result(self, client, job_id: str, info: dict, listed_status):
        """Contenu de l'onglet Résultat selon l'état du job."""
        status = info.get("status") or listed_status
        if status in ("accepted", "running"):
            progress = info.get("progress")
            suffix = "" if progress is None else f" (progression : {progress} %)"
            return ("Job en attente d'exécution" if status == "accepted" else "Job en cours d'exécution") + suffix
        if status == "dismissed":
            return "Job annulé : aucun résultat."
        try:
            result = client.get_job_results(job_id)
        except ApiError as e:
            result = str(e)
        if status != "failed":
            return "Aucun résultat." if result is None else result
        parts = ["Job en erreur.", "Journal complet : onglet « Journal ».", info.get("message"), result]
        return "\n\n".join(
            p if isinstance(p, str) else json.dumps(p, indent=2, ensure_ascii=False) for p in parts if p
        )

    def create(self):
        if JobCreateDialog(self.main.client(), self).exec():
            self.refresh()


class SchedulesTab(ListDetailTab):
    ACTIONS_COLUMN = 8

    def __init__(self, main):
        # Pas de tri : les boutons de la colonne Actions sont des widgets de cellule
        # qui ne suivent pas les lignes lors d'un tri.
        super().__init__(
            [
                "ID",
                "Titre",
                "Process",
                "Propriétaire",
                "Planification",
                "Activée",
                "Prochaine exécution",
                "Dernière exécution",
                "Actions",
            ],
            "Nouvelle planification…",
            main,
            sortable=False,
        )

    def fetch(self, silent):
        return self.main.client().list_schedules()

    def key_of(self, schedule):
        return schedule.get("scheduleId")

    def cells(self, s):
        rule = s.get("schedule") or {}
        return [
            self.key_of(s),
            s.get("title"),
            s.get("processId"),
            s.get("owner"),
            ", ".join(f"{key} : {value}" for key, value in rule.items()),
            s.get("enabled"),
            s.get("nextRun"),
            s.get("lastRun"),
            "",
        ]

    def decorate_row(self, row, schedule):
        schedule_id = str(self.key_of(schedule))
        enabled = schedule.get("enabled")

        box = QWidget()
        layout = QHBoxLayout(box)
        layout.setContentsMargins(2, 0, 2, 0)
        for label, handler, active in (
            ("Activer", self.enable, enabled is not True),
            ("Désactiver", self.disable, enabled is not False),
            ("Modifier", self.edit, True),
            ("Supprimer", self.delete, True),
        ):
            button = QPushButton(label)
            button.setEnabled(active)
            button.clicked.connect(lambda _=False, h=handler, sid=schedule_id: h(sid))
            layout.addWidget(button)
        self.table.setCellWidget(row, self.ACTIONS_COLUMN, box)
        self.table.resizeColumnToContents(self.ACTIONS_COLUMN)

    def _act(self, func, *args) -> None:
        if run_api(self, lambda: (func(*args), True)[1]):
            self.refresh()

    def _set_enabled(self, schedule_id: str, enabled: bool) -> None:
        client = self.main.client()
        # Relue juste avant le PUT, qui remplace toute la planification
        schedule = run_api(self, client.get_schedule, schedule_id)
        if schedule is None:
            return
        if enabled and not confirm_past_date(self, schedule.get("schedule") or {}):
            return
        self._act(client.set_schedule_enabled, schedule, enabled)

    def enable(self, schedule_id):
        self._set_enabled(schedule_id, True)

    def disable(self, schedule_id):
        self._set_enabled(schedule_id, False)

    def edit(self, schedule_id):
        client = self.main.client()
        schedule = run_api(self, client.get_schedule, schedule_id)
        if schedule is not None and ScheduleDialog(client, self, schedule=schedule).exec():
            self.refresh()
            if str(self.selected_key()) == schedule_id:
                self.show_detail()

    def delete(self, schedule_id):
        answer = QMessageBox.question(
            self, "Supprimer la planification", f"Supprimer définitivement la planification « {schedule_id} » ?"
        )
        if answer == QMessageBox.Yes:
            self._act(self.main.client().delete_schedule, schedule_id)

    def show_detail(self):
        schedule_id = self.selected_key()
        if schedule_id is None:
            return
        data = run_api(self, self.main.client().get_schedule, str(schedule_id))
        if data is not None:
            self.detail.set_json(data)

    def create(self):
        if ScheduleDialog(self.main.client(), self).exec():
            self.refresh()


class ConnectionTab(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        s = ServerSettings.load()
        form = QFormLayout(self)

        self.base_url = QLineEdit(s.base_url)
        self.base_url.setPlaceholderText("https://qgis.example.org")
        self.oapi_prefix = QLineEdit(s.oapi_prefix)
        self.schedules_prefix = QLineEdit(s.schedules_prefix)
        self.auth = QgsAuthConfigSelect()
        self.auth.setConfigId(s.auth_cfg)
        self.headers = QPlainTextEdit(s.extra_headers)
        self.headers.setPlaceholderText("Authorization: Bearer <jeton>\nCookie: nom=valeur")
        self.headers.setMaximumHeight(80)
        self.timeout = QSpinBox()
        self.timeout.setRange(1, 600)
        self.timeout.setSuffix(" s")
        self.timeout.setValue(s.timeout_s)
        self.processes_limit = QSpinBox()
        self.processes_limit.setRange(1, 100_000)
        self.processes_limit.setValue(s.processes_limit)

        form.addRow("URL du serveur", self.base_url)
        form.addRow("Préfixe OGC API", self.oapi_prefix)
        form.addRow("Préfixe planifications", self.schedules_prefix)
        form.addRow("Authentification QGIS", self.auth)
        form.addRow("En-têtes additionnels", self.headers)
        form.addRow("Délai d'attente", self.timeout)
        form.addRow("Nombre max. d'algorithmes listés", self.processes_limit)

        row = QHBoxLayout()
        save = QPushButton("Enregistrer")
        save.clicked.connect(self.save)
        test = QPushButton("Tester la connexion")
        test.clicked.connect(self.test)
        row.addWidget(save)
        row.addWidget(test)
        row.addStretch()
        form.addRow(row)

    def current(self) -> ServerSettings:
        return ServerSettings(
            base_url=self.base_url.text().strip(),
            oapi_prefix=self.oapi_prefix.text().strip() or "/oapi",
            schedules_prefix=self.schedules_prefix.text().strip() or "/schedules",
            auth_cfg=self.auth.configId(),
            extra_headers=self.headers.toPlainText(),
            timeout_s=self.timeout.value(),
            processes_limit=self.processes_limit.value(),
        )

    def save(self) -> None:
        self.current().save()

    def test(self) -> None:
        self.save()
        jobs = run_api(self, ApiClient(self.current()).list_jobs, 1)
        if jobs is not None:
            QMessageBox.information(self, "Connexion", "Connexion et authentification réussies.")


class MainDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("QGIS Processing Server Manager")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint, True)
        self.resize(900, 650)

        self.tabs = QTabWidget()
        self.jobs = JobsTab(self)
        self.schedules = SchedulesTab(self)
        self.connection = ConnectionTab(self)
        self.tabs.addTab(self.jobs, "Jobs")
        self.tabs.addTab(self.schedules, "Planifications")
        self.tabs.addTab(self.connection, "Connexion")
        self.tabs.currentChanged.connect(self.on_tab_changed)
        QVBoxLayout(self).addWidget(self.tabs)

        if not ServerSettings.load().base_url:
            self.tabs.setCurrentWidget(self.connection)

    def client(self) -> ApiClient:
        return ApiClient(ServerSettings.load())

    def on_tab_changed(self, index: int) -> None:
        tab = self.tabs.widget(index)
        if isinstance(tab, ListDetailTab) and tab.table.rowCount() == 0:
            tab.refresh()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if ServerSettings.load().base_url:
            self.on_tab_changed(self.tabs.currentIndex())

    def closeEvent(self, event) -> None:
        self.jobs.auto.setChecked(False)
        self.schedules.auto.setChecked(False)
        super().closeEvent(event)
