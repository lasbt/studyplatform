import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server import app as app_module
from server import run as run_module
from server import telegram as telegram_module
from server.documents import link_documents
from server.media import parse_range
from server.settings import CHUNK_SIZE
from server.store import CourseStore
from server.streaming import prefetch_chunks


def write_catalog(path: Path) -> None:
    path.write_text(json.dumps({
        "group_id": 123,
        "cursos": [{
            "id": "biology",
            "titulo": "Biologia - Curso teste (2026)",
            "modulos": [{
                "nome": "Aulas",
                "aulas": [
                    {"msg_id": 1, "tipo": "video", "titulo": "1. Ciclo celular.mp4",
                     "mime": "video/mp4", "duracao": 1800, "tamanho": 1000},
                    {"msg_id": 2, "tipo": "pdf", "titulo": "1. Ciclo celular - Apostila.pdf",
                     "mime": "application/pdf", "tamanho": 2000},
                    {"msg_id": 3, "tipo": "video", "titulo": "2 - Membrana plasmática",
                     "mime": "video/mp4", "duracao": 1200, "tamanho": 1000},
                ],
            }],
        }],
    }), encoding="utf-8")


class CourseCatalogTests(unittest.TestCase):
    def test_video_only_catalog_links_matching_documents(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "catalog.json"
            write_catalog(path)
            course = CourseStore(path).get_course("biology")
        self.assertEqual(course["total_videos"], 2)
        first = course["itens"][0]
        self.assertEqual(first["titulo"], "Ciclo celular")
        self.assertEqual(first["apostilas"], [{"msg_id": 2, "titulo": "1. Ciclo celular - Apostila"}])
        self.assertEqual(course["grupos"], [{"titulo": "Aulas 1–2", "inicio": 0, "fim": 2}])

    def test_title_match_wins_over_a_conflicting_lesson_number(self):
        videos = [
            {"msg_id": 1, "num": 1, "titulo": "Ciclo celular"},
            {"msg_id": 2, "num": 2, "titulo": "Membrana plasmática"},
        ]
        documents = [{"msg_id": 3, "titulo": "Aula 1 - Membrana plasmática"}]
        link_documents(videos, documents)
        self.assertNotIn("apostilas", videos[0])
        self.assertEqual(videos[1]["apostilas"][0]["msg_id"], 3)

    def test_server_runs_without_catalog_and_writes_no_json(self):
        with tempfile.TemporaryDirectory() as temp:
            catalog = Path(temp) / "missing.json"
            store = CourseStore(catalog)
            with patch.object(app_module, "store", store):
                response = app_module.app.test_client().get("/api/cursos")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["cursos"], [])
            response.close()
            serve = Mock()
            with patch.object(run_module, "store", store), \
                    patch.object(run_module, "CACHE_FILE", catalog), \
                    patch.object(run_module, "load_telegram_config", return_value=None), \
                    patch.dict(sys.modules, {"waitress": SimpleNamespace(serve=serve)}):
                run_module.main()
            serve.assert_called_once()
            self.assertEqual(list(Path(temp).iterdir()), [])

    def test_legacy_progress_is_read_only_for_browser_migration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            catalog, legacy = root / "catalog.json", root / "progresso.json"
            write_catalog(catalog)
            legacy.write_text(json.dumps({
                "concluidas": ["biology:1"],
                "posicoes": {"biology:1": 80},
                "ultima_aula": {"biology": "biology:1"},
                "assistido": {"biology:1": 50},
            }), encoding="utf-8")
            original = legacy.read_bytes()
            store = CourseStore(catalog, legacy)
            with patch.object(app_module, "store", store):
                response = app_module.app.test_client().get("/api/cursos?legacy=1")
            self.assertEqual(response.status_code, 200)
            self.assertIn("biology:1", response.get_json()["progresso"]["concluidas"])
            response.close()
            self.assertEqual(legacy.read_bytes(), original)


class PlayerApplicationTests(unittest.TestCase):
    def test_normal_routes_and_local_plyr_assets_are_served(self):
        client = app_module.app.test_client()
        for path in ("/courses", "/courses/biology", "/courses/biology/1"):
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            response.close()
        response = client.get("/courses/biology/1")
        page = response.get_data(as_text=True)
        response.close()
        self.assertIn('id="remainingTime"', page)
        self.assertIn('id="documentsList"', page)
        self.assertNotIn("pdfPreview", page)
        for path in (
            "/static/vendor/plyr/plyr.css", "/static/vendor/plyr/plyr.min.mjs",
            "/static/vendor/plyr/plyr.svg", "/static/app.js",
        ):
            response = client.get(path)
            self.assertEqual(response.status_code, 200)
            response.close()

    def test_removed_features_and_server_progress_endpoint_are_absent(self):
        client = app_module.app.test_client()
        for path in ("/planner", "/review", "/mentor", "/calendar", "/api/posicao", "/pdf/42"):
            with self.subTest(path=path):
                self.assertEqual(client.get(path).status_code, 404)

    def test_video_stream_uses_telegram_ranges(self):
        store = Mock()
        store.get_message_meta.return_value = {
            "tipo": "video", "nome": "Aula", "tamanho": 1000,
            "mime": "video/mp4", "duracao": 900,
        }
        bridge = Mock()
        bridge.stream_range.return_value = iter([b"video"])
        with patch.object(app_module, "store", store), patch.object(app_module, "_ready_telegram", return_value=bridge):
            response = app_module.app.test_client().get(
                "/stream/42", headers={"Range": "bytes=0-4"}, buffered=False,
            )
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.headers["Content-Range"], "bytes 0-4/1000")
        bridge.stream_range.assert_called_once_with(42, 0, 5, 1000, 900)
        response.close()

    def test_document_url_opens_pdf_inline_without_disk_cache(self):
        store = Mock()
        store.get_message_meta.return_value = {
            "tipo": "pdf", "nome": "Apostila", "tamanho": 1000,
            "mime": "application/pdf", "duracao": 0,
        }
        bridge = Mock()
        bridge.stream_range.return_value = iter([b"%PDF-"])
        with patch.object(app_module, "store", store), patch.object(app_module, "_ready_telegram", return_value=bridge):
            response = app_module.app.test_client().get(
                "/document/42", headers={"Range": "bytes=0-4"}, buffered=False,
            )
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.mimetype, "application/pdf")
        self.assertTrue(response.headers["Content-Disposition"].startswith("inline;"))
        bridge.stream_range.assert_called_once_with(42, 0, 5, 1000, -1)
        response.close()

    def test_ranges_are_bounded_and_prefetch_is_short(self):
        self.assertIsNone(parse_range("bytes=bad", 100))
        self.assertEqual(parse_range("bytes=-500", 1000), (500, 999))
        self.assertEqual(prefetch_chunks(120 * CHUNK_SIZE, 7200), 1)
        self.assertEqual(prefetch_chunks(10 * CHUNK_SIZE, 0), 4)

    def test_missing_telegram_credentials_are_optional(self):
        with tempfile.TemporaryDirectory() as temp:
            with patch.object(telegram_module, "CONFIG_FILE", Path(temp) / "missing.json"), \
                    patch.object(telegram_module, "BASE_DIR", Path(temp)), \
                    patch.dict(os.environ, {}, clear=True):
                self.assertIsNone(telegram_module.load_telegram_config())


if __name__ == "__main__":
    unittest.main()
