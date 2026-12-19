---
name: studyplatform
description: Maintain the minimal Studyplatform video and related-PDF player.
---

# Studyplatform engineering skill

The app has one purpose: list video courses, resume lessons, stream videos from Telegram,
and open PDFs linked to the selected lesson.

## Architecture

- `server/` is a Flask app. `server/app.py` serves the app shell and media/API routes.
- `server/store.py` reads `aulas_cache.json` and persists positions/completions in `progresso.json`.
- `server/telegram.py` streams media from Telegram and manages small video and PDF caches.
- `server/course_catalog.py` cleans course entries and links PDFs to lessons.
- `www/index.html`, `www/player.js`, and `www/player.css` implement the plain course list and player.
- Video.js is vendored in `www/vendor/videojs/`; do not add runtime CDN dependencies.

## Data and privacy

- Never read, print, commit, or expose `tg_config.json`, Telegram session files, or credentials.
- Do not overwrite or reset `progresso.json`, `aulas_cache.json`, or media cache data.
- This is a single-profile app. It has no login or per-student authorization; do not present it as a
  shared multi-user service.
- Keep media errors visible and preserve HTTP range requests for streaming video and PDFs.
- Keep progress saves local-first and synchronize position no more often than once per minute,
  except on pause, lesson change, and page exit.

## Validation

```bash
python -m unittest discover -s tests -v
python -m compileall -q server tests main.py
node --check www/player.js
git diff --check
```

Verify direct loads and refreshes on `/courses` and `/courses/<course>/<message>`.
