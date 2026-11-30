import json
from dataclasses import dataclass
from typing import Any, Optional
from urllib.parse import quote, urlencode

from qgis.core import QgsBlockingNetworkRequest
from qgis.PyQt.QtCore import QByteArray, QUrl
from qgis.PyQt.QtNetwork import QNetworkRequest

from ..core.settings import ServerSettings


# Type du corps de publication (OGC Application Package) des modèles et scripts
APP_PACKAGE_CONTENT_TYPE = "application/ogcapppkg+json"

SCHEDULES_PAGE_SIZE = 100


def schedule_body(
    process_id: str,
    inputs: dict,
    rule: dict,
    enabled: bool = True,
    title: Optional[str] = None,
    debug: bool = False,
) -> dict:
    """Corps de POST et PUT /schedules. ``rule`` contient une seule clé : cron, everySeconds ou at."""
    body = {"processId": process_id, "inputs": inputs, "schedule": rule, "enabled": enabled}
    if title:
        body["title"] = title
    if debug:
        body["debug"] = True
    return body


class ApiError(Exception):
    def __init__(self, message: str, status: int = 0, body: str = ""):
        super().__init__(message)
        self.status = status
        self.body = body


@dataclass
class CheckResult:
    """Résultat d'une vérification côté serveur.

    status: "ok" (présent), "missing" (absent) ou "unknown" (vérification impossible).
    """

    label: str
    status: str
    message: str = ""


class ApiClient:
    """Client HTTP synchrone. L'authentification est portée par la
    configuration d'authentification QGIS (``auth_cfg``) et/ou des en-têtes personnalisés."""

    def __init__(self, settings: ServerSettings):
        self.settings = settings

    # ---------- bas niveau ----------

    def _url(self, prefix: str, path: str, params: Optional[dict] = None) -> str:
        base = self.settings.base_url.strip().rstrip("/")
        if not base:
            raise ApiError("L'URL du serveur n'est pas configurée (onglet Connexion).")
        url = f"{base}/{prefix.strip('/')}/{path.lstrip('/')}".rstrip("/")
        if params:
            url += "?" + urlencode({k: v for k, v in params.items() if v not in (None, "")})
        return url

    def _oapi(self, path: str, params: Optional[dict] = None) -> str:
        return self._url(self.settings.oapi_prefix, path, params)

    def _schedules(self, path: str = "", params: Optional[dict] = None) -> str:
        return self._url(self.settings.schedules_prefix, path, params)

    def _request(
        self,
        method: str,
        url: str,
        payload: Any = None,
        raise_on_http_error: bool = True,
        content_type: str = "application/json",
    ):
        """Retourne (status_http, en-têtes, corps JSON décodé ou texte)."""
        req = QNetworkRequest(QUrl(url))
        req.setRawHeader(b"Accept", b"application/json")
        for name, value in self.settings.parsed_headers().items():
            req.setRawHeader(name.encode(), value.encode())
        if hasattr(req, "setTransferTimeout"):
            req.setTransferTimeout(self.settings.timeout_s * 1000)

        blocking = QgsBlockingNetworkRequest()
        if self.settings.auth_cfg:
            blocking.setAuthCfg(self.settings.auth_cfg)

        if method == "GET":
            blocking.get(req, forceRefresh=True)
        elif method in ("POST", "PUT"):
            req.setRawHeader(b"Content-Type", content_type.encode())
            body = json.dumps(payload).encode("utf-8") if payload is not None else b""
            send = blocking.post if method == "POST" else blocking.put
            send(req, QByteArray(body))
        elif method == "DELETE":
            blocking.deleteResource(req)
        else:
            raise ValueError(method)

        reply = blocking.reply()
        status = reply.attribute(QNetworkRequest.HttpStatusCodeAttribute) or 0
        headers = {bytes(k).decode().lower(): bytes(reply.rawHeader(k)).decode() for k in reply.rawHeaderList()}
        text = bytes(reply.content()).decode("utf-8", errors="replace")

        if status == 0:
            raise ApiError(f"Connexion impossible : {reply.errorString()}", 0, text)
        # Une redirection ou une page HTML signale en général une session absente (page de connexion).
        if status in (301, 302, 303, 307, 308) or (
            status == 200 and "text/html" in headers.get("content-type", "")
        ):
            raise ApiError(
                "Authentification requise : le serveur a renvoyé une redirection / page HTML "
                "au lieu de JSON. Vérifiez la configuration d'authentification.",
                status,
                text,
            )

        try:
            data = json.loads(text) if text.strip() else None
        except ValueError:
            data = text

        if raise_on_http_error and status >= 400:
            detail = data.get("detail") or data.get("description") or data if isinstance(data, dict) else text
            raise ApiError(f"HTTP {status} : {detail}", status, text)
        return status, headers, data

    # ---------- jobs ----------

    def list_jobs(self, limit: int = 100) -> list:
        _, _, data = self._request("GET", self._oapi("jobs", {"limit": limit}))
        if isinstance(data, dict):
            data = data.get("jobs", [])
        return data if isinstance(data, list) else []

    def get_job(self, job_id: str) -> Any:
        return self._request("GET", self._oapi(f"jobs/{quote(job_id, safe='')}"))[2]

    def get_job_results(self, job_id: str) -> Any:
        return self._request("GET", self._oapi(f"jobs/{quote(job_id, safe='')}/results"))[2]

    def get_job_logs(self, job_id: str) -> str:
        """Journal d'exécution complet (texte brut) ; ApiError 404 s'il n'existe pas."""
        _, _, data = self._request("GET", self._oapi(f"jobs/{quote(job_id, safe='')}/logs"))
        return data if isinstance(data, str) else ""

    def create_job(self, algorithm: str, parameters: dict, debug: bool = False) -> dict:
        body = {"inputs": parameters}
        if debug:
            body["debug"] = True
        url = self._oapi(f"processes/{quote(algorithm, safe=':')}/execution")
        status, headers, data = self._request("POST", url, body)
        result = data if isinstance(data, dict) else {"response": data}
        result.setdefault("_status", status)
        if "location" in headers:
            result.setdefault("_location", headers["location"])
        return result

    # ---------- planifications ----------

    def _schedule_url(self, schedule_id: str) -> str:
        return self._schedules(quote(schedule_id, safe=""))

    def list_schedules(self) -> list:
        """Toutes les planifications visibles : GET /schedules est paginé (10 par défaut)."""
        schedules: list = []
        while True:
            params = {"limit": SCHEDULES_PAGE_SIZE, "offset": len(schedules)}
            _, _, data = self._request("GET", self._schedules(params=params))
            page = data.get("schedules") if isinstance(data, dict) else None
            if not isinstance(page, list):
                raise ApiError("Réponse inattendue du serveur à la liste des planifications.")
            schedules.extend(page)
            # Le lien « next » est préféré à la taille de page : le serveur peut plafonner « limit »
            if not page or not any(link.get("rel") == "next" for link in data.get("links", [])):
                return schedules

    def get_schedule(self, schedule_id: str) -> Any:
        return self._request("GET", self._schedule_url(schedule_id))[2]

    def create_schedule(self, body: dict) -> dict:
        """POST /schedules ; ``body`` est construit par ``schedule_body``."""
        _, headers, data = self._request("POST", self._schedules(), body)
        result = dict(data) if isinstance(data, dict) else {}
        if "location" in headers:
            result.setdefault("_location", headers["location"])
        return result

    def update_schedule(self, schedule_id: str, body: dict) -> Any:
        """PUT /schedules/{id} : remplacement complet."""
        return self._request("PUT", self._schedule_url(schedule_id), body)[2]

    def set_schedule_enabled(self, schedule: dict, enabled: bool) -> Any:
        """Il n'y a pas de route dédiée : la planification lue est renvoyée en entier avec ``enabled`` modifié."""
        body = schedule_body(
            schedule["processId"],
            schedule.get("inputs") or {},
            schedule["schedule"],
            enabled,
            schedule.get("title"),
            bool(schedule.get("debug")),
        )
        return self.update_schedule(str(schedule["scheduleId"]), body)

    def delete_schedule(self, schedule_id: str) -> Any:
        return self._request("DELETE", self._schedule_url(schedule_id))[2]

    # ---------- vérifications côté serveur ----------
    # Contrat : voir docs/server-checks.md. GET /processes/{id} renvoie 200 si
    # l'algorithme existe, 404 sinon ; toute autre réponse signifie que la
    # vérification est indisponible (statut "unknown").

    def check_algorithm(self, algorithm_id: str) -> CheckResult:
        label = f"Algorithme {algorithm_id}"
        try:
            self._request("GET", self._oapi(f"processes/{quote(algorithm_id, safe=':')}"))
        except ApiError as e:
            if e.status == 404:
                return CheckResult(label, "missing", "Absent du serveur")
            return CheckResult(label, "unknown", f"Vérification indisponible ({e})")
        return CheckResult(label, "ok", "Présent sur le serveur")

    def list_algorithm_ids(self) -> set:
        """Identifiants des algorithmes disponibles sur le serveur (GET /processes?limit=N)."""
        _, _, data = self._request("GET", self._oapi("processes", {"limit": self.settings.processes_limit}))
        if isinstance(data, dict):
            data = data.get("processes", [])
        ids = set()
        for item in data if isinstance(data, list) else []:
            alg_id = item.get("id") if isinstance(item, dict) else item
            if isinstance(alg_id, str):
                ids.add(alg_id)
        return ids

    # ---------- publication des modèles et scripts ----------

    def _process_url(self, process_id: str) -> str:
        return self._oapi(f"processes/{quote(process_id, safe=':')}")

    def _publish(self, process_id: str, content: str, replace: bool) -> Any:
        """POST /processes pour une création, PUT /processes/{id} pour une modification."""
        body = {"processDescription": {"id": process_id}, "executionUnit": {"value": content}}
        method = "PUT" if replace else "POST"
        url = self._process_url(process_id) if replace else self._oapi("processes")
        return self._request(method, url, body, content_type=APP_PACKAGE_CONTENT_TYPE)[2]

    def publish_model(self, process_id: str, model3_xml: str, replace: bool = False) -> Any:
        return self._publish(process_id, model3_xml, replace)

    def publish_script(self, process_id: str, source: str, replace: bool = False) -> Any:
        return self._publish(process_id, source, replace)

    def delete_process(self, process_id: str) -> Any:
        return self._request("DELETE", self._process_url(process_id))[2]

    def check_prerequisites(self, algorithm_id: str) -> list:
        """Vérifie l'algorithme (les modèles ``model:<nom>`` sont inclus dans le registre)."""
        return [self.check_algorithm(algorithm_id)]
