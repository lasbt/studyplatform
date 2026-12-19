import json
import math
import threading

from .course_catalog import clean_course_items, course_meta_from_title, organize_course, nfc
from .documents import clean_course_documents, link_documents


class CourseStore:
    def __init__(
        self, cache_path, legacy_progress_path=None,
        fallback_cache_path=None, fallback_legacy_progress_path=None,
    ):
        self.cache_path = cache_path
        self.legacy_progress_path = legacy_progress_path
        self.fallback_cache_path = fallback_cache_path
        self.fallback_legacy_progress_path = fallback_legacy_progress_path
        self.lock = threading.RLock()
        self._mtime = None
        self._loaded_path = None
        self.courses, self.message_meta = {}, {}
        self.group_id, self.group_name, self.updated_at = 0, "", ""

    def _catalog_path(self):
        if self.cache_path.is_file() or self.fallback_cache_path is None:
            return self.cache_path
        return self.fallback_cache_path

    def catalog_available(self) -> bool:
        return self.cache_path.is_file() or bool(
            self.fallback_cache_path and self.fallback_cache_path.is_file()
        )

    def reload_if_needed(self, force: bool = False) -> None:
        path = self._catalog_path()
        try:
            modified = path.stat().st_mtime
        except FileNotFoundError:
            with self.lock:
                self.courses, self.message_meta = {}, {}
                self.group_id, self.group_name, self.updated_at = 0, "", ""
                self._mtime = None
                self._loaded_path = None
            return
        if not force and modified == self._mtime and path == self._loaded_path:
            return
        data = json.loads(path.read_text(encoding="utf-8"))
        courses, message_meta = {}, {}
        for raw in data.get("cursos", []):
            course_id = str(raw["id"])
            title = nfc(raw.get("titulo") or f"Curso {course_id}")
            videos = clean_course_items({**raw, "id": course_id})
            documents = clean_course_documents(raw)
            link_documents(videos, documents)
            courses[course_id] = {
                "id": course_id, "titulo": title, "items": videos,
                "enrolled": raw.get("enrolled") is True,
            }
            for item in videos:
                message_meta[item["msg_id"]] = {
                    "tipo": item["tipo"],
                    "nome": item["titulo"],
                    "mime": item["mime"],
                    "tamanho": item["tamanho"],
                    "duracao": item["duracao"],
                }
        with self.lock:
            self.courses, self.message_meta = courses, message_meta
            self.group_id = int(data.get("group_id") or 0)
            self.group_name = str(data.get("grupo") or "")
            self.updated_at = str(data.get("atualizado_em") or "")
            self._mtime = modified
            self._loaded_path = path

    def list_courses(self) -> dict:
        self.reload_if_needed()
        with self.lock:
            courses = list(self.courses.values())
            result = {
                "grupo": self.group_name,
                "atualizado_em": self.updated_at,
                "catalogo_disponivel": self.catalog_available(),
                "cursos": [],
            }
        result["cursos"] = [{
            "id": course["id"],
            "titulo": course["titulo"],
            **course_meta_from_title(course["titulo"]),
            "total": len(course["items"]),
            "duracao": sum(item["duracao"] for item in course["items"]),
            "enrolled": course["enrolled"],
        } for course in courses]
        return result

    def legacy_progress(self) -> dict | None:
        paths = (self.legacy_progress_path, self.fallback_legacy_progress_path)
        path = next((candidate for candidate in paths if candidate and candidate.is_file()), None)
        if path is None or not path.is_file():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError(f"Não foi possível migrar o progresso de {path.name}.") from exc
        if not isinstance(raw, dict):
            raise RuntimeError(f"O formato de {path.name} é inválido.")
        completed = raw.get("concluidas", [])
        if isinstance(completed, dict):
            completed = [key for key, value in completed.items() if value]
        result = {"concluidas": [str(value) for value in completed] if isinstance(completed, list) else []}
        for field in ("posicoes", "assistido"):
            values = raw.get(field, {})
            result[field] = {}
            if isinstance(values, dict):
                for key, value in values.items():
                    try:
                        number = float(value)
                    except (TypeError, ValueError):
                        continue
                    if math.isfinite(number) and number >= 0:
                        result[field][str(key)] = number
        values = raw.get("ultima_aula", {})
        result["ultima_aula"] = {
            str(key): str(value) for key, value in values.items()
        } if isinstance(values, dict) else {}
        return result

    def get_course(self, course_id: str) -> dict | None:
        self.reload_if_needed()
        with self.lock:
            course = self.courses.get(str(course_id))
            if not course:
                return None
            return organize_course(course, course["items"], self.group_id)

    def get_message_meta(self, message_id: int) -> dict | None:
        self.reload_if_needed()
        with self.lock:
            return self.message_meta.get(int(message_id))
