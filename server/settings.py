import os
import re
from pathlib import Path

# ======================== CONFIGURAÇÕES ========================
BASE_DIR = Path(__file__).resolve().parent.parent
WEB_DIR = BASE_DIR / "www"
CONFIG_FILE = BASE_DIR / "tg_config.json"
CACHE_FILE = BASE_DIR / "aulas_cache.json"
PROGRESS_FILE = BASE_DIR / "progresso.json"
PDF_CACHE_DIR = BASE_DIR / ".pdf_cache"

PORT = int(os.environ.get("PORT", "5000"))
HOST = os.environ.get("HOST", "127.0.0.1")

# --- Streaming (ajuste fino de desempenho) ---
CHUNK_SIZE = 1024 * 1024                  # 1 MB: maior bloco aceito pelo Telegram (alinhado)
PREFETCH_WINDOW = 4                       # blocos baixados em paralelo por vídeo (4 MB em voo)
VIDEO_PREFETCH_WINDOW_SECONDS = 60        # mantém cerca de 1 minuto em cada lado do seek
VIDEO_PREFETCH_MAX_CHUNKS = 24            # limita o prefetch por lado para respeitar o cache total
GLOBAL_DOWNLOAD_CONCURRENCY = 8           # teto global de downloads simultâneos (evita flood-wait)
MAX_VIDEO_RANGE_BYTES = 16 * 1024 * 1024  # tamanho máximo de cada resposta 206 de vídeo
CHUNK_CACHE_MAX_BYTES = 64 * 1024 * 1024  # cache LRU de blocos em RAM
MSG_CACHE_SIZE = 64
MSG_TTL_SECONDS = 20 * 60                 # referências de arquivo do Telegram expiram; renova

# --- PDFs ---
PDF_CACHE_MAX_FILE_BYTES = 60 * 1024 * 1024     # até aqui: baixa inteiro (em paralelo) para o disco
PDF_CACHE_MAX_TOTAL_BYTES = 200 * 1024 * 1024   # reserva espaço para o app em hospedagens com disco limitado
PDF_PARALLEL = 6                                # blocos de PDF baixados ao mesmo tempo
PDF_PREFETCH_MAX_JOBS = 6

# --- Aparência ---
APP_NAME = re.sub(r'[<>"\\]', "", os.environ.get("PLAYER_NAME", "Sala de Estudos")) or "Sala de Estudos"

# --- Memória ---
RAM_LIMIT_MB = int(os.environ.get("PLAYER_RAM_LIMIT_MB", "450"))  # meta: ficar abaixo de 500 MB

PDF_CACHE_DIR.mkdir(exist_ok=True)
