"""
69shuba.com (六九书吧) origin for gptwntranslator.

Implements the same interface as gptwntranslator's BaseWebOrigin so it can be
used as a drop-in plugin or run standalone.

Novel index:  https://www.69shuba.com/txt/{novel_id}/
Chapter page: https://www.69shuba.com/txt/{novel_id}/{chapter_id}.htm
"""

import gzip
import re
import time
from typing import Optional
from urllib.parse import urlparse

import requests
from bs4 import BeautifulSoup
from bs4.element import Tag as SoupTag


_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip, deflate",
    "Connection": "keep-alive",
    "Cache-Control": "max-age=0",
    "Referer": "https://www.69shuba.com/",
}

_ENCODINGS = ["utf-8", "gbk", "gb18030", "gb2312"]


def _decode(content: bytes) -> str:
    for enc in _ENCODINGS:
        try:
            return content.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return content.decode("utf-8", errors="replace")


def _get_soup(url: str, session: requests.Session) -> BeautifulSoup:
    resp = session.get(url, headers=_HEADERS, timeout=30)
    resp.raise_for_status()

    # requests auto-detects encoding but Chinese sites often report incorrectly
    raw = resp.content
    for enc in _ENCODINGS:
        try:
            html = raw.decode(enc)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    else:
        html = raw.decode("utf-8", errors="replace")

    return BeautifulSoup(html, "html.parser")


# ---------------------------------------------------------------------------
# Standalone data classes (mirrors gptwntranslator models without the dep)
# ---------------------------------------------------------------------------

class SubChapter:
    def __init__(self, novel_code, chapter_index, sub_chapter_index,
                 link, name, contents, release_date):
        self.novel_code = novel_code
        self.chapter_index = chapter_index
        self.sub_chapter_index = sub_chapter_index
        self.link = link
        self.name = name
        self.contents = contents
        self.release_date = release_date

    def __lt__(self, other):
        if self.chapter_index != other.chapter_index:
            return self.chapter_index < other.chapter_index
        return self.sub_chapter_index < other.sub_chapter_index

    def __repr__(self):
        return f"SubChapter({self.chapter_index}.{self.sub_chapter_index} {self.name!r})"


class Chapter:
    def __init__(self, novel_code, chapter_index, name, sub_chapters=None):
        self.novel_code = novel_code
        self.chapter_index = chapter_index
        self.name = name
        self.sub_chapters = sub_chapters or []

    def __lt__(self, other):
        return self.chapter_index < other.chapter_index

    def __repr__(self):
        return f"Chapter({self.chapter_index} {self.name!r})"


class Novel:
    def __init__(self, origin_code, novel_code, title, author, description,
                 language, author_link="", chapters=None):
        self.origin_code = origin_code
        self.novel_code = novel_code
        self.title = title
        self.author = author
        self.description = description
        self.language = language
        self.author_link = author_link
        self.chapters = chapters or []

    def __repr__(self):
        return f"Novel({self.novel_code!r} {self.title!r})"


# ---------------------------------------------------------------------------
# Shuba69Origin – the actual scraper
# ---------------------------------------------------------------------------

class Shuba69Origin:
    """Scraper for 69shuba.com, compatible with the gptwntranslator origin API."""

    code = "69shuba"
    name = "69shuba (六九书吧)"

    def __init__(self) -> None:
        self.location = "https://www.69shuba.com"
        self.language = "zh"
        self._session = requests.Session()

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _soup(self, url: str) -> BeautifulSoup:
        return _get_soup(url, self._session)

    def _get_title(self, soup: BeautifulSoup) -> str:
        for sel in [
            lambda s: s.find("div", {"class": "booknav2"}),
            lambda s: s.find("div", {"class": "book-info"}),
            lambda s: s,
        ]:
            el = sel(soup)
            if el:
                h1 = el.find("h1")
                if h1:
                    return h1.get_text().strip()
        return ""

    def _get_author(self, soup: BeautifulSoup) -> tuple[str, str]:
        # <p>作者：<a href="...">name</a></p>
        for p in soup.find_all("p"):
            text = p.get_text()
            if "作者" in text:
                a = p.find("a")
                if a:
                    return a.get_text().strip(), a.get("href", "")
                # No link – grab text after the colon
                m = re.search(r"作者[：:]\s*(.+)", text)
                if m:
                    return m.group(1).strip(), ""
        return "", ""

    def _get_description(self, soup: BeautifulSoup) -> str:
        for cls in ["navtxt", "intro", "book_intro", "desc"]:
            el = soup.find("div", {"class": cls})
            if el:
                p = el.find("p")
                return (p or el).get_text().strip()
        el = soup.find("div", {"id": "intro"})
        if el:
            return el.get_text().strip()
        return ""

    def _get_catalog(self, soup: BeautifulSoup) -> Optional[SoupTag]:
        for selector in [
            lambda s: s.find("div", {"class": "catalog"}),
            lambda s: s.find("div", {"class": "chapterlist"}),
            lambda s: s.find("div", {"id": "catalog"}),
            lambda s: s.find("ul",  {"class": "cf"}),
        ]:
            el = selector(soup)
            if el:
                return el
        return soup  # fallback: search the whole page

    def _get_sub_chapter_contents(self, soup: BeautifulSoup) -> str:
        content_el = (
            soup.find("div", {"id": "TXT"}) or
            soup.find("div", {"class": "txtnav"}) or
            soup.find("div", {"id": "content"}) or
            soup.find("div", {"class": "content"})
        )
        if not content_el:
            return ""

        # Remove navigation / ad noise
        for tag in content_el.find_all(["script", "style", "ins", "a"]):
            tag.decompose()

        lines = []
        for child in content_el.children:
            if not hasattr(child, "name"):
                text = str(child).strip()
                if text:
                    lines.append(text)
            elif child.name == "br":
                lines.append("")
            elif child.name in ("p", "div"):
                text = child.get_text().strip()
                if text:
                    lines.append(text)
        return "\n\n".join(filter(None, lines))

    # ------------------------------------------------------------------
    # gptwntranslator-compatible public API
    # ------------------------------------------------------------------

    def process_novel(self, novel_id: str) -> Novel:
        """Fetch novel metadata + chapter list (no chapter contents)."""
        url = f"{self.location}/txt/{novel_id}/"
        soup = self._soup(url)

        title = self._get_title(soup)
        author, author_link = self._get_author(soup)
        description = self._get_description(soup)
        catalog = self._get_catalog(soup)

        chapters: list[Chapter] = []
        chapter_index = 1
        sub_chapter_index = 1
        sub_chapters: list[SubChapter] = []

        for a in catalog.find_all("a", href=True):
            href: str = a["href"]
            if f"/txt/{novel_id}/" not in href:
                continue
            # Skip the index page link itself
            tail = href.split(f"/txt/{novel_id}/")[-1].strip("/")
            if not tail:
                continue

            chapter_id = tail.replace(".htm", "")
            name = a.get_text().strip()
            sub_chapters.append(SubChapter(
                novel_id, chapter_index, sub_chapter_index,
                chapter_id, name, "", ""
            ))
            sub_chapter_index += 1

        if sub_chapters:
            chapters.append(Chapter(novel_id, 1, "Chapters", sub_chapters=sub_chapters))

        return Novel(
            self.code, novel_id, title, author, description, self.language,
            author_link=author_link, chapters=chapters
        )

    def process_targets(self, novel: Novel, targets: dict) -> None:
        """
        Fetch chapter contents for the specified sub-chapters.

        targets: {chapter_index_str: [sub_chapter_index_str, ...]}
                 An empty sub-chapter list means "all sub-chapters in that chapter".
        """
        for chapter in novel.chapters:
            chapter.sub_chapters.sort()
            ch_key = str(chapter.chapter_index)
            if ch_key not in targets:
                continue

            sc_targets = targets[ch_key]
            for sc in chapter.sub_chapters:
                if sc_targets and str(sc.sub_chapter_index) not in sc_targets:
                    continue
                url = f"{self.location}/txt/{novel.novel_code}/{sc.link}.htm"
                soup = self._soup(url)
                sc.contents = self._get_sub_chapter_contents(soup)
                time.sleep(0.8)

    # ------------------------------------------------------------------
    # Convenience method for ad-hoc use
    # ------------------------------------------------------------------

    def get_chapter_list(self, novel_id: str) -> list[dict]:
        """Return a flat list of {number, title, chapter_id, url} dicts."""
        novel = self.process_novel(novel_id)
        result = []
        n = 1
        for chapter in novel.chapters:
            for sc in sorted(chapter.sub_chapters):
                result.append({
                    "number": n,
                    "title": sc.name,
                    "chapter_id": sc.link,
                    "url": f"{self.location}/txt/{novel_id}/{sc.link}.htm",
                })
                n += 1
        return result

    def get_chapter_content(self, novel_id: str, chapter_id: str) -> dict:
        """Scrape and return the content of a single chapter."""
        url = f"{self.location}/txt/{novel_id}/{chapter_id}.htm"
        soup = self._soup(url)
        title_el = soup.find("h1") or soup.find("div", {"class": "title"})
        title = title_el.get_text().strip() if title_el else ""
        content = self._get_sub_chapter_contents(soup)
        return {"chapter_id": chapter_id, "title": title, "content": content, "url": url}
