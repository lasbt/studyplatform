import gc
import gzip
import hashlib
import html
import json
import os
import re
import threading
import time
import unicodedata
from urllib.parse import quote

from flask import Flask, Response, request, send_file
from .settings import (
    APP_NAME, CACHE_FILE, HOST, MAX_VIDEO_RANGE_BYTES, PDF_CACHE_DIR,
    PDF_CACHE_MAX_FILE_BYTES, PORT, PROGRESS_FILE, RAM_LIMIT_MB, WEB_DIR,
)
from .store import CourseStore
from .telegram import TelegramBridge, load_or_prompt_config

app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="/static")


# ======================== UTILITÁRIOS ========================
def content_disposition_header(filename: str, attachment: bool = False) -> str:
    disp = "attachment" if attachment else "inline"
    ascii_name = (
        unicodedata.normalize("NFKD", filename or "arquivo")
        .encode("ascii", "ignore")
        .decode("ascii")
    )
    ascii_name = re.sub(r'["\\\r\n]+', "_", ascii_name).strip() or "arquivo.pdf"
    utf8_name = quote(filename or ascii_name, safe="")
    return f'{disp}; filename="{ascii_name}"; filename*=UTF-8\'\'{utf8_name}'


def json_response(payload: dict, status: int = 200) -> Response:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    accept = request.headers.get("Accept-Encoding", "")
    if "gzip" in accept and len(raw) > 1024:
        compressed = gzip.compress(raw, compresslevel=5)
        resp = Response(compressed, status=status, mimetype="application/json")
        resp.headers["Content-Encoding"] = "gzip"
        resp.headers["Vary"] = "Accept-Encoding"
        return resp
    return Response(raw, status=status, mimetype="application/json")


def parse_range_header(range_header: str, file_size: int, cap_bytes: int | None = None):
    """Retorna (start, end) inclusivos ou None se inválido."""
    if not range_header or not range_header.startswith("bytes="):
        return None
    spec = range_header[6:].split(",")[0].strip()
    if "-" not in spec:
        return None
    start_str, end_str = spec.split("-", 1)
    try:
        if start_str == "":
            # Suffix range: bytes=-500
            suffix = int(end_str)
            if suffix <= 0:
                return None
            start = max(0, file_size - suffix)
            end = file_size - 1
        else:
            start = int(start_str)
            if end_str == "":
                end = file_size - 1
                if cap_bytes is not None:
                    end = min(end, start + cap_bytes - 1)
            else:
                end = min(int(end_str), file_size - 1)
                if cap_bytes is not None:
                    end = min(end, start + cap_bytes - 1)
    except ValueError:
        return None
    if start < 0 or start >= file_size or end < start:
        return None
    return start, end


# ======================== MEMÓRIA / SISTEMA ========================
def process_rss_mb() -> float | None:
    """Memória residente (MB) do processo. Usa psutil se existir; senão, fallback nativo."""
    try:
        import psutil  # type: ignore

        return psutil.Process().memory_info().rss / 1048576
    except ImportError:
        pass
    except Exception:
        return None
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class PMC(ctypes.Structure):
                _fields_ = [
                    ("cb", wintypes.DWORD),
                    ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t),
                ]

            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            psapi = ctypes.WinDLL("psapi", use_last_error=True)
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            psapi.GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(PMC), wintypes.DWORD]
            pmc = PMC()
            pmc.cb = ctypes.sizeof(PMC)
            if psapi.GetProcessMemoryInfo(k32.GetCurrentProcess(), ctypes.byref(pmc), pmc.cb):
                return pmc.WorkingSetSize / 1048576
            return None
        with open("/proc/self/statm", encoding="ascii") as f:
            return int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE") / 1048576
    except Exception:
        return None


# ======================== INICIALIZAÇÃO ========================
store = CourseStore(CACHE_FILE, PROGRESS_FILE)
store.reload_if_needed(force=True)
tg: TelegramBridge | None = None


def ensure_tg() -> TelegramBridge:
    if tg is None:
        raise RuntimeError("Cliente Telegram ainda não inicializado.")
    tg.wait_ready()
    return tg


def memory_guard():
    """Vigia a RAM do processo e libera caches antes de estourar o limite."""
    soft, hard = RAM_LIMIT_MB * 0.75, RAM_LIMIT_MB * 0.90
    while True:
        time.sleep(10)
        rss = process_rss_mb()
        if rss is None:
            return
        try:
            if rss > hard:
                if tg:
                    tg.trim_caches(0)
                store.drop_enriched()
                gc.collect()
            elif rss > soft:
                if tg:
                    tg.trim_caches(8 * 1048576)
                gc.collect()
        except Exception:
            pass


# ======================== ROTAS DE API ========================
@app.route("/favicon.ico")
def favicon():
    return Response(b"", status=204)


_INDEX_CACHE: dict = {}


@app.route("/")
@app.route("/courses")
@app.route("/courses/<course_id>")
@app.route("/courses/<course_id>/<int:msg_id>")
def index(**_view_args):
    if not _INDEX_CACHE:
        rendered = HTML_PAGE.replace("__APP_NAME__", html.escape(APP_NAME, quote=True))
        rendered = rendered.replace("__APP_NAME_JS__", json.dumps(APP_NAME))
        raw = rendered.encode("utf-8")
        _INDEX_CACHE.update(raw=raw, gz=gzip.compress(raw, 9), etag='"' + hashlib.md5(raw).hexdigest()[:16] + '"')
    headers = {"ETag": _INDEX_CACHE["etag"], "Cache-Control": "no-cache", "Vary": "Accept-Encoding"}
    if request.headers.get("If-None-Match") == _INDEX_CACHE["etag"]:
        return Response(status=304, headers=headers)
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        headers["Content-Encoding"] = "gzip"
        return Response(_INDEX_CACHE["gz"], mimetype="text/html", headers=headers)
    return Response(_INDEX_CACHE["raw"], mimetype="text/html", headers=headers)


@app.route("/api/cursos")
def api_cursos():
    if not CACHE_FILE.exists():
        return json_response(
            {"erro": "Catálogo ausente: sincronize os cursos para gerar aulas_cache.json."},
            status=503,
        )
    resp = json_response(store.list_courses(include_progress=not request.args.get("leve")))
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/api/curso/<curso_id>")
def api_curso(curso_id: str):
    hit = store.get_course_json(curso_id)
    if not hit:
        return json_response({"erro": "Curso não encontrado"}, status=404)
    body, gz, etag = hit
    headers = {"ETag": etag, "Cache-Control": "private, max-age=0, must-revalidate", "Vary": "Accept-Encoding"}
    if request.headers.get("If-None-Match") == etag:
        return Response(status=304, headers=headers)
    if "gzip" in request.headers.get("Accept-Encoding", ""):
        headers["Content-Encoding"] = "gzip"
        return Response(gz, mimetype="application/json", headers=headers)
    return Response(body, mimetype="application/json", headers=headers)


@app.route("/api/concluir", methods=["POST"])
def api_concluir():
    body = request.get_json(silent=True) or {}
    item_id = str(body.get("id") or "")
    done = bool(body.get("concluida", True))
    if not item_id:
        return json_response({"erro": "id obrigatório"}, status=400)
    store.toggle_done(item_id, done)
    return json_response({"ok": True})


@app.route("/api/posicao", methods=["POST"])
def api_posicao():
    body = request.get_json(silent=True) or {}
    item_id = str(body.get("id") or "")
    curso_id = str(body.get("curso_id") or "")
    try:
        pos = float(body.get("posicao") or 0)
    except (TypeError, ValueError):
        pos = 0.0
    try:
        watched_seconds = max(0.0, float(body.get("assistido") or 0))
    except (TypeError, ValueError):
        watched_seconds = 0.0
    if item_id:
        store.save_position(item_id, curso_id, pos, watched_seconds)
    return json_response({"ok": True})


@app.route("/api/status")
def api_status():
    telegram_ready = bool(tg is not None and tg.ready.is_set() and not tg.error)
    info = {
        "ram_mb": None,
        "limite_mb": RAM_LIMIT_MB,
        "catalogo_pronto": CACHE_FILE.exists(),
        "telegram_pronto": telegram_ready,
    }
    rss = process_rss_mb()
    if rss is not None:
        info["ram_mb"] = round(rss, 1)
    if telegram_ready:
        info.update(tg.stats())
    elif not CACHE_FILE.exists():
        info["aviso"] = "Catálogo ausente: sincronize os cursos para habilitar a biblioteca."
    else:
        info["aviso"] = "Telegram não configurado: catálogo disponível, reprodução indisponível."
    return json_response(info)


def _serve_media(msg_id: int, is_pdf: bool, download: bool):
    meta = store.get_msg_meta(msg_id)
    if not meta:
        return Response("Arquivo não encontrado no cache.", status=404, mimetype="text/plain")
    total_size = meta["tamanho"]
    filename = meta["nome"] + (".pdf" if is_pdf else ".mp4")
    mimetype = "application/pdf" if is_pdf else (meta["mime"] or "video/mp4")

    try:
        bridge = ensure_tg()
    except Exception as exc:
        return Response(f"Erro ao conectar no Telegram: {exc}", status=503, mimetype="text/plain")

    # Use completed cache files immediately; otherwise stream while a disk copy downloads.
    if is_pdf and 0 < total_size <= PDF_CACHE_MAX_FILE_BYTES:
        pdf_path = bridge.get_cached_pdf(msg_id, total_size)
        if pdf_path is not None:
            try:
                resp = send_file(
                    pdf_path,
                    mimetype="application/pdf",
                    as_attachment=download,
                    download_name=filename,
                    conditional=True,
                )
                resp.headers["Content-Disposition"] = content_disposition_header(filename, download)
                resp.headers["Accept-Ranges"] = "bytes"
                resp.headers["Cache-Control"] = "private, max-age=86400"
                return resp
            except OSError as exc:
                app.logger.warning("Erro ao servir PDF em cache %s: %s", msg_id, exc)
                return Response(f"Erro ao servir PDF: {exc}", status=502, mimetype="text/plain")
        if request.method != "HEAD":
            bridge.prefetch_pdfs([(msg_id, total_size)])

    if total_size <= 0:
        return Response("Tamanho de arquivo inválido.", status=502, mimetype="text/plain")

    range_header = request.headers.get("Range")
    cap = None if is_pdf else MAX_VIDEO_RANGE_BYTES

    if range_header:
        parsed = parse_range_header(range_header, total_size, cap_bytes=cap)
        if parsed is None:
            resp = Response(b"", status=416)
            resp.headers["Content-Range"] = f"bytes */{total_size}"
            return resp
        start, end = parsed
        status = 206
    else:
        start = 0
        end = total_size - 1 if is_pdf else min(total_size - 1, MAX_VIDEO_RANGE_BYTES - 1)
        status = 200 if end == total_size - 1 else 206
    length = end - start + 1

    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Disposition": content_disposition_header(filename, download),
        "Cache-Control": "private, max-age=3600",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{total_size}"

    if request.method == "HEAD":
        return Response(b"", status=status, mimetype=mimetype, headers=headers)

    stream = (
        bridge.stream_range(msg_id, start, length, total_size)
        if is_pdf
        else bridge.stream_range(msg_id, start, length, total_size, meta.get("duracao", 0))
    )
    return Response(
        stream,
        status=status,
        mimetype=mimetype,
        headers=headers,
        direct_passthrough=True,
    )


@app.route("/stream/<int:msg_id>", methods=["GET", "HEAD"])
def stream_video(msg_id: int):
    return _serve_media(msg_id, is_pdf=False, download=False)


@app.route("/pdf/<int:msg_id>", methods=["GET", "HEAD"])
def stream_pdf(msg_id: int):
    return _serve_media(msg_id, is_pdf=True, download=request.args.get("dl") == "1")


# ======================== FRONTEND ========================
HTML_PAGE = (WEB_DIR / "index.html").read_text(encoding="utf-8")



# ======================== EXECUÇÃO ========================
def _serve():
    try:
        from waitress import serve
    except ImportError:
        print("Dica: 'pip install waitress psutil' deixa o servidor muito mais estável e permite medir a RAM.")
        app.run(host=HOST, port=PORT, threaded=True, use_reloader=False)
        return
    import logging

    logging.getLogger("waitress").setLevel(logging.ERROR)
    serve(
        app,
        host=HOST,
        port=PORT,
        threads=16,                       # vídeo + PDF + API em paralelo sem fila
        channel_timeout=120,
        outbuf_overflow=1 * 1048576,      # não acumula resposta em RAM
        outbuf_high_watermark=4 * 1048576,
        send_bytes=262144,
        connection_limit=200,
        ident="player",
    )


def main():
    global tg
    gc.set_threshold(700, 10, 10)
    if not CACHE_FILE.exists():
        print("Catálogo ausente; o servidor ficará disponível em modo limitado.")
    else:
        cfg = load_or_prompt_config()
        if cfg is None:
            print("Telegram não configurado; cursos serão listados, mas a reprodução ficará indisponível.")
        else:
            print("Conectando ao Telegram em segundo plano...")
            tg = TelegramBridge(cfg, store)
            tg.wait_ready()
            threading.Thread(target=memory_guard, daemon=True).start()
    rss = process_rss_mb()
    print(f"Pronto! Player rodando em http://{HOST}:{PORT}  (Ctrl+C para encerrar)")
    print(f"Limite de RAM configurado: {RAM_LIMIT_MB} MB" + (f" | uso atual: {rss:.0f} MB" if rss else ""))
    print(f"Diagnóstico em http://{HOST}:{PORT}/api/status")
    try:
        _serve()
    except KeyboardInterrupt:
        pass
    finally:
        store.flush()


if __name__ == "__main__":
    main()
