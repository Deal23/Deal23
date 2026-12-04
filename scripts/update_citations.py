#!/usr/bin/env python3
"""Update README badges only after a complete, validated Scholar response."""

from html.parser import HTMLParser
from pathlib import Path
import json
import os
import re
import sys
from urllib.parse import urlencode
from urllib.request import Request, urlopen

URL = "https://scholar.google.com/citations?user=GUH-kwcAAAAJ&hl=en&pagesize=100"
PAPERS = {
    "10.1002/mgea.70091": "machine learning potential for ga",
    "10.1007/s10853-025-11121-z": "tree model",
    "10.1080/19475411.2024.2385349": "self healing liquid metals",
    "10.1002/adma.74076": "liquid metal composites enabled",
}
README = Path(__file__).resolve().parents[1] / "README.md"


def normalize(value):
    return " ".join(re.sub(r"[^a-z0-9]+", " ", value.lower()).split())


class ScholarParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.total = []
        self.rows = []
        self.row = None
        self.capture = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        classes = attrs.get("class", "").split()
        if tag == "tr" and "gsc_a_tr" in classes:
            self.row = {"title": "", "citations": "", "has_citations": False}
        elif tag == "td" and "gsc_rsb_std" in classes:
            self.capture = "total"
            self.total.append("")
        elif self.row is not None and tag == "a" and "gsc_a_at" in classes:
            self.capture = "title"
        elif self.row is not None and tag == "td" and "gsc_a_c" in classes:
            self.row["has_citations"] = True
            self.capture = "citations"

    def handle_data(self, data):
        if self.capture == "total":
            self.total[-1] += data
        elif self.capture and self.row is not None:
            self.row[self.capture] += data

    def handle_endtag(self, tag):
        if (tag == "a" and self.capture == "title") or (tag == "td" and self.capture in ("total", "citations")):
            self.capture = None
        if tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def parse(html):
    parser = ScholarParser()
    parser.feed(html)
    if not parser.total or not parser.total[0].strip().replace(",", "").isdigit():
        raise ValueError("Scholar total citations missing or invalid")
    result = {"total": int(parser.total[0].strip().replace(",", ""))}
    for doi, title in PAPERS.items():
        matches = [row for row in parser.rows if normalize(title) in normalize(row["title"])]
        if len(matches) != 1 or not matches[0]["has_citations"]:
            raise ValueError(f"Expected one complete Scholar row for {doi}, found {len(matches)}")
        count = matches[0]["citations"].strip().replace(",", "")
        if count and not count.isdigit():
            raise ValueError(f"Invalid citation count for {doi}")
        result[doi] = int(count or 0)
    return result


def update_readme(text, counts):
    total_url = f'https://img.shields.io/badge/Google%20Scholar%20citations-{counts["total"]}-blue'
    text, replaced = re.subn(r'src="https://img\.shields\.io/badge/Google%20Scholar%20citations-[^"]+"(?= alt="Google Scholar total citations")', f'src="{total_url}"', text)
    if replaced != 1:
        raise ValueError("Expected one total citations badge")
    lines = text.splitlines(keepends=True)
    for doi in PAPERS:
        indices = [i for i, line in enumerate(lines) if f"https://doi.org/{doi}" in line]
        if len(indices) != 1:
            raise ValueError(f"Expected one README entry for {doi}")
        index = indices[0]
        url = f'https://img.shields.io/badge/citations-{counts[doi]}-blue'
        lines[index], replaced = re.subn(r'!\[citations\]\(https://img\.shields\.io/badge/citations-[^)]+\)', f'![citations]({url})', lines[index])
        if replaced != 1:
            raise ValueError(f"Expected one citations badge for {doi}")
    return "".join(lines)


def parse_serpapi(data):
    if not isinstance(data, dict) or data.get("error"):
        raise ValueError("SerpApi returned an error or invalid response")
    try:
        table = data["cited_by"]["table"]
        totals = [item["citations"]["all"] for item in table if "citations" in item]
        articles = data["articles"]
        if len(totals) != 1 or type(totals[0]) is not int or totals[0] < 0 or not isinstance(articles, list):
            raise ValueError("Invalid SerpApi citation data")
        result = {"total": totals[0]}
        for doi, title in PAPERS.items():
            matches = [article for article in articles if normalize(title) in normalize(article.get("title", ""))]
            if len(matches) != 1:
                raise ValueError(f"Expected one SerpApi article for {doi}, found {len(matches)}")
            cited_by = matches[0].get("cited_by", {})
            count = cited_by.get("value", 0) if isinstance(cited_by, dict) else None
            if type(count) is not int or count < 0 or (cited_by and "value" not in cited_by):
                raise ValueError(f"Invalid SerpApi citation count for {doi}")
            result[doi] = count
        return result
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("Incomplete SerpApi response") from error


def fetch_serpapi(api_key):
    params = urlencode({"engine": "google_scholar_author", "author_id": "GUH-kwcAAAAJ",
                        "hl": "en", "num": 100, "api_key": api_key})
    # Do not expose the request URL or API key in error messages.
    try:
        with urlopen("https://serpapi.com/search.json?" + params, timeout=60) as response:
            return parse_serpapi(json.load(response))
    except Exception as error:
        raise ValueError(f"SerpApi request or response failed ({type(error).__name__})") from None


def main():
    try:
        request = Request(URL, headers={"User-Agent": "Mozilla/5.0 (compatible; citation-update/1.0)"})
        with urlopen(request, timeout=30) as response:
            counts = parse(response.read().decode("utf-8"))
    except Exception as error:
        api_key = os.environ.get("SERPAPI_API_KEY")
        if not api_key:
            raise ValueError(f"Direct Scholar request failed ({error}); configure SERPAPI_API_KEY for fallback") from error
        print(f"Direct Scholar request failed ({error}); trying SerpApi", file=sys.stderr)
        counts = fetch_serpapi(api_key)
    updated = update_readme(README.read_text(encoding="utf-8"), counts)
    README.write_text(updated, encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"Citation update failed; existing badges preserved: {error}", file=sys.stderr)
        sys.exit(1)
