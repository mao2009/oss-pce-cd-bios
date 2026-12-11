#!/usr/bin/env python3
"""Validate the bilingual, search-readable GitHub Pages site using only stdlib."""
import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
from xml.etree import ElementTree

SITE = (Path(__file__).resolve().parents[1] / "site").resolve()
ROOT = Path(__file__).resolve().parents[1]
BASE = "https://mao2009.github.io/oss-pce-cd-bios/"
REPO = "https://github.com/mao2009/oss-pce-cd-bios"
ONES = ("zero", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
        "eleven", "twelve", "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen")
TENS = ("", "", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety")


def english_number(count):
    """English word for 0..99 (the DEV ROM count can grow with each merged slot); None outside that range."""
    if not 0 <= count <= 99:
        return None
    if count < 20:
        return ONES[count]
    return TENS[count // 10] + ("" if count % 10 == 0 else "-" + ONES[count % 10])
URLS = {
    (SITE / "index.html").resolve(): (BASE, "en"),
    (SITE / "ja" / "index.html").resolve(): (BASE + "ja/", "ja"),
}
LOCALES = {"en": BASE, "ja": BASE + "ja/", "x-default": BASE}
SHARE_MESSAGES = {"en":"oss-pce-cd-bios: Open-source PC Engine CD System Card BIOS project (development only; not compatible or released).","ja":"oss-pce-cd-bios：PCエンジンCD向けオープンソースBIOSを開発中（互換BIOSとして未完成・未リリース）。"}
SHARE_ENDPOINTS = {
    "x": ("twitter.com", "/intent/tweet"),
    "bluesky": ("bsky.app", "/intent/compose"),
    "facebook": ("www.facebook.com", "/sharer/sharer.php"),
    "line": ("social-plugins.line.me", "/lineit/share"),
}



class Page(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.ids, self.links, self.alternates = set(), [], {}
        self.link_cards = []
        self.share_links = []
        self.meta, self.canonicals, self.jsonld = {}, [], []
        self.mains = self.h1s = self.script_count = 0
        self.terminal_inlines = []
        self.lang = None
        self.in_script = False
        self.script_parts = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        self.mains += tag == "main"
        self.h1s += tag == "h1"
        if tag == "html":
            self.lang = attrs.get("lang")
        if attrs.get("id"):
            if attrs["id"] in self.ids:
                raise ValueError("duplicate ID: " + attrs["id"])
            self.ids.add(attrs["id"])
        if tag == "meta":
            key = attrs.get("name") or attrs.get("property")
            if key:
                if key in self.meta:
                    raise ValueError("duplicate meta: " + key)
                self.meta[key] = attrs.get("content")
        if tag == "link":
            if attrs.get("rel") == "canonical":
                self.canonicals.append(attrs.get("href"))
            if attrs.get("rel") == "alternate" and attrs.get("hreflang"):
                lang = attrs["hreflang"]
                if lang in self.alternates:
                    raise ValueError("duplicate hreflang: " + lang)
                self.alternates[lang] = attrs.get("href")
        if tag == "a" and "link-card" in attrs.get("class", "").split():
            self.link_cards.append(attrs.get("href"))
        if "terminal-inline" in attrs.get("class", "").split():
            self.terminal_inlines.append({
                "role": attrs.get("role"),
                "tabindex": attrs.get("tabindex"),
                "aria-label": attrs.get("aria-label", ""),
            })
        if tag == "a" and "share-link" in attrs.get("class", "").split():
            self.share_links.append({"platform": attrs.get("data-platform"), "href": attrs.get("href", ""),
                                     "target": attrs.get("target"), "rel": attrs.get("rel", ""),
                                     "label": attrs.get("aria-label")})
        if tag in ("a", "link") and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "img" and attrs.get("src"):
            self.links.append(attrs["src"])
        if tag == "script":
            self.script_count += 1
            if attrs.get("type") != "application/ld+json" or attrs.get("src"):
                raise ValueError("only inline JSON-LD metadata is permitted")
            if self.in_script:
                raise ValueError("nested script")
            self.in_script, self.script_parts = True, []

    def handle_data(self, data):
        if self.in_script:
            self.script_parts.append(data)

    def handle_endtag(self, tag):
        if tag == "script":
            if not self.in_script:
                raise ValueError("unexpected script end tag")
            self.jsonld.append(json.loads("".join(self.script_parts)))
            self.in_script = False


def validate_page(page, url, language):
    source = page.read_text(encoding="utf-8")
    doc = Page()
    doc.feed(source)
    doc.close()
    if doc.lang != language or doc.mains != 1 or doc.h1s != 1 or doc.in_script:
        raise ValueError(f"{page}: invalid language, landmarks, h1 or script")
    if not any(element["role"] == "region" and element["tabindex"] == "0"
               and element["aria-label"].strip() for element in doc.terminal_inlines):
        raise ValueError(f"{page}: terminal-inline keyboard region missing")
    if not {"content", "mission", "progress", "contribute", "links", "faq"} <= doc.ids:
        raise ValueError(f"{page}: a required section or skip target is missing")
    expected_cards = [
        REPO,
        REPO + "/blob/main/docs/status.md",
        REPO + "/blob/main/docs/roadmap.md",
        REPO + "/blob/main/CONTRIBUTING.md",
        REPO + "/blob/main/docs/experimental-bios-boot.md",
        REPO + "/blob/main/docs/frame-tracer-measurements.md",
    ]
    if doc.link_cards != expected_cards:
        raise ValueError(f"{page}: missing, duplicated or reordered project link cards")
    if [link["platform"] for link in doc.share_links] != list(SHARE_ENDPOINTS):
        raise ValueError(f"{page}: social sharing platforms are missing or reordered")
    message = SHARE_MESSAGES[language]
    for link in doc.share_links:
        platform = link["platform"]
        host, path = SHARE_ENDPOINTS[platform]
        parts = urlsplit(link["href"])
        if (parts.scheme, parts.netloc, parts.path, parts.fragment) != ("https", host, path, ""):
            raise ValueError(f"{page}: invalid {platform} sharing endpoint")
        if link["target"] != "_blank" or not {"noopener", "noreferrer"} <= set(link["rel"].split()) or not link["label"]:
            raise ValueError(f"{page}: unsafe or inaccessible {platform} sharing link")
        expected_query = {
            "x": {"text": message, "url": url},
            "bluesky": {"text": message + "\n\n" + url},
            "facebook": {"u": url},
            "line": {"url": url, "text": message},
        }[platform]
        if parse_qs(parts.query) != {key: [value] for key, value in expected_query.items()}:
            raise ValueError(f"{page}: {platform} sharing text or canonical URL mismatch")

    if doc.canonicals != [url] or doc.alternates != LOCALES:
        raise ValueError(f"{page}: canonical or reciprocal hreflang mismatch")
    if doc.meta.get("og:url") != url or doc.meta.get("og:type") != "website":
        raise ValueError(f"{page}: Open Graph URL/type mismatch")
    if doc.meta.get("robots") != "index, follow":
        raise ValueError(f"{page}: intended indexing directive missing")
    if not doc.meta.get("description") or not doc.meta.get("og:description"):
        raise ValueError(f"{page}: description metadata missing")
    for fact in ("EX_GETVER", "2026-10-20", "/pull/349", "UNVERIFIED", "BLOCKED"):
        if fact not in source:
            raise ValueError(f"{page}: missing dated evidence {fact}")
    if doc.script_count != 1 or len(doc.jsonld) != 1:
        raise ValueError(f"{page}: exactly one JSON-LD document required")
    data = doc.jsonld[0]
    if data.get("@context") != "https://schema.org":
        raise ValueError(f"{page}: invalid JSON-LD context")
    graph = data.get("@graph")
    if not isinstance(graph, list):
        raise ValueError(f"{page}: JSON-LD graph required")
    nodes = {item.get("@type"): item for item in graph if isinstance(item, dict)}
    if set(nodes) != {"WebSite", "WebPage", "SoftwareSourceCode"} or len(graph) != 3:
        raise ValueError(f"{page}: invalid JSON-LD node types")
    if nodes["WebSite"].get("url") != BASE:
        raise ValueError(f"{page}: WebSite URL mismatch")
    if nodes["WebPage"].get("url") != url or nodes["WebPage"].get("inLanguage") != language:
        raise ValueError(f"{page}: WebPage URL/language mismatch")
    code = nodes["SoftwareSourceCode"]
    if code.get("codeRepository") != REPO or code.get("url") != REPO:
        raise ValueError(f"{page}: SoftwareSourceCode repository URL mismatch")
    if code.get("license") != REPO + "/blob/main/LICENSE":
        raise ValueError(f"{page}: license link mismatch")
    if "unverified" not in code.get("description", "").lower():
        raise ValueError(f"{page}: structured data must not imply verified compatibility")
    return doc


def strip_css_comments(css):
    """Remove /* ... */ comments so commented-out declarations cannot satisfy the checks."""
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def parse_css_blocks(css):
    """Parse flat CSS into (selector, declarations, media_query) triples using only stdlib.

    Rules nested inside @media blocks are returned with media_query set to the
    @media query string (e.g. "(max-width: 980px)"); all other top-level
    selector{declarations} rules are returned with media_query "". Comments are
    stripped first so commented-out declarations cannot satisfy the checks.
    """
    css = strip_css_comments(css)
    blocks = []

    def parse_rules(chunk, media_query):
        for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", chunk):
            selector = match.group(1).strip()
            if selector.startswith("@"):
                continue
            blocks.append((selector, match.group(2), media_query))

    media_spans = []
    pos = 0
    while True:
        start = css.find("@media", pos)
        if start == -1:
            break
        brace = css.find("{", start)
        if brace == -1:
            break
        depth = 0
        for end in range(brace, len(css)):
            if css[end] == "{":
                depth += 1
            elif css[end] == "}":
                depth -= 1
                if depth == 0:
                    query = css[start + len("@media"):brace].strip()
                    parse_rules(css[brace + 1:end], query)
                    media_spans.append((start, end + 1))
                    pos = end + 1
                    break
        else:
            break
    if media_spans:
        top, last = [], 0
        for start, end in media_spans:
            top.append(css[last:start])
            last = end
        top.append(css[last:])
        parse_rules("".join(top), "")
    else:
        parse_rules(css, "")
    return blocks


def parse_declarations(decls):
    """Map a declaration block to {property: value} with names and values lowercased."""
    props = {}
    for decl in decls.split(";"):
        if ":" not in decl:
            continue
        name, _, value = decl.partition(":")
        name = name.strip().lower()
        if name:
            props[name] = value.strip().lower().replace("!important", "").strip()
    return props


def selectors_of(selector):
    return [part.strip() for part in selector.split(",")]


def check_css(css):
    """Structural CSS checks: the properties must live on the selectors that need them."""
    blocks = parse_css_blocks(css)
    for selector, decls, _ in blocks:
        if ".hero" in selectors_of(selector):
            props = parse_declarations(decls)
            for prop in ("overflow", "overflow-x", "overflow-y"):
                if props.get(prop) in ("hidden", "clip"):
                    raise ValueError("hero focus-clip fix missing (overflow must not clip focus)")
    if not any(".site-nav a" in selectors_of(selector)
                and parse_declarations(decls).get("min-height") == "44px"
                for selector, decls, _media in blocks):
        raise ValueError("missing nav 44px touch-target CSS")
    base_ok = any("html" in selectors_of(selector) and not media
                and parse_declarations(decls).get("scroll-padding-top") == "6rem"
                for selector, decls, media in blocks)
    if not base_ok:
        raise ValueError("missing base scroll-padding-top (html 6rem)")
    mobile_ok = any("html" in selectors_of(selector) and "max-width" in (media or "")
                and parse_declarations(decls).get("scroll-padding-top") == "1rem"
                for selector, decls, media in blocks)
    if not mobile_ok:
        raise ValueError("missing mobile scroll-padding override")
    def _focus_visible_ok(decls):
        props = parse_declarations(decls)
        if "outline" not in props:
            return False
        value = props.get("outline", "")
        if value in ("none", "0") or value.startswith("0"):
            return False
        if props.get("outline-width", "").startswith("0"):
            return False
        return True
    if not any(".terminal-inline:focus-visible" in selectors_of(selector)
                and _focus_visible_ok(decls)
                for selector, decls, _media in blocks):
        raise ValueError("missing terminal-inline focus style")


def parse_jsonld_api_list(description):
    """API names listed in the first parenthetical of the JSON-LD description.

    The description names every implemented slot once, comma-separated, before the
    first semicolon (e.g. "(EX_GETVER, MA_COS; none approved or ABI-verified)").
    """
    start = description.find("(")
    end = description.find(")", start + 1) if start != -1 else -1
    if start == -1 or end == -1:
        return []
    first = description[start + 1:end].split(";")[0]
    return [name.strip() for name in first.split(",") if name.strip()]


def check_links(pages):
    for page, doc in pages.items():
        for ref in doc.links:
            parts = urlsplit(ref)
            if parts.scheme in ("https", "mailto"):
                continue
            if parts.scheme or parts.netloc or ref.startswith("//"):
                raise ValueError(f"{page}: unsupported link scheme {ref}")
            target = (page.parent / unquote(parts.path)).resolve() if parts.path else page
            if not target.is_relative_to(SITE):
                raise ValueError(f"{page}: link escapes site: {ref}")
            if target.is_dir():
                target /= "index.html"
            if not target.is_file():
                raise ValueError(f"{page}: missing linked file: {ref}")
            if parts.fragment and target.suffix == ".html":
                if target not in pages or unquote(parts.fragment) not in pages[target].ids:
                    raise ValueError(f"{page}: missing linked anchor: {ref}")


def check_sitemap():
    xml = ElementTree.parse(SITE / "sitemap.xml").getroot()
    ns = "{http://www.sitemaps.org/schemas/sitemap/0.9}"
    alt_ns = "{http://www.w3.org/1999/xhtml}"
    if xml.tag != ns + "urlset":
        raise ValueError("invalid sitemap namespace/root")
    entries = xml.findall(ns + "url")
    if len(entries) != len(URLS):
        raise ValueError("sitemap must contain both locales only")
    urls = set()
    for entry in entries:
        loc = entry.findtext(ns + "loc")
        urls.add(loc)
        alts = {}
        for link in entry.findall(alt_ns + "link"):
            if link.get("rel") != "alternate":
                raise ValueError("invalid sitemap alternate relation")
            language = link.get("hreflang")
            if language in alts:
                raise ValueError("duplicate sitemap language")
            alts[language] = link.get("href")
        if alts != LOCALES:
            raise ValueError("sitemap hreflang links mismatch")
    if urls != {url for url, _ in URLS.values()}:
        raise ValueError("sitemap loc URLs do not match canonicals")


def check_dev_rom_counts():
    """The pages' DEV ROM counts must match the implementation ledger, so the two cannot drift apart.

    The ledger (spec/dev_implementations.json) is the source of truth for how many candidate slots
    hold a DEV ROM implementation; everything else on the site is a rendering of that number.
    """
    ledger = json.loads((ROOT / "spec" / "dev_implementations.json").read_text(encoding="utf-8"))
    slots = ledger["slots"]
    implemented = sorted(slot["candidate_name"] for slot in slots if slot.get("implementation"))
    count, total = len(implemented), len(slots)
    stubs = total - count
    word = english_number(count)
    if word is None:
        raise ValueError(f"no English number word for the DEV ROM count {count}")
    english = (SITE / "index.html").read_text(encoding="utf-8")
    japanese = (SITE / "ja" / "index.html").read_text(encoding="utf-8")
    llms = (SITE / "llms.txt").read_text(encoding="utf-8")
    for page, source in (("site/index.html", english), ("site/ja/index.html", japanese)):
        for name in implemented:
            if name not in source:
                raise ValueError(f"{page}: missing the implemented API {name}")
        if f'<span>{count}</span> / {total}' not in source:
            raise ValueError(f"{page}: DEV ROM count does not match the ledger ({count}/{total})")
        if f'<div class="stat-value">{stubs}</div>' not in source:
            raise ValueError(f"{page}: stub count does not match the ledger ({stubs})")
        if f"{word.capitalize()} DEV-only implemented slots" not in source:
            raise ValueError(f"{page}: implemented-slot description does not match the ledger")
    if f"開発専用の実装が{count}件" not in japanese:
        raise ValueError("site/ja/index.html: DEV ROM count does not match the ledger")
    if f"残り{stubs}スロット" not in japanese:
        raise ValueError("site/ja/index.html: stub count does not match the ledger")
    for name in implemented:
        if name not in llms:
            raise ValueError(f"site/llms.txt: missing the implemented API {name}")
    if f"{word.capitalize()} slots (" not in llms:
        raise ValueError("site/llms.txt: implemented-slot description does not match the ledger")
    if f"{stubs} other slots are nonreturning stubs" not in llms:
        raise ValueError(f"site/llms.txt: stub count does not match the ledger ({stubs})")
    for page, source in (("site/index.html", english), ("site/ja/index.html", japanese)):
        doc = Page()
        doc.feed(source)
        doc.close()
        if len(doc.jsonld) != 1:
            raise ValueError(f"{page}: exactly one JSON-LD document required")
        graph = doc.jsonld[0].get("@graph", [])
        code = next((item for item in graph if isinstance(item, dict) and item.get("@type") == "SoftwareSourceCode"), None)
        if code is None:
            raise ValueError(f"{page}: SoftwareSourceCode JSON-LD node missing")
        description = code.get("description", "")
        for name in implemented:
            if name not in description:
                raise ValueError(f"{page}: JSON-LD description missing the implemented API {name}")
        listed = parse_jsonld_api_list(description)
        missing = sorted(set(implemented) - set(listed))
        unexpected = sorted(set(listed) - set(implemented))
        if missing:
            raise ValueError(f"{page}: JSON-LD API list missing: {', '.join(missing)}")
        if unexpected:
            raise ValueError(f"{page}: JSON-LD API list unexpected: {', '.join(unexpected)}")
    if f"This revision contains {word} DEV routines" not in english:
        raise ValueError("site/index.html: milestone DEV count does not match the ledger")
    if "nine installed dev routines" in english.lower() or "are not nine " in english.lower():
        raise ValueError("site/index.html: stale Nine routine wording")


def main():
    pages = {page: validate_page(page, *values) for page, values in URLS.items()}
    check_links(pages)
    check_sitemap()
    check_dev_rom_counts()
    llms = (SITE / "llms.txt").read_text(encoding="utf-8")
    for fact in ("# oss-pce-cd-bios", BASE, REPO, "EX_GETVER", "UNVERIFIED", "2026-10-20", "not a commercially compatible BIOS"):
        if fact not in llms:
            raise ValueError("optional AI summary missing: " + fact)
    css = (SITE / "assets" / "styles.css").read_text(encoding="utf-8")
    for rule in ("@media (max-width:", "prefers-reduced-motion", ":focus-visible", ".share-panel", ".share-link"):
        if rule not in css:
            raise ValueError("missing responsive/accessibility CSS: " + rule)
    check_css(css)
    ElementTree.parse(SITE / "assets" / "mark.svg")
    print("PASS Pages: 2 languages, canonical/hreflang, JSON-LD, XML sitemap, AI summary, links, sections and CSS")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError, KeyError, TypeError, json.JSONDecodeError, ElementTree.ParseError) as error:
        sys.exit("FAIL Pages: " + str(error))
