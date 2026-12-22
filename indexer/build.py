#!/usr/bin/env python3
"""
Standalone Morphe Archive index builder.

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
import json
import os
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from icons import enrich_app_icons

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DOCS_DIR = ROOT / "docs"
SOURCES_FILE = DATA_DIR / "sources.txt"
BLOCKED_FILE = DATA_DIR / "blocked.txt"
ICON_CACHE = DATA_DIR / "icon_cache.json"
ICON_MISSES = DATA_DIR / "icon_misses.json"
SOURCES_MD = ROOT / "SOURCES.md"

DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
HTTP_UA = "MorpheArchiveIndexer/1.0 (+https://github.com/rugvedexe/morphe-archive)"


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
        m = DATE_RE.search(title) or DATE_RE.search(str(bundle.get("updatedAt") or ""))
        if m:
            date = m.group(0)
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

    return {
        "repo": meta["repo"],
        "host": meta["host"],
        "webUrl": meta["webUrl"],
        "avatarUrl": meta["avatarUrl"],
        "addUrl": meta["addUrl"],
        "source": source_url,
        "patchCount": total_patches,
        "appCount": len(apps_map),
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
    }
    if lc.get("title") or lc.get("date"):
        out["latestChanges"] = {"title": lc.get("title", ""), "date": lc.get("date", "")}
    return {k: v for k, v in out.items() if v is not None}


def build_index(limit: int | None = None, discover: bool = False) -> dict:
    blocked = {line.lower() for line in read_lines(BLOCKED_FILE)}
    seeds = read_lines(SOURCES_FILE)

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
        metas.append(meta)

    if limit:
        metas = metas[:limit]

    print(f"Inspecting {len(metas)} patch repositories...")
    active_repos: list[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
        futures = [pool.submit(inspect_repo, m) for m in metas]
        for fut in concurrent.futures.as_completed(futures):
            res = fut.result()
            if res and (res["appCount"] > 0 or res["universal"]):
                active_repos.append(res)

    print(f"Active repositories with patches: {len(active_repos)}")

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
            "latestChanges": {"title": r["latestChanges"]["title"], "date": r["latestChanges"]["date"]},
        })

        if r["latestChanges"]["date"] or r["latestChanges"]["title"]:
            recent_sources.append({
                "repo": r["repo"],
                "host": r["host"],
                "webUrl": r["webUrl"],
                "addUrl": r["addUrl"],
                "avatarUrl": r["avatarUrl"],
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
    generated_at = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    total_patches = sum(len(a["patches"]) for a in apps_out)

    return {
        "generatedAt": generated_at,
        "repoCount": len(repo_summaries),
        "appCount": len(apps_out),
        "patchCount": total_patches,
        "universalPatchCount": total_universal,
        "repos": repo_summaries,
        "universalSources": universal_sources,
        "recentSources": recent_sources[:80],
        "apps": apps_out,
    }


def write_outputs(data: dict) -> None:
    DOCS_DIR.mkdir(parents=True, exist_ok=True)
    full_path = DOCS_DIR / "data.json"
    lite_path = DOCS_DIR / "apps-lite.json"

    full_path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    lite = {
        "generatedAt": data["generatedAt"],
        "repoCount": data["repoCount"],
        "appCount": data["appCount"],
        "patchCount": data["patchCount"],
        "universalPatchCount": data["universalPatchCount"],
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
        "| Repository | Host | Apps | Patches |",
        "| --- | --- | ---: | ---: |",
    ]
    for r in data["repos"]:
        md_lines.append(f"| [{r['repo']}]({r['webUrl']}) | `{r['host']}` | {r['appCount']} | {r['patchCount']} |")
    SOURCES_MD.write_text("\n".join(md_lines) + "\n", encoding="utf-8")

    print(
        f"Wrote {full_path.name} ({full_path.stat().st_size / 1024:.0f} KB), "
        f"{lite_path.name} ({lite_path.stat().st_size / 1024:.0f} KB), and SOURCES.md"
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
