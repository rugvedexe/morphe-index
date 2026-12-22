"""Resolve and cache Android app icons for morphe-archive."""
from __future__ import annotations

import concurrent.futures
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

MISS_TTL_SECONDS = 14 * 86400
USER_AGENT = (
    "Mozilla/5.0 (Linux; Android 15; Pixel 9) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/133.0.0.0 Mobile Safari/537.36"
)
OG_IMAGE_RE = re.compile(r'property=["\']og:image["\']\s+content=["\']([^"\']+)["\']')
PLAY_SIZE_RE = re.compile(r"=[^/?#]+$")


def _get_text(url: str, timeout: int = 8) -> str | None:
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return resp.read().decode("utf-8", errors="ignore")
    except Exception:
        return None


def lookup_icon_url(package_name: str) -> str | None:
    """Try Google Play, then F-Droid, then Aptoide for an app icon URL."""
    encoded = urllib.parse.quote(package_name, safe=".")

    html = _get_text(f"https://play.google.com/store/apps/details?id={encoded}&hl=en")
    if html:
        match = OG_IMAGE_RE.search(html)
        if match:
            url = match.group(1).replace("&amp;", "&")
            if "play-lh.googleusercontent.com" in url:
                url = PLAY_SIZE_RE.sub("=s128-rw", url) if PLAY_SIZE_RE.search(url) else f"{url}=s128-rw"
            return url

    fdroid = _get_text(f"https://f-droid.org/api/v1/packages/{encoded}")
    if fdroid:
        try:
            if json.loads(fdroid).get("packageName"):
                return f"https://f-droid.org/repo/icons-640/{package_name}.png"
        except Exception:
            pass

    aptoide = _get_text(f"https://ws75.aptoide.com/api/7/app/getMeta?package_name={encoded}")
    if aptoide:
        try:
            icon = json.loads(aptoide).get("data", {}).get("icon")
            if isinstance(icon, str) and icon.startswith("http"):
                return icon
        except Exception:
            pass

    return None


def _load_dict(path: Path) -> dict:
    if not path.exists():
        return {}
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except Exception:
        return {}


def enrich_app_icons(
    apps: list[dict],
    cache_path: Path,
    misses_path: Path,
    max_lookups: int = 120,
    workers: int = 10,
) -> int:
    """Backfill missing iconUrl entries in-place and persist positive/negative caches."""
    now = int(time.time())
    cache = {k.lower(): v for k, v in _load_dict(cache_path).items() if isinstance(v, str) and v}
    misses = {
        k.lower(): int(v)
        for k, v in _load_dict(misses_path).items()
        if isinstance(v, (int, float)) and now - v < MISS_TTL_SECONDS
    }

    pending: list[str] = []
    for app in apps:
        pkg = (app.get("packageName") or "").strip()
        if not pkg or app.get("iconUrl"):
            continue
        key = pkg.lower()
        if key in cache:
            app["iconUrl"] = cache[key]
        elif key not in misses and len(pending) < max_lookups:
            pending.append(pkg)

    resolved = 0
    if pending:
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {pool.submit(lookup_icon_url, pkg): pkg for pkg in pending}
            for fut in concurrent.futures.as_completed(futures):
                pkg = futures[fut]
                key = pkg.lower()
                url = fut.result()
                if url:
                    cache[key] = url
                    misses.pop(key, None)
                    resolved += 1
                else:
                    misses[key] = now

        for app in apps:
            if not app.get("iconUrl"):
                key = (app.get("packageName") or "").lower()
                if key in cache:
                    app["iconUrl"] = cache[key]

    cache_path.write_text(json.dumps(dict(sorted(cache.items())), indent=2) + "\n", encoding="utf-8")
    misses_path.write_text(json.dumps(dict(sorted(misses.items())), indent=2) + "\n", encoding="utf-8")
    return resolved
