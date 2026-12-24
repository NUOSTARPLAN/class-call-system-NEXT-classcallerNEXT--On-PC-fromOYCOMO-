# -*- coding: utf-8 -*-
# 班级叫号器 (Class Caller)  Copyright (C) 2026 github-xiaoli · 本仓库由 github-NUOSTARPLAN 接替维护
# SPDX-License-Identifier: MIT
# 本程序以 MIT 许可证发布，详见同目录 LICENSE 与 NOTICE。
"""
数据备份 / 恢复模块：
- 每日自动备份：打包 data/ 下除 logs、backups、update 之外的内容
- 手动备份、备份列表、滚动保留最近 3 份
- 恢复：先自动备份一份 pre-restore，再写 restore.pending 标记，
  由主程序下次启动早期调用 apply_pending_restore() 真正覆盖（避免覆盖正在使用的 app.db）
- 导出整包：data/ + version.json，便于迁移到新电脑
"""
import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile

from flask import Blueprint, jsonify, request, send_file

backup_bp = Blueprint("backup", __name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ROOT_DIR = os.path.dirname(BASE_DIR)
DATA_DIR = os.path.join(ROOT_DIR, "data")

BACKUP_KEEP = 3                    # 只保留最近 3 份备份
BACKUP_PREFIX = "backup-"
# 这些顶层目录不进备份：日志可重建，备份自身不能递归，update 是更新临时状态
EXCLUDE_TOP = ("logs", "backups", "update")

_action_lock = threading.RLock()
_sched_lock = threading.Lock()
_sched_stop = threading.Event()
_sched_thread = None


# ---------------------------------------------------------------------------
# 路径与 JSON 小工具
# ---------------------------------------------------------------------------
def _timestamp():
    """备份文件名里的时间戳（测试可替换此函数）。"""
    return time.strftime("%Y%m%d-%H%M%S")


def _now_text():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def _backup_dir():
    path = os.path.join(DATA_DIR, "backups")
    os.makedirs(path, exist_ok=True)
    return path


def _update_dir():
    path = os.path.join(DATA_DIR, "update")
    os.makedirs(path, exist_ok=True)
    return path


def _read_json(path, default=None):
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return default if default is not None else {}


def _write_json(path, data):
    folder = os.path.dirname(path)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def _walk_data():
    """遍历 data/ 下需要备份的文件，返回 (绝对路径, zip 内相对路径)。

    顶层排除 logs/、backups/、update/，其它目录（sounds、uploads、plugins 等）
    原样保留；路径统一用 / 分隔，保证 Windows / Linux 的 zip 都通用。
    SQLite 的 -wal/-shm 临时文件跳过，数据库用 backup API 生成一致快照。
    """
    if not os.path.isdir(DATA_DIR):
        return
    for dirpath, dirnames, filenames in os.walk(DATA_DIR):
        if os.path.abspath(dirpath) == os.path.abspath(DATA_DIR):
            dirnames[:] = [d for d in dirnames if d not in EXCLUDE_TOP]
        for name in filenames:
            if name.endswith("-wal") or name.endswith("-shm") or name.endswith("-journal"):
                continue
            full = os.path.join(dirpath, name)
            rel = os.path.relpath(full, DATA_DIR).replace(os.sep, "/")
            yield full, rel


def _sqlite_snapshot(path):
    """用 SQLite backup API 生成一致的数据库快照临时文件；失败返回空串。"""
    tmp = ""
    try:
        import sqlite3
        fd, tmp = tempfile.mkstemp(prefix="cc-db-", suffix=".db")
        os.close(fd)
        src = sqlite3.connect(path, timeout=10)
        try:
            dst = sqlite3.connect(tmp)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return tmp
    except Exception:
        if tmp:
            try:
                os.remove(tmp)
            except Exception:
                pass
        return ""


def _backup_files():
    """按修改时间从新到旧列出备份 zip。"""
    folder = _backup_dir()
    items = []
    try:
        names = os.listdir(folder)
    except Exception:
        names = []
    for name in names:
        if not (name.startswith(BACKUP_PREFIX) and name.lower().endswith(".zip")):
            continue
        path = os.path.join(folder, name)
        if not os.path.isfile(path):
            continue
        try:
            mtime = os.path.getmtime(path)
            size = os.path.getsize(path)
        except Exception:
            continue
        items.append({"name": name, "path": path, "mtime": mtime, "size": size})
    items.sort(key=lambda x: (x["mtime"], x["name"]), reverse=True)
    return items


def _prune_backups(keep=BACKUP_KEEP, protect=""):
    """滚动删除旧备份，只保留最近 keep 份。

    protect 指定的文件永不删除：恢复时目标备份可能正好是最旧的一份，
    不能因为刚生成的 pre-restore 备份把它挤掉。
    """
    items = _backup_files()
    keep = max(1, int(keep))
    keep_names = set(it["name"] for it in items[:keep])
    if protect and protect not in keep_names:
        # 不突破 keep 上限：用目标备份替换掉第 keep 新的那一份
        keep_names = set(it["name"] for it in items[:keep - 1])
        keep_names.add(protect)
    for item in items:
        if item["name"] in keep_names:
            continue
        try:
            os.remove(item["path"])
        except Exception:
            pass


def _write_zip(zf, prefix=""):
    """把 data/ 下需要备份的文件写进 zip；app.db 用一致快照，其余直接写。

    prefix 用于导出整包（data/ + version.json）时给成员加 "data/" 前缀。
    """
    for full, rel in _walk_data():
        arc = prefix + rel
        if os.path.basename(full) == "app.db":
            snap = _sqlite_snapshot(full)
            if snap:
                try:
                    zf.write(snap, arc)
                finally:
                    try:
                        os.remove(snap)
                    except Exception:
                        pass
                continue
        zf.write(full, arc)


def _create_backup_locked(tag="", protect=""):
    """内部创建备份（调用方需持有 _action_lock）。返回备份文件名。"""
    folder = _backup_dir()
    base = BACKUP_PREFIX + _timestamp()
    clean_tag = re.sub(r"[^0-9A-Za-z_-]+", "-", str(tag or "").strip()).strip("-")
    if clean_tag:
        base += "-" + clean_tag
    name = base + ".zip"
    seq = 2
    while os.path.exists(os.path.join(folder, name)):
        name = "%s-%d.zip" % (base, seq)
        seq += 1
    path = os.path.join(folder, name)
    tmp = path + ".tmp"
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            _write_zip(zf)
        os.replace(tmp, path)
    except Exception:
        try:
            os.remove(tmp)
        except Exception:
            pass
        raise
    _prune_backups(protect=protect)
    return name


# ---------------------------------------------------------------------------
# 对外功能：自动 / 手动备份、列表
# ---------------------------------------------------------------------------
def ensure_daily_backup():
    """每天最多备份一次（按本机日期判断）；本次新建返回 True，否则 False。"""
    with _action_lock:
        today = time.strftime("%Y%m%d")
        # 只认自动备份的命名（不带 tag）；手动备份不应阻止当天的自动备份
        pattern = re.compile(r"^%s%s-\d{6}(?:-\d+)?\.zip$" % (BACKUP_PREFIX, today))
        for item in _backup_files():
            if pattern.match(item["name"]):
                return False
        _create_backup_locked("")
        print("[备份] 已完成今日自动备份，保留最近 %d 份" % BACKUP_KEEP)
        return True


def create_backup(tag=""):
    """手动创建一份备份，返回备份文件名（如 backup-20260101-120000-manual.zip）。"""
    with _action_lock:
        name = _create_backup_locked(tag)
        print("[备份] 已创建备份：%s" % name)
        return name


def list_backups():
    """返回 [{name, size, mtime}]，按时间从新到旧。"""
    return [{"name": item["name"], "size": item["size"], "mtime": item["mtime"]}
            for item in _backup_files()]


# ---------------------------------------------------------------------------
# 恢复：写入 pending 标记，下次启动时覆盖
# ---------------------------------------------------------------------------
def _zip_member_parts(name):
    """规范化 zip 成员路径；非法路径抛 ValueError，目录项返回 None。"""
    rel = str(name or "").replace("\\", "/").strip()
    while rel.startswith("./"):
        rel = rel[2:]
    if not rel or rel.endswith("/"):
        return None
    if rel.startswith("/") or re.match(r"^[A-Za-z]:", rel):
        raise ValueError("备份包包含非法路径：%s" % name)
    parts = [p for p in rel.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        raise ValueError("备份包包含非法路径：%s" % name)
    return parts


def _validate_zip(path):
    """校验备份包可读且不含路径穿越，返回成员列表。"""
    with zipfile.ZipFile(path) as zf:
        for info in zf.infolist():
            _zip_member_parts(info.filename)
        return zf.namelist()


def _safe_backup_path(name):
    """把备份文件名解析成 backups 目录内的真实路径；非法或不存在返回 None。"""
    text = str(name or "").strip()
    if not text or text != os.path.basename(text):
        return None
    if not (text.startswith(BACKUP_PREFIX) and text.lower().endswith(".zip")):
        return None
    path = os.path.join(_backup_dir(), text)
    return path if os.path.isfile(path) else None


def restore_backup(name):
    """安排一次恢复：先自动备份当前数据，再写 restore.pending。

    真正覆盖 data/ 要等下次启动（apply_pending_restore），因为 app.db 正在使用。
    返回 {"name", "pre", "pending", "time"}。
    """
    path = _safe_backup_path(name)
    if not path:
        raise ValueError("备份不存在：%s" % (name or ""))
    _validate_zip(path)
    with _action_lock:
        pre = _create_backup_locked("pre-restore", protect=os.path.basename(path))
        pending = {
            "name": os.path.basename(path),
            "ts": time.time(),
            "time": _now_text(),
            "pre": pre,
        }
        pending_path = os.path.join(_update_dir(), "restore.pending")
        _write_json(pending_path, pending)
    print("[备份] 已安排恢复 %s（当前数据已备份为 %s），重启后执行"
          % (pending["name"], pre))
    return {"name": pending["name"], "pre": pre,
            "pending": pending_path, "time": pending["time"]}


def apply_pending_restore():
    """启动早期调用：如果存在 restore.pending，以原子目录切换恢复 data/。

    返回 {"applied": True, "name": ..., "files": n} 或
        {"applied": False, "reason": "no_pending"} / {"applied": False, "error": ...}

    不逐文件覆盖正在使用的 data/：先在 data 同级隐藏目录完整解包，再整体换名切换。
    失败时原子回滚并保留 restore.pending 供下次启动重试；backups/update/logs 属于
    运行状态，从旧目录搬回新目录，不参与恢复覆盖。
    """
    pending_path = os.path.join(_update_dir(), "restore.pending")
    done_path = os.path.join(_update_dir(), "restore.done.json")
    if not os.path.isfile(pending_path):
        return {"applied": False, "reason": "no_pending"}

    pending = _read_json(pending_path, {})
    name = str(pending.get("name") or "")
    path = _safe_backup_path(name)
    if not path:
        done = {"ok": False, "name": name, "ts": time.time(),
                "time": _now_text(), "error": "备份不存在"}
        _write_json(done_path, done)
        try:
            os.remove(pending_path)
        except Exception:
            pass
        print("[备份] 恢复失败：备份不存在 %s" % name)
        return {"applied": False, "error": "备份不存在：%s" % name}

    data_dir = os.path.abspath(DATA_DIR)
    parent = os.path.dirname(data_dir)
    tmp = tempfile.mkdtemp(prefix=".cc-restore-new-", dir=parent)
    old_dir = ""
    committed = False
    copied = 0
    try:
        # 1) 先在 data 同盘暂存区完整解包；此时完全不碰现有 data/。
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                parts = _zip_member_parts(info.filename)
                if not parts:
                    continue
                if parts[0] in EXCLUDE_TOP:
                    continue
                target = os.path.join(tmp, *parts)
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info, "r") as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
                    copied += 1

        # 2) 原子切换。旧目录若仍有被占用的文件，Windows 在第一步就会拒绝，
        #    原 data 零改动；绝不会出现有些文件已覆盖、有些未覆盖的混合状态。
        if not os.path.isdir(data_dir):
            raise RuntimeError("数据目录不存在：%s" % data_dir)
        old_dir = tempfile.mkdtemp(prefix=".cc-restore-old-", dir=parent)
        os.rmdir(old_dir)
        os.rename(data_dir, old_dir)
        try:
            os.rename(tmp, data_dir)
        except Exception:
            os.rename(old_dir, data_dir)
            old_dir = ""
            raise
        tmp = ""

        # 3) 保留运行状态目录（日志、旧备份、更新/恢复标记）；目录重命名开销很小。
        #    任何一步失败则把已经搬走的目录和原始 data 全部换回去。
        moved = []
        try:
            for name_runtime in EXCLUDE_TOP:
                src = os.path.join(old_dir, name_runtime)
                if os.path.isdir(src):
                    os.rename(src, os.path.join(data_dir, name_runtime))
                    moved.append(name_runtime)
        except Exception:
            for name_runtime in reversed(moved):
                os.rename(os.path.join(data_dir, name_runtime),
                          os.path.join(old_dir, name_runtime))
            failed_dir = tempfile.mkdtemp(prefix=".cc-restore-failed-", dir=parent)
            os.rmdir(failed_dir)
            os.rename(data_dir, failed_dir)
            try:
                os.rename(old_dir, data_dir)
            except Exception:
                raise RuntimeError("恢复失败且回滚换名失败，原数据保留在 %s" % old_dir)
            old_dir = ""
            shutil.rmtree(failed_dir, ignore_errors=True)
            raise
        committed = True

        # 4) 数据已经切换到完整快照；写完成标记并移除 pending。若移除失败，
        #    保留 pending 只会在下次启动重放同一份快照，不会造成混合数据。
        try:
            _write_json(done_path, {"ok": True, "name": name, "files": copied,
                                    "ts": time.time(), "time": _now_text()})
            os.remove(pending_path)
        except Exception as mark_exc:
            print("[备份] 恢复完成但更新状态标记失败：%s" % mark_exc)
        print("[备份] 已从 %s 恢复 %d 个文件" % (name, copied))
        return {"applied": True, "name": name, "files": copied}
    except Exception as exc:
        if not committed:
            # 失败时绝不删除 pending：原 data 已完整回滚（或从未替换）。
            try:
                _write_json(done_path, {"ok": False, "name": name,
                                        "ts": time.time(), "time": _now_text(),
                                        "error": str(exc)})
            except Exception:
                pass
        print("[备份] 恢复失败：%s" % exc)
        return {"applied": False, "error": str(exc)}
    finally:
        if tmp and os.path.isdir(tmp):
            shutil.rmtree(tmp, ignore_errors=True)
        if committed and old_dir and os.path.isdir(old_dir):
            # 运行目录已经搬走；这里只剩被快照替换掉的旧业务文件。
            shutil.rmtree(old_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# 导出整包
# ---------------------------------------------------------------------------
def export_bundle():
    """生成可迁移 zip（data/ + version.json），返回临时文件路径。调用方负责删除。"""
    fd, tmp_path = tempfile.mkstemp(prefix="classcaller-export-", suffix=".zip")
    os.close(fd)
    try:
        with zipfile.ZipFile(tmp_path, "w", zipfile.ZIP_DEFLATED) as zf:
            _write_zip(zf, prefix="data/")
            version_path = os.path.join(ROOT_DIR, "version.json")
            if os.path.isfile(version_path):
                zf.write(version_path, "version.json")
    except Exception:
        _remove_quiet(tmp_path)
        raise
    return tmp_path


# ---------------------------------------------------------------------------
# 定时任务：每 6 小时检查一次每日备份
# ---------------------------------------------------------------------------
def start_scheduler(interval=6 * 3600):
    """启动后台线程，每 interval 秒检查一次 ensure_daily_backup()。

    由主程序在启动完成时调用；重复调用不会创建多个线程。
    """
    global _sched_thread
    with _sched_lock:
        if _sched_thread is not None and _sched_thread.is_alive():
            return _sched_thread
        _sched_stop.clear()

        def work():
            while not _sched_stop.is_set():
                try:
                    ensure_daily_backup()
                except Exception as exc:
                    print("[备份] 定时备份失败：%s" % exc)
                _sched_stop.wait(interval)

        _sched_thread = threading.Thread(target=work, daemon=True,
                                         name="backup-scheduler")
        _sched_thread.start()
        return _sched_thread


def stop_scheduler():
    """停止后台备份线程（程序退出或测试清理时调用）。"""
    global _sched_thread
    with _sched_lock:
        _sched_stop.set()
        thread = _sched_thread
        _sched_thread = None
    if thread is not None:
        thread.join(timeout=2.0)


# ---------------------------------------------------------------------------
# 路由（全部仅管理员可用）
# ---------------------------------------------------------------------------
def _need_auth():
    from auth import check_access
    return check_access()


def _need_admin():
    """管理员校验：非管理员返回 403，与项目其它后台接口保持一致。"""
    try:
        import login
        user = login.current_user()
    except Exception:
        user = None
    if user and user.get("is_admin"):
        return None
    return jsonify({"ok": False, "error": "需要管理员权限"}), 403


def _json_body():
    """容错取 JSON 请求体：前端没带 Content-Type 也能解析。"""
    data = request.get_json(silent=True)
    if isinstance(data, dict):
        return data
    try:
        raw = request.get_data(cache=True) or b""
        if not raw:
            return {}
        obj = json.loads(raw.decode("utf-8", "replace"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def _audit_backup(action, detail, target=""):
    try:
        import accounts
        import login
        user = login.current_user() or {}
        accounts.audit(action, user_id=user.get("id", ""),
                       username=user.get("username", ""),
                       target=target, ip=request.remote_addr or "",
                       detail=detail)
    except Exception:
        pass


@backup_bp.route("/api/backup/list", methods=["GET"])
def api_backup_list():
    err = _need_auth()
    if err:
        return err
    err = _need_admin()
    if err:
        return err
    return jsonify({"ok": True, "backups": list_backups(),
                    "keep": BACKUP_KEEP})


@backup_bp.route("/api/backup/create", methods=["POST"])
def api_backup_create():
    err = _need_auth()
    if err:
        return err
    err = _need_admin()
    if err:
        return err
    try:
        name = create_backup("manual")
    except Exception as exc:
        return jsonify({"ok": False, "error": "备份失败：%s" % exc}), 500
    _audit_backup("backup_create", "创建数据备份：%s" % name, target=name)
    return jsonify({"ok": True, "name": name, "backups": list_backups()})


@backup_bp.route("/api/backup/restore", methods=["POST"])
def api_backup_restore():
    err = _need_auth()
    if err:
        return err
    err = _need_admin()
    if err:
        return err
    data = _json_body()
    name = str(data.get("name") or "").strip()
    try:
        result = restore_backup(name)
    except ValueError as exc:
        return jsonify({"ok": False, "error": str(exc)}), 400
    except Exception as exc:
        return jsonify({"ok": False, "error": "安排恢复失败：%s" % exc}), 500
    _audit_backup("backup_restore", "安排恢复数据备份：%s" % name, target=name)
    return jsonify({"ok": True, "message": "已安排恢复，请重启程序",
                    "need_restart": True,
                    "name": result["name"], "pre": result["pre"],
                    "time": result["time"]})


@backup_bp.route("/api/backup/export", methods=["GET"])
def api_backup_export():
    err = _need_auth()
    if err:
        return err
    err = _need_admin()
    if err:
        return err
    try:
        path = export_bundle()
    except Exception as exc:
        return jsonify({"ok": False, "error": "导出失败：%s" % exc}), 500
    _audit_backup("backup_export", "导出整包数据")
    resp = send_file(path, as_attachment=True,
                     download_name="班级叫号器-数据-%s.zip" % _timestamp(),
                     mimetype="application/zip")
    resp.call_on_close(lambda: _remove_quiet(path))
    return resp


def _remove_quiet(path):
    try:
        os.remove(path)
    except Exception:
        pass
