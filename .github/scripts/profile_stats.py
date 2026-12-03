"""Refresh the numbers on the profile README.

Reads PyPI downloads (pypistats.org), GitHub stars, followers and release
downloads (GitHub API), then writes stats/stats.json, a light and a dark card
(stats/card-light.svg, stats/card-dark.svg) and the block between the
<!-- stats:start --> and <!-- stats:end --> markers in README.md.

A source that fails keeps its last good numbers from stats/stats.json, so a bad
day never shows zeros. Standard library only; run it with `python3`.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import re
import sys
import urllib.request
from pathlib import Path
from xml.sax.saxutils import escape

USER = "YasserShkeir"
PYPI_USER = "shkeiryasser"
CHART_WEEKS = 13

# The README's "Open source" list. The script orders it by use (PyPI downloads in
# the last 30 days, or all-time downloads from GitHub releases), then by stars,
# and writes each project's numbers after its line. Add a project here, not there.
PROJECTS = [
    {"name": "django-smart-ratelimit", "repo": "django-smart-ratelimit", "pypi": "django-smart-ratelimit",
     "about": "Rate limiting for Django, with sync and async support and several storage backends."},
    {"name": "django-safe-migrations", "repo": "django-safe-migrations", "pypi": "django-safe-migrations",
     "about": "Checks Django migrations for operations that can lock tables or cause downtime."},
    {"name": "quickset", "repo": "quickset", "pypi": "django-quickset",
     "about": "Serves a Django-Bolt read route from SQL captured once, in Python or from Rust, with the same response as before."},
    {"name": "Torpor", "repo": "torpor",
     "about": "A Swift menu bar app that measures Claude Code session memory and hibernates idle sessions."},
    {"name": "Glossbeam open edition", "repo": "glossbeam-open",
     "about": "The open-source Glossbeam for Mac: select text and the answer opens beside it, with your own Anthropic or OpenAI key."},
    {"name": "Sluice", "repo": "sluice",
     "about": "A local tool for inspecting and searching the API traffic from your own SaaS apps."},
]
PACKAGES = [p["pypi"] for p in PROJECTS if "pypi" in p]
# Below these, a number is left off the line rather than shown small.
SHOW_DOWNLOADS_FROM, SHOW_STARS_FROM = 10, 10  # the same cut-off as yasser-shkeir.com
# Checksums and signatures carry their own download counts; count only the app or package.
CHECKSUM = re.compile(r"\.(sha256|sha512|md5|asc|sig|pem|txt)$", re.I)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "stats"
README = ROOT / "README.md"
AGENT = {"User-Agent": "profile-stats-script/1.0"}


def get_json(url: str, headers: dict | None = None):
    request = urllib.request.Request(url, headers={**AGENT, **(headers or {})})
    with urllib.request.urlopen(request, timeout=30) as response:
        return json.load(response)


def github(path: str):
    headers = {"Accept": "application/vnd.github+json"}
    token = os.environ.get("GITHUB_TOKEN")
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return get_json(f"https://api.github.com/{path}", headers)


def pypi_stats() -> dict:
    """Daily downloads per package, without mirrors, for the last 180 days."""
    daily: dict[str, dict[str, int]] = {}
    for package in PACKAGES:
        rows = get_json(f"https://pypistats.org/api/packages/{package}/overall?mirrors=false")["data"]
        daily[package] = {r["date"]: r["downloads"] for r in rows if r["category"] == "without_mirrors"}
    dates = sorted({d for days in daily.values() for d in days})
    combined = [sum(daily[p].get(d, 0) for p in PACKAGES) for d in dates]
    weeks = []  # whole weeks counted back from the latest day pypistats has
    for end in range(len(dates), max(0, len(dates) - 7 * CHART_WEEKS), -7):
        if end - 7 < 0:
            break
        weeks.append({"start": dates[end - 7], "end": dates[end - 1], "downloads": sum(combined[end - 7:end])})
    return {
        "last_30_days": {p: sum(daily[p].get(d, 0) for d in dates[-30:]) for p in PACKAGES},
        "last_180_days": sum(combined),
        "weeks": weeks[::-1],
    }


def github_stats() -> dict:
    repos = [r for r in github(f"users/{USER}/repos?type=owner&per_page=100") if not r["fork"]]
    release_downloads = {}
    for repo in repos:
        assets = [a for rel in github(f"repos/{USER}/{repo['name']}/releases?per_page=100") for a in rel["assets"]]
        assets = [a for a in assets if not CHECKSUM.search(a["name"])]
        total = sum(a["download_count"] for a in assets)
        if total:
            release_downloads[repo["name"]] = total
    return {
        "stars": sum(r["stargazers_count"] for r in repos),
        "repo_stars": {r["name"]: r["stargazers_count"] for r in repos},
        "followers": github(f"users/{USER}")["followers"],
        "release_downloads": release_downloads,
    }


def refresh() -> dict:
    path = OUT / "stats.json"
    previous = json.loads(path.read_text()) if path.exists() else {}
    stats = {"updated": dt.datetime.now(dt.timezone.utc).date().isoformat()}
    for key, fetch in (("pypi", pypi_stats), ("github", github_stats)):
        try:
            stats[key] = fetch()
        except Exception as error:  # a source being down must not blank the card
            if key not in previous:
                raise
            print(f"{key}: {error}; keeping the last good numbers", file=sys.stderr)
            stats[key] = previous[key]
    return stats


# The card ---------------------------------------------------------------

THEMES = {
    "light": {"bg": "#ffffff", "border": "#d1d9e0", "ink": "#1f2328", "muted": "#59636e", "rule": "#e3e7eb", "accent": "#2c3fe5", "area": "#2c3fe5"},
    "dark": {"bg": "#0d1117", "border": "#3d444d", "ink": "#f0f6fc", "muted": "#9198a1", "rule": "#262c35", "accent": "#8f9bff", "area": "#8f9bff"},
}
FONT = "-apple-system, BlinkMacSystemFont, 'Segoe UI', 'Noto Sans', Helvetica, Arial, sans-serif"
W, H, PAD = 840, 272, 28


def n(value: int) -> str:
    return f"{value:,}"


def short_date(iso: str) -> str:
    day = dt.date.fromisoformat(iso)
    return f"{day.day} {day:%b}"


def long_date(iso: str) -> str:
    day = dt.date.fromisoformat(iso)
    return f"{day.day} {day:%b %Y}"


def card(stats: dict, theme: str) -> str:
    c = THEMES[theme]
    pypi, gh = stats["pypi"], stats["github"]
    month = pypi["last_30_days"]
    total = sum(month.values())
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}" '
        f'font-family="{FONT}" style="font-variant-numeric: tabular-nums">',
        f'<rect x="0.5" y="0.5" width="{W - 1}" height="{H - 1}" rx="12" fill="{c["bg"]}" stroke="{c["border"]}"/>',
    ]

    def text(x, y, body, size=14, fill=c["muted"], weight=400, anchor="start"):
        parts.append(
            f'<text x="{x}" y="{y}" font-size="{size}" font-weight="{weight}" fill="{fill}" '
            f'text-anchor="{anchor}">{body}</text>'
        )

    # Left: last month's PyPI downloads, then one bar per package.
    text(PAD, 44, "PyPI downloads, last 30 days")
    text(PAD, 94, n(total), size=44, fill=c["ink"], weight=600)
    text(PAD, 118, f"{n(pypi['last_180_days'])} in the last six months", size=13)
    bar_x, bar_max, num_x = 196, 126, 400
    biggest = max(month.values()) or 1
    for i, package in enumerate(sorted(month, key=month.get, reverse=True)):
        y = 152 + i * 24
        text(PAD, y, escape(package), size=13, fill=c["ink"])
        width = max(2, round(bar_max * month[package] / biggest))
        parts.append(f'<rect x="{bar_x}" y="{y - 9}" width="{width}" height="8" rx="2" fill="{c["accent"]}"/>')
        text(num_x, y, n(month[package]), size=13, fill=c["ink"], anchor="end")

    # Right: one bar per week, the latest one solid and labelled.
    weeks = pypi["weeks"]
    left, right, top, bottom, gap = 448, W - PAD, 76, 178, 4
    text(left, 44, f"PyPI downloads per week, last {len(weeks)} weeks")
    peak = max(w["downloads"] for w in weeks) or 1
    width = (right - left - gap * (len(weeks) - 1)) / len(weeks)
    for i, week in enumerate(weeks):
        x = left + i * (width + gap)
        height = max(2, (bottom - top) * week["downloads"] / peak)
        y, r = bottom - height, min(4, height / 2, width / 2)
        latest = i == len(weeks) - 1
        parts.append(
            f'<path d="M{x:.1f},{bottom} V{y + r:.1f} Q{x:.1f},{y:.1f} {x + r:.1f},{y:.1f} H{x + width - r:.1f} '
            f'Q{x + width:.1f},{y:.1f} {x + width:.1f},{y + r:.1f} V{bottom} Z" fill="{c["accent"]}"'
            f'{"" if latest else " fill-opacity=" + chr(34) + "0.4" + chr(34)}/>'
        )
        if latest:
            text(x + width, y - 8, f"{n(week['downloads'])} last week", size=12, fill=c["ink"], anchor="end")
    parts.append(f'<line x1="{left}" y1="{bottom + 0.5}" x2="{right}" y2="{bottom + 0.5}" stroke="{c["rule"]}"/>')
    text(left, bottom + 20, f"Week of {short_date(weeks[0]['start'])}", size=12)
    text(right, bottom + 20, f"to {short_date(weeks[-1]['end'])}", size=12, anchor="end")

    # Bottom: GitHub numbers and the date.
    parts.append(f'<line x1="{PAD}" y1="214" x2="{W - PAD}" y2="214" stroke="{c["rule"]}"/>')
    releases = sum(gh["release_downloads"].values())
    row = [(gh["stars"], "GitHub stars"), (gh["followers"], "followers"), (releases, "app and release downloads")]
    x = PAD
    for value, label in row:
        parts.append(
            f'<text x="{x}" y="246" font-size="14" fill="{c["muted"]}">'
            f'<tspan font-size="18" font-weight="600" fill="{c["ink"]}">{n(value)}</tspan> {label}</text>'
        )
        x += round(11 * len(n(value)) + 7.4 * (len(label) + 1)) + 36  # rough text widths, no font metrics in an SVG
    text(W - PAD, 246, f"Updated {long_date(stats['updated'])}", size=12, anchor="end")

    parts.append("</svg>")
    return "\n".join(parts) + "\n"


def readme_block(stats: dict) -> str:
    month = stats["pypi"]["last_30_days"]
    gh = stats["github"]
    alt = (
        f"{n(sum(month.values()))} PyPI downloads in the last 30 days "
        f"({', '.join(f'{p} {n(v)}' for p, v in sorted(month.items(), key=lambda kv: -kv[1]))}); "
        f"{n(gh['stars'])} GitHub stars; {n(gh['followers'])} followers; "
        f"{n(sum(gh['release_downloads'].values()))} app and release downloads. "
        f"Updated {long_date(stats['updated'])}."
    )
    return (
        "<!-- stats:start -->\n"
        f'<a href="https://pypi.org/user/{PYPI_USER}/">\n'
        "  <picture>\n"
        '    <source media="(prefers-color-scheme: dark)" srcset="stats/card-dark.svg">\n'
        f'    <img alt="{escape(alt, {chr(34): "&quot;"})}" src="stats/card-light.svg" width="100%">\n'
        "  </picture>\n"
        "</a>\n"
        "<!-- stats:end -->"
    )


def projects_block(stats: dict) -> str:
    month = stats["pypi"]["last_30_days"]
    gh = stats["github"]
    rows = []
    for p in PROJECTS:
        downloads = month.get(p.get("pypi"), 0)
        released = gh["release_downloads"].get(p["repo"], 0)
        stars = gh["repo_stars"].get(p["repo"], 0)
        figures = []
        if downloads >= SHOW_DOWNLOADS_FROM:
            figures.append(f"{n(downloads)} downloads last month")
        if released >= SHOW_DOWNLOADS_FROM:
            figures.append(f"{n(released)} downloads")
        if stars >= SHOW_STARS_FROM:
            figures.append(f"{n(stars)} stars")
        line = f"- **[{p['name']}](https://github.com/{USER}/{p['repo']})** — {p['about']}"
        if figures:
            line += f" <sub>{', '.join(figures)}</sub>"
        rows.append(((downloads or released), stars, line))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return "<!-- projects:start -->\n" + "\n".join(r[2] for r in rows) + "\n<!-- projects:end -->"


def replace_block(text: str, name: str, block: str) -> str:
    pattern = re.compile(rf"<!-- {name}:start -->.*?<!-- {name}:end -->", re.S)
    if not pattern.search(text):
        sys.exit(f"README.md has no <!-- {name}:start --> ... <!-- {name}:end --> block")
    return pattern.sub(lambda _: block, text)


def main() -> None:
    stats = refresh()
    OUT.mkdir(exist_ok=True)
    (OUT / "stats.json").write_text(json.dumps(stats, indent=2) + "\n")
    for theme in THEMES:
        (OUT / f"card-{theme}.svg").write_text(card(stats, theme))
    readme = replace_block(README.read_text(), "stats", readme_block(stats))
    README.write_text(replace_block(readme, "projects", projects_block(stats)))
    print(readme_block(stats).splitlines()[4].strip())


if __name__ == "__main__":
    main()
