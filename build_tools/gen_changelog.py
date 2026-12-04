# -*- coding: utf-8 -*-
"""从 git 历史生成中文 CHANGELOG.md（按 Conventional Commits 前缀分组）。

用法（在仓库根目录，或任意目录调用）：

    python build_tools/gen_changelog.py                      # 全量历史 → CHANGELOG.md
    python build_tools/gen_changelog.py --since v2.0.5       # 只统计 v2.0.5 之后的提交
    python build_tools/gen_changelog.py --since 2026-11-01   # 也接受日期
    python build_tools/gen_changelog.py --out docs/CHANGELOG.md

行为：
  * 读取 `git log --pretty=format:'%h|%ad|%s' --date=short`；
  * 按 feat/fix/perf/refactor/docs/test/chore 前缀分组，无法识别的归入「其它」；
  * 目标文件已存在时**不覆盖**旧内容：新内容插到第一个 `<!-- changelog:auto -->`
    标记之后；没有该标记时插在文件开头的标题（`# ...`）下面；
  * 重复运行是安全的：文件里已经出现过的提交哈希会被跳过，不会重复插入。
  * 目标文件不存在时，生成「更新日志」标题 + 自动生成标记 + 分组的完整文件。

分组标题以外的改动（手写的版本说明等）不会被删除，只是会被挤到新内容下方。
"""
import argparse
import os
import re
import subprocess
import sys

if hasattr(sys.stdout, "reconfigure"):
    # 输出统一走 UTF-8，避免 Windows 控制台/管道默认代码页把中文打成乱码或直接抛异常。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_OUT = "CHANGELOG.md"
MARKER = "<!-- changelog:auto -->"
TITLE = "# 更新日志"

# 分组顺序即渲染顺序；键是前缀别名（含常见变体），值是中文小节标题。
GROUP_ORDER = [
    ("feat", "新功能"),
    ("fix", "修复"),
    ("perf", "性能"),
    ("refactor", "重构"),
    ("docs", "文档"),
    ("test", "测试"),
    ("chore", "杂项"),
]
ALIASES = {
    "feature": "feat",
    "bugfix": "fix",
    "hotfix": "fix",
    "doc": "docs",
    "tests": "test",
    "build": "chore",
    "ci": "chore",
    "style": "chore",
}
OTHER_TITLE = "其它"

PREFIX_RE = re.compile(
    r"^(?P<type>[A-Za-z]+)(?:\((?P<scope>[^)]*)\))?(?P<breaking>!)?\s*[:：]\s*(?P<rest>.*)$"
)

FOOTER = (
    "\n---\n\n"
    "> 本文件由 `build_tools/gen_changelog.py` 自动生成。"
    "新内容插入在 `changelog:auto` 标记（HTML 注释）之后，标记下方的手写内容会一直保留。\n"
)

# 已写入的提交短哈希（形如 `abc1234`）：用于重复运行时的去重，避免同一条历史反复插入。
HASH_RE = re.compile(r"`([0-9a-f]{7,40})`")


def run_git(args):
    """执行 git 命令，返回标准输出文本（UTF-8）。"""
    proc = subprocess.run(
        ["git"] + args,
        cwd=ROOT,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", "replace").strip()
        raise SystemExit("[错误] git %s 失败：%s" % (" ".join(args), err))
    return proc.stdout.decode("utf-8", "replace")


def resolve_since(value):
    """`--since` 支持 git ref（tag/分支/提交）或日期；ref 会先解析成提交时间。"""
    if not value:
        return None
    try:
        commit = run_git(["rev-parse", "--verify", "--quiet", value + "^{commit}"]).strip()
    except SystemExit:
        commit = ""
    if commit:
        stamp = run_git(["log", "-1", "--format=%cI", commit]).strip()
        print("[信息] --since %s 解析为提交 %s（%s）" % (value, commit[:8], stamp))
        return stamp
    print("[信息] --since %s 按日期原样传给 git log" % value)
    return value


def read_commits(since=None):
    """返回 [(short_hash, date, subject), ...]，顺序与 git log 一致（新→旧）。"""
    args = ["log", "--no-merges", "--pretty=format:%h|%ad|%s", "--date=short"]
    if since:
        args.append("--since=" + since)
    raw = run_git(args)
    commits = []
    for line in raw.splitlines():
        parts = line.split("|", 2)
        if len(parts) != 3:
            continue
        commits.append((parts[0].strip(), parts[1].strip(), parts[2].strip()))
    return commits


def classify(subject):
    """把一条提交标题归类到 (group_key, 展示文本)。"""
    match = PREFIX_RE.match(subject)
    if not match:
        return "other", subject
    kind = match.group("type").lower()
    kind = ALIASES.get(kind, kind)
    known = {key for key, _ in GROUP_ORDER}
    if kind not in known:
        return "other", subject
    text = match.group("rest").strip() or subject
    scope = match.group("scope")
    if scope:
        text = "**%s**: %s" % (scope, text)
    if match.group("breaking"):
        text = "【破坏性变更】" + text
    return kind, text


def render(commits):
    """渲染分组后的 Markdown 正文（不含标题）。"""
    buckets = {key: [] for key, _ in GROUP_ORDER}
    buckets["other"] = []
    for short_hash, date, subject in commits:
        kind, text = classify(subject)
        buckets.setdefault(kind, []).append((short_hash, date, text))

    blocks = []
    ordered = list(GROUP_ORDER) + [("other", OTHER_TITLE)]
    for key, title in ordered:
        items = buckets.get(key) or []
        if not items:
            continue
        lines = ["## %s（%d）" % (title, len(items)), ""]
        for short_hash, date, text in items:
            lines.append("- %s（`%s`，%s）" % (text, short_hash, date))
        blocks.append("\n".join(lines))
    if not blocks:
        return ""
    return "\n\n".join(blocks) + "\n"


def merge_into_existing(existing, body):
    """把新正文插入已有文件：优先标记之后，其次标题之下，最后退化为最前面。"""
    body = body.rstrip() + "\n"
    if MARKER in existing:
        head, _, tail = existing.partition(MARKER)
        tail = tail.lstrip("\n")
        if not tail.strip():
            return head + MARKER + "\n\n" + body
        return head + MARKER + "\n\n" + body + "\n" + tail

    lines = existing.split("\n")
    for index, line in enumerate(lines):
        if line.startswith("# "):
            head = "\n".join(lines[:index + 1])
            rest = "\n".join(lines[index + 1:]).lstrip("\n")
            if not rest.strip():
                return head + "\n\n" + body
            return head + "\n\n" + body + "\n" + rest
    return body + "\n" + existing.lstrip("\n")


def build_document(body, existing=None):
    """返回最终要写入的文本。"""
    if existing is not None:
        return merge_into_existing(existing, body)
    return TITLE + "\n\n" + MARKER + "\n\n" + body + FOOTER


def main(argv=None):
    parser = argparse.ArgumentParser(description="从 git 历史生成中文 CHANGELOG.md")
    parser.add_argument("--since", default=None,
                        help="只统计该 ref/日期之后的提交（如 v2.0.5 或 2026-11-01）")
    parser.add_argument("--out", default=DEFAULT_OUT,
                        help="输出文件，默认 CHANGELOG.md（相对仓库根目录）")
    args = parser.parse_args(argv)

    out_path = args.out
    if not os.path.isabs(out_path):
        out_path = os.path.join(ROOT, out_path)

    since = resolve_since(args.since)
    commits = read_commits(since)
    if not commits:
        print("[提示] 没有取到任何提交（--since 条件过严？），未修改文件。")
        return 0

    body = render(commits)
    existing = None
    if os.path.isfile(out_path):
        with open(out_path, "r", encoding="utf-8", newline="") as f:
            existing = f.read()
        known = set(HASH_RE.findall(existing))
        if known:
            before = len(commits)
            commits = [item for item in commits if item[0] not in known]
            print("[信息] 目标文件里已有 %d 条历史，本次新增 %d 条"
                  % (before - len(commits), len(commits)))
            if not commits:
                print("[提示] 没有新增提交，%s 保持不变。" % out_path)
                return 0
            body = render(commits)

    document = build_document(body, existing)
    os.makedirs(os.path.dirname(out_path) or ".", exist_ok=True)
    with open(out_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(document)

    action = "更新" if existing is not None else "新建"
    print("[完成] %s %s：本次写入 %d 条提交" % (action, out_path, len(commits)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
