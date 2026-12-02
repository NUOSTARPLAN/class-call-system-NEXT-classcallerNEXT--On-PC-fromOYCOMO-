# -*- coding: utf-8 -*-
"""安装目录的 NTFS 权限收口（Windows）。

背景：安装包装在 Program Files 下，但程序需要写 `data/`（名单、日志、上传、
插件数据、更新包），所以 data 必须给普通用户写权限；而**代码目录**（`python/`
和各版本目录）一旦可写，普通用户就能替换 python.exe / 库 dll，等管理员
（或计划任务）启动时提权 —— 这是典型的本地提权路径，必须只读。

约定：
    ROOT（安装根目录）    Users:M     —— OTA 要在这一层新建版本目录
    ROOT\\data            Users:M（递归）
    ROOT\\python          只读（RX）
    ROOT\\<版本号>        只读（RX）
    ROOT\\version.json    Users:M     —— OTA 换版本要改它

本模块只做“尽力而为”的权限调整：失败时返回 (False, 说明)，绝不抛异常，
调用方（安装器 / update.py）自己决定是提示还是回退到提权路径。
"""
import os
import subprocess
import sys

USERS = "*S-1-5-32-545"      # BUILTIN\Users
ADMINS = "*S-1-5-32-544"     # BUILTIN\Administrators
SYSTEM = "*S-1-5-18"         # NT AUTHORITY\SYSTEM

IS_WINDOWS = sys.platform.startswith("win")


def _icacls(args, timeout=120):
    """跑一次 icacls。返回 (成功?, 输出)。"""
    if not IS_WINDOWS:
        return False, "非 Windows 环境，跳过"
    exe = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", "icacls.exe")
    if not os.path.isfile(exe):
        exe = "icacls"
    try:
        p = subprocess.run([exe] + list(args), capture_output=True, timeout=timeout,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        out = (p.stdout or b"").decode("mbcs", "replace") + (p.stderr or b"").decode("mbcs", "replace")
        return p.returncode == 0, out.strip()
    except Exception as exc:
        return False, str(exc)


def harden(path):
    """把目录改成“管理员可写、普通用户只读”，并去掉继承来的多余权限。"""
    if not os.path.isdir(path):
        return False, "目录不存在：%s" % path
    ok1, out1 = _icacls([path, "/inheritance:r"])
    ok2, out2 = _icacls([path, "/grant", "%s:(OI)(CI)F" % SYSTEM,
                         "/grant", "%s:(OI)(CI)F" % ADMINS,
                         "/grant", "%s:(OI)(CI)RX" % USERS])
    return (ok1 and ok2), (out1 + "\n" + out2).strip()


def allow_write(path, recursive=True):
    """给普通用户写权限（data 目录用）。"""
    if not os.path.isdir(path):
        return False, "目录不存在：%s" % path
    args = [path, "/grant", "%s:%s" % (USERS, "(OI)(CI)M" if recursive else "M")]
    if recursive:
        args.append("/T")
    args.extend(["/C", "/Q"])
    return _icacls(args)


def allow_write_file(path):
    """给普通用户对单个文件的写权限（version.json 用）。"""
    if not os.path.isfile(path):
        return False, "文件不存在：%s" % path
    return _icacls([path, "/grant", "%s:M" % USERS])


def harden_install(root):
    """安装器调用的总入口：ROOT 这层可写、data 可写、代码目录只读。

    返回 [(动作, 成功?, 说明), ...]，方便安装器把失败写进日志。
    """
    import json

    root = os.path.abspath(root)
    steps = []
    steps.append(("根目录可写（OTA 建版本目录）",) + allow_write(root, recursive=False))
    data = os.path.join(root, "data")
    if os.path.isdir(data):
        steps.append(("data 递归可写",) + allow_write(data, recursive=True))
    ver = ""
    try:
        with open(os.path.join(root, "version.json"), "r", encoding="utf-8") as f:
            ver = str(json.load(f).get("version") or "")
    except Exception:
        ver = ""
    for child in ("python", ver):
        if not child:
            continue
        p = os.path.join(root, child)
        if os.path.isdir(p):
            steps.append(("%s 只读" % child,) + harden(p))
    vpath = os.path.join(root, "version.json")
    if os.path.isfile(vpath):
        steps.append(("version.json 可写",) + allow_write_file(vpath))
    return steps


def users_can_write(path):
    """探测普通用户是否能写这个目录（用 icacls 里有没有 Users 的写权限判断）。

    返回 True / False / None（探测不了）。
    """
    ok, out = _icacls([path])
    if not ok:
        return None
    for line in out.splitlines():
        if "Users" in line or USERS in line:
            upper = line.upper()
            if any(code in upper for code in (":(F)", ":F", "(M)", ":M", "(W)", ":W")):
                return True
    return False


if __name__ == "__main__":
    target = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.abspath(__file__))
    for item in harden_install(target):
        print("%-34s %s  %s" % (item[0], "OK" if item[1] else "FAIL", item[2][:200]))
