# -*- coding: utf-8 -*-
"""第 1 步：组装便携 Python 运行时（python/ 目录）。

来源：基础解释器（Base Python）与一个装好依赖的 venv 的 site-packages。
用法：
    set CC_PY_BASE=<Python 安装目录，含 python.exe / Lib / DLLs>
    set CC_VENV_SITE=<venv\\Lib\\site-packages>
    python build_exe_step1.py
裁掉 Doc / include / libs / tcl / tkinter / test / idlelib / pip 等运行时用不到的东西。
"""
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根目录
BUILD = os.environ.get("CC_BUILD", os.path.join(ROOT, "build", "installer_build"))

BASE = os.environ.get("CC_PY_BASE", "")
VENV_SP = os.environ.get("CC_VENV_SITE", "")
OUT = os.path.join(BUILD, "payload", "python")

DROP_LIB = {
    "test", "tests", "idlelib", "turtledemo", "tkinter", "ensurepip",
    "lib2to3", "pydoc_data", "site-packages", "dist-packages",
}
DROP_SP = {"pip", "setuptools", "wheel", "pkg_resources", "PyInstaller", "__pycache__"}
DROP_SP_PREFIX = ("pip-", "setuptools-", "wheel-", "_distutils_hack")


def copy_tree(src, dst, skip_names=(), skip_prefixes=()):
    os.makedirs(dst, exist_ok=True)
    for name in os.listdir(src):
        if name in skip_names or (skip_prefixes and name.startswith(skip_prefixes)):
            continue
        s = os.path.join(src, name)
        d = os.path.join(dst, name)
        if os.path.isdir(s):
            if name == "__pycache__":
                continue
            copy_tree(s, d, skip_names, skip_prefixes)
        else:
            shutil.copy2(s, d)


def main():
    if not os.path.isdir(BASE):
        raise SystemExit("请先用环境变量 CC_PY_BASE 指定基础 Python 安装目录（含 python.exe）")
    if not os.path.isdir(VENV_SP):
        raise SystemExit("请先用环境变量 CC_VENV_SITE 指定 venv 的 Lib\\site-packages")
    if os.path.isdir(OUT):
        shutil.rmtree(OUT)
    os.makedirs(OUT)

    # 1) 解释器本体
    for name in ("python.exe", "pythonw.exe", "python3.dll", "python312.dll",
                 "vcruntime140.dll", "vcruntime140_1.dll", "LICENSE.txt"):
        src = os.path.join(BASE, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(OUT, name))
        else:
            print("  [warn] 缺少", src)

    # 2) DLLs（标准库的 .pyd）——去掉 tkinter / tcl
    dlls = os.path.join(OUT, "DLLs")
    os.makedirs(dlls, exist_ok=True)
    for name in os.listdir(os.path.join(BASE, "DLLs")):
        low = name.lower()
        if low.startswith(("_tkinter", "tcl", "tk8", "tk86", "tcl86")):
            continue
        s = os.path.join(BASE, "DLLs", name)
        if os.path.isfile(s):
            shutil.copy2(s, os.path.join(dlls, name))
        else:
            copy_tree(s, os.path.join(dlls, name))

    # 3) Lib（标准库）
    print("复制标准库…", flush=True)
    copy_tree(os.path.join(BASE, "Lib"), os.path.join(OUT, "Lib"),
              skip_names=DROP_LIB, skip_prefixes=("config-", "site-packages"))
    # 基础 Lib 里的 site-packages 万一是空目录也删掉
    base_sp = os.path.join(OUT, "Lib", "site-packages")
    if os.path.isdir(base_sp):
        shutil.rmtree(base_sp)

    # 4) 第三方包
    print("复制 site-packages（253MB）…", flush=True)
    copy_tree(VENV_SP, base_sp, skip_names=DROP_SP, skip_prefixes=DROP_SP_PREFIX)

    # 5) 统计 + 自检
    total = 0
    n = 0
    for dp, dns, fns in os.walk(OUT):
        for f in fns:
            total += os.path.getsize(os.path.join(dp, f))
            n += 1
    print("便携运行时: %d 个文件, %.1f MB" % (n, total / 1024 / 1024))

    py = os.path.join(OUT, "python.exe")
    code = ("import sys, flask, werkzeug, jinja2, cv2, numpy, PIL, win32api, win32con,"
            " zeroconf, psutil, sounddevice, comtypes, cryptography, tabulate, aiohttp;"
            " import edge_tts; print('IMPORT-OK', sys.version.split()[0],"
            " 'cv2', cv2.__version__, 'numpy', numpy.__version__)")
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    r = subprocess.run([py, "-c", code], capture_output=True, text=True, env=env,
                       cwd=BUILD)
    print("---- 自检 ----")
    print(r.stdout.strip() or "(无 stdout)")
    if r.returncode != 0:
        print(r.stderr[-3000:])
        raise SystemExit("自检失败")


if __name__ == "__main__":
    main()
