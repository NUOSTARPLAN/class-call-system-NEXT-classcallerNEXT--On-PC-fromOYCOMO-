# -*- coding: utf-8 -*-
"""把 Tcl/Tk（tkinter）支持文件补进便携 Python 运行时。

背景：安装包自带的 `payload/python` 是精简的 Windows 嵌入式 Python，默认没有
`_tkinter.pyd` / `tcl86t.dll` / `tk86t.dll` / `Lib/tkinter` / `tcl/`，于是课程表
桌面悬浮窗（`2.0.0/plugins/coursetable/window.py`，tkinter 实现）在安装版里
点“打开悬浮窗”会静默失败。本脚本从一个**带 tkinter 的完整 CPython 3.12 安装**
复制这些文件到目标运行时（同一 Python 3.12 的 64 位 Windows 版本）。

用法：
    python build_tools/installer/prepare_tk_runtime.py --source <完整 Python 目录>
    python build_tools/installer/prepare_tk_runtime.py --source <完整 Python 目录> --verify-only

不指定 `--source` 时依次尝试环境变量 `CCS_TK_SOURCE`、`CCS_TK_PYTHON`（指向
python.exe 或其所在目录）。`--target` 默认 `build/installer_build/payload/python`。

复制内容：
  DLLs/_tkinter.pyd、tcl86t.dll、tk86t.dll、libffi-8.dll（存在才复制）
  Lib/tkinter/            （排除 __pycache__）
  tcl/                    （只留运行时脚本：tcl8.6、tk8.6、tcl8、dde1.4、reg1.3；
                            排除 nmake、tix、demos、*.lib/*.sh/*.pdb）
最后用目标 `python.exe` 实际执行 `import tkinter; tk.Tk()` 验证（--verify-only 只验证）。
"""
import argparse
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DEFAULT_TARGET = os.path.join(ROOT, "build", "installer_build", "payload", "python")
# 放在 2.0.0/ 下（与 plugins 平级）：随 OTA 的 2.0.0/ 整体替换一起下发，又不进入插件目录树哈希
DEFAULT_VENDOR = os.path.join(ROOT, "2.0.0", "coursetable_tk")
DLL_NAMES = ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll", "libffi-8.dll")
TCL_KEEP = ("tcl8", "tcl8.6", "tk8.6", "dde1.4", "reg1.3", "tcl8.4", "tk8.4", "tcl8.5", "tk8.5")


def _norm(path):
    return os.path.normpath(os.path.abspath(os.path.expanduser(path)))


def resolve_source(explicit=None):
    """返回带 tkinter 的完整 Python 安装目录（含 python.exe）。"""
    candidates = []
    if explicit:
        candidates.append(explicit)
    for env in ("CCS_TK_SOURCE", "CCS_TK_PYTHON"):
        if os.environ.get(env):
            candidates.append(os.environ[env])
    for c in candidates:
        c = _norm(c)
        if os.path.isfile(c):
            c = os.path.dirname(c)
        if os.path.isfile(os.path.join(c, "python.exe")):
            return c
    raise SystemExit("找不到带 tkinter 的 Python 3.12 安装；请用 --source 指定 "
                     "（例如另一个完整 CPython 3.12 的安装目录，或设 CCS_TK_SOURCE）")


def verify(target):
    """用目标运行时真实创建一次 Tk 窗口（立即销毁），返回 (ok, 说明)。"""
    py = os.path.join(target, "python.exe")
    code = (
        "import sys, tkinter as tk\n"
        "r = tk.Tk(); r.withdraw(); r.update_idletasks()\n"
        "print('tkinter-ok', sys.version.split()[0], tk.TkVersion, tk.TclVersion)\n"
        "r.destroy()\n"
    )
    try:
        cp = subprocess.run([py, "-c", code], capture_output=True, text=True,
                            timeout=60, encoding="utf-8", errors="replace")
    except Exception as exc:
        return False, "运行目标 python.exe 失败：%s" % exc
    out = (cp.stdout or "") + (cp.stderr or "")
    if cp.returncode == 0 and "tkinter-ok" in out:
        return True, out.strip().splitlines()[-1]
    return False, out.strip()[-600:] or ("exit %s" % cp.returncode)


def ensure(target, source=None):
    """保证目标运行时能创建 Tk 窗口：可用则直接通过，否则从 source 补装后复验。"""
    ok, msg = verify(target)
    if ok:
        return True, msg
    src = resolve_source(source)
    prepare(src, target)
    return verify(target)


def vendor_ready(vendor):
    """插件自带的 Tk 运行时是否齐全（供 OTA 升级的老运行时也能开浮窗）。"""
    return (os.path.isfile(os.path.join(vendor, "tkinter", "__init__.py"))
            and os.path.isfile(os.path.join(vendor, "_tkinter.pyd"))
            and os.path.isdir(os.path.join(vendor, "tcl", "tcl8.6"))
            and os.path.isdir(os.path.join(vendor, "tcl", "tk8.6")))


def prepare_vendor(source, vendor=None):
    """把 Tk 运行时放进 `2.0.0/coursetable_tk/`（随 OTA 一起升级）。

    安装包升级（OTA）只替换 `2.0.0/` 源码目录，不会改动 `payload/python`；
    因此老版本（运行时没有 Tk）收到 v3.0.06 的 OTA 后，浮窗靠这份随 OTA 下发的
    Tk 运行时启动。该目录是构建产物，不入源码版本库。
    """
    source = _norm(source)
    vendor = _norm(vendor or DEFAULT_VENDOR)
    src_dlls = os.path.join(source, "DLLs")
    src_tk = os.path.join(source, "Lib", "tkinter")
    src_tcl = os.path.join(source, "tcl")
    for name in ("_tkinter.pyd", "tcl86t.dll", "tk86t.dll"):
        if not os.path.isfile(os.path.join(src_dlls, name)):
            raise SystemExit("源 Python 缺少 %s：%s" % (name, src_dlls))
    if not os.path.isfile(os.path.join(src_tk, "__init__.py")):
        raise SystemExit("源 Python 缺少 Lib/tkinter：%s" % src_tk)
    if not os.path.isdir(os.path.join(src_tcl, "tcl8.6")) or not os.path.isdir(os.path.join(src_tcl, "tk8.6")):
        raise SystemExit("源 Python 缺少 tcl/tcl8.6 或 tcl/tk8.6：%s" % src_tcl)
    if os.path.isdir(vendor):
        shutil.rmtree(vendor)
    os.makedirs(vendor, exist_ok=True)
    for name in DLL_NAMES + ("zlib1.dll", "tcl86.dll", "tk86.dll"):
        src = os.path.join(src_dlls, name)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(vendor, name))
    shutil.copytree(src_tk, os.path.join(vendor, "tkinter"),
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    n = _copy_tcl(src_tcl, os.path.join(vendor, "tcl"))
    # 附带许可文本（Tcl/Tk 与 Python 许可都要求随分发保留声明）
    for cand in (os.path.join(source, "LICENSE.txt"), os.path.join(src_tcl, "license.terms")):
        if os.path.isfile(cand):
            shutil.copy2(cand, os.path.join(vendor, os.path.basename(cand)))
    print("已生成插件自带 Tk 运行时：%s（tcl 脚本 %d 个文件）" % (vendor, n))
    return vendor


def _copy_tcl(src_tcl, dst_tcl):
    """只复制运行时需要的 Tcl/Tk 脚本目录。"""
    if os.path.isdir(dst_tcl):
        shutil.rmtree(dst_tcl)
    os.makedirs(dst_tcl, exist_ok=True)
    copied = 0
    for name in sorted(os.listdir(src_tcl)):
        src = os.path.join(src_tcl, name)
        if name in TCL_KEEP and os.path.isdir(src):
            shutil.copytree(src, os.path.join(dst_tcl, name),
                            ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.lib",
                                                          "*.sh", "*.pdb", "*.n", "*.c", "*.h"))
            for r, ds, fs in os.walk(os.path.join(dst_tcl, name)):
                if "demos" in ds:
                    ds.remove("demos")
                    shutil.rmtree(os.path.join(r, "demos"), ignore_errors=True)
                if "images" in ds and name == "tix8.4.3":
                    ds.remove("images")
                copied += len(fs)
        elif os.path.isfile(src) and name in ("tcl86t.dll",):
            shutil.copy2(src, os.path.join(dst_tcl, name))
    return copied


def prepare(source, target, verify_only=False):
    source, target = _norm(source), _norm(target)
    if not os.path.isfile(os.path.join(target, "python.exe")):
        raise SystemExit("目标运行时不存在：%s" % target)
    if not verify_only:
        if _norm(source) == target:
            print("目标已是源运行时，跳过复制")
        else:
            src_dlls = os.path.join(source, "DLLs")
            dst_dlls = os.path.join(target, "DLLs")
            os.makedirs(dst_dlls, exist_ok=True)
            for name in DLL_NAMES:
                src = os.path.join(src_dlls, name)
                if not os.path.isfile(src):
                    if name == "libffi-8.dll":
                        continue
                    raise SystemExit("源 Python 缺少 %s（不是完整带 Tk 的 CPython）：%s" % (name, src))
                shutil.copy2(src, os.path.join(dst_dlls, name))
            # 兼容旧式 Tcl/Tk 8.6 的 DLL 名称（无 t 后缀）
            for alt in ("zlib1.dll", "tcl86.dll", "tk86.dll"):
                src = os.path.join(src_dlls, alt)
                if os.path.isfile(src):
                    shutil.copy2(src, os.path.join(dst_dlls, alt))
            src_tk = os.path.join(source, "Lib", "tkinter")
            if not os.path.isdir(src_tk):
                raise SystemExit("源 Python 缺少 Lib/tkinter：%s" % src_tk)
            dst_tk = os.path.join(target, "Lib", "tkinter")
            if os.path.isdir(dst_tk):
                shutil.rmtree(dst_tk)
            shutil.copytree(src_tk, dst_tk, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            src_tcl = os.path.join(source, "tcl")
            if not os.path.isdir(os.path.join(src_tcl, "tcl8.6")) or not os.path.isdir(os.path.join(src_tcl, "tk8.6")):
                raise SystemExit("源 Python 缺少 tcl/tcl8.6 或 tcl/tk8.6：%s" % src_tcl)
            n = _copy_tcl(src_tcl, os.path.join(target, "tcl"))
            print("已复制 tkinter 文件；tcl 脚本目录文件数：%d" % n)
    ok, msg = verify(target)
    print(("[verify] " if ok else "[verify FAILED] ") + msg)
    if not ok:
        raise SystemExit(1)
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(description="为便携 Python 运行时补装 Tcl/Tk（tkinter）")
    ap.add_argument("--source", default=None, help="带 tkinter 的完整 CPython 3.12 安装目录或 python.exe")
    ap.add_argument("--target", default=DEFAULT_TARGET, help="目标运行时目录（默认 payload/python）")
    ap.add_argument("--vendor-dir", default=DEFAULT_VENDOR, help="随 OTA 下发的 Tk 运行时目录（默认 2.0.0/coursetable_tk）")
    ap.add_argument("--no-vendor", action="store_true", help="不生成插件自带 Tk 运行时")
    ap.add_argument("--verify-only", action="store_true", help="只验证目标运行时能否 import tkinter 并创建窗口")
    args = ap.parse_args(argv)
    target = _norm(args.target)
    if args.verify_only:
        ok, msg = verify(target)
        print(("[verify] " if ok else "[verify FAILED] ") + msg)
        return 0 if ok else 1
    source = resolve_source(args.source)
    prepare(source, target)
    if not args.no_vendor:
        prepare_vendor(source, args.vendor_dir)
    return 0


if __name__ == "__main__":
    sys.exit(main())
