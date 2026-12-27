"""Build the catalog pages and Markdown-based note pages for open-life-tips.

Usage:
    python3 scripts/build_catalog.py
    python3 scripts/build_catalog.py --check
"""

from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE_URL = "https://hynux.github.io/open-life-tips/"
AUTO_MARKER = "<!-- generated-by: open-life-tips/build_catalog.py -->"

SHELVES = [
    {
        "name": "实用指南",
        "slug": "guides",
        "description": "操作步骤、清单与工具教程：解决具体问题，照着做即可。",
    },
    {
        "name": "专题手册",
        "slug": "handbooks",
        "description": "围绕一个领域重新组织的系统读本：按章节学习，按版本迭代。",
    },
    {
        "name": "报告与趋势",
        "slug": "reports",
        "description": "外部报告、行业观点和年度预测：保留出处、日期与核验记录。",
    },
    {
        "name": "阅读笔记",
        "slug": "notes",
        "description": "单篇文章、一本书或一种方法的精读笔记：轻量、可直接读完。",
    },
]
SHELF_NAMES = [s["name"] for s in SHELVES]
SHELF_GROUPS = {
    "实用指南": ["摄影", "数码", "出行", "居家", "吃喝"],
}
STATUSES = ("维护中", "常青", "快照", "已归档")
STATUS_CLASS = {
    "维护中": "status-maintain",
    "常青": "status-evergreen",
    "快照": "status-snapshot",
    "已归档": "status-archived",
}
REQUIRED_FIELDS = ("title", "summary", "topics", "source", "status", "updated", "page")
RESERVED_PAGE_NAMES = {
    "index.html",
    "index.htm",
    "default.html",
    "main.html",
    "page.html",
    "home.html",
    "readme.html",
}


class SiteError(Exception):
    """A problem with the site's metadata or structure."""


def _parse_scalar(raw: str):
    raw = raw.strip()
    if raw.startswith('"') and raw.endswith('"'):
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise SiteError(f"无法解析带引号的值：{raw[:60]}") from exc
    if len(raw) >= 2 and raw[0] == "'" and raw[-1] == "'":
        return raw[1:-1].replace("''", "'")
    if raw.startswith("[") and raw.endswith("]"):
        inner = raw[1:-1].strip()
        if not inner:
            return []
        return [_parse_scalar(part.strip()) for part in inner.split(",")]
    if raw.lower() in ("true", "false"):
        return raw.lower() == "true"
    if re.fullmatch(r"-?\d+", raw):
        return int(raw)
    return raw


def load_meta(meta_path: Path) -> dict:
    """Parse the small YAML subset used by meta.yml (no external dependency)."""
    if not meta_path.is_file():
        raise SiteError(f"缺少 {meta_path.relative_to(ROOT)}")
    data: dict = {}
    lines = meta_path.read_text(encoding="utf-8").splitlines()
    i = 0
    while i < len(lines):
        stripped = lines[i].strip()
        i += 1
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise SiteError(f"{meta_path.relative_to(ROOT)} 第 {i} 行缺少冒号")
        key, rest = stripped.split(":", 1)
        key, rest = key.strip(), rest.strip()
        if not key:
            raise SiteError(f"{meta_path.relative_to(ROOT)} 第 {i} 行缺少字段名")
        if rest:
            data[key] = _parse_scalar(rest)
            continue
        items = []
        j = i
        while j < len(lines):
            candidate = lines[j].strip()
            if not candidate or candidate.startswith("#"):
                j += 1
                continue
            if lines[j].lstrip().startswith("- "):
                items.append(_parse_scalar(lines[j].lstrip()[2:].strip()))
                j += 1
            else:
                break
        data[key] = items if items else ""
        i = j
    return data


def _clean_topics(value) -> list[str]:
    if isinstance(value, str):
        value = [value]
    if not isinstance(value, list):
        raise SiteError("topics 必须是列表")
    topics = []
    for item in value:
        text = str(item).strip()
        if text:
            topics.append(text)
    if not topics:
        raise SiteError("topics 不能为空")
    if len(set(topics)) != len(topics):
        raise SiteError("topics 有重复项")
    return topics


def validate_page_name(value) -> str:
    """Require a descriptive HTML filename; reject generic placeholder names."""
    if not isinstance(value, str) or not value.strip():
        raise SiteError("page 不能为空，必须填写有信息量的 HTML 文件名")
    name = value.strip()
    if "/" in name or "\\" in name or name.startswith(".") or not name.lower().endswith(".html"):
        raise SiteError(f"page 必须是同目录下的 .html 文件名，不能含路径：{name}")
    if name.lower() in RESERVED_PAGE_NAMES:
        raise SiteError(f"page 不能使用无信息量的通用命名：{name}")
    stem = name[:-5].strip(" .-_")
    if len(stem) < 2:
        raise SiteError(f"page 文件名信息量不足：{name}")
    return name


def _load_entry(shelf: dict, shelf_index: int, group: str, entry_dir: Path) -> dict:
    rel = entry_dir.relative_to(ROOT)
    meta = load_meta(entry_dir / "meta.yml")
    for field in REQUIRED_FIELDS:
        if field not in meta or meta[field] == "":
            raise SiteError(f"{rel}/meta.yml 缺少字段 {field}")
    if not isinstance(meta["title"], str) or not meta["title"].strip():
        raise SiteError(f"{rel}/meta.yml 的 title 不能为空")
    if not isinstance(meta["summary"], str) or not meta["summary"].strip():
        raise SiteError(f"{rel}/meta.yml 的 summary 不能为空")
    if not isinstance(meta["source"], str) or not meta["source"].strip():
        raise SiteError(f"{rel}/meta.yml 的 source 不能为空")
    status = str(meta["status"]).strip()
    if status not in STATUSES:
        raise SiteError(f"{rel}/meta.yml 的 status 必须是：{'、'.join(STATUSES)}")
    updated = str(meta["updated"]).strip()
    try:
        date.fromisoformat(updated)
    except ValueError as exc:
        raise SiteError(f"{rel}/meta.yml 的 updated 不是 YYYY-MM-DD：{updated}") from exc
    order = meta.get("order", 999)
    if not isinstance(order, int):
        raise SiteError(f"{rel}/meta.yml 的 order 必须是整数")
    topics = _clean_topics(meta["topics"])
    page = validate_page_name(meta["page"])
    readme = entry_dir / "README.md"
    if not readme.is_file() or not readme.read_text(encoding="utf-8").strip():
        raise SiteError(f"{rel}/README.md 不存在或为空")
    base = f"{shelf['name']}/{group}/{entry_dir.name}/" if group else f"{shelf['name']}/{entry_dir.name}/"
    url = f"{base}{page}"
    return {
        "shelf": shelf["name"],
        "shelf_slug": shelf["slug"],
        "shelf_index": shelf_index,
        "group": group,
        "slug": entry_dir.name,
        "page": page,
        "path": entry_dir,
        "rel": rel.as_posix(),
        "url": url,
        "title": meta["title"].strip(),
        "summary": meta["summary"].strip(),
        "topics": topics,
        "source": meta["source"].strip(),
        "status": status,
        "version": str(meta.get("version", "")).strip(),
        "updated": updated,
        "order": order,
    }


def load_entries() -> list[dict]:
    """Load and validate every entry under the four shelves."""
    entries: list[dict] = []
    for shelf_index, shelf in enumerate(SHELVES, start=1):
        shelf_dir = ROOT / shelf["name"]
        if not shelf_dir.is_dir():
            raise SiteError(f"缺少栏目目录：{shelf['name']}/")
        groups = SHELF_GROUPS.get(shelf["name"])
        if groups is not None:
            for child in sorted(shelf_dir.iterdir(), key=lambda p: p.name):
                if child.is_dir() and child.name not in groups:
                    raise SiteError(
                        f"{child.relative_to(ROOT)}/ 不是约定的主题分组；"
                        f"{shelf['name']} 下只允许：{'、'.join(groups)}"
                    )
            for group in groups:
                group_dir = shelf_dir / group
                if not group_dir.exists():
                    continue
                if not group_dir.is_dir():
                    raise SiteError(f"{group_dir.relative_to(ROOT)} 必须是目录")
                for entry_dir in sorted(group_dir.iterdir(), key=lambda p: p.name):
                    if not entry_dir.is_dir() or entry_dir.name.startswith("."):
                        continue
                    entries.append(_load_entry(shelf, shelf_index, group, entry_dir))
        else:
            for entry_dir in sorted(shelf_dir.iterdir(), key=lambda p: p.name):
                if not entry_dir.is_dir() or entry_dir.name.startswith("."):
                    continue
                entries.append(_load_entry(shelf, shelf_index, "", entry_dir))

    def sort_key(entry: dict):
        groups = SHELF_GROUPS.get(entry["shelf"], [])
        group_index = groups.index(entry["group"]) if groups else 0
        return (entry["shelf_index"], group_index, entry["order"], entry["title"])

    entries.sort(key=sort_key)
    return entries


def _esc(value) -> str:
    return html.escape(str(value), quote=True)


def _is_auto_page(path: Path) -> bool:
    if not path.is_file():
        return False
    try:
        return AUTO_MARKER in path.read_text(encoding="utf-8", errors="ignore")[:800]
    except OSError:
        return False


def _shelf_map(entries: list[dict]) -> list[tuple[dict, list[dict]]]:
    grouped = []
    for shelf in SHELVES:
        grouped.append((shelf, [e for e in entries if e["shelf"] == shelf["name"]]))
    return grouped


CATALOG_CSS = """
:root{--bg:#f7f3ed;--paper:#fffdf9;--ink:#221e1b;--muted:#6f655d;--line:#e7ddd2;--accent:#d4552d;--accent-soft:#fff0e8}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.7 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Noto Sans SC","Microsoft YaHei",sans-serif}
a{color:inherit}
.wrap{max-width:1080px;margin:0 auto;padding:0 24px}
.hero{padding:56px 0 30px;border-bottom:1px solid var(--line);background:linear-gradient(180deg,#fffaf4 0%,rgba(247,243,237,0) 100%)}
.eyebrow{color:var(--accent);font-size:12px;font-weight:700;letter-spacing:.14em}
h1{font-size:clamp(34px,5vw,52px);line-height:1.1;margin:10px 0 12px;letter-spacing:-.02em}
.lead{font-size:18px;color:var(--muted);max-width:780px;margin:0}
.stats{display:flex;gap:22px;flex-wrap:wrap;margin-top:22px;color:var(--muted);font-size:14px}
.stats strong{color:var(--ink);font-size:18px}
.toolbar{background:var(--paper);border:1px solid var(--line);border-radius:18px;padding:18px;margin:26px 0 8px;box-shadow:0 10px 30px rgba(65,42,20,.04);display:grid;gap:14px}
.search input{width:100%;padding:13px 16px;border:1px solid var(--line);border-radius:12px;font:inherit;background:#fff;outline:none}
.search input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.filters,.tag-row{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.chip{border:1px solid var(--line);background:transparent;color:var(--ink);border-radius:999px;padding:6px 13px;font:inherit;font-size:14px;cursor:pointer}
.chip:hover{border-color:#cdb9a8}
.chip.active{background:var(--ink);border-color:var(--ink);color:#fff}
.chip:focus-visible{outline:3px solid var(--accent);outline-offset:2px}
.tag-row .tag-label{font-size:13px;color:var(--muted);margin-right:2px}
.tag-row .chip{font-size:13px;padding:4px 11px}
.result{display:flex;justify-content:space-between;gap:12px;align-items:center;font-size:13px;color:var(--muted);border-top:1px dashed var(--line);padding-top:12px}
.reset{border:0;background:transparent;color:var(--accent);font:inherit;font-size:13px;cursor:pointer;text-decoration:underline;text-underline-offset:3px}
.shelf{margin:40px 0 54px;scroll-margin-top:20px}
.section-head{display:flex;align-items:baseline;gap:12px}
.section-head h2{font-size:26px;margin:0;letter-spacing:-.01em}
.section-count{font-size:13px;color:var(--muted)}
.section-desc{color:var(--muted);margin:6px 0 18px;font-size:15px}
.group+.group{margin-top:28px}
.group-head{display:flex;align-items:baseline;gap:8px;margin:0 0 10px}
.group-head h3{font-size:18px;line-height:1.4;margin:0}
.group-count{font-size:12px;color:var(--muted)}
.cards{display:grid;grid-template-columns:repeat(auto-fill,minmax(290px,1fr));gap:14px}
.card{display:flex;flex-direction:column;gap:10px;background:var(--paper);border:1px solid var(--line);border-radius:16px;padding:20px;text-decoration:none;color:inherit;transition:transform .15s ease,border-color .15s ease,box-shadow .15s ease;min-height:196px}
.card:hover{transform:translateY(-2px);border-color:#d5b9a8;box-shadow:0 12px 28px rgba(65,42,20,.08)}
.card:focus-visible{outline:3px solid var(--accent);outline-offset:3px}
.card-top{display:flex;justify-content:space-between;align-items:center;gap:10px;font-size:12px}
.status{display:inline-flex;align-items:center;padding:2px 9px;border-radius:999px;font-weight:600;white-space:nowrap}
.status-maintain{background:#e8f4ee;color:#1d684d}
.status-evergreen{background:#e8f1fa;color:#245a80}
.status-snapshot{background:#fff2d8;color:#885810}
.status-archived{background:#eee9e4;color:#776a60}
.updated{color:var(--muted)}
.card h3{margin:0;font-size:20px;line-height:1.35;letter-spacing:-.01em}
.card p{margin:0;color:var(--muted);font-size:14.5px;flex:1}
.tags{display:flex;flex-wrap:wrap;gap:6px}
.tag{font-size:12px;padding:2px 8px;border-radius:6px;background:#f5ede5;color:#7a5d4b}
.card-foot{display:flex;justify-content:space-between;gap:10px;align-items:center;color:var(--muted);font-size:12.5px;border-top:1px dashed var(--line);padding-top:11px;margin-top:2px}
.card-foot .source{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.go{color:var(--accent);font-weight:600;white-space:nowrap}
.empty{display:block;background:var(--paper);border:1px dashed var(--line);border-radius:16px;padding:28px;text-align:center;color:var(--muted);margin:20px 0 50px}
[hidden]{display:none!important}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
.topnav{border-bottom:1px solid var(--line);background:rgba(255,253,249,.9);position:sticky;top:0;z-index:5;backdrop-filter:blur(8px)}
.topnav .wrap{display:flex;justify-content:space-between;gap:16px;align-items:center;min-height:52px;font-size:13px;color:var(--muted);flex-wrap:wrap}
.topnav a{color:var(--ink);font-weight:600;text-decoration:none}
footer{padding:28px 0 48px;color:var(--muted);font-size:13px;border-top:1px solid var(--line)}
@media(max-width:640px){.wrap{padding:0 16px}.hero{padding:38px 0 24px}.card{min-height:0}.toolbar{padding:14px;border-radius:14px}.stats{gap:14px}.section-head h2{font-size:23px}}
"""

READING_CSS = """
:root{--bg:#f7f3ed;--paper:#fffdf9;--ink:#221e1b;--muted:#6f655d;--line:#e7ddd2;--accent:#d4552d;--accent-soft:#fff0e8}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:16px/1.85 -apple-system,BlinkMacSystemFont,"PingFang SC","Hiragino Sans GB","Noto Sans SC","Microsoft YaHei",sans-serif}
a{color:#b84822;text-underline-offset:3px}
.topbar{border-bottom:1px solid var(--line);background:rgba(255,253,249,.92);position:sticky;top:0;z-index:5;backdrop-filter:blur(8px)}
.topbar .wrap{max-width:960px;margin:0 auto;padding:0 24px;min-height:52px;display:flex;justify-content:space-between;gap:16px;align-items:center;flex-wrap:wrap;font-size:13px;color:var(--muted)}
.topbar a{color:var(--ink);font-weight:600;text-decoration:none}
article.doc{max-width:900px;margin:34px auto 64px;padding:clamp(24px,5vw,54px);background:var(--paper);border:1px solid var(--line);border-radius:18px;box-shadow:0 14px 36px rgba(65,42,20,.05)}
.doc h1{font-size:clamp(30px,4.5vw,42px);line-height:1.25;margin:0 0 18px;letter-spacing:-.02em}
.doc h2{font-size:24px;margin:2.1em 0 .7em;padding-top:.35em;border-top:1px solid var(--line);line-height:1.4}
.doc h2:first-of-type{border-top:none;margin-top:1.4em}
.doc h3{font-size:18px;margin:1.6em 0 .5em}
.doc p,.doc li{font-size:16px}
.doc blockquote{margin:18px 0;padding:12px 18px;background:#fbf4ed;border-left:3px solid var(--accent);color:#5f5148;border-radius:0 10px 10px 0}
.doc blockquote p{margin:.35em 0}
.doc table{width:100%;border-collapse:collapse;font-size:14.5px;display:block;overflow-x:auto;margin:16px 0}
.doc th,.doc td{border:1px solid var(--line);padding:10px 12px;text-align:left;vertical-align:top;min-width:110px}
.doc th{background:#f7f0e9;font-weight:600}
.doc code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;background:#f4eee7;padding:.12em .36em;border-radius:5px;font-size:.92em}
.doc pre{background:#2a2521;color:#f7f1ea;padding:16px;border-radius:12px;overflow:auto;line-height:1.6}
.doc pre code{background:transparent;padding:0;color:inherit}
.doc hr{border:0;border-top:1px solid var(--line);margin:2.4em 0}
.doc img{max-width:100%;height:auto}
footer.pagefoot{max-width:900px;margin:0 auto 48px;padding:0 24px;color:var(--muted);font-size:13px}
@media(max-width:640px){article.doc{margin:18px 12px 36px;padding:22px 18px;border-radius:14px}.topbar .wrap{padding:0 16px}}
"""


def _card_html(entry: dict, href: str, show_shelf: bool = False) -> str:
    tags = "".join(f'<span class="tag">{_esc(t)}</span>' for t in entry["topics"])
    search_blob = " ".join(
        [entry["title"], entry["summary"], entry["source"], entry["status"], entry["shelf"], *entry["topics"]]
    ).lower()
    topics = "|".join(entry["topics"])
    return f"""
      <a class="card" href="{_esc(href)}" data-shelf="{_esc(entry['shelf'])}" data-topics="{_esc(topics)}" data-search="{_esc(search_blob)}">
        <div class="card-top">
          <span class="status {STATUS_CLASS[entry['status']]}">{_esc(entry['status'])}</span>
          <span class="updated">更新 {_esc(entry['updated'])}</span>
        </div>
        <h3>{_esc(entry['title'])}</h3>
        <p>{_esc(entry['summary'])}</p>
        <div class="tags">{tags}</div>
        <div class="card-foot"><span class="source">{_esc(entry['source'])}</span><span class="go">打开 →</span></div>
      </a>"""


def _catalog_page(
    title: str,
    lead: str,
    stats_html: str,
    topnav_html: str,
    toolbar_html: str,
    sections_html: str,
    js: str = "",
) -> str:
    return f"""<!doctype html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(title)}</title>
<style>{CATALOG_CSS}</style>
</head>
<body>
{topnav_html}
<header class="hero"><div class="wrap">
  <div class="eyebrow">PERSONAL KNOWLEDGE LIBRARY</div>
  <h1>{_esc(title)}</h1>
  <p class="lead">{_esc(lead)}</p>
  {stats_html}
</div></header>
<main class="wrap">
{toolbar_html}
{sections_html}
</main>
<footer><div class="wrap">由 <code>scripts/build_catalog.py</code> 生成 · 一个仓库，四个栏目，持续更新</div></footer>
{js}
</body>
</html>
"""


def build_home_html(entries: list[dict]) -> str:
    active = [e for e in entries if e["status"] != "已归档"]
    archived = [e for e in entries if e["status"] == "已归档"]
    all_tags = Counter(t for e in entries for t in e["topics"])
    tags = sorted(all_tags, key=lambda t: (-all_tags[t], t))
    last_updated = max((e["updated"] for e in entries), default="—")

    stats = f"""<div class="stats"><span><strong>{len(active)}</strong> 条内容</span><span><strong>{len(SHELVES)}</strong> 个栏目</span><span><strong>{len(tags)}</strong> 个主题标签</span><span>最近更新 <strong>{_esc(last_updated)}</strong></span></div>"""
    shelf_buttons = '<button class="chip active" type="button" data-shelf-filter="all" aria-pressed="true">全部</button>' + "".join(
        f'<button class="chip" type="button" data-shelf-filter="{_esc(s["name"])}" aria-pressed="false">{_esc(s["name"])}</button>'
        for s in SHELVES
    )
    tag_buttons = "".join(
        f'<button class="chip" type="button" data-tag="{_esc(t)}" aria-pressed="false">{_esc(t)}</button>' for t in tags
    )
    toolbar = f"""<div class="wrap"><div class="toolbar">
  <label class="search"><span class="sr-only">搜索内容</span><input id="q" type="search" placeholder="搜索标题、主题、来源…" autocomplete="off"></label>
  <div class="filters" role="group" aria-label="按栏目筛选">{shelf_buttons}</div>
  <div class="tag-row"><span class="tag-label">主题</span>{tag_buttons}</div>
  <div class="result"><span id="count" aria-live="polite">显示 {len(active)} / {len(active)} 条</span><button class="reset" id="reset" type="button" hidden>重置筛选</button></div>
</div></div>"""

    sections = []
    for shelf, shelf_entries in _shelf_map(entries):
        active_entries = [e for e in shelf_entries if e["status"] != "已归档"]
        if not active_entries:
            continue
        groups_cfg = SHELF_GROUPS.get(shelf["name"])
        if groups_cfg:
            blocks = []
            for group_name in groups_cfg:
                group_items = [e for e in active_entries if e["group"] == group_name]
                if not group_items:
                    continue
                cards = "".join(_card_html(e, e["url"]) for e in group_items)
                blocks.append(
                    f"""
    <div class="group" data-group="{_esc(group_name)}">
      <div class="group-head"><h3>{_esc(group_name)}</h3><span class="group-count">{len(group_items)} 条</span></div>
      <div class="cards">{cards}
      </div>
    </div>"""
                )
            body = "".join(blocks)
        else:
            cards = "".join(_card_html(e, e["url"]) for e in active_entries)
            body = f"""
    <div class="cards">{cards}
    </div>"""
        sections.append(
            f"""<section class="shelf" id="{_esc(shelf['slug'])}" data-section="{_esc(shelf['name'])}">
  <div class="section-head"><h2>{_esc(shelf['name'])}</h2><span class="section-count">{len(active_entries)} 条</span></div>
  <p class="section-desc">{_esc(shelf['description'])}</p>{body}
</section>"""
        )
    if archived:
        cards = "".join(_card_html(e, e["url"]) for e in archived)
        sections.append(
            f"""<section class="shelf" id="archived" data-section="已归档">
  <div class="section-head"><h2>已归档</h2><span class="section-count">{len(archived)} 条</span></div>
  <p class="section-desc">保留原 URL 与内容，仅改状态，不再主动更新。</p>
  <div class="cards">{cards}
  </div>
</section>"""
        )
    sections_html = "\n".join(sections) + """
<div class="empty" id="empty" hidden>没有匹配的内容。换个关键词，或重置筛选。</div>
"""
    total_active = len(active)
    js = f"""<script>
(function () {{
  var input = document.getElementById('q');
  var count = document.getElementById('count');
  var reset = document.getElementById('reset');
  var empty = document.getElementById('empty');
  var cards = Array.prototype.slice.call(document.querySelectorAll('.card'));
  var sections = Array.prototype.slice.call(document.querySelectorAll('.shelf'));
  var groups = Array.prototype.slice.call(document.querySelectorAll('.group'));
  var shelfButtons = Array.prototype.slice.call(document.querySelectorAll('[data-shelf-filter]'));
  var tagButtons = Array.prototype.slice.call(document.querySelectorAll('[data-tag]'));
  var activeShelf = 'all';
  var activeTag = '';
  var TOTAL = {total_active};

  function apply() {{
    var query = input.value.trim().toLowerCase();
    var terms = query ? query.split(/\\s+/) : [];
    var shown = 0;
    cards.forEach(function (card) {{
      var shelfOk = activeShelf === 'all' || card.dataset.shelf === activeShelf;
      var topics = (card.dataset.topics || '').split('|');
      var tagOk = !activeTag || topics.indexOf(activeTag) !== -1;
      var hay = card.dataset.search || '';
      var textOk = terms.every(function (term) {{ return hay.indexOf(term) !== -1; }});
      var visible = shelfOk && tagOk && textOk;
      card.hidden = !visible;
      if (visible) shown += 1;
    }});
    groups.forEach(function (group) {{
      group.hidden = !group.querySelector('.card:not([hidden])');
    }});
    sections.forEach(function (section) {{
      section.hidden = !section.querySelector('.card:not([hidden])');
    }});
    count.textContent = '显示 ' + shown + ' / ' + TOTAL + ' 条';
    empty.hidden = shown !== 0;
    reset.hidden = !(query || activeTag || activeShelf !== 'all');
  }}

  input.addEventListener('input', apply);
  shelfButtons.forEach(function (button) {{
    button.addEventListener('click', function () {{
      activeShelf = button.dataset.shelfFilter;
      shelfButtons.forEach(function (b) {{
        var on = b === button;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      }});
      apply();
    }});
  }});
  tagButtons.forEach(function (button) {{
    button.addEventListener('click', function () {{
      activeTag = activeTag === button.dataset.tag ? '' : button.dataset.tag;
      tagButtons.forEach(function (b) {{
        var on = b.dataset.tag === activeTag;
        b.classList.toggle('active', on);
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
      }});
      apply();
    }});
  }});
  reset.addEventListener('click', function () {{
    input.value = '';
    activeShelf = 'all';
    activeTag = '';
    shelfButtons.forEach(function (b) {{
      var on = b.dataset.shelfFilter === 'all';
      b.classList.toggle('active', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
    }});
    tagButtons.forEach(function (b) {{
      b.classList.remove('active');
      b.setAttribute('aria-pressed', 'false');
    }});
    apply();
  }});
  apply();
}})();
</script>"""
    page = _catalog_page(
        "open-life-tips",
        "生活经验与专题知识库。一个仓库，四个栏目，持续生长。",
        stats,
        "",
        toolbar,
        sections_html,
        js,
    )
    # GitHub Pages (Jekyll) builds this page to the site root; no generic
    # index.html needs to exist in the source repository.
    return "---\nlayout: null\npermalink: /\n---\n{% raw %}\n" + page + "\n{% endraw %}\n"


def build_shelf_html(shelf: dict, entries: list[dict], all_count: int) -> str:
    shelf_entries = [e for e in entries if e["shelf"] == shelf["name"]]
    active = [e for e in shelf_entries if e["status"] != "已归档"]
    archived = [e for e in shelf_entries if e["status"] == "已归档"]

    def from_shelf(e: dict) -> str:
        return "./" + e["url"].split("/", 1)[1]

    groups_cfg = SHELF_GROUPS.get(shelf["name"])
    if groups_cfg:
        blocks = []
        for group_name in groups_cfg:
            group_items = [e for e in active if e["group"] == group_name]
            if not group_items:
                continue
            cards = "".join(_card_html(e, from_shelf(e)) for e in group_items)
            blocks.append(
                f"""
    <div class="group" data-group="{_esc(group_name)}">
      <div class="group-head"><h3>{_esc(group_name)}</h3><span class="group-count">{len(group_items)} 条</span></div>
      <div class="cards">{cards}
      </div>
    </div>"""
            )
        body = "".join(blocks)
    else:
        cards = "".join(_card_html(e, from_shelf(e)) for e in active)
        body = f"""
    <div class="cards">{cards}
    </div>"""
    if archived:
        cards = "".join(_card_html(e, from_shelf(e)) for e in archived)
        body += f"""
    <div class="group" data-group="已归档">
      <div class="group-head"><h3>已归档</h3><span class="group-count">{len(archived)} 条</span></div>
      <div class="cards">{cards}
      </div>
    </div>"""
    sections_html = f"""<section class="shelf" id="{_esc(shelf['slug'])}">
  <div class="section-head"><h2>{_esc(shelf['name'])}</h2><span class="section-count">{len(shelf_entries)} 条</span></div>
  <p class="section-desc">{_esc(shelf['description'])}</p>{body}
</section>"""
    stats = f"""<div class="stats"><span><strong>{len(shelf_entries)}</strong> 条内容</span><span>全站共 <strong>{all_count}</strong> 条</span></div>"""
    topnav = f"""<div class="topnav"><div class="wrap"><a href="../">← 返回 open-life-tips</a><span>{_esc(shelf['name'])}</span></div></div>"""
    return _catalog_page(shelf["name"], shelf["description"], stats, topnav, "", sections_html)


def _readme_table(items: list[dict], from_shelf: bool = False) -> list[str]:
    lines = ["| 条目 | 说明 | 主题 | 状态 | 更新 |", "|---|---|---|---|---|"]
    for e in items:
        link = ("./" + e["url"].split("/", 1)[1]) if from_shelf else f"./{e['url']}"
        lines.append(
            f"| [{e['title']}]({link}) | {e['summary']} | {'、'.join(e['topics'])} | {e['status']} | {e['updated']} |"
        )
    lines.append("")
    return lines


def build_root_readme(entries: list[dict]) -> str:
    lines = [
        "# open-life-tips",
        "",
        "<!-- 自动生成：python3 scripts/build_catalog.py；请勿手改 -->",
        "",
        "> 生活经验与专题知识库：一个仓库、四个栏目、持续生长。",
        "",
        f"在线站点：<{SITE_URL}>",
        "",
        "## 目录",
        "",
    ]
    for shelf, shelf_entries in _shelf_map(entries):
        if not shelf_entries:
            continue
        lines += [f"### {shelf['name']}", "", shelf["description"], ""]
        groups_cfg = SHELF_GROUPS.get(shelf["name"])
        if groups_cfg:
            for group_name in groups_cfg:
                group_items = [e for e in shelf_entries if e["group"] == group_name]
                if not group_items:
                    continue
                lines += [f"#### {group_name}", ""]
                lines += _readme_table(group_items)
        else:
            lines += _readme_table(shelf_entries)
    lines += [
        "## 约定",
        "",
        "- 一级目录固定为四个内容栏目：`实用指南`、`专题手册`、`报告与趋势`、`阅读笔记`；主题写进 `meta.yml` 的 `topics`，不再新建主题一级目录。",
        "- `实用指南/` 先按生活主题分组：`实用指南/<主题>/<条目>/`（摄影、数码、出行、居家、吃喝）；`专题手册/`、`报告与趋势/`、`阅读笔记/` 为 `栏目/<条目>/`。",
        "- 每个条目至少包含 `meta.yml` 与 `README.md`；`meta.yml` 的 `page` 指定有信息量的内容页文件名（禁止 `index.html`、`main.html`、`page.html` 等通用命名）；只有 README 的条目由脚本按 `page` 生成阅读页，附件放 `files/`。",
        "- 生命周期写进 `meta.yml` 的 `status`（`维护中` / `常青` / `快照` / `已归档`），不建 `归档/` 目录，不改原 URL。",
        "- 新增条目、更新内容或调整分类后，运行 `python3 scripts/build_catalog.py && python3 scripts/check_site.py`，提交并推送 `main`。",
        "- 给人和 Agent 的完整发布规则见 [AGENTS.md](./AGENTS.md)，新增条目可用 `python3 scripts/new_entry.py` 生成骨架。",
        "",
        "## 本地命令",
        "",
        "```bash",
        "python3 -m pip install -r requirements.txt",
        "python3 scripts/new_entry.py --shelf 阅读笔记 --slug 我的笔记 --title '我的笔记' --summary '一句话说明'",
        "python3 scripts/new_entry.py --shelf 实用指南 --group 摄影 --slug 拍摄笔记 --title '拍摄笔记' --summary '一句话说明'",
        "python3 scripts/build_catalog.py",
        "python3 scripts/check_site.py",
        "```",
        "",
        "首次运行需要安装 `requirements.txt` 中的 Markdown 依赖；CI 会检查生成物是否最新。",
        "",
    ]
    return "\n".join(lines)


def build_shelf_readme(shelf: dict, entries: list[dict]) -> str:
    shelf_entries = [e for e in entries if e["shelf"] == shelf["name"]]
    lines = [
        f"# {shelf['name']}",
        "",
        "<!-- 自动生成：python3 scripts/build_catalog.py；请勿手改 -->",
        "",
        f"> {shelf['description']}",
        "",
        "[← 返回总目录](../README.md)",
        "",
    ]
    if not shelf_entries:
        lines += ["> 暂无条目。", ""]
        return "\n".join(lines)
    groups_cfg = SHELF_GROUPS.get(shelf["name"])
    if groups_cfg:
        for group_name in groups_cfg:
            group_items = [e for e in shelf_entries if e["group"] == group_name]
            if not group_items:
                continue
            lines += [f"### {group_name}", ""]
            lines += _readme_table(group_items, from_shelf=True)
    else:
        lines += _readme_table(shelf_entries, from_shelf=True)
    return "\n".join(lines)


def _markdown_to_html(text: str) -> str:
    try:
        import markdown
    except ImportError as exc:
        raise SystemExit(
            "缺少 Markdown 依赖。请先运行：python3 -m pip install -r requirements.txt"
        ) from exc
    return markdown.markdown(
        text,
        extensions=["tables", "fenced_code", "sane_lists"],
        output_format="html5",
    )


def build_note_page(entry: dict) -> str:
    readme = entry["path"] / "README.md"
    source = readme.read_text(encoding="utf-8")
    # The README's own H1 is the document title; avoid duplicating it in a separate header.
    body = _markdown_to_html(source)
    back_prefix = "../../../" if entry["group"] else "../../"
    return f"""<!doctype html>
{AUTO_MARKER}
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{_esc(entry['title'])} · open-life-tips</title>
<style>{READING_CSS}</style>
</head>
<body>
<nav class="topbar"><div class="wrap"><a href="{back_prefix}">← 返回 open-life-tips</a><span>{_esc(entry['shelf'])} / {_esc(entry['slug'])}</span></div></nav>
<article class="doc">
{body}
</article>
<footer class="pagefoot">由 <code>scripts/build_catalog.py</code> 从 README.md 生成 · 条目更新日期 {_esc(entry['updated'])}</footer>
</body>
</html>
"""


def build_outputs(entries: list[dict] | None = None) -> dict[Path, str]:
    entries = load_entries() if entries is None else entries
    outputs: dict[Path, str] = {}
    outputs[ROOT / "open-life-tips.html"] = build_home_html(entries)
    outputs[ROOT / "README.md"] = build_root_readme(entries)
    for shelf, _ in _shelf_map(entries):
        outputs[ROOT / shelf["name"] / "README.md"] = build_shelf_readme(shelf, entries)
    for entry in entries:
        page_path = entry["path"] / entry["page"]
        if page_path.exists() and not _is_auto_page(page_path):
            # Authored page (single-file handbook, standalone HTML app, etc.): keep it.
            continue
        outputs[page_path] = build_note_page(entry)
    return outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="只检查生成物是否为最新，不写文件")
    args = parser.parse_args(argv)
    try:
        outputs = build_outputs()
    except SiteError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1

    if args.check:
        stale = []
        for path, content in outputs.items():
            if not path.is_file() or path.read_text(encoding="utf-8") != content:
                stale.append(path.relative_to(ROOT))
        if stale:
            print("以下生成物缺失或过期，请运行 python3 scripts/build_catalog.py：")
            for path in stale:
                print(f"  - {path}")
            return 1
        print(f"生成物已是最新：{len(outputs)} 个文件")
        return 0

    for path, content in outputs.items():
        path.write_text(content, encoding="utf-8")
    print(f"已生成 {len(outputs)} 个文件（首页、README 与 Markdown 阅读页）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
