---
name: studyplatform
description: Maintain the lightweight Studyplatform Telegram video player.
---

# Studyplatform engineering skill

The app lists video lessons, streams them from Telegram, keeps browser-local progress, and links
related apostillas to their Telegram messages. Keep the product focused on that flow.

## Architecture

- `server/app.py` serves normal course paths, the catalog API, and the video stream endpoint.
- `server/course_catalog.py` extracts video metadata; `server/documents.py` links related PDFs.
- `server/store.py` reads the optional catalog without modifying it.
- `server/telegram.py` connects Telethon; `server/streaming.py` handles bounded ranged streams.
- `www/app.js` handles navigation/local progress; `www/player.js` initializes local Plyr assets.
- Plyr assets are vendored in `www/vendor/plyr/`; never add a runtime CDN dependency.

## Data and behavior

- Never read, print, commit, or expose Telegram credentials or session files.
- The app must start without JSON files and must not create or modify any JSON file.
- `course_catalog.json`, `config.json`, and `progress.json` use English names. Continue accepting
  legacy `aulas_cache.json`, `tg_config.json`, and `progresso.json` as read-only fallbacks.
- Telegram credentials remain server-only; prefer environment variables and never return config
  values or session material to the browser.
- Playback state belongs in browser `localStorage`; legacy progress may be imported once but never
  written or synchronized by the server.
- Keep HTTP range requests for videos, resume playback, and show remaining lesson time.
- Mark completion automatically after playback ends and at least 90% was watched. No completion button.
- Never add a PDF relay endpoint: related documents open their Telegram message at `t.me/c/...`.
- An external Telegram video link bypasses this app's relay but cannot preserve in-player position tracking.
- Telegram message links require the student to be signed in and authorized for the private channel.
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
