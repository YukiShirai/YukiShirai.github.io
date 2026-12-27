"""Refresh Google Scholar counts, keeping the previous cache on failed requests."""
import re
import sys
from datetime import timezone, datetime
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import Request, urlopen

import yaml
from lxml import html

ROOT = Path(__file__).resolve().parents[1]
USER_AGENT = "AcademicWebsiteCitationCache/1.0"
SCHOLAR = "https://scholar.google.com"
CACHE = ROOT / "_data/citations.yml"


def fetch(url):
    with urlopen(Request(url, headers={"User-Agent": USER_AGENT}), timeout=20) as response:
        return response.read()


def read_ids(bib):
    # Supports the braced and quoted ID formats used in papers.bib.
    return set(re.findall(r'\bgoogle_scholar_id\s*=\s*["{]([A-Za-z0-9_-]+)["}]', bib))


def parse_profile(content, user_id):
    doc = html.fromstring(content)
    counts = {}
    for row in doc.xpath('//tr[contains(concat(" ",normalize-space(@class)," ")," gsc_a_tr ")]'):
        titles = row.xpath('.//a[contains(concat(" ",normalize-space(@class)," ")," gsc_a_at ")]')
        citations = row.xpath('.//a[contains(concat(" ",normalize-space(@class)," ")," gsc_a_ac ")]')
        if len(titles) != 1 or len(citations) != 1:
            continue
        query = parse_qs(urlsplit(titles[0].get("href", "")).query)
        ids = query.get("citation_for_view", [])
        if len(ids) != 1 or not ids[0].startswith(user_id + ":"):
            continue
        article_id = ids[0].split(":", 1)[1]
        if not re.fullmatch(r"[A-Za-z0-9_-]+", article_id):
            continue
        raw = citations[0].text_content().strip().replace(",", "")
        # A blank citation link with no href is Scholar's uncited-paper indicator.
        if raw == "" and not citations[0].get("href"):
            count = 0
        elif re.fullmatch(r"\d+\s*[*∗]?", raw):
            count = int(re.match(r"\d+", raw).group())
        else:
            continue
        counts[article_id] = count
    if not counts:
        raise ValueError("No valid Scholar publication rows; profile unavailable or HTML changed")
    return counts


def merge(cache, user_id, wanted, counts, today):
    papers = cache.setdefault("papers", {})
    for article_id in sorted(wanted & counts.keys()):
        key = f"{user_id}:{article_id}"
        papers[key] = {"citations": counts[article_id], "updated_at": today}
    return cache


def refresh():
    # Protego handles the robots.txt longest-match and wildcard rules.
    from protego import Protego

    socials = yaml.safe_load((ROOT / "_data/socials.yml").read_text(encoding="utf-8"))
    user_id = str(socials["scholar_userid"]).strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", user_id):
        raise ValueError("Invalid scholar_userid")
    wanted = read_ids((ROOT / "_bibliography/papers.bib").read_text(encoding="utf-8"))
    if not wanted:
        raise ValueError("No Google Scholar IDs configured")
    # Public user-first profile only; no pagination or retry on a denied request.
    url = SCHOLAR + "/citations?" + urlencode({"user": user_id, "hl": "en", "pagesize": 100})
    robots = Protego.parse(fetch(SCHOLAR + "/robots.txt").decode("utf-8"))
    if not robots.can_fetch(url, USER_AGENT):
        raise ValueError("Google Scholar robots.txt does not allow this request")
    counts = parse_profile(fetch(url), user_id)
    matched = wanted & counts.keys()
    if not matched:
        raise ValueError("No configured publication IDs matched the Scholar profile")
    cache = yaml.safe_load(CACHE.read_text(encoding="utf-8")) if CACHE.exists() else {"papers": {}}
    if not isinstance(cache, dict) or not isinstance(cache.get("papers"), dict):
        raise ValueError("Invalid citations.yml; refusing to overwrite")
    merge(cache, user_id, wanted, counts, datetime.now(timezone.utc).date().isoformat())
    output = yaml.safe_dump(cache, sort_keys=True, allow_unicode=True)
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(output, encoding="utf-8")
    tmp.replace(CACHE)
    print(f"Updated {len(matched)}/{len(wanted)} publications; retained any unmatched cached counts.")


if __name__ == "__main__":
    try:
        refresh()
    except Exception as error:
        # Do not erase the cached counts or fail the site deployment.
        print(f"::warning::Scholar refresh skipped; using previous cache: {error}", file=sys.stderr)
