# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 github-xiaoli · 本仓库由 github-NUOSTARPLAN 接替维护
# SPDX-License-Identifier: MIT
# 本程序以 MIT 许可证发布，详见同目录 LICENSE 与 NOTICE。
"""
文件传输：浏览电脑全部文件、新建文件夹、移动/复制、重命名、删除、
拖拽或选择文件上传、下载电脑文件。
"""
import os
import shutil
import stat
import string
import time

from flask import Blueprint, jsonify, request, send_file

from auth import check_access

fs_bp = Blueprint("fs", __name__)

# 禁止操作的关键系统目录（防止误删系统）
_BLOCK_NAMES = {"windows", "program files", "program files (x86)",
                "programdata", "system volume information", "$recycle.bin",
                "recovery", "boot"}

# 本程序自己的数据目录：里面有 auth.json（设备密钥）、config.json（令牌签名密钥
# auth_secret）、ssl.key（HTTPS 私钥）、app.db（账号与会话）。这些一旦能通过
# 文件传输下载，等于把整台电脑的控制权交出去，所以整目录禁止读写。
_APP_DIR = os.path.dirname(os.path.abspath(__file__))
_DATA_DIR = os.path.normcase(os.path.join(os.path.dirname(_APP_DIR), "data"))


def _path_text(p):
    """只接受真实的字符串/PathLike 路径，拒绝空串、NUL 与复合对象。"""
    if p is None:
        return ""
    if isinstance(p, os.PathLike):
        try:
            p = os.fspath(p)
        except Exception:
            return ""
    if not isinstance(p, str):
        return ""
    if "\x00" in p or not p.strip():
        return ""
    return p


def _norm(p):
    """仅做词法规范化；安全判断还必须结合 _resolve() 的真实路径。"""
    raw = _path_text(p)
    if not raw:
        return ""
    try:
        return os.path.normpath(os.path.abspath(raw))
    except Exception:
        return ""


def _strip_extended_prefix(p):
    """把 Windows 的 \\\\?\\ / \\\\.\\ / \\\\?\\Global\\ / UNC 前缀还原成普通路径。

    ntpath.realpath 在悬空 junction、设备路径或卷路径上可能返回扩展前缀，
    不还原的话与 data 根目录比较时会被绕过或误判。
    """
    if os.name != "nt" or not p:
        return p
    try:
        while True:
            low = p.lower()
            if low.startswith("\\\\?\\global\\"):
                p = p[len("\\\\?\\Global\\"):]
            elif low.startswith("\\\\.\\global\\"):
                p = p[len("\\\\.\\Global\\"):]
            elif low.startswith("\\\\?\\unc\\") or low.startswith("\\\\.\\unc\\"):
                p = "\\\\" + p[8:]
            elif low.startswith("\\\\?\\"):
                p = p[4:]
            elif (low.startswith("\\\\.\\") and len(p) >= 7
                  and p[4:5].isalpha() and p[5:7] == ":\\"):
                p = p[4:]
            else:
                break
    except Exception:
        return p
    return p


def _resolve(p):
    """返回真实规范路径：展开符号链接、NTFS junction、8.3 短名与悬空链接目标。

    对尚不存在的尾部（例如 upload 的目标文件），先解析最近存在的父目录，
    再把剩余路径段拼回去并 normpath，避免经由已存在的链接父目录写到外部。
    """
    raw = _path_text(p)
    if not raw:
        return ""
    try:
        # 直接对原始输入调用 realpath：在 POSIX 上能按“先展开链接、再处理 ..”
        # 的真实顺序解析，也支持不存在尾部。
        rp = _strip_extended_prefix(os.path.realpath(raw))
        rp = os.path.normpath(rp)
        if not rp:
            return ""
        if not os.path.exists(rp):
            # 兜底：某些旧实现不会展开不存在尾部，显式从最近存在祖先拼回。
            # 注意用 lexists，悬空链接本身也算“存在”，其目标由 realpath 解析。
            cur = rp
            tail = []
            while cur and not os.path.lexists(cur):
                parent = os.path.dirname(cur)
                if not parent or parent == cur:
                    break
                tail.append(os.path.basename(cur))
                cur = parent
            if tail and cur and os.path.lexists(cur):
                base = _strip_extended_prefix(os.path.realpath(cur))
                base = os.path.normpath(base)
                for part in reversed(tail):
                    base = os.path.join(base, part)
                rp = os.path.normpath(base)
        return rp
    except Exception:
        return ""


def _within(path, root):
    """path 是否等于 root 或位于 root 之内（Windows 不区分大小写）。"""
    if not path or not root:
        return False
    try:
        p = os.path.normcase(os.path.normpath(path))
        r = os.path.normcase(os.path.normpath(root))
        if p == r:
            return True
        if not r.endswith(os.sep):
            r += os.sep
        return p.startswith(r)
    except Exception:
        return False


def _is_drive_root(p):
    try:
        drive, rest = os.path.splitdrive(p)
        if len(drive) != 2 or drive[1] != ":":
            return False
        rest = rest.replace("/", "\\")
        return rest in ("", "\\")
    except Exception:
        return False


def _secret_roots():
    roots = []
    for value in (_resolve(_DATA_DIR), _norm(_DATA_DIR)):
        if value and value not in roots:
            roots.append(value)
    return roots


def _is_secret(p):
    """按真实路径判断是否是本程序数据目录（及其任何子项）。"""
    candidates = []
    n = _norm(p)
    if n:
        candidates.append(n)
    r = _resolve(p)
    if r and r not in candidates:
        candidates.append(r)
    roots = _secret_roots()
    if not roots or not candidates:
        return False
    for cand in candidates:
        for root in roots:
            if _within(cand, root):
                return True
    return False


def _path_parts(p):
    """按层级拆路径（小写），用于逐级比对黑名单，而不是只比最后一段。"""
    try:
        _drive, rest = os.path.splitdrive(p)
        rest = str(rest).replace("/", os.sep)
        return [x.lower() for x in rest.split(os.sep) if x]
    except Exception:
        return []


def _is_blocked(p):
    """词法路径与真实路径都必须通过盘符根、系统目录名和 data 目录检查。"""
    n = _norm(p)
    if not n:
        return True
    r = _resolve(p)
    if not r:
        return True
    blocked = {str(x).lower() for x in _BLOCK_NAMES}
    for cand in (n, r):
        if _is_drive_root(cand):
            return True
        if any(part in blocked for part in _path_parts(cand)):
            return True
    return _is_secret(p)


def _safe_name(name):
    if not isinstance(name, str):
        name = ""
    name = os.path.basename(name)
    for ch in '\\\\/:*?"<>|':
        name = name.replace(ch, "_")
    return name.strip() or "未命名"


def _is_junction_path(path):
    isjunction = getattr(os.path, "isjunction", None)
    try:
        if isjunction is not None:
            return bool(isjunction(path))
        if os.name == "nt":
            st = os.lstat(path)
            return getattr(st, "st_reparse_tag", 0) in (0xA0000003, 0xA000000C)
    except Exception:
        return False
    return False


def _is_link_entry(path):
    """是否是符号链接或 NTFS junction（含悬空链接）。"""
    try:
        if os.path.islink(path):
            return True
    except Exception:
        pass
    return _is_junction_path(path)


def _secret_file_identities():
    """返回 _DATA_DIR 内普通文件的 (st_dev, st_ino) 集合；扫描失败返回 None。

    硬链接没有独立的目标路径，realpath 看不出它和 data 里某个文件是同一份数据。
    只在候选文件 st_nlink > 1 时才做该扫描，正常文件无额外开销。
    """
    root = _resolve(_DATA_DIR)
    if not root:
        return set()
    ids = set()
    if not os.path.isdir(root):
        return ids
    stack = [root]
    failed = False
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    p = entry.path
                    try:
                        if _is_link_entry(p):
                            continue
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(p)
                        elif entry.is_file(follow_symlinks=False):
                            # Windows 上 DirEntry.stat(follow_symlinks=False) 来自
                            # 目录项缓存，st_dev/st_ino/st_nlink 可能全是 0；此处已
                            # 排除链接，用 os.stat(p) 才能拿到真实的文件 ID。
                            st = os.stat(p)
                            if stat.S_ISREG(st.st_mode):
                                ids.add((st.st_dev, st.st_ino))
                    except OSError:
                        failed = True
        except OSError:
            failed = True
    return None if failed else ids


def _is_hardlink_to_secret(path, st=None):
    """候选普通文件是否与 data 目录内文件共享同一 inode（硬链接别名）。"""
    try:
        if st is None:
            st = os.stat(path)
    except Exception:
        return False
    try:
        if not stat.S_ISREG(st.st_mode) or getattr(st, "st_nlink", 1) <= 1:
            return False
        ids = _secret_file_identities()
        if ids is None:
            return True  # 无法确认时保守拒绝
        return (st.st_dev, st.st_ino) in ids
    except Exception:
        return True


def _tree_has_unsafe_entries(root):
    """目录树中是否有符号链接/junction 或指向 data 的硬链接。

    copytree 即使传 symlinks=True 在 Windows 上仍会跟随 junction 复制出
    secret 内容，跨卷 move 也会走 copy；因此在复制/移动/删除整个目录前
    先检查，发现链接就整次拒绝，避免读到或写到树外。
    """
    secret_ids = None
    loaded = False
    stack = [root]
    while stack:
        cur = stack.pop()
        try:
            with os.scandir(cur) as entries:
                for entry in entries:
                    p = entry.path
                    try:
                        if _is_link_entry(p):
                            return True
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(p)
                            continue
                        # 同上：已排除链接，用 os.stat(p) 获取真实的 nlink/inode
                        st = os.stat(p)
                        if stat.S_ISREG(st.st_mode) and getattr(st, "st_nlink", 1) > 1:
                            if not loaded:
                                secret_ids = _secret_file_identities()
                                loaded = True
                            if secret_ids is None:
                                return True
                            if (st.st_dev, st.st_ino) in secret_ids:
                                return True
                    except OSError:
                        return True
        except OSError:
            return True
    return False


def _safe_new_child(parent, child):
    """校验尚未存在的写入目标：必须仍是合法父目录的直接子项，且不在禁区。"""
    if os.path.lexists(child):
        # 包含悬空链接：绝不把已存在的目录项当成可新建目标
        return False
    parent_real = _resolve(parent)
    child_real = _resolve(child)
    if not parent_real or not child_real:
        return False
    try:
        if os.path.normcase(os.path.dirname(child_real)) != os.path.normcase(parent_real):
            return False
    except Exception:
        return False
    if _is_blocked(child_real):
        return False
    if _is_hardlink_to_secret(child_real):
        return False
    return True


def _unique_dest(dest_dir, name):
    base, ext = os.path.splitext(name)
    cand = os.path.join(dest_dir, name)
    i = 1
    # 用 lexists：悬空的符号链接/junction 也占位，不能被当成“可写入的新名字”
    while os.path.lexists(cand):
        cand = os.path.join(dest_dir, "%s - 副本(%d)%s" % (base, i, ext))
        i += 1
    return cand


def _drives():
    drives = []
    for d in string.ascii_uppercase:
        p = d + ":\\"
        if os.path.exists(p):
            drives.append({"path": p, "name": d + ":"})
    return drives


@fs_bp.route("/api/fs/drives")
def api_fs_drives():
    err = check_access()
    if err:
        return err
    return jsonify({"ok": True, "drives": _drives()})


@fs_bp.route("/api/fs/list")
def api_fs_list():
    err = check_access()
    if err:
        return err
    path = _norm(request.args.get("path", ""))
    if not path or not os.path.isdir(path):
        return jsonify({"ok": False, "error": "路径不存在"}), 400
    # 读取类接口保持原语义：只禁止本程序 data 目录，允许浏览其他目录
    if _is_secret(path):
        return jsonify({"ok": False, "error": "该目录不允许访问"}), 403
    parent = os.path.dirname(path)
    if parent == path:
        parent = ""
    items = []
    secret_ids = None
    secret_loaded = False
    try:
        for name in os.listdir(path):
            full = os.path.join(path, name)
            try:
                # 任何解析后落入 data 的目录项（不论它自身是普通目录、链接别名还是
                # 硬链接别名）都不列出；不能只过滤“本身是链接”的条目。
                if _is_secret(full):
                    continue
                st = os.stat(full)
                if stat.S_ISREG(st.st_mode) and getattr(st, "st_nlink", 1) > 1:
                    if not secret_loaded:
                        secret_ids = _secret_file_identities()
                        secret_loaded = True
                    if secret_ids is None or (st.st_dev, st.st_ino) in secret_ids:
                        continue
                is_dir = os.path.isdir(full)
                items.append({
                    "name": name,
                    "path": full,
                    "is_dir": is_dir,
                    "size": 0 if is_dir else st.st_size,
                    "mtime": time.strftime("%Y-%m-%d %H:%M:%S",
                                           time.localtime(st.st_mtime)),
                })
            except Exception:
                items.append({"name": name, "path": full,
                              "is_dir": os.path.isdir(full), "size": 0,
                              "mtime": ""})
    except Exception:
        return jsonify({"ok": False, "error": "无法读取目录"}), 400
    items.sort(key=lambda x: (not x["is_dir"], x["name"].lower()))
    return jsonify({"ok": True, "path": path, "parent": parent, "items": items})


@fs_bp.route("/api/fs/mkdir", methods=["POST"])
def api_fs_mkdir():
    err = check_access()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    path = _norm(data.get("path", ""))
    name = _safe_name(data.get("name", ""))
    if not path or not os.path.isdir(path):
        return jsonify({"ok": False, "error": "目录不存在"}), 400
    if _is_blocked(path):
        return jsonify({"ok": False, "error": "该目录不允许新建"}), 403
    new_path = os.path.join(path, name)
    if os.path.lexists(new_path):
        return jsonify({"ok": False, "error": "已存在同名项目"}), 400
    if not _safe_new_child(path, new_path):
        return jsonify({"ok": False, "error": "该目录不允许新建"}), 403
    try:
        os.makedirs(new_path)
        return jsonify({"ok": True})
    except Exception:
        return jsonify({"ok": False, "error": "创建失败"}), 400


@fs_bp.route("/api/fs/rename", methods=["POST"])
def api_fs_rename():
    err = check_access()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    path = _norm(data.get("path", ""))
    new_name = _safe_name(data.get("new_name", ""))
    if not path or not os.path.exists(path):
        return jsonify({"ok": False, "error": "路径不存在"}), 400
    if _is_blocked(path) or _is_hardlink_to_secret(path):
        return jsonify({"ok": False, "error": "系统目录不允许重命名"}), 400
    parent = os.path.dirname(path)
    dst = os.path.join(parent, new_name)
    if os.path.lexists(dst):
        return jsonify({"ok": False, "error": "已存在同名项目"}), 400
    if not _safe_new_child(parent, dst):
        return jsonify({"ok": False, "error": "系统目录不允许重命名"}), 403
    try:
        os.rename(path, dst)
        return jsonify({"ok": True})
    except Exception:
        return jsonify({"ok": False, "error": "重命名失败"}), 400


@fs_bp.route("/api/fs/copy", methods=["POST"])
def api_fs_copy():
    return _copy_move(False)


@fs_bp.route("/api/fs/move", methods=["POST"])
def api_fs_move():
    return _copy_move(True)


def _copy_move(is_move):
    err = check_access()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    src = _norm(data.get("path", ""))
    dest_dir = _norm(data.get("dest_dir", ""))
    if not src or not os.path.exists(src):
        return jsonify({"ok": False, "error": "源路径不存在"}), 400
    if not dest_dir or not os.path.isdir(dest_dir):
        return jsonify({"ok": False, "error": "目标目录不存在"}), 400
    if _is_blocked(dest_dir):
        return jsonify({"ok": False, "error": "目标目录不允许写入"}), 403
    if _is_blocked(src) or _is_hardlink_to_secret(src):
        return jsonify({"ok": False, "error": "系统目录不允许操作"}), 400
    if os.path.isdir(src) and _tree_has_unsafe_entries(src):
        return jsonify({"ok": False, "error": "源目录包含链接，不允许操作"}), 400
    dst = _unique_dest(dest_dir, os.path.basename(src))
    if not _safe_new_child(dest_dir, dst):
        return jsonify({"ok": False, "error": "目标目录不允许写入"}), 403
    try:
        if is_move:
            shutil.move(src, dst)
        else:
            if os.path.isdir(src):
                shutil.copytree(src, dst)
            else:
                shutil.copy2(src, dst)
        return jsonify({"ok": True, "dest": dst})
    except Exception:
        return jsonify({"ok": False, "error": "操作失败"}), 400


@fs_bp.route("/api/fs/delete", methods=["POST"])
def api_fs_delete():
    err = check_access()
    if err:
        return err
    data = request.get_json(silent=True) or {}
    paths = data.get("paths") or []
    if isinstance(paths, str):
        paths = [paths]
    if not isinstance(paths, (list, tuple)):
        paths = []
    deleted = 0
    skipped = []
    for p in paths:
        p = _norm(p)
        if not p or not os.path.exists(p):
            skipped.append(p)
            continue
        if _is_blocked(p) or _is_hardlink_to_secret(p):
            skipped.append(p)
            continue
        try:
            if os.path.isdir(p):
                if _tree_has_unsafe_entries(p):
                    skipped.append(p)
                    continue
                shutil.rmtree(p)
            else:
                os.remove(p)
            deleted += 1
        except Exception:
            skipped.append(p)
    return jsonify({"ok": True, "deleted": deleted, "skipped": len(skipped)})


@fs_bp.route("/api/fs/download", methods=["GET", "POST"])
def api_fs_download():
    # 允许 POST 表单携带 token：部分浏览器对脚本点击的 <a download> 不放行，
    # 用真实表单提交能稳定触发下载（且是流式，不吃内存）。
    # 统一走 check_access：本机直连放行 / 会话放行 / 旧令牌放行，其余 401。
    err = check_access()
    if err:
        return err
    raw_path = request.form.get("path") or request.args.get("path", "")
    path = _norm(raw_path)
    if not path or not os.path.isfile(path):
        return jsonify({"ok": False, "error": "文件不存在"}), 400
    # 下载同样保持原语义：只禁止 data 目录（含硬链接别名）
    if _is_secret(path) or _is_hardlink_to_secret(path):
        return jsonify({"ok": False, "error": "该目录不允许下载"}), 403
    try:
        return send_file(path, as_attachment=True,
                         download_name=os.path.basename(path),
                         conditional=True)
    except Exception:
        return jsonify({"ok": False, "error": "下载失败"}), 400


@fs_bp.route("/api/fs/upload", methods=["POST"])
def api_fs_upload():
    err = check_access()
    if err:
        return err
    dest_dir = _norm(request.form.get("path", ""))
    if not dest_dir or not os.path.isdir(dest_dir):
        return jsonify({"ok": False, "error": "目标目录不存在"}), 400
    if _is_blocked(dest_dir):
        return jsonify({"ok": False, "error": "目标目录不允许上传"}), 403
    files = request.files.getlist("files")
    if not files and "file" in request.files:
        files = [request.files["file"]]
    if not files:
        return jsonify({"ok": False, "error": "未收到文件"}), 400
    saved = 0
    failed = 0
    for f in files:
        name = _safe_name(f.filename)
        if not name:
            failed += 1
            continue
        ok = False
        for _attempt in range(8):
            fd = None
            dst = ""
            try:
                dst = _unique_dest(dest_dir, name)
                if not _safe_new_child(dest_dir, dst):
                    break
                flags = (os.O_WRONLY | os.O_CREAT | os.O_EXCL
                         | getattr(os, "O_BINARY", 0))
                fd = os.open(dst, flags, 0o666)
            except FileExistsError:
                continue
            except Exception:
                break
            try:
                # 用 O_CREAT|O_EXCL 独占创建：即使校验后被塞入悬空链接，
                # 也不会跟随链接写到目录外（失败后可重试下一个副本名）。
                with os.fdopen(fd, "wb") as fh:
                    fd = None
                    f.save(fh)
                ok = True
            except Exception:
                if fd is not None:
                    try:
                        os.close(fd)
                    except Exception:
                        pass
                try:
                    os.remove(dst)
                except Exception:
                    pass
            break
        if ok:
            saved += 1
        else:
            failed += 1
    return jsonify({"ok": True, "saved": saved, "failed": failed})
