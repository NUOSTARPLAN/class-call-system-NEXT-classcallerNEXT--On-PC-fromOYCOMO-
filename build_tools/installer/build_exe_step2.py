# -*- coding: utf-8 -*-
"""第 2 步：组装 payload/（程序文件 + 启动入口 + 文档），然后用便携运行时自检启动。

版本目录名不写死：读仓库根目录 version.json 的 version（当前 2.0.37），
payload 里就是 payload\\<version>\\，安装器也按 version.json 找这个目录。
"""
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根目录
SRC = ROOT
BUILD = os.environ.get("CC_BUILD", os.path.join(ROOT, "build", "installer_build"))
PAY = os.path.join(BUILD, "payload")
PY = os.path.join(PAY, "python", "python.exe")

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")


def force_rmtree(path):
    """删目录树前先去掉只读位：从仓库拷来的文件可能带 R 属性，shutil.rmtree 会 PermissionError。"""
    if not os.path.isdir(path):
        return
    for root, dirs, files in os.walk(path):
        for name in files + dirs:
            try:
                os.chmod(os.path.join(root, name), stat.S_IWRITE)
            except OSError:
                pass
    try:
        os.chmod(path, stat.S_IWRITE)
    except OSError:
        pass
    shutil.rmtree(path)

TOP_FILES = [
    "version.json", "LICENSE", "LICENSE-中文全文译文.txt", "LICENSE-中文参考译文.txt",
    "NOTICE", "README.md", "PLUGINS.md", "PLUGIN-API.md", "使用说明.txt",
    "示例名条.csv", "start.bat", "启动-隐藏窗口.vbs",
    "0-Deepseek-Plugins.md", "0-Deepseek-EXPORT.md",
]


def payload_version():
    """payload 里的版本目录名 = version.json 里的 version（2.0.37）。"""
    path = os.path.join(SRC, "version.json")
    with open(path, encoding="utf-8") as f:
        ver = str(json.load(f).get("version") or "").strip()
    if not ver:
        raise SystemExit("version.json 里没有 version 字段：%s" % path)
    print("payload 版本目录:", ver)
    return ver


def copy_app():
    def ig(d, names):
        return [n for n in names
                if n in ("__pycache__", "data", "debug.log", "debug.log.old")
                or n.endswith(".pyc")]
    ver = payload_version()
    # 清掉旧的版本目录（2.0.0、2.0.37…），只留当前版本这一个
    for name in os.listdir(PAY):
        p = os.path.join(PAY, name)
        if os.path.isdir(p) and VERSION_RE.match(name):
            force_rmtree(p)
    dst = os.path.join(PAY, ver)
    shutil.copytree(os.path.join(SRC, "2.0.0"), dst, ignore=ig)
    for name in TOP_FILES:
        s = os.path.join(SRC, name)
        if os.path.isfile(s):
            shutil.copy2(s, os.path.join(PAY, name))
        else:
            print("  [warn] 缺", name)
    # 启动入口（安装版快捷方式指向 pythonw.exe start.py）
    shutil.copy2(os.path.join(SRC, "installer", "payload_start.py"),
                 os.path.join(PAY, "start.py"))
    # 著作权许可授权声明（MIT 再许可的依据，随安装包一起分发）
    #   签名件是仓库根目录下的 PDF（文件名以「著作权许可授权声明」开头即可）
    decl_pdf = None
    for name in sorted(os.listdir(SRC)):
        if name.startswith("著作权许可授权声明") and name.lower().endswith(".pdf"):
            decl_pdf = os.path.join(SRC, name)
            break
    if decl_pdf:
        shutil.copy2(decl_pdf, os.path.join(PAY, "著作权许可授权声明.pdf"))
        print("  授权声明: %s -> 著作权许可授权声明.pdf" % os.path.basename(decl_pdf))
    else:
        print("  [warn] 根目录没有 著作权许可授权声明*.pdf（安装包将只带文字版）")
    decl_txt = os.path.join(SRC, "docs", "著作权许可授权声明-打印版.txt")
    if os.path.isfile(decl_txt):
        shutil.copy2(decl_txt, os.path.join(PAY, "著作权许可授权声明.txt"))

    # 教师手册（docs 下的 HTML/PDF 拷到安装根目录，老师双击就能看）
    for rel, name in (("docs/使用说明-教师版.pdf", "使用说明-教师版.pdf"),
                      ("docs/教师使用手册.html", "教师使用手册.html")):
        src = os.path.join(SRC, rel)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(PAY, name))
            print("  手册:", name, "%.1f MB" % (os.path.getsize(src) / 1048576))
        else:
            print("  [warn] 缺手册", rel)
    # 数据目录骨架
    os.makedirs(os.path.join(PAY, "data", "update"), exist_ok=True)
    print("payload 文件数:", sum(len(f) for _, _, f in os.walk(PAY)))


def smoke():
    """用 payload 里的运行时真正启动一次，确认能出网页。"""
    cfg = os.path.join(PAY, "data", "config.json")
    with open(cfg, "w", encoding="utf-8") as f:
        f.write('{"port": 8300, "wizard_done": true, "theme": "office-light"}')
    with open(os.path.join(PAY, "data", "state.json"), "w", encoding="utf-8") as f:
        f.write('{"wizard_done": true}')

    env = {k: v for k, v in os.environ.items()
           if k.upper() not in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV")}
    log = open(os.path.join(BUILD, "smoke_payload.log"), "w",
               encoding="utf-8", errors="replace")
    p = subprocess.Popen([PY, os.path.join(PAY, "start.py")], cwd=PAY, env=env,
                         stdout=log, stderr=subprocess.STDOUT)
    ok = False
    try:
        import urllib.request
        for _ in range(40):
            time.sleep(1)
            try:
                with urllib.request.urlopen("http://127.0.0.1:8300/api/health", timeout=3) as r:
                    body = r.read().decode("utf-8", "replace")
                    print("  health:", r.status, body[:120])
                    ok = r.status == 200
                    break
            except Exception:
                continue
    finally:
        p.terminate()
        try:
            p.wait(timeout=10)
        except Exception:
            p.kill()
        log.close()
    if not ok:
        print(open(os.path.join(BUILD, "smoke_payload.log"),
                   encoding="utf-8", errors="replace").read()[-2500:])
        raise SystemExit("payload 启动自检失败")
    # 清理自检产生的运行数据（debug.log 是输入法等外部程序写到 cwd 的杂物，别打进包里）
    shutil.rmtree(os.path.join(PAY, "data"), ignore_errors=True)
    os.makedirs(os.path.join(PAY, "data", "update"), exist_ok=True)
    for junk in ("debug.log", "debug.log.old"):
        jp = os.path.join(PAY, junk)
        if os.path.isfile(jp):
            try:
                os.remove(jp)
                print("  清掉自检杂物:", junk)
            except OSError:
                pass
    print("payload 启动自检通过")


def ensure_tk_runtime():
    """确认打包用的便携 Python 真正带 Tk，并生成随插件下发的 Tk 运行时。

    课程表悬浮窗依赖 tkinter：
      * 完整安装包：payload/python 自带 Tk；
      * OTA 升级：只替换 2.0.0/，所以 2.0.0/ 下还要有一份自带 Tk（coursetable_tk/）。
    """
    import importlib.util
    helper_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "prepare_tk_runtime.py")
    spec = importlib.util.spec_from_file_location("prepare_tk_runtime", helper_path)
    tkrt = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tkrt)
    target = os.path.join(PAY, "python")
    ok, msg = tkrt.verify(target)
    if ok:
        print("  Tk 自检通过:", msg)
    else:
        print("  payload 运行时缺少可用 tkinter，尝试从 CCS_TK_SOURCE 补装…")
        try:
            source = tkrt.resolve_source(None)
            tkrt.prepare(source, target)
        except SystemExit as exc:
            raise SystemExit(
                "payload 运行时 Tk 不可用（%s）。请先运行 "
                "python build_tools/installer/prepare_tk_runtime.py --source <带 Tk 的完整 Python 3.12 目录>，"
                "或设置 CCS_TK_SOURCE 后重试。" % str(exc))
        ok, msg = tkrt.verify(target)
        if not ok:
            raise SystemExit("payload 运行时 Tk 自检仍失败：%s" % msg)
        print("  Tk 自检通过:", msg)
    vendor = os.path.join(ROOT, "2.0.0", "coursetable_tk")
    if not tkrt.vendor_ready(vendor):
        print("  生成随插件下发的 Tk 运行时（OTA 用）…")
        try:
            source = tkrt.resolve_source(None)
            tkrt.prepare_vendor(source, vendor)
        except SystemExit as exc:
            raise SystemExit("插件自带 Tk 运行时生成失败：%s" % str(exc))
    if not tkrt.vendor_ready(vendor):
        raise SystemExit("插件自带 Tk 运行时不完整：%s" % vendor)
    print("  插件自带 Tk 运行时就绪:", vendor)


if __name__ == "__main__":
    ensure_tk_runtime()
    copy_app()
    smoke()
