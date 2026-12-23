#!/usr/bin/env python3
"""
Standalone Morphe Index builder.

Reads community patch repo references from data/sources.txt, optionally discovers
new GitHub repos, inspects patches-bundle.json and patches-list.json concurrently,
enriches missing app icons, and outputs:
  - docs/data.json       (full minified index)
  - docs/apps-lite.json  (compact index without changelog items)
  - SOURCES.md           (markdown list of active repos)
"""
from __future__ import annotations

import concurrent.futures
import datetime as dt
import email.utils
import hashlib
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

from icons import enrich_app_icons

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"
SOURCES_FILE = DATA_DIR / "sources.txt"
INACTIVE_FILE = DATA_DIR / "inactive.txt"
BLOCKED_FILE = DATA_DIR / "blocked.txt"
SOURCE_HEALTH_FILE = DATA_DIR / "source_health.json"
ICON_CACHE = DATA_DIR / "icon_cache.json"
ICON_MISSES = DATA_DIR / "icon_misses.json"
SOURCES_MD = ROOT / "SOURCES.md"
PRUNE_FAILURE_THRESHOLD = 8
SITE_URL = "https://rugvedexe.github.io/morphe-index/"

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
HTTP_UA = "MorpheIndexBot/1.0 (+https://github.com/rugvedexe/morphe-index)"


def classify_health(date_str: str, today: dt.date) -> tuple[str, int | None]:
    """Return (status, age_days) where status is active|idle|stale|unknown."""
    m = DATE_RE.search(date_str or "")
    if not m:
        return "unknown", None
    try:
        parsed = dt.date.fromisoformat(m.group(0))
        age = max(0, (today - parsed).days)
    except ValueError:
        return "unknown", None
    if age <= 30:
        return "active", age
    if age <= 90:
        return "idle", age
    return "stale", age


def load_source_health() -> dict[str, dict]:
    if not SOURCE_HEALTH_FILE.exists():
        return {}
    try:
        raw = json.loads(SOURCE_HEALTH_FILE.read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except Exception:
        return {}


def save_source_health(health_map: dict[str, dict]) -> None:
    SOURCE_HEALTH_FILE.parent.mkdir(parents=True, exist_ok=True)
    SOURCE_HEALTH_FILE.write_text(
        json.dumps(health_map, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def compute_repo_fingerprint(apps_map: dict[str, dict], universal: list[dict]) -> str:
    """Stable SHA-1 signature of all package:patch pairs to spot byte-equivalent forks."""
    tokens: list[str] = []
    for pkg, info in apps_map.items():
        for p_name in info["patches"].keys():
            tokens.append(f"{pkg}:{p_name}")
    for u in universal:
        tokens.append(f"*:{u.get('name', '')}")
    if not tokens:
        return ""
    tokens.sort()
    return hashlib.sha1("\n".join(tokens).encode("utf-8")).hexdigest()[:16]


def read_lines(path: Path) -> list[str]:
    if not path.exists():
        return []
    return [
        line.strip()
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def parse_repo(entry: str) -> dict | None:
    raw = entry.strip().rstrip("/")
    if not raw:
        return None
    if raw.startswith(("http://", "https://")):
        parsed = urllib.parse.urlparse(raw)
        host = parsed.netloc.lower().removeprefix("www.")
        path = parsed.path.strip("/").removesuffix(".git")
    else:
        host = "github.com"
        path = raw.removesuffix(".git")
    if "/" not in path:
        return None
    owner = path.split("/")[0]
    if host == "gitlab.com":
        raw_bases = [
            f"https://gitlab.com/{path}/-/raw/main",
            f"https://gitlab.com/{path}/-/raw/master",
        ]
        web_url = f"https://gitlab.com/{path}"
        avatar_url = ""
        add_url = f"https://morphe.software/add-source?url={urllib.parse.quote(raw_bases[0] + '/patches-bundle.json', safe='')}"
    else:
        raw_bases = [
            f"https://raw.githubusercontent.com/{path}/main",
            f"https://raw.githubusercontent.com/{path}/master",
        ]
        web_url = f"https://github.com/{path}"
        avatar_url = f"https://github.com/{owner}.png?size=96"
        add_url = f"https://morphe.software/add-source?github={urllib.parse.quote(path, safe='/')}"
    return {
        "repo": path,
        "host": host,
        "webUrl": web_url,
        "avatarUrl": avatar_url,
        "addUrl": add_url,
        "rawBases": raw_bases,
    }


def fetch_json(url: str, timeout: int = 10, headers: dict | None = None):
    hdrs = {"User-Agent": HTTP_UA, "Accept": "application/json"}
    if headers:
        hdrs.update(headers)
    try:
        req = urllib.request.Request(url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            if resp.status != 200:
                return None
            return json.loads(resp.read().decode("utf-8", errors="ignore"))
    except Exception:
        return None


def discover_github_repos(token: str | None) -> list[str]:
    """Optional weekly discovery via GitHub search API."""
    queries = [
        "morphe+patches+in:name,description",
        "topic:morphe-patches",
    ]
    headers = {"Authorization": f"Bearer {token}"} if token else None
    found: set[str] = set()
    for q in queries:
        for page in (1, 2):
            url = f"https://api.github.com/search/repositories?q={q}&sort=updated&per_page=100&page={page}"
            data = fetch_json(url, timeout=15, headers=headers)
            if not isinstance(data, dict):
                break
            items = data.get("items") or []
            for item in items:
                full = (item.get("full_name") or "").strip()
                if full and not item.get("archived"):
                    found.add(full)
            if len(items) < 100:
                break
    return sorted(found, key=str.lower)


def extract_date(bundle: dict) -> tuple[str, str]:
    title = ""
    date = ""
    version = str(bundle.get("version") or "").strip()
    changes = bundle.get("latestChanges") or bundle.get("changelog")
    if isinstance(changes, dict):
        title = str(changes.get("title") or version).strip()
        date = str(changes.get("date") or "").strip()
    elif isinstance(changes, str):
        title = changes.splitlines()[0][:120].strip()
    if not date:
        for field in (
            bundle.get("created_at"),
            bundle.get("createdAt"),
            bundle.get("updated_at"),
            bundle.get("updatedAt"),
            bundle.get("date"),
            title,
            bundle.get("description"),
        ):
            if not field:
                continue
            m = DATE_RE.search(str(field))
            if m:
                date = m.group(0)
                break
    if not title and version:
        title = f"{version} ({date})" if date else version
    return title, date


def parse_changelog_items(bundle: dict) -> list[dict]:
    items = []
    desc = bundle.get("description")
    if isinstance(desc, str) and desc.strip():
        items.append({"category": "Release", "text": desc.strip()[:220]})
    return items


def inspect_repo(meta: dict) -> dict | None:
    """Fetch patches-bundle.json and patches-list.json for a single repo."""
    bundle = None
    base_used = None
    for base in meta["rawBases"]:
        candidate = fetch_json(f"{base}/patches-bundle.json", timeout=8)
        if isinstance(candidate, dict):
            bundle = candidate
            base_used = base
            break
    if not bundle or not base_used:
        return None

    source_url = f"{base_used}/patches-bundle.json"
    patches_raw = fetch_json(f"{base_used}/patches-list.json", timeout=10)
    if isinstance(patches_raw, dict):
        patch_entries = patches_raw.get("patches") or patches_raw.get("items") or []
    elif isinstance(patches_raw, list):
        patch_entries = patches_raw
    else:
        patch_entries = []

    if not patch_entries and not bundle.get("download_url"):
        return None

    title, date = extract_date(bundle)
    apps_map: dict[str, dict] = {}
    universal: list[dict] = []
    total_patches = 0

    for p in patch_entries:
        if not isinstance(p, dict):
            continue
        p_name = str(p.get("name") or "").strip()
        if not p_name:
            continue
        total_patches += 1
        p_desc = str(p.get("description") or "").strip()
        compat = p.get("compatiblePackages")

        if not compat:
            universal.append({"name": p_name, "description": p_desc})
            continue

        if isinstance(compat, dict):
            compat_iter = [{"name": k, "versions": v} for k, v in compat.items()]
        elif isinstance(compat, list):
            compat_iter = compat
        else:
            compat_iter = []

        for pkg_obj in compat_iter:
            display_name = ""
            icon_color = ""
            icon_url = ""
            vers: list[str] = []
            if isinstance(pkg_obj, str):
                pkg = pkg_obj.strip()
            elif isinstance(pkg_obj, dict):
                # Prefer real Android package ID over human display name
                pkg = str(
                    pkg_obj.get("packageName")
                    or pkg_obj.get("package_name")
                    or ""
                ).strip()
                raw_name = str(pkg_obj.get("name") or "").strip()
                if not pkg:
                    # Legacy format where "name" holds the package ID (contains dots, no spaces)
                    if "." in raw_name and " " not in raw_name:
                        pkg = raw_name
                    else:
                        continue
                elif raw_name and raw_name != pkg:
                    display_name = raw_name

                icon_color = str(pkg_obj.get("appIconColor") or pkg_obj.get("iconColor") or "").strip()
                icon_url = str(pkg_obj.get("iconUrl") or pkg_obj.get("appIconUrl") or "").strip()

                raw_v = pkg_obj.get("versions") or []
                vers.extend(str(v).strip() for v in raw_v if v and str(v).strip().lower() != "null")
                for tgt in (pkg_obj.get("targets") or []):
                    if isinstance(tgt, dict):
                        tv = str(tgt.get("version") or "").strip()
                        if tv and tv.lower() != "null" and tv not in vers:
                            vers.append(tv)
            else:
                continue
            if not pkg:
                continue
            entry = apps_map.setdefault(
                pkg,
                {
                    "packageName": pkg,
                    "name": display_name,
                    "iconColor": icon_color,
                    "iconUrl": icon_url,
                    "patches": {},
                    "versions": set(),
                },
            )
            if not entry["name"] and display_name:
                entry["name"] = display_name
            if not entry["iconColor"] and icon_color:
                entry["iconColor"] = icon_color
            if not entry["iconUrl"] and icon_url:
                entry["iconUrl"] = icon_url
            if p_name not in entry["patches"] or (not entry["patches"][p_name] and p_desc):
                entry["patches"][p_name] = p_desc
            entry["versions"].update(vers)

    fingerprint = compute_repo_fingerprint(apps_map, universal)
    return {
        "repo": meta["repo"],
        "host": meta["host"],
        "webUrl": meta["webUrl"],
        "avatarUrl": meta["avatarUrl"],
        "addUrl": meta["addUrl"],
        "source": source_url,
        "patchCount": total_patches,
        "appCount": len(apps_map),
        "fingerprint": fingerprint,
        "latestChanges": {
            "title": title,
            "date": date,
            "items": parse_changelog_items(bundle),
        },
        "apps": apps_map,
        "universal": universal,
    }


def compact_source(s: dict) -> dict:
    lc = s.get("latestChanges") or {}
    out = {
        "repo": s["repo"],
        "host": s.get("host"),
        "webUrl": s.get("webUrl"),
        "addUrl": s.get("addUrl"),
        "source": s.get("source"),
        "avatarUrl": s.get("avatarUrl"),
        "versions": s.get("versions", []),
        "patches": s.get("patches", []),
        "health": s.get("health"),
        "ageDays": s.get("ageDays"),
        "forkOf": s.get("forkOf"),
    }
    if lc.get("title") or lc.get("date"):
        out["latestChanges"] = {"title": lc.get("title", ""), "date": lc.get("date", "")}
    return {k: v for k, v in out.items() if v is not None}


def build_index(limit: int | None = None, discover: bool = False) -> dict:
    blocked = {line.lower() for line in read_lines(BLOCKED_FILE)}
    seeds = read_lines(SOURCES_FILE)
    health_map = load_source_health()
    today = dt.datetime.now(dt.timezone.utc).date()
    today_iso = today.isoformat()

    if discover:
        token = os.environ.get("GITHUB_TOKEN")
        new_repos = discover_github_repos(token)
        existing_lc = {r.lower() for r in seeds}
        added = [r for r in new_repos if r.lower() not in existing_lc and r.lower() not in blocked]
        if added:
            seeds.extend(added)
            SOURCES_FILE.write_text("\n".join(sorted(set(seeds), key=str.lower)) + "\n", encoding="utf-8")
            print(f"Discovered {len(added)} new candidate repos")

    metas = []
    seen = set()
    for line in seeds:
        if line.lower() in blocked:
            continue
        meta = parse_repo(line)
        if not meta:
            continue
        key = f"{meta['host']}/{meta['repo'].lower()}"
        if key in seen:
            continue
        seen.add(key)
        meta["rawLine"] = line
        meta["healthKey"] = key
        metas.append(meta)

    if limit:
        metas = metas[:limit]

    print(f"Inspecting {len(metas)} patch repositories...")
    active_repos: list[dict] = []
    succeeded_keys: set[str] = set()
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        future_map = {pool.submit(inspect_repo, m): m for m in metas}
        for fut in concurrent.futures.as_completed(future_map):
            meta = future_map[fut]
            res = fut.result()
            if res and (res["appCount"] > 0 or res["universal"]):
                active_repos.append(res)
                succeeded_keys.add(meta["healthKey"])

    failed_count = len(metas) - len(succeeded_keys)
    pruned_lines: list[str] = []

    # Only update failure tracking on full runs (never prune during INDEX_LIMIT dry-runs)
    if not limit:
        for meta in metas:
            hk = meta["healthKey"]
            prev = health_map.get(hk, {})
            if hk in succeeded_keys:
                health_map[hk] = {"failures": 0, "lastOk": today_iso}
            else:
                fails = int(prev.get("failures", 0)) + 1
                health_map[hk] = {"failures": fails, "lastOk": prev.get("lastOk", "")}
                if fails >= PRUNE_FAILURE_THRESHOLD:
                    pruned_lines.append(meta["rawLine"])

        if pruned_lines:
            pruned_lc = {x.lower() for x in pruned_lines}
            kept_seeds = [s for s in seeds if s.lower() not in pruned_lc]
            existing_inactive = read_lines(INACTIVE_FILE)
            inactive_lc = {x.lower() for x in existing_inactive}
            merged_inactive = existing_inactive + [x for x in pruned_lines if x.lower() not in inactive_lc]
            SOURCES_FILE.write_text("\n".join(kept_seeds) + "\n", encoding="utf-8")
            INACTIVE_FILE.write_text("\n".join(sorted(set(merged_inactive), key=str.lower)) + "\n", encoding="utf-8")
            print(f"Pruned {len(pruned_lines)} dead sources (>= {PRUNE_FAILURE_THRESHOLD} consecutive failures) to inactive.txt")

        # Keep health map tidy for active/tracked sources only
        active_hk = {m["healthKey"] for m in metas}
        health_map = {k: v for k, v in health_map.items() if k in active_hk and k.lower() not in {p.lower() for p in pruned_lines}}
        save_source_health(health_map)

    print(f"Active repositories with patches: {len(active_repos)} (failed/empty: {failed_count})")

    # Classify bundle health & detect duplicate patch fingerprints
    canonical_by_fp: dict[str, str] = {}
    status_counts = {"active": 0, "idle": 0, "stale": 0, "unknown": 0}
    duplicate_fork_count = 0

    for r in sorted(active_repos, key=lambda x: (-x["patchCount"], -x["appCount"], x["repo"].lower())):
        status, age_days = classify_health(r["latestChanges"]["date"], today)
        r["health"] = status
        r["ageDays"] = age_days
        status_counts[status] = status_counts.get(status, 0) + 1

        fp = r.get("fingerprint") or ""
        if fp and (r["patchCount"] >= 2 or r["appCount"] >= 1):
            owner_repo = canonical_by_fp.get(fp)
            if owner_repo and owner_repo.lower() != r["repo"].lower():
                r["forkOf"] = owner_repo
                duplicate_fork_count += 1
            else:
                canonical_by_fp[fp] = r["repo"]
                r["forkOf"] = None
        else:
            r["forkOf"] = None

    merged_apps: dict[str, dict] = {}
    universal_sources: list[dict] = []
    repo_summaries: list[dict] = []
    recent_sources: list[dict] = []
    total_universal = 0

    for r in sorted(active_repos, key=lambda x: (-x["patchCount"], x["repo"].lower())):
        repo_summaries.append({
            "repo": r["repo"],
            "host": r["host"],
            "webUrl": r["webUrl"],
            "addUrl": r["addUrl"],
            "source": r["source"],
            "avatarUrl": r["avatarUrl"],
            "appCount": r["appCount"],
            "patchCount": r["patchCount"],
            "health": r["health"],
            "ageDays": r["ageDays"],
            "forkOf": r["forkOf"],
            "latestChanges": {"title": r["latestChanges"]["title"], "date": r["latestChanges"]["date"]},
        })

        if r["latestChanges"]["date"] or r["latestChanges"]["title"]:
            recent_sources.append({
                "repo": r["repo"],
                "host": r["host"],
                "webUrl": r["webUrl"],
                "addUrl": r["addUrl"],
                "avatarUrl": r["avatarUrl"],
                "health": r["health"],
                "appCount": r["appCount"],
                "patchCount": r["patchCount"],
                "latestChanges": r["latestChanges"],
            })

        if r["universal"]:
            total_universal += len(r["universal"])
            universal_sources.append({
                "repo": r["repo"],
                "host": r["host"],
                "webUrl": r["webUrl"],
                "addUrl": r["addUrl"],
                "source": r["source"],
                "avatarUrl": r["avatarUrl"],
                "patches": r["universal"],
                "health": r["health"],
                "ageDays": r["ageDays"],
                "forkOf": r["forkOf"],
                "latestChanges": {"title": r["latestChanges"]["title"], "date": r["latestChanges"]["date"]},
            })

        for pkg, info in r["apps"].items():
            fallback_name = pkg.split(".")[-1].replace("_", " ").replace("-", " ").title()
            target = merged_apps.setdefault(
                pkg,
                {
                    "packageName": pkg,
                    "name": info.get("name") or fallback_name,
                    "iconUrl": info.get("iconUrl") or "",
                    "iconColor": info.get("iconColor") or "",
                    "versions": set(),
                    "patches": {},
                    "sources": [],
                },
            )
            if info.get("name") and (not target["name"] or target["name"] == fallback_name):
                target["name"] = info["name"]
            if info.get("iconColor") and not target["iconColor"]:
                target["iconColor"] = info["iconColor"]
            if info.get("iconUrl") and not target["iconUrl"]:
                target["iconUrl"] = info["iconUrl"]
            p_list = [{"name": k, "description": v} for k, v in sorted(info["patches"].items())]
            v_list = sorted(info["versions"], reverse=True)
            target["versions"].update(v_list)
            for k, v in info["patches"].items():
                if k not in target["patches"] or (not target["patches"][k] and v):
                    target["patches"][k] = v
            target["sources"].append({
                "repo": r["repo"],
                "host": r["host"],
                "webUrl": r["webUrl"],
                "addUrl": r["addUrl"],
                "source": r["source"],
                "avatarUrl": r["avatarUrl"],
                "health": r["health"],
                "ageDays": r["ageDays"],
                "forkOf": r["forkOf"],
                "latestChanges": r["latestChanges"],
                "versions": v_list,
                "patches": p_list,
            })

    apps_out: list[dict] = []
    for pkg in sorted(merged_apps):
        a = merged_apps[pkg]
        p_details = [{"name": k, "description": v} for k, v in sorted(a["patches"].items())]
        apps_out.append({
            "packageName": pkg,
            "name": a["name"],
            "iconUrl": a["iconUrl"],
            "iconColor": a["iconColor"],
            "versions": sorted(a["versions"], reverse=True),
            "patches": [p["name"] for p in p_details],
            "patchDetails": p_details,
            "sources": sorted(a["sources"], key=lambda s: -len(s["patches"])),
        })

    new_icons = enrich_app_icons(apps_out, ICON_CACHE, ICON_MISSES, max_lookups=2500, workers=16)
    print(f"Resolved {new_icons} new app icons")

    recent_sources.sort(key=lambda r: r["latestChanges"].get("date", ""), reverse=True)
    generated_dt = dt.datetime.now(dt.timezone.utc)
    generated_at = generated_dt.strftime("%Y-%m-%d %H:%M UTC")
    total_patches = sum(len(a["patches"]) for a in apps_out)

    health_summary = {
        "generatedAt": generated_at,
        "generatedIso": generated_dt.isoformat(),
        "totalScanned": len(metas),
        "activeCount": len(repo_summaries),
        "failedCount": failed_count,
        "prunedCount": len(pruned_lines),
        "duplicateForkCount": duplicate_fork_count,
        "statusCounts": status_counts,
    }

    return {
        "generatedAt": generated_at,
        "generatedIso": generated_dt.isoformat(),
        "repoCount": len(repo_summaries),
        "appCount": len(apps_out),
        "patchCount": total_patches,
        "universalPatchCount": total_universal,
        "health": health_summary,
        "repos": repo_summaries,
        "universalSources": universal_sources,
        "recentSources": recent_sources[:80],
        "apps": apps_out,
    }


def write_rss_feed(data: dict) -> Path:
    feed_path = DOCS_DIR / "feed.xml"
    now_rfc = email.utils.format_datetime(dt.datetime.now(dt.timezone.utc))
    items_xml: list[str] = []
    for r in (data.get("recentSources") or [])[:50]:
        lc = r.get("latestChanges") or {}
        repo = r.get("repo") or "bundle"
        title = lc.get("title") or "Updated release"
        date_str = lc.get("date") or ""
        pub_rfc = now_rfc
        m = DATE_RE.search(date_str)
        if m:
            try:
                d_obj = dt.datetime.fromisoformat(m.group(0) + "T00:00:00+00:00")
                pub_rfc = email.utils.format_datetime(d_obj)
            except ValueError:
                pass
        link = r.get("webUrl") or SITE_URL
        desc = f"{repo} — {r.get('appCount', 0)} apps, {r.get('patchCount', 0)} patches. {title}"
        guid = f"{repo}@{date_str or title}"
        items_xml.append(
            "    <item>\n"
            f"      <title>{xml_escape(f'{repo}: {title}')}</title>\n"
            f"      <link>{xml_escape(link)}</link>\n"
            f"      <guid isPermaLink=\"false\">{xml_escape(guid)}</guid>\n"
            f"      <pubDate>{pub_rfc}</pubDate>\n"
            f"      <description>{xml_escape(desc)}</description>\n"
            "    </item>"
        )

    rss = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0">\n'
        "  <channel>\n"
        "    <title>Morphe Index — Bundle Updates</title>\n"
        f"    <link>{xml_escape(SITE_URL)}</link>\n"
        "    <description>Latest Morphe patch bundle updates and releases.</description>\n"
        f"    <lastBuildDate>{now_rfc}</lastBuildDate>\n"
        + "\n".join(items_xml)
        + "\n  </channel>\n</rss>\n"
    )
    feed_path.write_text(rss, encoding="utf-8")
    return feed_path


def write_outputs(data: dict) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    full_path = DOCS_DIR / "data.json"
    lite_path = DOCS_DIR / "apps-lite.json"
    health_path = DOCS_DIR / "health.json"

    full_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    health_path.write_text(json.dumps(data.get("health") or {}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    feed_path = write_rss_feed(data)

    lite = {
        "generatedAt": data["generatedAt"],
        "generatedIso": data.get("generatedIso"),
        "repoCount": data["repoCount"],
        "appCount": data["appCount"],
        "patchCount": data["patchCount"],
        "universalPatchCount": data["universalPatchCount"],
        "health": data.get("health"),
        "repos": data["repos"],
        "universalSources": [compact_source(u) for u in data["universalSources"]],
        "apps": [
            {
                "packageName": a["packageName"],
                "name": a["name"],
                "iconUrl": a["iconUrl"],
                "iconColor": a["iconColor"],
                "versions": a["versions"],
                "patches": a["patches"],
                "patchDetails": a["patchDetails"],
                "sources": [compact_source(s) for s in a["sources"]],
            }
            for a in data["apps"]
        ],
    }
    lite_path.write_text(json.dumps(lite, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    md_lines = [
        "# Active Sources",
        "",
        f"Updated: `{data['generatedAt']}` — **{data['repoCount']}** repos, **{data['appCount']}** apps, **{data['patchCount']}** patches.",
        "",
        "| Repository | Host | Status | Apps | Patches |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for r in data["repos"]:
        st = r.get("health") or "unknown"
        if r.get("forkOf"):
            st = f"{st} (fork)"
        md_lines.append(f"| [{r['repo']}]({r['webUrl']}) | `{r['host']}` | {st} | {r['appCount']} | {r['patchCount']} |")
    SOURCES_MD.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(
        f"Wrote {full_path.name} ({full_path.stat().st_size / 1024:.0f} KB), "
        f"{lite_path.name} ({lite_path.stat().st_size / 1024:.0f} KB), "
        f"{health_path.name}, {feed_path.name}, and SOURCES.md"
    )


def main() -> int:
    limit_env = os.environ.get("INDEX_LIMIT", "").strip()
    limit = int(limit_env) if limit_env.isdigit() else None
    discover = os.environ.get("RUN_DISCOVERY", "").lower() in ("1", "true", "yes")
    data = build_index(limit=limit, discover=discover)
    write_outputs(data)
    return 0


if __name__ == "__main__":
    sys.exit(main())
