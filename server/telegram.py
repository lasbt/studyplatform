import asyncio
import json
import logging
import os
import threading
import time
from collections import OrderedDict
from pathlib import Path

from telethon import TelegramClient
from telethon.tl.types import PeerChannel

from .settings import (
    BASE_DIR, CONFIG_FILE, LEGACY_CONFIG_FILE, MESSAGE_CACHE_SIZE, MESSAGE_TTL_SECONDS,
)
from .streaming import RangeStreamer


def load_telegram_config() -> dict | None:
    saved = {}
    config_path = CONFIG_FILE if CONFIG_FILE.exists() else LEGACY_CONFIG_FILE
    if config_path.exists():
        saved = json.loads(config_path.read_text(encoding="utf-8"))
    api_id = os.environ.get("TG_API_ID") or saved.get("api_id")
    api_hash = os.environ.get("TG_API_HASH") or saved.get("api_hash")
    session = os.environ.get("TG_SESSION") or saved.get("session")
    if not session:
        sessions = sorted(BASE_DIR.glob("*.session"))
        session = sessions[0].stem if sessions else "telegram_player"
    if not api_id or not api_hash:
        return None
    session_path = Path(session)
    if not session_path.is_absolute():
        session_path = BASE_DIR / session_path
    return {"api_id": int(api_id), "api_hash": str(api_hash), "session": str(session_path)}


class TelegramBridge:
    def __init__(self, config: dict, group_id: int):
        self.config, self.group_id = config, group_id
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.error = None
        self.client = None
        self.entity = None
        self.messages = OrderedDict()
        self.streamer = None
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self._connect())
            self.ready.set()
            self.loop.run_forever()
        except Exception as exc:
            self.error = exc
            logging.getLogger(__name__).error(
                "Não foi possível iniciar o cliente Telegram (%s).", type(exc).__name__,
            )
            self.ready.set()

    async def _connect(self) -> None:
        self.client = TelegramClient(
            self.config["session"], self.config["api_id"], self.config["api_hash"],
            receive_updates=False, request_retries=3, connection_retries=5,
            retry_delay=1, flood_sleep_threshold=60,
        )
        await self.client.start()
        await self._resolve_entity()
        self.streamer = RangeStreamer(self.client, self.loop, self.get_message)

    async def _resolve_entity(self) -> None:
        if not self.group_id:
            raise RuntimeError("O catálogo não informa o grupo do Telegram.")
        raw_id = str(self.group_id)
        channel_id = int(raw_id[4:] if raw_id.startswith("-100") else abs(self.group_id))
        try:
            self.entity = await self.client.get_entity(PeerChannel(channel_id))
        except Exception:
            async for dialog in self.client.iter_dialogs():
                if getattr(dialog.entity, "id", None) == channel_id:
                    self.entity = dialog.entity
                    break
        if self.entity is None:
            raise RuntimeError("O grupo do catálogo não foi encontrado nesta conta Telegram.")

    def wait_ready(self) -> None:
        self.ready.wait()
        if self.error:
            raise RuntimeError("Não foi possível conectar ao Telegram.") from self.error

    async def get_message(self, message_id: int, force: bool = False):
        if not force:
            cached = self.messages.get(message_id)
            if cached and time.monotonic() - cached[0] < MESSAGE_TTL_SECONDS:
                self.messages.move_to_end(message_id)
                return cached[1]
        message = await self.client.get_messages(self.entity, ids=message_id)
        if message and message.media:
            self.messages[message_id] = (time.monotonic(), message)
            self.messages.move_to_end(message_id)
            while len(self.messages) > MESSAGE_CACHE_SIZE:
                self.messages.popitem(last=False)
        return message

    def stream_range(self, message_id: int, start: int, length: int, total_size: int, duration: int):
        self.wait_ready()
        return self.streamer.stream(message_id, start, length, total_size, duration)
