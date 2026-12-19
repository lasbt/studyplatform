import atexit
import gzip
import hashlib
import json
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

from .course_catalog import clean_course_items, course_meta_from_title, nfc, organize_course

# ======================== REPOSITÓRIO DE DADOS ========================
class CourseStore:
    ENRICHED_KEEP = 3  # cursos organizados mantidos em memória (JSON + gzip prontos)

    def __init__(self, cache_path: Path, progress_path: Path):
        self.cache_path = cache_path
        self.progress_path = progress_path
        self.lock = threading.RLock()          # progresso + troca de snapshot (seções curtíssimas)
        self._reload_lock = threading.Lock()
        self._enrich_lock = threading.Lock()   # organizar um curso NÃO bloqueia o streaming
        self._mtime = -1.0
        self._last_check = 0.0
        self.grupo = ""
        self.group_id = 0
        self.atualizado_em = ""
        self.courses: dict[str, dict] = {}
        self.msg_meta: dict[int, dict] = {}
        self._enriched: OrderedDict[str, tuple[bytes, bytes, str]] = OrderedDict()  # json, gzip, etag
        self.progress = self._load_progress()
        self._dirty = False
        self._evt = threading.Event()
        threading.Thread(target=self._writer_loop, daemon=True).start()
        atexit.register(self.flush)

    # ---------- cache de aulas ----------
    def reload_if_needed(self, force: bool = False):
        now = time.monotonic()
        if not force and now - self._last_check < 2.0:
            return
        self._last_check = now
        try:
            mtime = self.cache_path.stat().st_mtime
        except OSError:
            return
        if mtime == self._mtime:
            return
        with self._reload_lock:
            if mtime == self._mtime:
                return
            data = json.loads(self.cache_path.read_text(encoding="utf-8"))
            new_courses: dict[str, dict] = {}
            new_meta: dict[int, dict] = {}
            for c in data.get("cursos", []):
                cid = str(c["id"])
                titulo = nfc(c.get("titulo", f"Curso {cid}"))
                items = clean_course_items({**c, "id": cid})
                vids = [i for i in items if i["tipo"] == "video"]
                for it in items:
                    mime = it.pop("mime", "") or ("application/pdf" if it["tipo"] == "pdf" else "video/mp4")
                    new_meta.setdefault(it["msg_id"], {
                        "tipo": it["tipo"], "mime": mime, "tamanho": it["tamanho"], "nome": it["titulo"],
                        "duracao": max(0, int(it.get("duracao") or 0)) if it["tipo"] == "video" else 0,
                    })
                new_courses[cid] = {
                    "id": cid, "titulo": titulo, "items": items, **course_meta_from_title(titulo),
                    "enrolled": c.get("enrolled") is True,
                    "n_videos": len(vids), "n_pdfs": len(items) - len(vids),
                    "duracao": sum(v["duracao"] for v in vids),
                }
            grupo = data.get("grupo", "")
            gid = int(data.get("group_id") or 0)
            atual = data.get("atualizado_em", "")
            del data
            with self.lock:
                self.grupo, self.group_id, self.atualizado_em = grupo, gid, atual
                self.courses = new_courses
                self.msg_meta = new_meta
                self._enriched = OrderedDict()
                self._mtime = mtime

    def list_courses(self, include_progress: bool = True) -> dict:
        self.reload_if_needed()
        with self.lock:
            done = set(self.progress["concluidas"])
            prog = {
                "concluidas": list(self.progress["concluidas"]),
                "posicoes": dict(self.progress["posicoes"]),
                "ultima_aula": dict(self.progress["ultima_aula"]),
                "assistido": dict(self.progress["assistido"]),
            }
            acesso = dict(self.progress.get("acesso", {}))
            courses = self.courses
            grupo, atualizado = self.grupo, self.atualizado_em
        cursos = []
        for cid, c in courses.items():
            kind = "video" if c["n_videos"] else "pdf"
            total = c["n_videos"] or c["n_pdfs"]
            n_done = sum(1 for i in c["items"] if i["tipo"] == kind and i["id"] in done)
            enrolled = c["enrolled"] or cid in acesso or cid in prog["ultima_aula"]
            last_item_id = prog["ultima_aula"].get(cid, "")
            cursos.append({
                "id": cid, "titulo": c["titulo"], "materia": c["materia"], "professor": c["professor"],
                "ano": c["ano"], "tipo": kind, "total": total, "concluidas": n_done,
                "qtd_pdfs": c["n_pdfs"], "duracao": c["duracao"], "acesso": int(acesso.get(cid, 0)),
                "enrolled": enrolled, "ultimo_item": last_item_id,
            })
        out = {"grupo": grupo, "atualizado_em": atualizado, "cursos": cursos}
        if include_progress:
            out["progresso"] = prog
        return out

    def get_course_json(self, curso_id: str):
        """(json, gzip, etag) já prontos — organizar + serializar acontece uma vez por curso."""
        self.reload_if_needed()
        cid = str(curso_id)
        with self._enrich_lock:
            hit = self._enriched.get(cid)
            if hit:
                self._enriched.move_to_end(cid)
                return hit
            c = self.courses.get(cid)
            if c is None:
                return None
            payload = organize_course({"id": cid, "titulo": c["titulo"]}, c["items"], self.group_id)
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            hit = (body, gzip.compress(body, compresslevel=6), '"' + hashlib.md5(body).hexdigest()[:16] + '"')
            self._enriched[cid] = hit
            while len(self._enriched) > self.ENRICHED_KEEP:
                self._enriched.popitem(last=False)
            return hit

    def drop_enriched(self):
        with self._enrich_lock:
            self._enriched.clear()

    def get_msg_meta(self, msg_id: int) -> dict | None:
        self.reload_if_needed()
        return self.msg_meta.get(int(msg_id))  # leitura sem lock: o dict é trocado atomicamente

    # ---------- progresso (gravação em segundo plano) ----------
    def _load_progress(self) -> dict:
        default = {"concluidas": [], "posicoes": {}, "ultima_aula": {}, "acesso": {}, "assistido": {}}
        if not self.progress_path.exists():
            return default
        try:
            raw = json.loads(self.progress_path.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return default
            concluidas = raw.get("concluidas", [])
            if isinstance(concluidas, dict):
                concluidas = [k for k, v in concluidas.items() if v]
            elif not isinstance(concluidas, list):
                concluidas = []
            posicoes = raw.get("posicoes", {}) if isinstance(raw.get("posicoes"), dict) else {}
            ultima = raw.get("ultima_aula", {}) if isinstance(raw.get("ultima_aula"), dict) else {}
            acesso = raw.get("acesso", {}) if isinstance(raw.get("acesso"), dict) else {}
            assistido = raw.get("assistido", {}) if isinstance(raw.get("assistido"), dict) else {}
            return {
                "concluidas": list(dict.fromkeys(str(x) for x in concluidas)),
                "posicoes": {str(k): float(v) for k, v in posicoes.items() if isinstance(v, (int, float))},
                "ultima_aula": {str(k): str(v) for k, v in ultima.items()},
                "acesso": {str(k): int(v) for k, v in acesso.items() if isinstance(v, (int, float))},
                "assistido": {str(k): max(0.0, float(v)) for k, v in assistido.items() if isinstance(v, (int, float))},
            }
        except Exception:
            return default

    def _mark_dirty(self):
        self._dirty = True
        self._evt.set()

    def _writer_loop(self):
        while True:
            self._evt.wait()
            time.sleep(2.0)  # junta várias alterações numa única gravação
            self._evt.clear()
            self.flush()

    def flush(self):
        with self.lock:
            if not self._dirty:
                return
            self._dirty = False
            raw = json.dumps(self.progress, ensure_ascii=False, separators=(",", ":"))
        tmp = self.progress_path.with_suffix(".tmp")
        try:
            tmp.write_text(raw, encoding="utf-8")
            os.replace(tmp, self.progress_path)
        except OSError:
            self._mark_dirty()  # tenta de novo (ex.: antivírus segurando o arquivo)

    def toggle_done(self, item_id: str, done: bool) -> None:
        with self.lock:
            s = set(self.progress["concluidas"])
            if (item_id in s) == done:
                return
            if done:
                s.add(item_id)
            else:
                s.discard(item_id)
            self.progress["concluidas"] = sorted(s)
            self._mark_dirty()

    def save_position(self, item_id: str, curso_id: str, pos: float, watched_seconds: float = 0):
        with self.lock:
            changed = False
            if pos >= 0:
                position = round(float(pos), 1)
                if self.progress["posicoes"].get(item_id) != position:
                    self.progress["posicoes"][item_id] = position
                    changed = True
            if watched_seconds > 0:
                watched = self.progress["assistido"].get(item_id, 0)
                updated_watched = max(watched, round(float(watched_seconds), 1))
                if updated_watched != watched:
                    self.progress["assistido"][item_id] = updated_watched
                    changed = True
            if curso_id:
                ultima = self.progress["ultima_aula"].get(curso_id)
                acesso = self.progress.setdefault("acesso", {})
                last_access = acesso.get(curso_id, 0)
                now = int(time.time())
                if ultima != item_id:
                    self.progress["ultima_aula"][curso_id] = item_id
                    changed = True
                if ultima != item_id or now - last_access >= 300:
                    acesso[curso_id] = now
                    changed = True
            if changed:
                self._mark_dirty()
