# Morphe Index

![Morphe Index](assets/icon_preview.png)

Standalone index of Android apps, patch bundles, and updates for Morphe Manager. Live at `https://rugvedexe.github.io/morphe-index/`.

## Features
- Fast, responsive catalog of Morphe-compatible apps and patch bundles (mobile 2-column grid / list toggle, Dark / OLED / Light themes).
- All-bundles **Compare** matrix inside each app drawer with bundle picker, stale/fork filters, target APK versions, unique/shared highlights, and shareable links (`#app=<pkg>&view=compare`).
- Bundle detail drawers, health badges (`Active` / `Idle` / `Stale` / `Fork`), duplicate fork detection, and quick APK search links.
- Bookmarks with JSON export/import and shareable URL hashes, keyboard shortcuts (`/`, `1–3`, `Esc`), RSS feed (`feed.xml`), and `health.json`.

## Layout
- `indexer/build.py` — concurrent Python indexer (zero third-party dependencies) generating `docs/data.json`, compact `docs/apps-lite.json`, `docs/health.json`, `docs/feed.xml`, and `SOURCES.md`.
- `indexer/icons.py` — resolves missing app icons (Google Play, F-Droid, Aptoide) with a 14-day miss cache.
- `indexer/make_icons.py` — builds the SVG/PNG Morphe Index icon set.
- `data/` — `sources.txt`, `inactive.txt`, `blocked.txt`, `source_health.json`, `icon_cache.json`, `icon_misses.json`.
- `site/index.html` / `docs/` — static PWA deployed directly via GitHub Pages artifact.
- `.github/workflows/sync.yml` — checks & updates every **6 hours** (`0 */6 * * *`, UTC) with weekly GitHub discovery on Sundays and automatic dead-source pruning after 8 consecutive failures.

## Run locally
```bash
python3 indexer/build.py
python3 -m http.server 8765 --directory docs
```

Optional feed URL for **Morphe Helper**:
`https://rugvedexe.github.io/morphe-index/apps-lite.json`
