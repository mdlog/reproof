#!/usr/bin/env python3
"""Builds the Reproof docs into landing/site/docs/ (static HTML, served by the landing page's Caddy).

    python3 -I landing/docs-src/build.py            # from the repository root
    python3 -I landing/docs-src/build.py --check     # build, then fail on broken internal links

Sources are Markdown files in content/ with front matter (title, description); STYLE.md describes
the dialect. Needs the `markdown` and `pygments` packages (Ubuntu: python3-markdown, python3-pygments).
The output is committed, so the landing image needs no build step.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import html
import json
import pathlib
import re
import shutil
import subprocess
import sys

import markdown
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import TextLexer, get_lexer_by_name
from pygments.util import ClassNotFound

HERE = pathlib.Path(__file__).resolve().parent
CONTENT = HERE / "content"
ASSETS = HERE / "assets"
SITE = HERE.parent / "site"
OUT = SITE / "docs"
ORIGIN = "https://reproof.mdloglabs.org"
REPO = "https://github.com/mdlog/reproof"
EDIT_BASE = f"{REPO}/blob/main/landing/docs-src/content/"

NAV = [
    ("Get started", ["index", "get-started/quickstart", "get-started/concepts"]),
    ("How it works", ["how-it-works/architecture", "how-it-works/round", "how-it-works/oracle",
                      "how-it-works/canaries", "how-it-works/verdicts", "how-it-works/incentives",
                      "how-it-works/economics", "how-it-works/security"]),
    ("Guides", ["guides/send-reports", "guides/run-a-miner", "guides/miner-policies",
                "guides/run-a-validator"]),
    ("Reference", ["reference/cli", "reference/spec", "reference/testnet", "reference/limits",
                   "reference/faq"]),
]

DIAGRAM_CAPTIONS = {
    "architecture": "Who talks to whom. The green path is the proof: an exploit travels from a miner to the "
                    "validator's sandbox, and a confirmed verdict carries it back to the receiver.",
    "round": "One round, left to right. Miners commit before anything is revealed, and only the validator's "
             "own sandbox decides whether an exploit worked.",
    "weights": "From one task's score to emission on a miner's hotkey. The validator computes the left half; "
               "the chain computes the right half.",
}

CALLOUT_TITLES = {"NOTE": "Note", "TIP": "Tip", "IMPORTANT": "Important", "WARNING": "Warning", "CAUTION": "Caution"}


# --------------------------------------------------------------------------- pages

class Page:
    def __init__(self, slug: str, section: str):
        self.slug, self.section = slug, section
        self.src = CONTENT / f"{slug}.md"
        text = self.src.read_text(encoding="utf-8")
        self.meta, self.body = parse_front_matter(text, self.src)
        self.title = self.meta["title"]
        self.description = self.meta.get("description", "")
        self.url = "/docs/" if slug == "index" else f"/docs/{slug}/"
        self.html = ""
        self.toc: list[dict] = []
        self.ids: set[str] = set()

    @property
    def out_file(self) -> pathlib.Path:
        return OUT / "index.html" if self.slug == "index" else OUT / self.slug / "index.html"


def parse_front_matter(text: str, path: pathlib.Path) -> tuple[dict, str]:
    if not text.startswith("---\n"):
        sys.exit(f"{path}: missing front matter")
    end = text.index("\n---", 4)
    meta = {}
    for line in text[4:end].splitlines():
        if line.strip():
            k, _, v = line.partition(":")
            meta[k.strip()] = v.strip().strip('"')
    if "title" not in meta:
        sys.exit(f"{path}: front matter has no title")
    return meta, text[end + 4:].lstrip("\n")


# --------------------------------------------------------------------------- markdown dialect

class Stash:
    """Holds rendered HTML fragments while Markdown runs, so it cannot rewrite them."""

    def __init__(self):
        self.items: list[str] = []

    def put(self, fragment: str) -> str:
        self.items.append(fragment)
        return f"@@STASH{len(self.items) - 1}@@"

    def restore(self, out: str) -> str:
        for i, frag in enumerate(self.items):
            token = f"@@STASH{i}@@"
            out = out.replace(f"<p>{token}</p>", frag).replace(token, frag)
        return out


FENCE = re.compile(r"^(?P<ind>[ \t]*)(?P<fence>`{3,}|~{3,})[ \t]*(?P<lang>[\w+#.-]*)[^\n]*\n(?P<code>.*?)\n(?P=ind)(?P=fence)[ \t]*$",
                   re.M | re.S)
LANG_ALIASES = {"sh": "bash", "shell": "bash", "console": "bash", "sol": "solidity", "ps1": "powershell",
                "jsonc": "json", "txt": "text", "systemd": "ini"}
FORMATTER = HtmlFormatter(nowrap=True, classprefix="t-")


def render_code(code: str, lang: str) -> str:
    lang = LANG_ALIASES.get(lang.lower(), lang.lower()) or "text"
    try:
        lexer = TextLexer() if lang in ("text", "output") else get_lexer_by_name(lang)
    except ClassNotFound:
        lexer = TextLexer()
    body = highlight(code, lexer, FORMATTER).rstrip("\n")
    label = {"bash": "Shell", "json": "JSON", "solidity": "Solidity", "python": "Python", "c": "C",
             "text": "Text", "output": "Output", "markdown": "Markdown", "ini": "Config",
             "powershell": "PowerShell", "toml": "TOML", "yaml": "YAML", "diff": "Diff"}.get(lang, lang)
    return (f'<div class="code" data-lang="{html.escape(lang)}"><div class="code-head"><span>{html.escape(label)}</span>'
            f'<button class="copy" type="button" aria-label="Copy {html.escape(label)} to clipboard">Copy</button></div>'
            f'<pre><code>{body}</code></pre></div>')


def stash_fences(src: str, stash: Stash) -> str:
    def repl(m: re.Match) -> str:
        ind = m.group("ind")
        lines = m.group("code").split("\n")
        code = "\n".join(line[len(ind):] if line.startswith(ind) else line.lstrip() for line in lines)
        return f"{ind}{stash.put(render_code(code, m.group('lang')))}"
    return FENCE.sub(repl, src)


def convert_callouts(src: str) -> str:
    out, lines, i = [], src.split("\n"), 0
    head = re.compile(r"^(?P<ind>[ \t]*)>\s*\[!(?P<kind>NOTE|TIP|IMPORTANT|WARNING|CAUTION)\]\s*$")
    while i < len(lines):
        m = head.match(lines[i])
        if not m:
            out.append(lines[i])
            i += 1
            continue
        ind, kind = m.group("ind"), m.group("kind")
        body, i = [], i + 1
        while i < len(lines) and re.match(rf"^{re.escape(ind)}>", lines[i]):
            body.append(re.sub(rf"^{re.escape(ind)}> ?", "", lines[i]))
            i += 1
        out += ["", f'{ind}<div class="callout callout-{kind.lower()}" markdown="1">',
                f'{ind}<p class="callout-title">{CALLOUT_TITLES[kind]}</p>', ""]
        out += [f"{ind}{b}" if b else "" for b in body]
        out += ["", f"{ind}</div>", ""]
    return "\n".join(out)


CARD = re.compile(r"^\s*[-*]\s+\[(?P<title>[^\]]+)\]\((?P<href>[^)]+)\)\s*[:—-]\s*(?P<desc>.+?)\s*$")


def inline_md(text: str) -> str:
    out = markdown.markdown(text)
    out = re.sub(r"^<p>|</p>$", "", out.strip())
    return re.sub(r"</?a\b[^>]*>", "", out)          # a card is already a link


def convert_blocks(src: str, stash: Stash) -> str:
    def cards(m: re.Match) -> str:
        items = []
        for line in m.group(1).strip().splitlines():
            c = CARD.match(line)
            if not c:
                if line.strip():
                    sys.exit(f"cards: cannot parse line: {line!r}")
                continue
            items.append(f'<a class="card" href="{html.escape(c["href"])}"><span class="card-title">'
                         f'{html.escape(c["title"])}</span><span class="card-desc">{inline_md(c["desc"])}</span></a>')
        return "\n" + stash.put('<div class="cards">' + "".join(items) + "</div>") + "\n"

    src = re.sub(r"^\{\{cards\}\}\s*\n(.*?)^\{\{/cards\}\}\s*$", cards, src, flags=re.M | re.S)
    src = re.sub(r"^\{\{steps\}\}\s*$", '\n<div class="steps" markdown="1">\n', src, flags=re.M)
    src = re.sub(r"^\{\{/steps\}\}\s*$", "\n</div>\n", src, flags=re.M)

    def diagram(m: re.Match) -> str:
        name = m.group(1)
        svg_path = ASSETS / "diagrams" / f"{name}.svg"
        if not svg_path.exists():
            sys.exit(f"diagram {name}: {svg_path} does not exist")
        cap = DIAGRAM_CAPTIONS.get(name, "")
        fig = (f'<figure class="diagram diagram-{name}"><div class="diagram-scroll">{svg_path.read_text(encoding="utf-8")}</div>'
               + (f"<figcaption>{html.escape(cap)}</figcaption>" if cap else "") + "</figure>")
        return "\n" + stash.put(fig) + "\n"

    return re.sub(r"^\{\{diagram:([\w-]+)\}\}\s*$", diagram, src, flags=re.M)


def render(page: Page) -> None:
    stash = Stash()
    src = convert_callouts(page.body)
    src = stash_fences(src, stash)
    src = convert_blocks(src, stash)
    md = markdown.Markdown(extensions=["tables", "toc", "md_in_html", "attr_list", "sane_lists", "def_list"],
                           extension_configs={"toc": {"permalink": "#", "permalink_class": "anchor",
                                                      "permalink_title": "Link to this section",
                                                      "toc_depth": "2-3"}})
    out = stash.restore(md.convert(src))
    out = re.sub(r"<table>", '<div class="table-wrap"><table>', out).replace("</table>", "</table></div>")
    out = re.sub(r'<a href="(https?://(?!reproof\.mdloglabs\.org)[^"]+)"', r'<a class="ext" href="\1" rel="noopener"', out)
    page.html, page.toc = out, md.toc_tokens
    page.ids = set(re.findall(r'\bid="([^"]+)"', out))


# --------------------------------------------------------------------------- template

def esc(s: str) -> str:
    return html.escape(s, quote=True)


def updated(page: Page) -> str:
    if page.src is None:
        return ""
    try:
        r = subprocess.run(["git", "log", "-1", "--format=%cs", "--", str(page.src)], capture_output=True,
                           text=True, cwd=HERE, timeout=10)
        day = r.stdout.strip()
    except Exception:
        day = ""
    d = dt.date.fromisoformat(day) if day else dt.date.today()
    return f"{d.day} {d.strftime('%B %Y')}"


def nav_html(pages: dict[str, Page], current: Page | None) -> str:
    parts = []
    for section, slugs in NAV:
        links = []
        for slug in slugs:
            p = pages[slug]
            cur = ' aria-current="page"' if p is current else ""
            links.append(f'<li><a href="{p.url}"{cur}>{esc(p.title)}</a></li>')
        parts.append(f'<div class="nav-group"><p class="nav-label">{esc(section)}</p><ul>{"".join(links)}</ul></div>')
    return "".join(parts)


def toc_html(page: Page, idp: str = "toc") -> str:
    def items(tokens) -> str:
        out = []
        for t in tokens:
            name = re.sub(r"<[^>]+>", "", t["name"])
            kids = f"<ul>{items(t['children'])}</ul>" if t["children"] else ""
            out.append(f'<li><a href="#{t["id"]}" data-level="{t["level"]}">{name}</a>{kids}</li>')
        return "".join(out)
    if not page.toc:
        return ""
    return (f'<nav class="toc" aria-labelledby="{idp}-h"><p class="toc-h" id="{idp}-h">On this page</p>'
            f'<ul>{items(page.toc)}</ul></nav>')


def pager_html(order: list[Page], page: Page) -> str:
    i = order.index(page)
    prev = order[i - 1] if i > 0 else None
    nxt = order[i + 1] if i + 1 < len(order) else None
    cells = []
    if prev:
        cells.append(f'<a class="pager-prev" href="{prev.url}" rel="prev"><span>Previous</span>{esc(prev.title)}</a>')
    else:
        cells.append("<span></span>")
    if nxt:
        cells.append(f'<a class="pager-next" href="{nxt.url}" rel="next"><span>Next</span>{esc(nxt.title)}</a>')
    return f'<nav class="pager" aria-label="Previous and next page">{"".join(cells)}</nav>'


def doc_foot(page: Page, order: list[Page]) -> str:
    if page not in order:
        return ""
    return (f'<footer class="doc-foot"><p class="doc-meta"><span>Updated {updated(page)}</span>'
            f'<a class="ext" href="{EDIT_BASE}{page.slug}.md">Edit this page on GitHub</a></p>'
            f'{pager_html(order, page)}</footer>')


def page_html(page: Page, pages: dict[str, Page], order: list[Page], sprite: str, asset_v: str) -> str:
    title = "Reproof docs" if page.slug == "index" else f"{page.title} · Reproof docs"
    crumb_section = "" if page.slug in ("index", "404") else f'<li>{esc(page.section)}</li>'
    robots = '<meta name="robots" content="noindex">\n' if page.slug == "404" else ""
    canonical = ORIGIN + page.url
    lede = f'<p class="lede">{esc(page.description)}</p>' if page.description else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(title)}</title>
<meta name="description" content="{esc(page.description)}">
{robots}<link rel="canonical" href="{canonical}">
<meta property="og:type" content="article">
<meta property="og:title" content="{esc(title)}">
<meta property="og:description" content="{esc(page.description)}">
<meta property="og:url" content="{canonical}">
<meta property="og:image" content="{ORIGIN}/og.png">
<meta name="twitter:card" content="summary_large_image">
<meta name="theme-color" content="#0a0d11">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="icon" href="/favicon-32.png" sizes="32x32" type="image/png">
<link rel="apple-touch-icon" href="/apple-touch-icon.png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=JetBrains+Mono:wght@400;500;700&family=Schibsted+Grotesk:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/docs/assets/docs.css?v={asset_v}">
<script src="/docs/assets/docs.js?v={asset_v}" defer></script>
</head>
<body>
{sprite}
<a class="skip" href="#content">Skip to content</a>
<header class="bar">
  <div class="bar-in">
    <button class="nav-toggle" type="button" aria-controls="sidebar" aria-expanded="false" aria-label="Open navigation">
      <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true"><path d="M3 5.5h14M3 10h14M3 14.5h14" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
    </button>
    <a class="brand" href="/" aria-label="Reproof home"><svg width="30" height="24" viewBox="0 0 125.1 100" aria-hidden="true"><use href="#rp-mark"/></svg><svg class="wm" width="93" height="21" viewBox="0 0 443.8 100" aria-hidden="true"><use href="#rp-word"/></svg></a>
    <a class="bar-docs" href="/docs/">Docs</a>
    <button class="search-open" type="button" aria-haspopup="dialog" aria-label="Search the docs">
      <svg width="16" height="16" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="m11 11 3.5 3.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
      <span class="search-label">Search docs</span><kbd class="search-kbd">Ctrl K</kbd>
    </button>
    <nav class="bar-links" aria-label="Site">
      <a href="https://mdlog.github.io/reproof/" class="ext">Live status</a>
      <a href="{REPO}" class="ext">GitHub</a>
    </nav>
  </div>
</header>
<div class="shell">
  <aside class="sidebar" id="sidebar" aria-label="Documentation">
    <nav>{nav_html(pages, page if page.slug != "404" else None)}</nav>
  </aside>
  <main class="main" id="content">
    <article class="doc">
      <nav aria-label="Breadcrumb"><ol class="crumbs"><li><a href="/docs/">Docs</a></li>{crumb_section}</ol></nav>
      <h1>{esc(page.title)}</h1>
      {lede}
      {f'<details class="toc-mobile"><summary>On this page</summary>{toc_html(page, "toc-m")}</details>' if page.toc else ""}
      <div class="prose">
{page.html}
      </div>
      {doc_foot(page, order)}
    </article>
    <aside class="rail">{toc_html(page)}</aside>
  </main>
</div>
<footer class="site-foot">
  <div class="site-foot-in">
    <p>Reproof is open source under the MIT license. Built for the 2026 Bittensor Global Hackathon, Track 1.</p>
    <p><a href="/">Home</a><a href="/docs/">Docs</a><a class="ext" href="https://mdlog.github.io/reproof/">Live status</a><a class="ext" href="{REPO}">GitHub</a></p>
  </div>
</footer>
<div class="search" id="search" role="dialog" aria-modal="true" aria-labelledby="search-h" hidden>
  <div class="search-box">
    <h2 class="visually-hidden" id="search-h">Search the docs</h2>
    <div class="search-field">
      <svg width="18" height="18" viewBox="0 0 16 16" aria-hidden="true"><circle cx="7" cy="7" r="5" fill="none" stroke="currentColor" stroke-width="1.6"/><path d="m11 11 3.5 3.5" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>
      <input id="search-q" type="search" placeholder="Search: oracle, canary, spec, systemd…" autocomplete="off" spellcheck="false" aria-controls="search-results" aria-describedby="search-hint">
      <button class="search-close" type="button" aria-label="Close search">Esc</button>
    </div>
    <ul class="search-results" id="search-results" role="listbox" aria-label="Results"></ul>
    <p class="search-hint" id="search-hint">Arrow keys to move, Enter to open.</p>
  </div>
</div>
</body>
</html>
"""


class NotFound(Page):
    """The site's 404 page, in the docs layout. Caddy serves it for any missing path."""

    def __init__(self):
        self.slug, self.section, self.src, self.meta = "404", "", None, {}
        self.title = "Page not found"
        self.description = "There is no page at this address."
        self.url = "/404.html"
        self.toc, self.ids = [], set()
        self.html = (
            '<p>The link may be old, or the page may have moved when the docs were reorganized. '
            'Press <kbd>/</kbd> to search, or start from one of these:</p>'
            '<div class="cards">'
            '<a class="card" href="/docs/"><span class="card-title">Overview</span>'
            '<span class="card-desc">What Reproof is and who it is for.</span></a>'
            '<a class="card" href="/docs/get-started/quickstart/"><span class="card-title">Quickstart</span>'
            '<span class="card-desc">Send a report and read its verdict.</span></a>'
            '<a class="card" href="/"><span class="card-title">Home page</span>'
            '<span class="card-desc">The Reproof landing page and live subnet numbers.</span></a>'
            '</div>')


# --------------------------------------------------------------------------- search, links, sitemap

def strip_tags(s: str) -> str:
    s = re.sub(r'<a class="anchor"[^>]*>.*?</a>', "", s, flags=re.S)
    s = re.sub(r'<div class="code-head">.*?</div>', "", s, flags=re.S)
    s = re.sub(r"<svg\b.*?</svg>", "", s, flags=re.S)
    s = re.sub(r"</?(?:a|code|strong|em|span|kbd|mark)\b[^>]*>", "", s)   # inline: no gap
    s = re.sub(r"<[^>]+>", " ", s)                                         # block: a gap
    s = re.sub(r"\s+", " ", html.unescape(s)).strip()
    return re.sub(r"\s+([,.;:)])", r"\1", s)


def search_index(order: list[Page]) -> dict:
    pages, entries = [], []
    for pi, p in enumerate(order):
        pages.append({"t": p.title, "u": p.url, "s": p.section, "d": p.description})
        parts = re.split(r'(<h[23] id="[^"]+">.*?</h[23]>)', p.html, flags=re.S)
        heading, hid = "", ""
        for part in parts:
            m = re.match(r'<h[23] id="([^"]+)">(.*?)</h[23]>', part, flags=re.S)
            if m:
                hid, heading = m.group(1), strip_tags(m.group(2))
                continue
            text = strip_tags(part)
            if text or heading:
                entries.append({"p": pi, "i": hid, "h": heading, "x": text[:1800]})
    return {"pages": pages, "entries": entries}


def check_links(order: list[Page]) -> list[str]:
    by_url = {p.url: p for p in order}
    problems = []
    for p in order:
        for href in re.findall(r'href="(/docs/[^"]*)"', p.html):
            path, _, frag = href.partition("#")
            target = by_url.get(path)
            if target is None:
                problems.append(f"{p.slug}: link to missing page {href}")
            elif frag and frag not in target.ids:
                problems.append(f"{p.slug}: link to missing anchor {href}")
        for href in re.findall(r'href="(\.\.?/[^"]*|[\w-]+\.md[^"]*)"', p.html):
            problems.append(f"{p.slug}: relative link {href} (use /docs/... paths)")
    return problems


def sitemap(order: list[Page]) -> str:
    today = dt.date.today().isoformat()
    urls = [f"{ORIGIN}/"] + [ORIGIN + p.url for p in order]
    rows = "".join(f"<url><loc>{u}</loc><lastmod>{today}</lastmod></url>" for u in urls)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{rows}</urlset>\n'


# --------------------------------------------------------------------------- main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit non-zero on broken internal links")
    args = ap.parse_args()

    pages: dict[str, Page] = {}
    order: list[Page] = []
    for section, slugs in NAV:
        for slug in slugs:
            if not (CONTENT / f"{slug}.md").exists():
                sys.exit(f"missing page: content/{slug}.md")
            p = Page(slug, section)
            pages[slug] = p
            order.append(p)
    extra = {str(f.relative_to(CONTENT))[:-3] for f in CONTENT.rglob("*.md")} - set(pages)
    if extra:
        sys.exit(f"pages not in NAV: {sorted(extra)}")

    for p in order:
        render(p)

    landing = (SITE / "index.html").read_text(encoding="utf-8")
    m = re.search(r'<svg width="0" height="0"[^>]*>.*?</svg>', landing, flags=re.S)
    if not m:
        sys.exit("could not find the logo sprite in site/index.html")
    sprite = m.group(0)

    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "assets").mkdir(parents=True)
    digest = hashlib.sha256()
    for name in ("docs.css", "docs.js"):
        data = (ASSETS / name).read_bytes()
        digest.update(data)
        (OUT / "assets" / name).write_bytes(data)
    asset_v = digest.hexdigest()[:10]

    for p in order:
        p.out_file.parent.mkdir(parents=True, exist_ok=True)
        p.out_file.write_text(page_html(p, pages, order, sprite, asset_v), encoding="utf-8")
    (SITE / "404.html").write_text(page_html(NotFound(), pages, order, sprite, asset_v), encoding="utf-8")
    (OUT / "search.json").write_text(json.dumps(search_index(order), separators=(",", ":")), encoding="utf-8")
    (SITE / "sitemap.xml").write_text(sitemap(order), encoding="utf-8")
    (SITE / "robots.txt").write_text(f"User-agent: *\nAllow: /\nSitemap: {ORIGIN}/sitemap.xml\n", encoding="utf-8")

    problems = check_links(order)
    words = sum(len(strip_tags(p.html).split()) for p in order)
    print(f"built {len(order)} pages, {words:,} words, into {OUT.relative_to(HERE.parent.parent)}")
    for line in problems:
        print("  link:", line)
    if args.check and problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
