"""Create a new entry skeleton under one of the four shelves."""

from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

from build_catalog import ROOT, SHELF_GROUPS, SHELF_NAMES, SiteError, validate_page_name


def _yaml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=False)


def main() -> int:
    parser = argparse.ArgumentParser(description="在 open-life-tips 中创建一个新条目骨架")
    parser.add_argument("--shelf", required=True, choices=SHELF_NAMES, help="所属栏目")
    parser.add_argument("--group", help="主题分组；仅 实用指南 必填（摄影/数码/出行/居家/吃喝）")
    parser.add_argument("--slug", required=True, help="条目目录名（建议短而稳定，不带日期和版本）")
    parser.add_argument("--page", help="内容页的 .html 文件名（有信息量；默认 <slug>.html；禁止 index/main/page 等通用名）")
    parser.add_argument("--title", help="条目标题，默认同 slug")
    parser.add_argument("--summary", default="待补充：一句话说明这条内容解决什么问题。")
    parser.add_argument("--topics", default="", help="主题标签，用逗号分隔")
    parser.add_argument("--source", default="待补充：来源、作者或机构。")
    parser.add_argument("--status", default="常青", choices=["维护中", "常青", "快照"])
    args = parser.parse_args()

    slug = args.slug.strip()
    if not slug or any(ch in slug for ch in "/\\") or slug.startswith("."):
        print("错误：slug 不能包含路径分隔符，也不能以点开头。", file=sys.stderr)
        return 1
    groups = SHELF_GROUPS.get(args.shelf)
    if groups is not None:
        if not args.group:
            print(f"错误：--shelf {args.shelf} 必须同时指定 --group（{'、'.join(groups)}）。", file=sys.stderr)
            return 1
        if args.group not in groups:
            print(f"错误：{args.shelf} 只允许 --group：{'、'.join(groups)}。", file=sys.stderr)
            return 1
        target = ROOT / args.shelf / args.group / slug
    else:
        if args.group:
            print(f"错误：--shelf {args.shelf} 不使用 --group 分组。", file=sys.stderr)
            return 1
        target = ROOT / args.shelf / slug
    if target.exists():
        print(f"错误：{target.relative_to(ROOT)} 已存在。", file=sys.stderr)
        return 1
    try:
        page = validate_page_name(args.page or f"{slug}.html")
    except SiteError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1
    title = (args.title or slug).strip()
    topics = [item.strip() for item in args.topics.replace("，", ",").split(",") if item.strip()]
    if not topics:
        topics = ["待分类"]
    topics_yaml = "[" + ", ".join(topics) + "]"
    target.mkdir(parents=True)
    meta = "\n".join(
        [
            f"title: {_yaml_string(title)}",
            f"summary: {_yaml_string(args.summary.strip())}",
            f"topics: {topics_yaml}",
            f"source: {_yaml_string(args.source.strip())}",
            f"status: {_yaml_string(args.status)}",
            'version: "v1.0"',
            f"updated: {date.today().isoformat()}",
            "order: 100",
            f"page: {_yaml_string(page)}",
            "",
        ]
    )
    (target / "meta.yml").write_text(meta, encoding="utf-8")
    (target / "README.md").write_text(
        "\n".join(
            [
                f"# {title}",
                "",
                f"> {args.summary.strip()}",
                "",
                "- 来源：待补充",
                "- 状态：首次发布",
                "",
                f"在这里写正文。只要保存 `README.md`，运行 `scripts/build_catalog.py` 会按 `meta.yml` 的 `page` 自动生成阅读页 `{page}`。",
                "",
            ]
        ),
        encoding="utf-8",
    )
    print(f"已创建 {target.relative_to(ROOT)}/（meta.yml + README.md）")
    print("下一步：")
    print(f"  1. 编辑 meta.yml 与 README.md（或放入内容页 {page} / files/）")
    print("  2. python3 scripts/build_catalog.py")
    print("  3. python3 scripts/check_site.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
