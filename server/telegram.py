import asyncio
import json
import logging
import os
import sys
import threading
import time
from collections import OrderedDict, deque
from pathlib import Path

from telethon import TelegramClient
from telethon.tl.types import PeerChannel

from .settings import (
    BASE_DIR, CHUNK_CACHE_MAX_BYTES, CHUNK_SIZE, CONFIG_FILE, GLOBAL_DOWNLOAD_CONCURRENCY,
    MSG_CACHE_SIZE, MSG_TTL_SECONDS, PDF_CACHE_DIR, PDF_CACHE_MAX_FILE_BYTES,
    PDF_CACHE_MAX_TOTAL_BYTES, PDF_PARALLEL, PDF_PREFETCH_MAX_JOBS, PREFETCH_WINDOW,
    VIDEO_PREFETCH_MAX_CHUNKS, VIDEO_PREFETCH_WINDOW_SECONDS,
)
from .store import CourseStore


def video_prefetch_chunks(total_size: int, duration_seconds: int) -> int:
    if total_size <= 0:
        return 0
    if duration_seconds <= 0:
        return min(PREFETCH_WINDOW, VIDEO_PREFETCH_MAX_CHUNKS)
    minute_bytes = total_size * VIDEO_PREFETCH_WINDOW_SECONDS
    denominator = duration_seconds * CHUNK_SIZE
    return min(VIDEO_PREFETCH_MAX_CHUNKS, max(1, (minute_bytes + denominator - 1) // denominator))


# ======================== GERENCIADOR TELETHON ========================
def load_or_prompt_config() -> dict | None:
    api_id = os.environ.get("TG_API_ID")
    api_hash = os.environ.get("TG_API_HASH")
    session = os.environ.get("TG_SESSION")

    if CONFIG_FILE.exists():
        saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        api_id = api_id or str(saved.get("api_id", ""))
        api_hash = api_hash or saved.get("api_hash", "")
        session = session or saved.get("session", "")

    if not session:
        existing_sessions = sorted(BASE_DIR.glob("*.session"))
        session = existing_sessions[0].stem if existing_sessions else "telegram_player"

    if not api_id or not api_hash:
        if not sys.stdin.isatty():
            return None
        print("\n=== Configuração inicial (salva apenas em tg_config.json local) ===")
        api_id = input("Digite seu API_ID (apenas números): ").strip()
        api_hash = input("Digite seu API_HASH: ").strip()
        CONFIG_FILE.write_text(
            json.dumps({"api_id": int(api_id), "api_hash": api_hash, "session": session}, indent=2),
            encoding="utf-8",
        )
        print("Configuração salva em tg_config.json.\n")

    return {"api_id": int(api_id), "api_hash": api_hash, "session": str(BASE_DIR / session)}


class TelegramBridge:
    """
    Streaming otimizado:
      * o arquivo é dividido em blocos alinhados de 1 MB (máximo aceito pelo Telegram);
      * até PREFETCH_WINDOW blocos são baixados EM PARALELO (rede deixa de ser o gargalo);
      * blocos recentes ficam num cache LRU pequeno (voltar/avançar no vídeo é instantâneo);
      * downloads iguais pedidos ao mesmo tempo são unificados.
    Toda a estrutura de cache vive na thread do event loop, então não precisa de locks.
    """

    def __init__(self, cfg: dict, store: CourseStore):
        self.cfg = cfg
        self.store = store
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.error: Exception | None = None
        self.client: TelegramClient | None = None
        self.entity = None
        self._msg_cache: OrderedDict[int, tuple[float, object]] = OrderedDict()
        self._chunk_cache: OrderedDict[tuple[int, int], bytes] = OrderedDict()
        self._chunk_bytes = 0
        self._inflight: dict[tuple[int, int], asyncio.Future] = {}
        self._sem: asyncio.Semaphore | None = None
        self._pdf_sem: asyncio.Semaphore | None = None
        self._pdf_jobs: dict[int, asyncio.Future] = {}
        for stale in PDF_CACHE_DIR.glob("*.part"):
            try:
                stale.unlink()
            except OSError:
                pass
        self._prune_pdf_cache()
        self.thread = threading.Thread(target=self._run_loop, daemon=True)
        self.thread.start()

    # ---------- ciclo de vida ----------
    def _run_loop(self):
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._start())
            self.ready.set()
            self.loop.run_forever()
        except Exception as exc:
            self.error = exc
            self.ready.set()

    async def _start(self):
        self._sem = asyncio.Semaphore(GLOBAL_DOWNLOAD_CONCURRENCY)
        self._pdf_sem = asyncio.Semaphore(PDF_PARALLEL)
        self.client = TelegramClient(
            self.cfg["session"],
            self.cfg["api_id"],
            self.cfg["api_hash"],
            receive_updates=False,   # não precisamos de updates: poupa RAM e CPU
            request_retries=3,
            connection_retries=5,
            retry_delay=1,
            flood_sleep_threshold=60,
        )
        await self.client.start()
        await self._resolve_entity()

    async def _resolve_entity(self):
        self.store.reload_if_needed(force=True)
        gid = self.store.group_id
        if not gid:
            return
        try:
            self.entity = await self.client.get_entity(PeerChannel(gid))
        except Exception:
            try:
                self.entity = await self.client.get_entity(int(f"-100{gid}"))
            except Exception:
                async for d in self.client.iter_dialogs():
                    if getattr(d.entity, "id", None) == gid:
                        self.entity = d.entity
                        break
        if self.entity is None:
            raise RuntimeError(f"Grupo ID {gid} não encontrado na sua conta.")

    def wait_ready(self):
        self.ready.wait()
        if self.error:
            raise self.error

    # ---------- mensagens (com validade, pois a referência do arquivo expira) ----------
    async def get_message(self, msg_id: int, force: bool = False):
        if not force:
            hit = self._msg_cache.get(msg_id)
            if hit and time.monotonic() - hit[0] < MSG_TTL_SECONDS:
                self._msg_cache.move_to_end(msg_id)
                return hit[1]
        if self.entity is None:
            await self._resolve_entity()
        msg = await self.client.get_messages(self.entity, ids=msg_id)
        if msg and msg.media:
            self._msg_cache[msg_id] = (time.monotonic(), msg)
            self._msg_cache.move_to_end(msg_id)
            while len(self._msg_cache) > MSG_CACHE_SIZE:
                self._msg_cache.popitem(last=False)
        return msg

    # ---------- blocos ----------
    async def _download_chunk(self, msg_id: int, idx: int, total_size: int, sem=None) -> bytes:
        offset = idx * CHUNK_SIZE
        expected = min(CHUNK_SIZE, total_size - offset) if total_size else 0
        sem = sem or self._sem
        last_exc: Exception | None = None
        for attempt in range(3):
            try:
                msg = await self.get_message(msg_id, force=attempt > 0)
                if not msg or not msg.media:
                    raise FileNotFoundError("Mídia não encontrada no Telegram.")
                async with sem:
                    parts = []
                    async for part in self.client.iter_download(
                        msg.media,
                        offset=offset,
                        request_size=CHUNK_SIZE,
                        limit=1,
                        file_size=total_size or None,
                    ):
                        parts.append(bytes(part))
                data = b"".join(parts)
                if not data or (expected and len(data) != expected):
                    raise IOError("Telegram devolveu bloco incompleto.")
                return data
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                last_exc = exc
                await asyncio.sleep(0.4 * (attempt + 1))
        raise last_exc if last_exc else RuntimeError("falha no download")

    async def _fetch_chunk(self, msg_id: int, idx: int, total_size: int) -> bytes:
        key = (msg_id, idx)
        data = self._chunk_cache.get(key)
        if data is not None:
            self._chunk_cache.move_to_end(key)
            return data
        fut = self._inflight.get(key)
        if fut is None:
            fut = asyncio.ensure_future(self._download_chunk(msg_id, idx, total_size))
            self._inflight[key] = fut

            def _done(f, k=key):
                self._inflight.pop(k, None)
                if not f.cancelled() and f.exception() is None:
                    self._store_chunk(k, f.result())

            fut.add_done_callback(_done)
        # shield: se o navegador abortar este pedido, o bloco em andamento continua e vai pro cache
        return await asyncio.shield(fut)

    def _store_chunk(self, key: tuple[int, int], data: bytes):
        if key in self._chunk_cache:
            return
        self._chunk_cache[key] = data
        self._chunk_bytes += len(data)
        while self._chunk_bytes > CHUNK_CACHE_MAX_BYTES and len(self._chunk_cache) > 1:
            _, old = self._chunk_cache.popitem(last=False)
            self._chunk_bytes -= len(old)

    def _prefetch(self, msg_id: int, first_idx: int, count: int, total_size: int):
        last_idx = (total_size - 1) // CHUNK_SIZE if total_size else first_idx + count
        for i in range(first_idx, min(first_idx + count, last_idx + 1)):
            if (msg_id, i) not in self._chunk_cache and (msg_id, i) not in self._inflight:
                t = asyncio.ensure_future(self._fetch_chunk(msg_id, i, total_size))
                t.add_done_callback(lambda f: f.cancelled() or f.exception())

    def stream_range(
        self, msg_id: int, start: int, length: int, total_size: int, duration_seconds: int = 0
    ):
        """Gerador (roda na thread do servidor web). Sempre devolve objetos `bytes`."""
        end = start + length - 1
        first, last = start // CHUNK_SIZE, end // CHUNK_SIZE
        skip = start - first * CHUNK_SIZE
        remaining = length
        next_idx = first
        pending: deque = deque()
        completed = False
        try:
            while remaining > 0:
                while next_idx <= last and len(pending) < PREFETCH_WINDOW:
                    pending.append(
                        asyncio.run_coroutine_threadsafe(
                            self._fetch_chunk(msg_id, next_idx, total_size), self.loop
                        )
                    )
                    next_idx += 1
                if not pending:
                    break
                data = pending.popleft().result(timeout=90)
                if skip:
                    data = data[skip:]
                    skip = 0
                if len(data) > remaining:
                    data = data[:remaining]
                if not data:
                    break
                remaining -= len(data)
                yield data
            completed = remaining <= 0
        except GeneratorExit:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("Erro no stream msg_id=%s: %s", msg_id, exc)
        finally:
            for f in pending:
                f.cancel()
            if completed and total_size:
                try:
                    self.loop.call_soon_threadsafe(
                        self._prefetch_around,
                        msg_id,
                        first,
                        last,
                        total_size,
                        video_prefetch_chunks(total_size, duration_seconds),
                    )
                except RuntimeError:
                    pass
    def _prefetch_around(self, msg_id: int, first: int, last: int, total_size: int, count: int):
        if count <= 0:
            return
        last_chunk = (total_size - 1) // CHUNK_SIZE
        before = max(0, first - count)
        if before < first:
            self._prefetch(msg_id, before, first - before, total_size)
        after = last + 1
        if after <= last_chunk:
            self._prefetch(msg_id, after, min(count, last_chunk - after + 1), total_size)

    # ---------- manutenção ----------
    def _trim_sync(self, keep_bytes: int):
        while self._chunk_bytes > keep_bytes and self._chunk_cache:
            _, old = self._chunk_cache.popitem(last=False)
            self._chunk_bytes -= len(old)
        while len(self._msg_cache) > 16:
            self._msg_cache.popitem(last=False)

    def trim_caches(self, keep_bytes: int = 0):
        self.loop.call_soon_threadsafe(self._trim_sync, keep_bytes)

    def stats(self) -> dict:
        return {
            "cache_blocos_mb": round(self._chunk_bytes / 1048576, 1),
            "blocos_em_cache": len(self._chunk_cache),
            "downloads_em_andamento": len(self._inflight),
            "pdfs_baixando": len(self._pdf_jobs),
        }

    # ---------- PDFs: download paralelo direto para o disco ----------
    def _prune_pdf_cache(self, keep: Path | None = None):
        files = [p for p in PDF_CACHE_DIR.glob("*.pdf") if p.is_file() and p != keep]
        keep_size = keep.stat().st_size if keep is not None and keep.exists() else 0
        total = keep_size + sum(p.stat().st_size for p in files)
        if total <= PDF_CACHE_MAX_TOTAL_BYTES:
            return
        files.sort(key=lambda p: p.stat().st_mtime)
        for p in files:
            if total <= PDF_CACHE_MAX_TOTAL_BYTES:
                break
            sz = p.stat().st_size
            try:
                p.unlink()
                total -= sz
            except OSError:
                pass

    async def _download_pdf(self, msg_id: int, total_size: int, target: Path) -> Path:
        tmp = PDF_CACHE_DIR / f"{msg_id}.part"
        n = max(1, -(-total_size // CHUNK_SIZE))
        tasks: list[asyncio.Future] = []
        await self.get_message(msg_id)  # resolve a mensagem uma vez só (os blocos reaproveitam)
        try:
            with open(tmp, "wb") as f:
                f.truncate(total_size)

                async def one(i: int):
                    if self._pdf_sem is None:
                        raise RuntimeError("Semáforo de download de PDF não inicializado.")
                    async with self._pdf_sem:
                        data = await self._fetch_chunk(msg_id, i, total_size)
                    f.seek(i * CHUNK_SIZE)
                    f.write(data)

                tasks = [asyncio.ensure_future(one(i)) for i in range(n)]
                await asyncio.gather(*tasks)
            os.replace(tmp, target)
        except BaseException:
            for t in tasks:
                t.cancel()
            try:
                tmp.unlink()
            except OSError:
                pass
            raise
        self._prune_pdf_cache(keep=target)
        return target

    async def _ensure_pdf(self, msg_id: int, total_size: int) -> Path:
        target = PDF_CACHE_DIR / f"{msg_id}.pdf"
        cached = self.get_cached_pdf(msg_id, total_size)
        if cached is not None:
            return cached
        job = self._pdf_jobs.get(msg_id)
        if job is None:
            job = asyncio.ensure_future(self._download_pdf(msg_id, total_size, target))
            self._pdf_jobs[msg_id] = job

            def _done(f, k=msg_id):
                self._pdf_jobs.pop(k, None)
                if not f.cancelled():
                    f.exception()

            job.add_done_callback(_done)
        return await asyncio.shield(job)  # várias abas/cliques esperam o MESMO download

    def get_cached_pdf(self, msg_id: int, total_size: int) -> Path | None:
        target = PDF_CACHE_DIR / f"{msg_id}.pdf"
        try:
            if target.stat().st_size != total_size:
                return None
            os.utime(target, None)
        except FileNotFoundError:
            return None
        return target

    def _schedule_prefetch(self, todo: list[tuple[int, int]]):
        for mid, size in todo:
            if len(self._pdf_jobs) >= PDF_PREFETCH_MAX_JOBS:
                break
            t = asyncio.ensure_future(self._ensure_pdf(mid, size))
            t.add_done_callback(lambda f: f.cancelled() or f.exception())

    def prefetch_pdfs(self, todo: list[tuple[int, int]]):
        try:
            self.loop.call_soon_threadsafe(self._schedule_prefetch, todo)
        except RuntimeError:
            pass
