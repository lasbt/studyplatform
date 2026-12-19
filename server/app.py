import json

from flask import Flask, Response, request, send_file

from .media import serve_media
from .settings import CACHE_FILE, LEGACY_PROGRESS_FILE, WEB_DIR
from .store import CourseStore

app = Flask(__name__, static_folder=str(WEB_DIR), static_url_path="/static")
store = CourseStore(CACHE_FILE, LEGACY_PROGRESS_FILE)
telegram = None


def set_telegram(bridge) -> None:
    global telegram
    telegram = bridge


def _json(payload: dict, status: int = 200, max_age: int = 300):
    response = Response(json.dumps(payload, ensure_ascii=False), status=status, mimetype="application/json")
    response.headers["Cache-Control"] = f"private, max-age={max_age}"
    return response


def _ready_telegram():
    if telegram is None:
        raise RuntimeError("O Telegram não está configurado neste servidor.")
    telegram.wait_ready()
    return telegram


@app.get("/favicon.ico")
def favicon():
    return Response(b"", status=204)


@app.get("/")
@app.get("/courses")
@app.get("/courses/<course_id>")
@app.get("/courses/<course_id>/<int:message_id>")
def index(**_route):
    return send_file(WEB_DIR / "index.html", max_age=0)


@app.get("/api/cursos")
def api_courses():
    catalog = store.list_courses()
    if request.args.get("legacy") == "1":
        progress = store.legacy_progress()
        if progress is not None:
            catalog["progresso"] = progress
    return _json(catalog)


@app.get("/api/curso/<course_id>")
def api_course(course_id: str):
    course = store.get_course(course_id)
    return _json(course, max_age=3600) if course else _json({"erro": "Curso não encontrado."}, 404)


@app.route("/stream/<int:message_id>", methods=["GET", "HEAD"])
def stream_video(message_id: int):
    return serve_media(message_id, "video", store, _ready_telegram)


@app.route("/document/<int:message_id>", methods=["GET", "HEAD"])
def stream_document(message_id: int):
    return serve_media(message_id, "pdf", store, _ready_telegram)
