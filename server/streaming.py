import asyncio
import logging
import time
from collections import OrderedDict, deque

from .settings import (
    CHUNK_CACHE_BYTES, CHUNK_SIZE, DOWNLOAD_CONCURRENCY,
    PREFETCH_MAX_CHUNKS, PREFETCH_SECONDS, PREFETCH_WINDOW,
)


def prefetch_chunks(total_size: int, duration: int) -> int:
    if total_size <= 0:
        return 0
    if duration < 0:
        return 0
    if duration <= 0:
        return min(PREFETCH_WINDOW, PREFETCH_MAX_CHUNKS)
    return min(PREFETCH_MAX_CHUNKS, max(1, (total_size * PREFETCH_SECONDS + duration * CHUNK_SIZE - 1) // (duration * CHUNK_SIZE)))


class RangeStreamer:
    def __init__(self, client, loop, get_message):
        self.client, self.loop, self.get_message = client, loop, get_message
        self.semaphore = asyncio.Semaphore(DOWNLOAD_CONCURRENCY)
        self.chunks = OrderedDict()
        self.inflight = {}
        self.cached_bytes = 0

    async def _download(self, message_id: int, index: int, total_size: int) -> bytes:
        offset = index * CHUNK_SIZE
        expected = min(CHUNK_SIZE, total_size - offset)
        for attempt in range(3):
            try:
                message = await self.get_message(message_id, force=attempt > 0)
                if not message or not message.media:
                    raise FileNotFoundError("Mídia não encontrada no Telegram.")
                async with self.semaphore:
                    parts = [
                        bytes(part) async for part in self.client.iter_download(
                            message.media, offset=offset, request_size=CHUNK_SIZE,
                            limit=1, file_size=total_size,
                        )
                    ]
                data = b"".join(parts)
                if len(data) != expected:
                    raise IOError("O Telegram devolveu um bloco incompleto.")
                return data
            except asyncio.CancelledError:
                raise
            except Exception:
                if attempt == 2:
                    raise
                await asyncio.sleep(.4 * (attempt + 1))
        raise IOError("Não foi possível baixar o bloco do vídeo.")

    async def _fetch(self, message_id: int, index: int, total_size: int) -> bytes:
        key = (message_id, index)
        if key in self.chunks:
            self.chunks.move_to_end(key)
            return self.chunks[key]
        future = self.inflight.get(key)
        if future is None:
            future = asyncio.ensure_future(self._download(message_id, index, total_size))
            self.inflight[key] = future
            future.add_done_callback(lambda task: self._cache_result(key, task))
        return await asyncio.shield(future)

    def _cache_result(self, key, task) -> None:
        self.inflight.pop(key, None)
        if task.cancelled() or task.exception():
            return
        data = task.result()
        if key in self.chunks:
            return
        self.chunks[key] = data
        self.cached_bytes += len(data)
        while self.cached_bytes > CHUNK_CACHE_BYTES and len(self.chunks) > 1:
            _, old = self.chunks.popitem(last=False)
            self.cached_bytes -= len(old)

    def _prefetch(self, message_id: int, first: int, count: int, total_size: int) -> None:
        last = (total_size - 1) // CHUNK_SIZE
        for index in range(first, min(first + count, last + 1)):
            if (message_id, index) not in self.chunks and (message_id, index) not in self.inflight:
                task = asyncio.ensure_future(self._fetch(message_id, index, total_size))
                task.add_done_callback(lambda result: result.cancelled() or result.exception())

    def _prefetch_ahead(self, message_id: int, last: int, total_size: int, count: int) -> None:
        after = last + 1
        if after * CHUNK_SIZE < total_size:
            self._prefetch(message_id, after, count, total_size)

    def stream(self, message_id: int, start: int, length: int, total_size: int, duration: int = 0):
        first = start // CHUNK_SIZE
        last = (start + length - 1) // CHUNK_SIZE
        skip, remaining, next_index = start % CHUNK_SIZE, length, first
        pending = deque()
        complete = False
        try:
            while remaining:
                while next_index <= last and len(pending) < PREFETCH_WINDOW:
                    pending.append(asyncio.run_coroutine_threadsafe(
                        self._fetch(message_id, next_index, total_size), self.loop,
                    ))
                    next_index += 1
                data = pending.popleft().result(timeout=90)
                data = data[skip:]
                skip = 0
                data = data[:remaining]
                if not data:
                    break
                remaining -= len(data)
                yield data
            complete = remaining == 0
        except GeneratorExit:
            raise
        except Exception as exc:
            logging.getLogger(__name__).warning("Falha ao transmitir vídeo %s: %s", message_id, exc)
            raise
        finally:
            for future in pending:
                future.cancel()
            if complete:
                self.loop.call_soon_threadsafe(
                    self._prefetch_ahead, message_id, last, total_size,
                    prefetch_chunks(total_size, duration),
                )
