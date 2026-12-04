# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 xiaoli
# SPDX-License-Identifier: GPL-3.0-or-later
"""生成 2.0.0/plugins/trusted.json（内置插件可信清单）。

用法（在仓库任意位置执行都行）：

    python build_tools/gen_plugin_trusted.py            # 写入 trusted.json
    python build_tools/gen_plugin_trusted.py --check    # 只比对，不一致退出码 1
    python build_tools/gen_plugin_trusted.py --out X    # 写到别的路径

扫描 `2.0.0/plugins/<id>/plugin.json`，按固定算法（plugin_system._tree_sha256，
见那里注释）算目录树哈希，输出：

    {"<id>": {"version": "1.0.0", "tree_sha256": "…"}, ...}

目录树哈希**必须**和运行时用同一份实现，所以这里直接 import plugin_system
取 `_tree_sha256`，不重复写一套（两边算法不一致会让自检永远失败）。

注意：
  * 主题插件（type=theme）也在 plugins/ 下，一起算进来，方便以后扩展；
  * 清单里没有 id 的老主题用目录名当 id；
  * 改动内置插件文件后要重新跑一次本脚本，否则 /api/plugins/integrity
    会报"目录树哈希不一致"——这是预期行为（文件确实变了）。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
APP_DIR = os.path.join(ROOT, "2.0.0")
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import plugin_system as ps  # noqa: E402


def collect(plugins_dir):
    """扫 plugins/*/plugin.json，返回 {id: {version, tree_sha256}}。"""
    out = {}
    if not os.path.isdir(plugins_dir):
        return out
    for name in sorted(os.listdir(plugins_dir)):
        folder = os.path.join(plugins_dir, name)
        if not os.path.isdir(folder):
            continue
        manifest_path = os.path.join(folder, "plugin.json")
        if not os.path.isfile(manifest_path):
            continue
        try:
            with open(manifest_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
        except Exception as exc:
            print("跳过 %s：plugin.json 读不了（%s）" % (name, exc))
            continue
        if not isinstance(raw, dict):
            print("跳过 %s：plugin.json 不是对象" % name)
            continue
        pid = str(raw.get("id") or name).strip()
        if not ps._ID_RE.match(pid):
            print("跳过 %s：id 不合法（%r）" % (name, pid))
            continue
        out[pid] = {
            "version": str(raw.get("version") or "1.0.0"),
            "tree_sha256": ps._tree_sha256(folder),
        }
    return out


def main():
    parser = argparse.ArgumentParser(description="生成内置插件可信清单 trusted.json")
    parser.add_argument("--plugins", default=os.path.join(APP_DIR, "plugins"),
                        help="插件根目录（默认 2.0.0/plugins）")
    parser.add_argument("--out", default=os.path.join(APP_DIR, "plugins", "trusted.json"),
                        help="输出文件（默认 2.0.0/plugins/trusted.json）")
    parser.add_argument("--check", action="store_true",
                        help="只比对现有文件，不一致时返回退出码 1")
    args = parser.parse_args()

    data = collect(os.path.abspath(args.plugins))
    text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    out_path = os.path.abspath(args.out)

    if args.check:
        try:
            with open(out_path, "r", encoding="utf-8") as f:
                current = json.load(f)
        except Exception:
            current = None
        if current != data:
            print("trusted.json 已过期：%s（重新运行本脚本即可）" % out_path)
            return 1
        print("trusted.json 是最新的（%d 个插件）" % len(data))
        return 0

    tmp = out_path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    os.replace(tmp, out_path)
    print("已写入 %s（%d 个插件）" % (out_path, len(data)))
    for pid in sorted(data):
        print("  %-20s v%-8s %s" % (pid, data[pid]["version"],
                                    data[pid]["tree_sha256"][:16]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
