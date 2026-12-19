import re
import unicodedata
from urllib.parse import quote

from flask import Response, request

from .settings import MAX_VIDEO_RANGE_BYTES


def parse_range(value: str, size: int):
    if not value.startswith("bytes=") or "," in value or "-" not in value:
        return None
    start_text, end_text = value[6:].split("-", 1)
    try:
        if not start_text:
            suffix = min(int(end_text), MAX_VIDEO_RANGE_BYTES)
            if suffix <= 0:
                return None
            start, end = max(0, size - suffix), size - 1
        else:
            start = int(start_text)
            end = int(end_text) if end_text else size - 1
    except ValueError:
        return None
    end = min(end, size - 1, start + MAX_VIDEO_RANGE_BYTES - 1)
    return (start, end) if 0 <= start <= end < size else None


def _disposition(filename: str) -> str:
    ascii_name = unicodedata.normalize("NFKD", filename).encode("ascii", "ignore").decode()
    ascii_name = re.sub(r'["\\\r\n]+', "_", ascii_name).strip() or "video.mp4"
    return f'inline; filename="{ascii_name}"; filename*=UTF-8\'\'{quote(filename, safe="")}'


def serve_media(message_id: int, media_type: str, store, get_bridge):
    meta = store.get_message_meta(message_id)
    if not meta or meta["tipo"] != media_type:
        return Response("Arquivo não encontrado no catálogo.", status=404, mimetype="text/plain")
    size = int(meta["tamanho"])
    if size <= 0:
        return Response("Tamanho de arquivo inválido no catálogo.", status=502, mimetype="text/plain")
    try:
        bridge = get_bridge()
    except RuntimeError as exc:
        return Response(str(exc), status=503, mimetype="text/plain")
    range_header = request.headers.get("Range")
    if range_header:
        bounds = parse_range(range_header, size)
        if bounds is None:
            response = Response(b"", status=416)
            response.headers["Content-Range"] = f"bytes */{size}"
            return response
        start, end = bounds
        status = 206
    else:
        start, end = 0, min(size - 1, MAX_VIDEO_RANGE_BYTES - 1)
        status = 200 if end == size - 1 else 206
    length = end - start + 1
    headers = {
        "Accept-Ranges": "bytes",
        "Content-Length": str(length),
        "Content-Disposition": _disposition(meta["nome"] + (".pdf" if media_type == "pdf" else ".mp4")),
        "Cache-Control": "private, max-age=3600",
    }
    if status == 206:
        headers["Content-Range"] = f"bytes {start}-{end}/{size}"
    if request.method == "HEAD":
        return Response(b"", status=status, mimetype=meta["mime"], headers=headers)
    duration = meta.get("duracao", 0) if media_type == "video" else -1
    return Response(
        bridge.stream_range(message_id, start, length, size, duration),
        status=status, mimetype=meta["mime"], headers=headers, direct_passthrough=True,
    )
