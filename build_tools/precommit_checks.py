# -*- coding: utf-8 -*-
"""离线可用的 pre-commit 本地钩子集合（标准库实现，不联网、不装依赖）。

背景：pre-commit 官方钩子仓库（https://github.com/pre-commit/pre-commit-hooks）
需要 pre-commit 在首次运行时联网 clone，本项目的开发机/CI 可能完全离线。
所以 `.pre-commit-config.yaml` 里全部用 `repo: local` + `language: system`，
由本文件实现等价的几个通用检查：

    python build_tools/precommit_checks.py trailing-whitespace   <files...>
    python build_tools/precommit_checks.py end-of-file-fixer     <files...>
    python build_tools/precommit_checks.py check-yaml            <files...>
    python build_tools/precommit_checks.py check-merge-conflict  <files...>
    python build_tools/precommit_checks.py check-added-large-files --maxkb 2048 <files...>

返回码与 pre-commit 官方钩子保持一致：
  0 = 通过；1 = 有问题（能自动修的已经就地修好，需要重新 `git add`）。
"""
import argparse
import os
import re
import sys

if hasattr(sys.stdout, "reconfigure"):
    # 输出统一走 UTF-8：pre-commit 按 UTF-8 解码钩子输出，Windows 默认代码页会让中文路径乱码。
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# 中日韩文字 / 全角标点：Markdown、纯文本里的中文段落允许保留行尾空白
# （两空格在 Markdown 里表示硬换行，中文排版工具也常留行尾空格）。
CJK_RE = re.compile("[\u3000-\u303f\u4e00-\u9fff\uff00-\uffef]")
CONFLICT_RE = re.compile(r"^(<{7}|={7}|>{7})(\s|$)")
TEXT_EXT_ALLOW_TRAILING = {".md", ".mdx", ".txt"}


def read_text(path):
    """按 UTF-8 读取，保留原始换行符；二进制/非 UTF-8 文件返回 None。"""
    try:
        with open(path, "r", encoding="utf-8", newline="") as f:
            return f.read()
    except (UnicodeDecodeError, OSError):
        return None


def write_text(path, text):
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)


def iter_paths(paths):
    for path in paths:
        if os.path.isfile(path):
            yield path


def check_trailing_whitespace(paths):
    """删掉行尾空格/制表符；.md/.txt 里的中文行原样保留。"""
    changed = []
    for path in iter_paths(paths):
        text = read_text(path)
        if text is None:
            continue
        allow_cjk = os.path.splitext(path)[1].lower() in TEXT_EXT_ALLOW_TRAILING
        out = []
        dirty = False
        for line in text.split("\n"):
            body, cr = (line[:-1], "\r") if line.endswith("\r") else (line, "")
            if not (allow_cjk and CJK_RE.search(body)):
                stripped = body.rstrip(" \t")
                if stripped != body:
                    dirty = True
                    body = stripped
            out.append(body + cr)
        if dirty:
            write_text(path, "\n".join(out))
            changed.append(path)
    if changed:
        print("[trailing-whitespace] 已清理行尾空白（请重新 git add）：")
        for path in changed:
            print("  " + path)
        return 1
    return 0


def fix_end_of_file(paths):
    """保证文件以恰好一个换行结尾（保留已有的 CRLF 风格）。"""
    changed = []
    for path in iter_paths(paths):
        text = read_text(path)
        if text is None or not text:
            continue
        eol = "\r\n" if "\r\n" in text else "\n"
        fixed = text.rstrip("\r\n") + eol
        if fixed != text:
            write_text(path, fixed)
            changed.append(path)
    if changed:
        print("[end-of-file-fixer] 已修复文件结尾换行（请重新 git add）：")
        for path in changed:
            print("  " + path)
        return 1
    return 0


def _light_yaml_check(path, text):
    """PyYAML 缺失时的兜底：只查缩进制表符、明显未闭合的引号、同级重复键。

    注意：YAML 里序列项（`- `）会开启一个新的映射，所以同一缩进的 `name:`/`entry:`
    在不同列表项之间重复是合法的——遇到新的 `- ` 项时要清掉更深缩进的已见键集合。
    """
    problems = []
    seen_at_indent = {}
    for lineno, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        indent = len(line) - len(line.lstrip(" "))
        if line[indent:indent + 1] == "\t" or "\t" in line[:indent]:
            problems.append("%s:%d 缩进里出现制表符（YAML 只允许空格）" % (path, lineno))
        body = line[indent:]
        if body.startswith("- ") or body.strip() == "-":
            # 新列表项：上一项的键（缩进更深）都属于旧的映射，作废
            for key in [k for k in seen_at_indent if k > indent]:
                del seen_at_indent[key]
            rest = body[1:].lstrip()
            indent += len(body) - len(rest)
            body = rest
            if not body:
                continue
        m = re.match(r"^([\w.\-/]+):\s*(.*)$", body)
        if m:
            key, value = m.group(1), m.group(2).rstrip()
            if value and value.count('"') % 2:
                problems.append("%s:%d 双引号未闭合" % (path, lineno))
            if value and value.count("'") % 2:
                problems.append("%s:%d 单引号未闭合" % (path, lineno))
            bucket = seen_at_indent.setdefault(indent, set())
            if key in bucket:
                problems.append("%s:%d 同一层级重复的键 %r" % (path, lineno, key))
            bucket.add(key)
        for key in [k for k in seen_at_indent if k > indent]:
            del seen_at_indent[key]
    return problems


def check_yaml(paths):
    try:
        import yaml  # noqa: F401  （可选依赖，仅在装了 PyYAML 时做严格校验）
    except ImportError:
        yaml = None
    problems = []
    for path in iter_paths(paths):
        text = read_text(path)
        if text is None:
            continue
        if yaml is not None:
            try:
                yaml.safe_load(text)
            except Exception as exc:  # PyYAML 的异常类型随版本变化，统一捕获
                problems.append("%s: %s" % (path, exc))
        else:
            problems.extend(_light_yaml_check(path, text))
    if problems:
        print("[check-yaml] 发现问题：")
        for item in problems:
            print("  " + item)
        return 1
    if yaml is None:
        print("[check-yaml] 提示：未安装 PyYAML，已改用轻量结构检查"
              "（pip install pyyaml 可获得严格校验）")
    return 0


def check_merge_conflict(paths):
    hits = []
    for path in iter_paths(paths):
        text = read_text(path)
        if text is None:
            continue
        for lineno, line in enumerate(text.splitlines(), 1):
            if CONFLICT_RE.match(line):
                hits.append("%s:%d %s" % (path, lineno, line[:40]))
    if hits:
        print("[check-merge-conflict] 发现未解决的冲突标记：")
        for hit in hits:
            print("  " + hit)
        return 1
    return 0


def check_added_large_files(paths, maxkb):
    limit = maxkb * 1024
    hits = []
    for path in iter_paths(paths):
        size = os.path.getsize(path)
        if size > limit:
            hits.append("%s（%.1f MB）" % (path, size / 1024.0 / 1024.0))
    if hits:
        print("[check-added-large-files] 超过 %d KB，请改用发布产物或加钩子排除：" % maxkb)
        for hit in hits:
            print("  " + hit)
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="pre-commit 本地钩子（离线可用，等价于 pre-commit-hooks 的常用检查）")
    sub = parser.add_subparsers(dest="command", required=True)

    for name, help_text in (
        ("trailing-whitespace", "删除行尾空白（.md/.txt 的中文行保留）"),
        ("end-of-file-fixer", "保证文件以单个换行结尾"),
        ("check-yaml", "校验 YAML 语法"),
        ("check-merge-conflict", "检查未解决的 git 冲突标记"),
        ("check-added-large-files", "检查超大文件"),
    ):
        child = sub.add_parser(name, help=help_text)
        if name == "check-added-large-files":
            child.add_argument("--maxkb", type=int, default=2048)
        child.add_argument("files", nargs="*")

    args = parser.parse_args(argv)
    if args.command == "trailing-whitespace":
        return check_trailing_whitespace(args.files)
    if args.command == "end-of-file-fixer":
        return fix_end_of_file(args.files)
    if args.command == "check-yaml":
        return check_yaml(args.files)
    if args.command == "check-merge-conflict":
        return check_merge_conflict(args.files)
    return check_added_large_files(args.files, args.maxkb)


if __name__ == "__main__":
    sys.exit(main())
