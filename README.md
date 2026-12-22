# Morphe Archive

![Morphe Archive](assets/icon_preview.png)

Standalone index of Android apps, patch bundles, and updates for Morphe Manager. Live at `https://rugvedexe.github.io/morphe-archive/`.

## Layout
- `indexer/build.py` — concurrent Python indexer (zero third-party dependencies) generating `docs/data.json`, compact `docs/apps-lite.json`, and `SOURCES.md`.
- `indexer/icons.py` — resolves missing app icons (Google Play, F-Droid, Aptoide) with a 14-day miss cache.
- `indexer/make_icons.py` — builds the SVG/PNG icon set.
- `data/` — `sources.txt`, `blocked.txt`, `icon_cache.json`, `icon_misses.json`.
- `site/index.html` / `docs/` — responsive static web app with dark, OLED, and light themes, mobile 2-column grid / list toggle, bookmarks, URL hash sharing, and PWA support.
- `.github/workflows/sync.yml` — refreshes the index every 6 hours and deploys GitHub Pages directly (no bloated `data.json` commits in git history).

## Run locally
```bash
python3 indexer/build.py
python3 -m http.server 8765 --directory docs
```

Optional feed URL for **Morphe Helper**:
`https://rugvedexe.github.io/morphe-archive/apps-lite.json`
