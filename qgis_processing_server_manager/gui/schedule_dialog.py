from datetime import datetime, timedelta, timezone

from qgis.PyQt.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from ..api.client import ApiClient, schedule_body
from .job_dialog import AlgorithmParametersForm
from .widgets import confirm_prerequisites, run_api

# Clé de « schedule » -> (libellé, aide). Les dates et heures sont interprétées en heure locale du serveur.
RULE_TYPES = {
    "cron": ("Cron", "5 champs, heure du serveur : minute heure jour mois jour_semaine (ex. 0 6 * * 1)"),
    "everySeconds": ("Intervalle", "Nombre entier de secondes (60 minimum par défaut sur le serveur)"),
    "at": ("Date unique", "Date ISO 8601, heure du serveur si sans fuseau (ex. 2026-12-01T06:00:00+01:00)"),
}


def default_rule_value(key: str) -> str:
    if key == "cron":
        return "0 6 * * 1"
    if key == "everySeconds":
        return "3600"
    date = datetime.now().astimezone() + timedelta(hours=1)
    return date.replace(second=0, microsecond=0).isoformat()


def confirm_past_date(parent: QWidget, rule: dict) -> bool:
    """Une date « at » passée sur une planification activée déclenche une exécution immédiate."""
    try:
        date = datetime.fromisoformat(str(rule["at"]).strip().replace("Z", "+00:00"))
    except (KeyError, ValueError):
        return True  # pas une date unique, ou format laissé à la validation du serveur
    if date.tzinfo is None:
        date = date.astimezone()  # heure locale : poste supposé dans le même fuseau que le serveur
    if date > datetime.now(timezone.utc):
        return True
    answer = QMessageBox.question(
        parent,
        "Date passée",
        f"La date {rule['at']} est passée : le processus sera exécuté immédiatement.\n\nContinuer ?",
    )
    return answer == QMessageBox.Yes


class ScheduleDialog(QDialog):
    """Création d'une planification, ou remplacement de ``schedule`` (réponse de GET /schedules/{id})."""

    def __init__(
        self, client: ApiClient, parent=None, algorithm: str = "", parameters: dict = None, schedule: dict = None
    ):
        super().__init__(parent)
        self.client = client
        self.schedule_id = str(schedule["scheduleId"]) if schedule else None
        self.setWindowTitle("Modifier la planification" if schedule else "Nouvelle planification")
        self.resize(560, 620)

        layout = QVBoxLayout(self)
        head = QFormLayout()
        self.title_edit = QLineEdit()
        self.title_edit.setPlaceholderText("facultatif")
        self.rule_type = QComboBox()
        for key, (label, _) in RULE_TYPES.items():
            self.rule_type.addItem(label, key)
        self.rule_value = QLineEdit()
        self.rule_help = QLabel()
        self.rule_help.setWordWrap(True)
        self.enabled = QCheckBox("Activée")
        self.enabled.setChecked(True)
        head.addRow("Titre", self.title_edit)
        head.addRow("Type", self.rule_type)
        head.addRow("Valeur", self.rule_value)
        head.addRow("", self.rule_help)
        head.addRow("", self.enabled)
        layout.addLayout(head)

        self.form = AlgorithmParametersForm(self, client)
        if schedule:
            algorithm = schedule.get("processId", "")
            parameters = schedule.get("inputs") or {}
        if algorithm:
            self.form.algorithm.setText(algorithm)
        if parameters is not None:
            self.form.parameters.set_json(parameters)
        self.form.debug.setChecked(bool((schedule or {}).get("debug")))
        layout.addLayout(self.form)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Enregistrer" if schedule else "Créer")
        buttons.accepted.connect(self.submit)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        rule = (schedule or {}).get("schedule") or {}
        key = next((k for k in RULE_TYPES if k in rule), "cron")
        self.rule_type.setCurrentIndex(self.rule_type.findData(key))
        self.rule_value.setText(str(rule.get(key, default_rule_value(key))))
        self.rule_help.setText(RULE_TYPES[key][1])
        if schedule:
            self.title_edit.setText(schedule.get("title") or "")
            self.enabled.setChecked(bool(schedule.get("enabled", True)))

        self._last_key = key
        self._values = {}  # saisie conservée par type
        self.rule_type.currentIndexChanged.connect(self.on_rule_type_changed)

    def on_rule_type_changed(self, _index: int) -> None:
        self._values[self._last_key] = self.rule_value.text()
        key = self.rule_type.currentData()
        self.rule_value.setText(self._values.get(key, default_rule_value(key)))
        self.rule_help.setText(RULE_TYPES[key][1])
        self._last_key = key

    def rule(self) -> dict:
        key = self.rule_type.currentData()
        value = self.rule_value.text().strip()
        if not value:
            raise ValueError(f"{RULE_TYPES[key][0]} : champ vide.")
        if key == "everySeconds":
            try:
                return {key: int(value)}
            except ValueError:
                raise ValueError("Intervalle : un nombre entier de secondes est attendu.") from None
        return {key: value}

    def submit(self) -> None:
        try:
            rule = self.rule()
            algorithm, parameters = self.form.values()
        except ValueError as e:
            QMessageBox.warning(self, "Saisie invalide", str(e))
            return

        if self.enabled.isChecked() and not confirm_past_date(self, rule):
            return
        if not confirm_prerequisites(self, self.client, algorithm):
            return
        body = schedule_body(
            algorithm,
            parameters,
            rule,
            self.enabled.isChecked(),
            self.title_edit.text().strip(),
            self.form.debug.isChecked(),
        )

        if self.schedule_id is None:
            result = run_api(self, self.client.create_schedule, body)
            if result is None:
                return
            created = result.get("scheduleId") or result.get("_location", "")
            QMessageBox.information(
                self, "Planification créée", f"Planification créée.\nIdentifiant : {created or '(non renvoyé)'}"
            )
        else:
            if run_api(self, lambda: (self.client.update_schedule(self.schedule_id, body), True)[1]) is None:
                return
            QMessageBox.information(self, "Planification modifiée", "Modifications enregistrées.")
        self.accept()
