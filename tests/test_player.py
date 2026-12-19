import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, call, patch

from server import app as app_module
from server import telegram as telegram_module
from server.store import CourseStore


def write_catalog(path: Path) -> None:
    path.write_text(json.dumps({"cursos": [{
        "id": "biology",
        "titulo": "Biologia - Curso teste",
        "modulos": [{
            "nome": "Aulas",
            "aulas": [
                {
                    "msg_id": 1, "tipo": "video", "titulo": "1. Ciclo celular e divisão celular",
                    "mime": "video/mp4", "duracao": 1800, "tamanho": 1000,
                },
                {
                    "msg_id": 2, "tipo": "pdf", "titulo": "Aula 1 - Ciclo celular e divisão celular",
                    "mime": "application/pdf", "tamanho": 2000,
                },
                {
                    "msg_id": 3, "tipo": "video", "titulo": "2. Membrana plasmática",
                    "mime": "video/mp4", "duracao": 1200, "tamanho": 1000,
                },
            ],
        }],
    }]}), encoding="utf-8")


class CourseProgressTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.cache_path = root / "courses.json"
        self.progress_path = root / "progress.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_watch_position_and_completion_persist(self):
        store = CourseStore(self.cache_path, self.progress_path)
        store.save_position("biology:1", "biology", 80, 50)
        store.save_position("biology:1", "biology", 20, 35)
        store.toggle_done("biology:1", True)
        store.flush()

        reloaded = CourseStore(self.cache_path, self.progress_path)

        self.assertEqual(reloaded.progress["posicoes"]["biology:1"], 20)
        self.assertEqual(reloaded.progress["assistido"]["biology:1"], 50)
        self.assertIn("biology:1", reloaded.progress["concluidas"])
        self.assertEqual(reloaded.progress["ultima_aula"]["biology"], "biology:1")

    def test_course_listing_includes_enrolled_and_started_courses(self):
        self.cache_path.write_text(json.dumps({"cursos": [
            {"id": "enrolled", "titulo": "Matemática", "enrolled": True, "modulos": []},
            {"id": "started", "titulo": "Física", "modulos": []},
            {"id": "catalog", "titulo": "Química", "modulos": []},
        ]}), encoding="utf-8")
        store = CourseStore(self.cache_path, self.progress_path)
        store.reload_if_needed(force=True)
        store.save_position("started:12", "started", 20)

        courses = {item["id"]: item for item in store.list_courses()["cursos"]}

        self.assertTrue(courses["enrolled"]["enrolled"])
        self.assertTrue(courses["started"]["enrolled"])
        self.assertFalse(courses["catalog"]["enrolled"])
        self.assertEqual(courses["started"]["ultimo_item"], "started:12")

    def test_course_api_exposes_the_pdf_linked_to_a_video_lesson(self):
        write_catalog(self.cache_path)
        store = CourseStore(self.cache_path, self.progress_path)
        store.reload_if_needed(force=True)

        with patch.object(app_module, "store", store):
            response = app_module.app.test_client().get("/api/curso/biology")

        self.assertEqual(response.status_code, 200)
        course = response.get_json()
        first_video = next(item for item in course["itens"] if item["msg_id"] == 1)
        self.assertIn(2, first_video["pdf_ids"])
        self.assertEqual(course["pdf_index"]["2"]["titulo"], "Aula 1 - Ciclo celular e divisão celular")


class PlayerApplicationTests(unittest.TestCase):
    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        root = Path(self.temp_dir.name)
        self.cache_path = root / "courses.json"
        self.progress_path = root / "progress.json"

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_pages_and_assets_are_minimal_and_served_locally(self):
        client = app_module.app.test_client()
        page = client.get("/courses/demo/42")
        css = client.get("/static/player.css")
        script = client.get("/static/player.js")
        player_asset = client.get("/static/vendor/videojs/video.min.js")

        self.assertEqual(page.status_code, 200)
        self.assertIn(b'id="courseLibrary"', page.data)
        self.assertIn(b'id="coursePage"', page.data)
        self.assertIn(b'id="pdfList"', page.data)
        self.assertIn(b'href="/courses"', page.data)
        self.assertNotIn(b"planner", page.data.lower())
        self.assertNotIn(b"calendar", page.data.lower())
        self.assertIn("playbackRateMenuButton", script.get_data(as_text=True))
        self.assertIn("api/posicao", script.get_data(as_text=True))
        self.assertIn(".course-page", css.get_data(as_text=True))
        self.assertEqual(player_asset.status_code, 200)
        self.assertGreater(int(player_asset.headers["Content-Length"]), 100_000)

        for response in (page, css, script, player_asset):
            response.close()

    def test_removed_study_routes_are_not_exposed(self):
        client = app_module.app.test_client()
        for path in ("/planner", "/review", "/mentor", "/calendar", "/api/study", "/api/questions", "/thumbnail/42"):
            with self.subTest(path=path):
                response = client.get(path)
                self.assertEqual(response.status_code, 404)
                response.close()

    def test_missing_catalog_is_reported_without_blocking_startup(self):
        missing_cache = Path(self.temp_dir.name) / "missing-courses.json"
        with patch.object(app_module, "CACHE_FILE", missing_cache):
            response = app_module.app.test_client().get("/api/cursos")

        self.assertEqual(response.status_code, 503)
        self.assertIn("aulas_cache.json", response.get_json()["erro"])
        response.close()

    def test_server_starts_in_limited_mode_without_catalog(self):
        missing_cache = Path(self.temp_dir.name) / "missing.json"
        with patch.object(app_module, "CACHE_FILE", missing_cache), \
                patch.object(app_module, "_serve") as serve, \
                redirect_stdout(io.StringIO()):
            app_module.main()
        serve.assert_called_once()

    def test_missing_telegram_config_is_optional_in_noninteractive_mode(self):
        root = Path(self.temp_dir.name)
        with patch.object(telegram_module, "CONFIG_FILE", root / "tg_config.json"), \
                patch.object(telegram_module, "BASE_DIR", root), \
                patch.object(sys, "stdin", io.StringIO()), \
                patch.dict(os.environ, {}, clear=True):
            config = telegram_module.load_or_prompt_config()

        self.assertIsNone(config)

    def test_position_api_persists_watch_time(self):
        store = CourseStore(self.cache_path, self.progress_path)
        with patch.object(app_module, "store", store):
            response = app_module.app.test_client().post(
                "/api/posicao",
                json={"id": "biology:1", "curso_id": "biology", "posicao": 42, "assistido": 30},
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(store.progress["posicoes"]["biology:1"], 42)
        self.assertEqual(store.progress["assistido"]["biology:1"], 30)
        store.flush()

    def test_pdf_stream_starts_with_range_before_cache_completes(self):
        store = Mock()
        store.get_msg_meta.return_value = {"tipo": "pdf", "nome": "Apostila", "tamanho": 1000, "mime": "application/pdf"}
        bridge = Mock()
        bridge.get_cached_pdf.return_value = None
        bridge.stream_range.return_value = iter([b"%PDF-"])

        with patch.object(app_module, "store", store), patch.object(app_module, "ensure_tg", return_value=bridge):
            response = app_module.app.test_client().get("/pdf/42", headers={"Range": "bytes=0-4"}, buffered=False)

        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.headers["Content-Range"], "bytes 0-4/1000")
        bridge.prefetch_pdfs.assert_called_once_with([(42, 1000)])
        bridge.stream_range.assert_called_once_with(42, 0, 5, 1000)
        response.close()

    def test_video_stream_passes_duration_to_time_based_prefetch(self):
        store = Mock()
        store.get_msg_meta.return_value = {
            "tipo": "video", "nome": "Aula", "tamanho": 1000, "mime": "video/mp4", "duracao": 3600,
        }
        bridge = Mock()
        bridge.stream_range.return_value = iter([b"video"])

        with patch.object(app_module, "store", store), patch.object(app_module, "ensure_tg", return_value=bridge):
            response = app_module.app.test_client().get("/stream/42", headers={"Range": "bytes=0-4"}, buffered=False)

        self.assertEqual(response.status_code, 206)
        bridge.stream_range.assert_called_once_with(42, 0, 5, 1000, 3600)
        response.close()


class TelegramCacheTests(unittest.TestCase):
    def test_video_prefetch_window_is_bounded_and_scales_with_bitrate(self):
        chunk_size = telegram_module.CHUNK_SIZE
        self.assertEqual(telegram_module.video_prefetch_chunks(120 * chunk_size, 7200), 1)
        self.assertEqual(telegram_module.video_prefetch_chunks(240 * chunk_size, 3600), 4)
        self.assertEqual(telegram_module.video_prefetch_chunks(10 * chunk_size, 0), 4)
        self.assertEqual(telegram_module.video_prefetch_chunks(1000 * chunk_size, 60), 24)

    def test_video_prefetch_keeps_chunks_before_and_after_the_current_range(self):
        bridge = object.__new__(telegram_module.TelegramBridge)
        bridge._prefetch = Mock()

        telegram_module.TelegramBridge._prefetch_around(
            bridge, 42, 10, 11, 100 * telegram_module.CHUNK_SIZE, 3,
        )

        self.assertEqual(bridge._prefetch.call_args_list, [
            call(42, 7, 3, 100 * telegram_module.CHUNK_SIZE),
            call(42, 12, 3, 100 * telegram_module.CHUNK_SIZE),
        ])

    def test_pdf_cache_pruning_includes_the_new_file_in_disk_limit(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            cache_dir = Path(temp_dir)
            old_file = cache_dir / "old.pdf"
            new_file = cache_dir / "new.pdf"
            old_file.write_bytes(b"a" * 8)
            new_file.write_bytes(b"b" * 8)
            os.utime(old_file, (1, 1))
            bridge = object.__new__(telegram_module.TelegramBridge)

            with patch.object(telegram_module, "PDF_CACHE_DIR", cache_dir), \
                    patch.object(telegram_module, "PDF_CACHE_MAX_TOTAL_BYTES", 12):
                telegram_module.TelegramBridge._prune_pdf_cache(bridge, keep=new_file)

            self.assertFalse(old_file.exists())
            self.assertTrue(new_file.exists())


if __name__ == "__main__":
    unittest.main()
