# 维护与元数据说明

面向人类维护者的简版规则；Agent 执行时必须同时遵循 [AGENTS.md](./AGENTS.md)。**所有公开文本一律禁止绝对目录路径、真实用户名、设备名、私有源目录和本地文件 URL，只写相对路径或占位符。**

## 一条内容怎么放

```text
open-life-tips/
├── 实用指南/       # 照做型：按 摄影/数码/出行/居家/吃喝 主题分组
├── 专题手册/       # 成体系的长读本
├── 报告与趋势/     # 外部报告、行业观察、年度预测
└── 阅读笔记/       # 单篇文章/一本书/一种方法
```

目录规则：

- `实用指南/<主题>/<条目>/`：`<主题>` 只能是 `摄影`、`数码`、`出行`、`居家`、`吃喝`；不得把条目直接放在 `实用指南/` 下。
- `专题手册/<条目>/`、`报告与趋势/<条目>/`、`阅读笔记/<条目>/`：直接归入栏目。
- 主题标签同时写进 `meta.yml` 的 `topics`；归档只改 `status`，不移动文件。

## meta.yml 字段

| 字段 | 必填 | 说明 |
|---|---|---|
| `title` | 是 | 卡片标题 |
| `summary` | 是 | 1–2 句话说明 |
| `topics` | 是 | 标签列表，如 `[政经, 宏观, 地缘]` |
| `source` | 是 | 来源、作者或机构，可带日期与版本 |
| `status` | 是 | `维护中` / `常青` / `快照` / `已归档` |
| `updated` | 是 | 本条目最近一次更新日期，`YYYY-MM-DD` |
| `page` | 是 | 内容页文件名（同目录下的 `.html`，必须有信息量，如 `看懂世界-手册.html`）；禁止 `index.html`、`main.html`、`page.html`、`default.html` 等通用命名 |
| `version` | 否 | 内容版本，如 `v1.2`、`第一版` |
| `order` | 否 | 同栏目排序，小号在前，默认 999 |

`meta.yml` 使用受限 YAML：普通 `key: value`、带引号字符串、行内列表 `[a, b]`，或 `key:` 后接 `- item` 列表；不支持嵌套对象、多行字符串。`topics` 是唯一必须为列表的字段。

## 新增

```bash
python3 scripts/new_entry.py --shelf 阅读笔记 --slug 我的笔记 \
  --title "我的笔记" --summary "一句话说明" --topics "方法,表达"
python3 scripts/new_entry.py --shelf 实用指南 --group 摄影 --slug 我的拍摄笔记 \
  --title "我的拍摄笔记" --summary "一句话说明" --topics "摄影,教程"
```

随后编辑该目录的 `meta.yml` 与 `README.md`。如果放入文件名为 `page` 的现成内容页，构建器会保留它；否则会根据 `README.md` 生成同名阅读页。`--page` 可指定有信息量的文件名，默认 `<slug>.html`。

## 更新已有条目

1. 在源项目修改并导出清洁发布包；
2. 替换条目内 `page` 指定的内容页 / `files/` 与 `README.md`；
3. 更新 `meta.yml` 的 `version`、`updated`；
4. 运行：

   ```bash
   python3 -m pip install -r requirements.txt
   python3 scripts/build_catalog.py
   python3 scripts/check_site.py
   ```

5. 提交并推送 `main`，确认 [线上站点](https://hynux.github.io/open-life-tips/) 已更新。

## 常见错误

- 不要把长手册拆成独立仓库或独立 Pages；
- 不要复制本机绝对目录、用户目录、挂载卷、设备名或本地文件 URL；一律使用仓库内相对路径或通用占位符；
- 不要把原始字幕、视频、凭据或未核验外链放进仓库；
- 不要直接手改自动生成的根 `README.md`、`open-life-tips.html` 或栏目 `README.md`；
- 不要用 `index`、`main`、`page` 等无信息量名称命名内容页、脚本或资源；
- 不再为旧路径保留跳转页；目录或 URL 变更后，以首页生成的链接为准并同步更新引用。

## 许可

本仓库原创内容采用 **MIT + NO CLAUDE License（MITNC-1.0）**，SPDX 标识：`LicenseRef-MITNC-1.0`；完整条款见 [LICENSE](./LICENSE)。该许可为 source-available，并非 OSI 认证的开源许可。

第三方报告、视频、文章、商标、链接和引文归各自权利人，不在本许可范围内；引用时请保持简短并注明出处。
