---
name: studyplatform
description: Maintain the lightweight Studyplatform Telegram video player.
---

# Studyplatform engineering skill

The app lists video lessons, streams them from Telegram, keeps browser-local progress, and links
related apostillas directly to the browser's PDF viewer. Keep the product focused on that flow.

## Architecture

- `server/app.py` serves normal course paths, the catalog API, and media endpoints.
- `server/course_catalog.py` extracts video metadata; `server/documents.py` links related PDFs.
- `server/store.py` reads the optional catalog without modifying it.
- `server/telegram.py` connects Telethon; `server/streaming.py` handles bounded ranged streams.
- `www/app.js` handles navigation/local progress; `www/player.js` initializes local Plyr assets.
- Plyr assets are vendored in `www/vendor/plyr/`; never add a runtime CDN dependency.

## Data and behavior

- Never read, print, commit, or expose Telegram credentials or session files.
- The app must start without JSON files and must not create or modify any JSON file.
- `aulas_cache.json`, legacy `tg_config.json`, and legacy `progresso.json` are optional read-only
  inputs. Prefer environment variables for Telegram credentials.
- Playback state belongs in browser `localStorage`; legacy progress may be imported once but never
  written or synchronized by the server.
- Keep HTTP range requests, resume playback, and show remaining lesson time.
- Mark completion automatically after playback ends and at least 90% was watched. No completion button.
- Do not cache PDFs on disk or embed them in the course page; `/document/<id>` streams them inline.
- This single-profile app has no authentication; never describe it as a safe multi-user service.
- Keep errors visible and preserve keyboard access, responsive layout, and reduced-motion behavior.

## Validation

```bash
python -m unittest discover -s tests -v
python -m compileall -q server tests main.py
node --check www/app.js
node --check www/player.js
git diff --check
```

Verify direct loads and refreshes on `/courses` and `/courses/<course>/<message>`. Confirm that
running without catalog/config JSON creates no files.
