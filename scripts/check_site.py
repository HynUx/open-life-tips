"""Validate the published open-life-tips tree.

Checks structure, metadata, generated pages, local links/anchors, absolute
filesystem paths in all public text (including docs), secret patterns, and
forbidden large/raw files. Network links are not fetched here.
"""

from __future__ import annotations

import json
import re
import sys
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit

from build_catalog import ROOT, SHELF_NAMES, SiteError, load_entries

ALLOWED_TOP_DIRS = set(SHELF_NAMES) | {"scripts", ".github"}
ALLOWED_TOP_FILES = {
    "README.md",
    "open-life-tips.html",
    "requirements.txt",
    ".gitignore",
    "AGENTS.md",
    "CONTRIBUTING.md",
    "LICENSE",
    "CNAME",
    "404.html",
}
GENERIC_FILE_STEMS = {"index", "main", "default", "page"}
TEXT_SUFFIXES = {
    ".html",
    ".md",
    ".yml",
    ".yaml",
    ".json",
    ".txt",
    ".css",
    ".js",
    ".webmanifest",
    ".svg",
}
FORBIDDEN_SUFFIXES = {
    ".mp4",
    ".mov",
    ".m4a",
    ".mp3",
    ".wav",
    ".zst",
    ".sqlite",
    ".db",
    ".cookie",
}
MAX_FILE_SIZE = 25 * 1024 * 1024

URL_PATTERN = re.compile(r"https?://[^\s\"'<>)]+")

# Build path patterns from components so this public checker does not contain
# literal absolute filesystem paths itself.
_ABS_ROOTS = (
    "Users", "Volumes", "home", "root", "private", "Applications",
    "mnt", "media", "tmp", "var", "etc", "opt", "srv", "usr", "bin", "lib",
)
LOCAL_PATH_PATTERNS = {
    "绝对目录路径": re.compile(r"(?<![\w/])/(?:" + "|".join(_ABS_ROOTS) + r")(?=/|$)"),
    "Windows 绝对目录路径": re.compile(r"(?<![A-Za-z0-9])[A-Za-z]:\\"),
    "本地文件 URL": re.compile("file:" + "//" + "/", re.I),
}
SECRET_PATTERNS = {
    "OpenAI 风格密钥": re.compile(r"sk-[A-Za-z0-9_-]{20,}"),
    "GitHub token": re.compile(r"(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "私钥块": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
}
SKIP_SCHEMES = {"http", "https", "mailto", "tel", "javascript", "data", "blob"}
BINARY_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".gif"}
# Construct markers from parts so this checker never contains literal local paths.
BINARY_PATH_MARKERS = [
    ("绝对目录路径", ("/" + "Users" + "/").encode()),
    ("绝对目录路径", ("/" + "Volumes" + "/").encode()),
    ("本地文件 URL", ("file:" + "//" + "/").encode()),
]


class LinkParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[tuple[str, str]] = []
        self.ids: set[str] = set()
        self.refresh: list[str] = []

    def handle_starttag(self, tag: str, attrs) -> None:
        data = dict(attrs)
        if data.get("id"):
            self.ids.add(data["id"])
        if tag == "a" and data.get("name"):
            self.ids.add(data["name"])
        if tag in {"a", "area", "link"} and data.get("href"):
            self.links.append((tag, data["href"]))
        if tag in {"img", "script", "iframe", "source", "video", "audio", "embed", "track", "input"} and data.get("src"):
            self.links.append((tag, data["src"]))
        if tag == "object" and data.get("data"):
            self.links.append((tag, data["data"]))
        if tag == "meta" and (data.get("http-equiv") or "").lower() == "refresh" and data.get("content"):
            match = re.search(r"url\s*=\s*(.+)$", data["content"], re.I)
            if match:
                self.refresh.append(match.group(1).strip().strip("'\""))


def _published_files() -> list[Path]:
    files: list[Path] = []
    for path in ROOT.rglob("*"):
        if not path.is_file():
            continue
        rel = path.relative_to(ROOT)
        if any(part in {".git", "__pycache__", ".venv"} for part in rel.parts):
            continue
        files.append(path)
    return files


def _is_published_text(rel: Path) -> bool:
    if rel.parts[0] in {"scripts", ".github"} or rel.name.startswith("."):
        return False
    return rel.suffix.lower() in TEXT_SUFFIXES


def _check_structure(failures: list[str]) -> None:
    for path in ROOT.iterdir():
        if path.name in {".git", ".DS_Store"} or path.name.startswith("."):
            continue
        if path.is_dir() and path.name not in ALLOWED_TOP_DIRS:
            failures.append(f"根目录出现未约定目录：{path.name}/（请归入四个栏目之一）")
        if path.is_file() and path.name not in ALLOWED_TOP_FILES:
            failures.append(f"根目录出现未约定文件：{path.name}")

    for path in _published_files():
        rel = path.relative_to(ROOT)
        if path.stem.lower() in GENERIC_FILE_STEMS:
            failures.append(f"使用了无信息量的通用文件名：{rel}（请改为表达内容/用途的名称）")
        if path.suffix.lower() in FORBIDDEN_SUFFIXES:
            failures.append(f"发现不应进入发布仓库的大体积/原始文件：{rel}")
        if path.stat().st_size > MAX_FILE_SIZE:
            failures.append(f"文件超过 {MAX_FILE_SIZE // (1024 * 1024)}MB 限制：{rel}")
        if rel.parts[0] in SHELF_NAMES and any(part in {"transcripts", "videos", "_digests", "iterations"} for part in rel.parts):
            failures.append(f"发现未约定的底稿目录：{rel}")


def _scan_text(failures: list[str]) -> None:
    for path in _published_files():
        rel = path.relative_to(ROOT)
        if not _is_published_text(rel):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        scrubbed = URL_PATTERN.sub("", text)
        for label, pattern in LOCAL_PATH_PATTERNS.items():
            if pattern.search(scrubbed):
                failures.append(f"{rel}：包含{label}")
        for label, pattern in SECRET_PATTERNS.items():
            if pattern.search(text):
                failures.append(f"{rel}：疑似包含{label}")
        if path.suffix.lower() == ".webmanifest":
            try:
                data = json.loads(text)
            except json.JSONDecodeError as exc:
                failures.append(f"{rel}：manifest JSON 解析失败（{exc.msg}）")
                continue
            for icon in data.get("icons", []):
                src = icon.get("src")
                if src and not (path.parent / src).is_file():
                    failures.append(f"{rel}：manifest 图标不存在 {src}")


def _scan_binary(failures: list[str]) -> None:
    """Catch local paths embedded uncompressed in PDF/Image files.

    Compressed PDF text still requires a text/metadata check when publishing
    (see AGENTS.md); this is the zero-dependency raw-bytes safety net in CI.
    """
    for path in _published_files():
        if path.suffix.lower() not in BINARY_SUFFIXES:
            continue
        data = path.read_bytes()
        rel = path.relative_to(ROOT)
        for label, marker in BINARY_PATH_MARKERS:
            if marker in data:
                failures.append(f"{rel}：二进制内容包含{label}")


def _check_entries(failures: list[str]) -> list[dict]:
    try:
        entries = load_entries()
    except SiteError as exc:
        failures.append(str(exc))
        return []
    for entry in entries:
        page_path = entry["path"] / entry["page"]
        if not page_path.is_file():
            failures.append(f"{entry['rel']}/{entry['page']} 不存在（先运行 scripts/build_catalog.py）")
    return entries


def _check_links(failures: list[str]) -> tuple[int, int, int]:
    html_files = sorted(_published_files_for_html())
    id_cache: dict[Path, set[str]] = {}
    parsed_cache: dict[Path, LinkParser] = {}
    link_count = 0
    anchor_count = 0
    root_resolved = ROOT.resolve()

    def get_parser(path: Path) -> LinkParser:
        nonlocal parsed_cache
        if path not in parsed_cache:
            parser = LinkParser()
            parser.feed(path.read_text(encoding="utf-8", errors="replace"))
            parser.close()
            parsed_cache[path] = parser
            id_cache[path] = parser.ids
        return parsed_cache[path]

    for source in html_files:
        parser = get_parser(source)
        values = list(parser.links) + [("meta-refresh", value) for value in parser.refresh]
        for tag, raw in values:
            raw = raw.strip()
            if not raw:
                continue
            try:
                parts = urlsplit(raw)
            except ValueError:
                failures.append(f"{source.relative_to(ROOT)}：链接格式错误 {raw[:80]}")
                continue
            if parts.scheme.lower() in SKIP_SCHEMES or parts.netloc or raw.startswith("//"):
                continue
            target: Path
            path_part = unquote(parts.path)
            if not path_part:
                target = source.resolve()
            else:
                if path_part.startswith("/"):
                    target = (ROOT / path_part.lstrip("/")).resolve()
                else:
                    target = (source.parent / path_part).resolve()
            try:
                target.relative_to(root_resolved)
            except ValueError:
                failures.append(f"{source.relative_to(ROOT)}：链接越出仓库 {raw[:100]}")
                continue
            if target.is_dir():
                candidate = target / "README.md"
                if candidate.is_file():
                    target = candidate
            if not target.is_file():
                failures.append(f"{source.relative_to(ROOT)}：站内链接不存在 {raw[:120]}")
                continue
            link_count += 1
            if parts.fragment and target.suffix.lower() in {".html", ".htm"}:
                anchor_count += 1
                ids = get_parser(target).ids
                if unquote(parts.fragment) not in ids:
                    failures.append(f"{source.relative_to(ROOT)}：锚点不存在 {raw[:120]}")
    return len(html_files), link_count, anchor_count


def _published_files_for_html() -> list[Path]:
    return [p for p in _published_files() if p.suffix.lower() in {".html", ".htm"}]


def main() -> int:
    failures: list[str] = []
    _check_structure(failures)
    _scan_text(failures)
    _scan_binary(failures)
    entries = _check_entries(failures)
    html_count, link_count, anchor_count = _check_links(failures)
    if failures:
        print(f"检查失败：{len(failures)} 个问题", file=sys.stderr)
        for item in failures:
            print(f"  - {item}", file=sys.stderr)
        return 1
    print(
        f"检查通过：{len(entries)} 个条目，{html_count} 个 HTML，"
        f"{link_count} 个站内链接、{anchor_count} 个锚点，未发现本机路径或疑似密钥。"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
