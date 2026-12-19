import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "www"
CONFIG_FILE = BASE_DIR / "config.json"
LEGACY_CONFIG_FILE = BASE_DIR / "tg_config.json"
CACHE_FILE = BASE_DIR / "course_catalog.json"
LEGACY_CACHE_FILE = BASE_DIR / "aulas_cache.json"
LEGACY_PROGRESS_FILE = BASE_DIR / "progress.json"
PREVIOUS_PROGRESS_FILE = BASE_DIR / "progresso.json"
HOST = os.environ.get("HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "5000"))
CHUNK_SIZE = 1024 * 1024
PREFETCH_WINDOW = 4
PREFETCH_SECONDS = 15
PREFETCH_MAX_CHUNKS = 8
CHUNK_CACHE_BYTES = 32 * 1024 * 1024
MAX_VIDEO_RANGE_BYTES = 16 * 1024 * 1024
DOWNLOAD_CONCURRENCY = 4
MESSAGE_CACHE_SIZE = 64
MESSAGE_TTL_SECONDS = 20 * 60
