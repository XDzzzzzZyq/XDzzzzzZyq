"""Render the existing stats snapshot as GitHub-safe, standalone SVGs."""

from datetime import date as Date
from html import escape
import json
from pathlib import Path
import re

from update_stats import END, ROOT, START, render_stats, replace_stats


PALETTES = {
    "dark": {
        "background": "#0d1117", "panel": "#151b23", "border": "#303945",
        "text": "#f0f3f7", "muted": "#9daab9", "track": "#29313d",
        "accent": "#ffab66", "tint": "#32251f", "added": "#78dba9", "deleted": "#eaa0b0",
        "projects": ["#ffab66", "#7bc7ef", "#d8c27a", "#bda4ef", "#78dba9", "#eaa0b0"],
    },
    "light": {
        "background": "#fffdf9", "panel": "#f6f4f0", "border": "#e3ddd5",
        "text": "#242c36", "muted": "#64717e", "track": "#e8e3dc",
        "accent": "#ad500e", "tint": "#fff0df", "added": "#227849", "deleted": "#a3425f",
        "projects": ["#c96a24", "#3285b5", "#a28627", "#8863b3", "#31845b", "#b45d75"],
    },
}


def render_svg(rows, date, theme, mobile=False):
    colors = PALETTES[theme]
    width = 460 if mobile else 880
    margin, gap = 24 if mobile else 28, 16
    columns = 1 if mobile else 2
    project_width = (width - 2 * margin - gap * (columns - 1)) / columns
    projects_y = 424 if mobile else 294
    project_rows = (len(rows) + columns - 1) // columns
    footer_y = projects_y + project_rows * 84 + 18
    height = footer_y + 50
    source_total = sum(row["code"] for row in rows)
    files = sum(row["files"] for row in rows)
    activity = {sha: item for row in rows for sha, item in row["activity"].items()}
    added = sum(item["added"] for item in activity.values())
    deleted = sum(item["deleted"] for item in activity.values())
    subtitle = (f"{source_total:,} source lines across {len(rows)} selected repositories. "
                f"{len(activity):,} authored commits, {added:,} lines added and {deleted:,} deleted. "
                f"Updated {date} UTC.")
    svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
           f'viewBox="0 0 {width} {height}" role="img" aria-labelledby="title description">',
           '<title id="title">Code and contributions</title>',
           f'<desc id="description">{escape(subtitle)}</desc>']

    def rect(x, y, w, h, fill, radius=12, stroke=None):
        edge = f' stroke="{stroke}"' if stroke else ""
        svg.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" '
                   f'rx="{radius}" fill="{fill}"{edge}/>')

    def text(x, y, value, size=14, color=None, weight=400, anchor="start", number=False, spacing=None):
        family = "Consolas, Menlo, monospace" if number else "Arial, Helvetica, sans-serif"
        attrs = f' font-family="{family}"'
        if spacing is not None:
            attrs += f' letter-spacing="{spacing}"'
        svg.append(f'<text x="{x:g}" y="{y:g}" font-size="{size}" font-weight="{weight}" '
                   f'text-anchor="{anchor}" fill="{color or colors["text"]}"{attrs}>{escape(str(value))}</text>')

    rect(0.5, 0.5, width - 1, height - 1, colors["background"], 20, colors["border"])
    rect(margin, 28, 5, 14, colors["accent"], 2)
    text(margin + 14, 39, "GITHUB / SELECTED WORK", 10, colors["muted"], 600, spacing=1.6)
    text(margin, 80, "Code & contributions", 26 if mobile else 30, weight=650)
    if not mobile:
        svg.append(f'<circle cx="{width - margin - 110}" cy="35" r="3" fill="{colors["added"]}"/>')
        text(width - margin, 39, "DAILY REFRESH", 10, colors["muted"], 600, "end", spacing=1)
        text(width - margin, 79, "Graphics · Learning · Research", 12, colors["muted"], anchor="end")

    metrics = [
        ("SOURCE LINES", f"{source_total:,}", f"{len(rows)} selected repositories", colors["accent"]),
        ("MY COMMITS", f"{len(activity):,}", "Unique authored commits", colors["text"]),
        ("LINES ADDED", f"+{added:,}", "Cumulative history", colors["added"]),
        ("LINES DELETED", f"−{deleted:,}", "Cumulative history", colors["deleted"]),
    ]
    metric_columns = 2 if mobile else 4
    metric_width = (width - 2 * margin - gap * (metric_columns - 1)) / metric_columns
    for index, (label, value, caption, color) in enumerate(metrics):
        x = margin + (index % metric_columns) * (metric_width + gap)
        y = 110 + (index // metric_columns) * 128
        rect(x, y, metric_width, 112, colors["tint"] if index == 0 else colors["panel"])
        text(x + 16, y + 25, label, 10, colors["muted"], 600, spacing=1.2)
        # Keep full values legible if cumulative activity grows to millions.
        font_size = min(34, (metric_width - 32) / (len(value) * 0.63))
        text(x + 16, y + 69, value, font_size, color, 600, number=True)
        text(x + 16, y + 94, caption, 10.5, colors["muted"])

    text(margin, projects_y - 29, "Project footprint", 18, weight=600)
    if not mobile:
        text(width - margin, projects_y - 29, "Current source · Personal activity", 11,
             colors["muted"], anchor="end")
    for index, row in enumerate(rows):
        x = margin + (index % columns) * (project_width + gap)
        y = projects_y + (index // columns) * 84
        color = colors["projects"][index % len(colors["projects"])]
        rect(x, y, project_width, 70, colors["panel"])
        svg.append(f'<circle cx="{x + 17:g}" cy="{y + 23:g}" r="3.5" fill="{color}"/>')
        text(x + 29, y + 28, row["name"], 14, weight=600)
        text(x + project_width - 16, y + 28, f"{row['code']:,}", 17, weight=600, anchor="end", number=True)
        commits = len(row["activity"])
        text(x + 16, y + 48, f"{commits:,} authored commits", 10.5, colors["muted"])
        share = row["code"] / source_total if source_total else 0
        text(x + project_width - 16, y + 48, f"{share:.1%} of source", 10.5, colors["muted"], anchor="end")
        bar_width = project_width - 32
        rect(x + 16, y + 58, bar_width, 3, colors["track"], 1.5)
        if share:
            rect(x + 16, y + 58, bar_width * share, 3, color, 1.5)

    formatted_date = Date.fromisoformat(date).strftime("%d %b %Y")
    text(margin, footer_y, f"{files:,} source files · {len(rows)} repositories", 11, colors["muted"])
    text(width - margin, footer_y, formatted_date + " · UTC", 10.5, colors["muted"], anchor="end")
    text(margin, footer_y + 22, "Repository source totals and personal editing history.", 10, colors["muted"])
    svg.append("</svg>")
    return "\n".join(svg) + "\n"


def render_readme(rows, date):
    return "\n".join([
        "<picture>",
        '  <source media="(prefers-color-scheme: dark) and (max-width: 600px)" srcset="assets/stats/mobile-dark.svg">',
        '  <source media="(max-width: 600px)" srcset="assets/stats/mobile-light.svg">',
        '  <source media="(prefers-color-scheme: dark)" srcset="assets/stats/desktop-dark.svg">',
        '  <img width="100%" src="assets/stats/desktop-light.svg" alt="Code and contribution statistics across my selected projects; full data below.">',
        "</picture>", "", "<details>", "<summary>Full numbers &amp; counted commits</summary>", "",
        render_stats(rows, date), "", "</details>",
    ])


def main():
    cache = json.loads((ROOT / ".github/stats-cache.json").read_text(encoding="utf-8"))
    config = json.loads((ROOT / ".github/stats-repos.json").read_text(encoding="utf-8"))
    rows = [cache["repositories"][repo["repo"]] for repo in config["repositories"]]
    readme_path = ROOT / "README.md"
    readme = readme_path.read_bytes().decode("utf-8")
    replace_stats(readme, "")  # Validate boundaries before writing assets.
    block = readme.split(START, 1)[1].split(END, 1)[0]
    match = re.search(r"Updated \*\*(\d{4}-\d{2}-\d{2}) UTC\*\*", block)
    if not match:
        raise ValueError("Run the stats updater first; the snapshot date is missing")
    date = match.group(1)
    directory = ROOT / "assets/stats"
    directory.mkdir(parents=True, exist_ok=True)
    for mobile in (False, True):
        for theme in PALETTES:
            name = ("mobile" if mobile else "desktop") + f"-{theme}.svg"
            (directory / name).write_text(render_svg(rows, date, theme, mobile), encoding="utf-8")
    readme_path.write_bytes(replace_stats(readme, render_readme(rows, date)).encode("utf-8"))


if __name__ == "__main__":
    main()
