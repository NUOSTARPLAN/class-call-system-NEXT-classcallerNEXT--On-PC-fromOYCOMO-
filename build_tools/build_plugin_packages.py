# -*- coding: utf-8 -*-
"""把 `2.0.0/plugins/catalog/<id>/` 里的插件源码打成 zip，并生成插件市场索引。

用法（在项目根目录）：

    python build_tools/build_plugin_packages.py            # 打包 + 生成 catalog.json
    python build_tools/build_plugin_packages.py --check    # 只校验，不写文件

产物：

    2.0.0/plugins/catalog/<id>-<version>.zip   可直接给"插件市场"安装
    2.0.0/plugins/catalog.json                 市场列表（含 sha256 与大小）

约定：
  * 每个 catalog 子目录就是一个完整插件目录（含 plugin.json / main.py …）；
  * zip 内层保留一层 <id>/ 目录，install_package() 能自动识别；
  * __pycache__、*.pyc、隐藏文件不打包；
  * catalog.json 里保留人工维护的字段（tags/order/homepage），脚本只覆盖
    name/version/description/author/icon/permissions/file/sha256/size。
"""
import argparse
import hashlib
import io
import json
import os
import sys
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP_DIR = os.path.join(ROOT, "2.0.0")
CATALOG_DIR = os.path.join(APP_DIR, "plugins", "catalog")
CATALOG_JSON = os.path.join(APP_DIR, "plugins", "catalog.json")

SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}
SKIP_EXT = {".pyc", ".pyo", ".zip", ".log", ".tmp"}


def load_manifest(folder):
    path = os.path.join(folder, "plugin.json")
    with open(path, "r", encoding="utf-8") as f:
        data = json.load(f)
    for key in ("id", "name", "version"):
        if not data.get(key):
            raise SystemExit("[错误] %s 缺少 %s 字段" % (path, key))
    if data.get("type", "feature") != "feature":
        raise SystemExit("[错误] %s 不是功能插件（type=%s）"
                         % (path, data.get("type")))
    return data


def collect_files(folder):
    """列出要打包的文件（相对路径，posix 分隔）。"""
    out = []
    for base, dirs, files in os.walk(folder):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
        for name in sorted(files):
            if name.startswith("."):
                continue
            if os.path.splitext(name)[1].lower() in SKIP_EXT:
                continue
            path = os.path.join(base, name)
            rel = os.path.relpath(path, folder).replace("\\", "/")
            out.append((path, rel))
    return out


def build_zip(pid, version, folder, out_path):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for path, rel in collect_files(folder):
            zf.write(path, "%s/%s" % (pid, rel))
    raw = buf.getvalue()
    tmp = out_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(raw)
    os.replace(tmp, out_path)
    return raw


def existing_catalog():
    try:
        with open(CATALOG_JSON, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        return {"schema": 1, "plugins": []}
    if isinstance(data, list):
        return {"schema": 1, "plugins": data}
    data.setdefault("plugins", [])
    return data


def main(argv=None):
    parser = argparse.ArgumentParser(description="打包插件市场的 zip 并生成索引")
    parser.add_argument("--check", action="store_true", help="只校验，不写文件")
    args = parser.parse_args(argv)

    if not os.path.isdir(CATALOG_DIR):
        print("[错误] 找不到目录：%s" % CATALOG_DIR)
        return 2

    catalog = existing_catalog()
    old = dict((item.get("id"), item) for item in catalog["plugins"])
    entries = []
    for pid in sorted(os.listdir(CATALOG_DIR)):
        folder = os.path.join(CATALOG_DIR, pid)
        if not os.path.isdir(folder) or not os.path.isfile(os.path.join(folder, "plugin.json")):
            continue
        manifest = load_manifest(folder)
        version = str(manifest["version"])
        zip_name = "%s-%s.zip" % (pid, version)
        zip_path = os.path.join(CATALOG_DIR, zip_name)
        if args.check:
            raw = None
            size, digest = 0, ""
            print("[检查] %s v%s：%d 个文件" % (pid, version, len(collect_files(folder))))
        else:
            raw = build_zip(pid, version, folder, zip_path)
            size = len(raw)
            digest = hashlib.sha256(raw).hexdigest()
            print("[打包] %-16s v%-7s %6.1f KB  %s"
                  % (pid, version, size / 1024.0, zip_name))
        keep = old.get(pid) or {}
        entry = {
            "id": pid,
            "name": str(manifest.get("name") or pid),
            "version": version,
            "description": str(manifest.get("description") or "")[:300],
            "author": str(manifest.get("author") or "")[:40],
            "icon": str(manifest.get("icon") or "🧩")[:8],
            "tags": keep.get("tags") or manifest.get("tags") or [],
            "permissions": manifest.get("permissions") or [],
            "file": "plugins/catalog/" + zip_name,
            "sha256": digest,
            "size": size,
            "homepage": str(manifest.get("homepage") or keep.get("homepage") or "")[:200],
        }
        entries.append(entry)

    catalog["plugins"] = entries
    if args.check:
        print("\n共 %d 个市场插件（未写入）" % len(entries))
        return 0
    tmp = CATALOG_JSON + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CATALOG_JSON)
    print("\n已写入 %s（%d 个条目）" % (CATALOG_JSON, len(entries)))
    return 0


if __name__ == "__main__":
    sys.exit(main())