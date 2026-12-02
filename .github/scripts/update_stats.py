#!/usr/bin/env python3
"""Count the profile owner's commits and pull requests and write them into README.md.

Run by the "Update Stats" workflow. The numbers come straight from GitHub's
search API, and each run prints the exact queries and totals to its log and job
summary, so anyone can open a run and see where the README numbers came from.

Needs a STATS_TOKEN secret (a classic token with the `repo` scope) so private
and organisation repos are counted too. Without it the run does nothing.
"""

import datetime
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER = os.environ.get("GH_USER", "RoyneThu0")
TOKEN = os.environ.get("STATS_TOKEN", "")
REPO = os.environ.get("GITHUB_REPOSITORY", f"{USER}/{USER}")
README = "README.md"
START, END = "<!-- STATS:START -->", "<!-- STATS:END -->"
RUNS_URL = f"https://github.com/{REPO}/actions/workflows/stats.yml"

# key: (label, search endpoint, query, badge colour, badge logo)
STATS = {
    "commits": ("Commits", "commits", f"author:{USER}", "36BCF7", "git"),
    "prs": ("Pull Requests", "issues", f"author:{USER} type:pr", "238636", "github"),
    "merged": ("PRs Merged", "issues", f"author:{USER} type:pr is:merged", "8957E5", "github"),
}


def search_total(endpoint: str, query: str) -> int:
    url = f"https://api.github.com/search/{endpoint}?q={urllib.parse.quote(query)}&per_page=1"
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {TOKEN}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "profile-readme-stats",
        },
    )
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                data = json.load(resp)
            break
        except urllib.error.HTTPError as err:
            # Search has a tight rate limit; wait it out instead of failing the run.
            if err.code in (403, 429) and attempt < 3:
                wait = int(err.headers.get("Retry-After") or 60)
                print(f"Rate limited on {query!r}, retrying in {wait}s...")
                time.sleep(wait)
                continue
            sys.exit(f"GitHub API error {err.code} for {query!r}: {err.read().decode()[:300]}")
    if data.get("incomplete_results"):
        sys.exit(f"GitHub returned incomplete results for {query!r}; try again later.")
    return int(data["total_count"])


def badge(label: str, value: int, colour: str, logo: str) -> str:
    src = (
        "https://img.shields.io/badge/"
        f"{urllib.parse.quote(label)}-{urllib.parse.quote(f'{value:,}')}-{colour}"
        f"?style=for-the-badge&logo={logo}&logoColor=white"
    )
    return f'<a href="{RUNS_URL}"><img src="{src}" alt="{label}: {value:,}"/></a>'


def render(counts: dict, today: datetime.date) -> str:
    badges = "\n".join(
        f"  {badge(label, counts[key], colour, logo)}"
        for key, (label, _, _, colour, logo) in STATS.items()
    )
    date = f"{today.day} {today:%b %Y}"
    return (
        f"{START}\n"
        f'<p align="center">\n{badges}\n</p>\n'
        f'<p align="center"><sub>Counted by the GitHub API across public, private &amp; org repos'
        f' · updated {date} · <a href="{RUNS_URL}">see the run logs</a></sub></p>\n'
        f"{END}"
    )


def current_counts(block: str) -> dict:
    """Read the numbers already in the README back out of the badge alt text."""
    found = {}
    for key, (label, *_rest) in STATS.items():
        m = re.search(rf'alt="{re.escape(label)}: ([\d,]+)"', block)
        if m:
            found[key] = int(m.group(1).replace(",", ""))
    return found


def main() -> None:
    if not TOKEN:
        print("::warning::STATS_TOKEN secret is not set, so the README was left as it is.")
        return

    counts = {}
    summary = ["| Stat | Search query | Count |", "| --- | --- | ---: |"]
    for key, (label, endpoint, query, *_rest) in STATS.items():
        counts[key] = search_total(endpoint, query)
        print(f"{label:<14} GET /search/{endpoint}?q={query}  ->  total_count = {counts[key]:,}")
        summary.append(f"| {label} | `/search/{endpoint}?q={query}` | {counts[key]:,} |")

    with open(README, encoding="utf-8") as fh:
        text = fh.read()
    pattern = re.compile(re.escape(START) + r".*?" + re.escape(END), re.S)
    match = pattern.search(text)
    if not match:
        sys.exit(f"Could not find the {START} ... {END} markers in {README}.")

    old = current_counts(match.group(0))
    for key, value in counts.items():
        # A big drop almost always means the token lost access (expired, or not
        # authorised for an organisation), not that the work disappeared.
        if old.get(key) and value < old[key] / 2:
            sys.exit(
                f"{STATS[key][0]} fell from {old[key]:,} to {value:,}. "
                "Check that STATS_TOKEN is valid and authorised for your organisations."
            )

    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as fh:
            fh.write(f"### Commit and PR counts for @{USER}\n\n" + "\n".join(summary) + "\n")

    if old == counts:
        print("Counts unchanged, README left as it is.")
        return

    block = render(counts, datetime.datetime.now(datetime.timezone.utc).date())
    with open(README, "w", encoding="utf-8") as fh:
        fh.write(text[: match.start()] + block + text[match.end() :])
    print("README updated.")


if __name__ == "__main__":
    main()
