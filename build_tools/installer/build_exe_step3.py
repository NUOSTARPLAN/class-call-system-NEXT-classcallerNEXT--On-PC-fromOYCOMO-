# -*- coding: utf-8 -*-
"""第 3 步：打包 payload.zip，并编译 uninstall.exe / Setup.exe。

用法：
    python build_exe_step3.py                打 zip + 调 csc 编译（csc 可能被系统拒绝）
    SKIP_CSC=1 python build_exe_step3.py     只打 payload.zip，再用 bash compile.sh 编译

产物：
  build/installer_build/out/payload.zip
  build/installer_build/out/uninstall.exe
  build/installer_build/out/Setup-test.exe   （asInvoker + /TEST 用，装到用户目录）
  build/installer_build/out/Setup.exe        （requireAdministrator，正式包）
"""
import os
import subprocess
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # 仓库根目录
BUILD = os.environ.get("CC_BUILD", os.path.join(ROOT, "build", "installer_build"))
PAY = os.path.join(BUILD, "payload")
SRC = os.path.dirname(os.path.abspath(__file__))   # Setup.cs / Uninstall.cs 与本脚本同目录
OUT = os.path.join(BUILD, "out")
CSC = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
FW = r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319"
ICON = os.path.join(ROOT, "2.0.0", "static", "favicon.ico")

REFS = [
    os.path.join(FW, "System.dll"),
    os.path.join(FW, "System.Core.dll"),
    os.path.join(FW, "System.Drawing.dll"),
    os.path.join(FW, "System.Windows.Forms.dll"),
    os.path.join(FW, "System.IO.Compression.dll"),
    os.path.join(FW, "System.IO.Compression.FileSystem.dll"),
]

ADMIN_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<assembly manifestVersion="1.0" xmlns="urn:schemas-microsoft-com:asm.v1">
  <assemblyIdentity version="1.0.0.0" name="ClassCallerSetup"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v2">
    <security>
      <requestedPrivileges xmlns="urn:schemas-microsoft-com:asm.v3">
        <requestedExecutionLevel level="requireAdministrator" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1">
    <application>
      <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/>
      <supportedOS Id="{1f676c76-80e1-4239-95bb-83d0f6d0da78}"/>
      <supportedOS Id="{4a2f28e3-53b9-4441-ba9c-d69d4a4a6e38}"/>
    </application>
  </compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true</dpiAware>
    </windowsSettings>
  </application>
</assembly>
"""

USER_MANIFEST = """<?xml version="1.0" encoding="utf-8"?>
<assembly manifestVersion="1.0" xmlns="urn:schemas-microsoft-com:asm.v1">
  <assemblyIdentity version="1.0.0.0" name="ClassCallerSetup"/>
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v2">
    <security>
      <requestedPrivileges xmlns="urn:schemas-microsoft-com:asm.v3">
        <requestedExecutionLevel level="asInvoker" uiAccess="false"/>
      </requestedPrivileges>
    </security>
  </trustInfo>
  <application xmlns="urn:schemas-microsoft-com:asm.v3">
    <windowsSettings>
      <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true</dpiAware>
    </windowsSettings>
  </application>
</assembly>
"""


def write_text(path, text):
    with open(path, "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(text)


def make_zip():
    zp = os.path.join(OUT, "payload.zip")
    if os.path.exists(zp):
        os.remove(zp)
    t0 = time.time()
    n = 0
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:   # v3.0.01: level 9 keeps installer < 100 MiB
        for dirpath, dirnames, filenames in os.walk(PAY):
            dirnames.sort()
            rel_dir = os.path.relpath(dirpath, PAY).replace(os.sep, "/")
            if rel_dir != "." and not filenames and not dirnames:
                z.writestr(rel_dir + "/", "")
            for fn in sorted(filenames):
                full = os.path.join(dirpath, fn)
                rel = os.path.relpath(full, PAY).replace(os.sep, "/")
                z.write(full, rel)
                n += 1
    size = os.path.getsize(zp)
    print("payload.zip: %d 个文件, %.1f MB, 耗时 %.0fs" % (n, size / 1048576, time.time() - t0))
    return zp


def csc(out_name, sources, manifest, extra=(), target="winexe"):
    args = [CSC, "/nologo", "/target:" + target, "/platform:anycpu", "/optimize+",
            "/codepage:65001", "/utf8output",
            "/win32icon:" + ICON,
            "/win32manifest:" + manifest,
            "/out:" + os.path.join(OUT, out_name)]
    for r in REFS:
        args.append("/r:" + r)
    for e in extra:
        args.append(e)
    args.extend(sources)
    print("编译", out_name, flush=True)
    out = ""
    for attempt in range(4):
        target_path = os.path.join(OUT, out_name)
        if os.path.exists(target_path):
            try:
                os.remove(target_path)      # 有时被 Defender 短暂占用
            except OSError:
                time.sleep(2)
                try:
                    os.remove(target_path)
                except OSError:
                    pass
        r = subprocess.run(args, capture_output=True)
        out = (r.stdout + r.stderr).decode("utf-8", "replace")
        if r.returncode == 0:
            break
        if "CS0016" in out and attempt < 3:
            print("  文件被占用，2 秒后重试…", flush=True)
            time.sleep(2)
            continue
        print(out[-4000:])
        raise SystemExit("编译失败：" + out_name)
    for line in out.splitlines():
        if "warning" in line.lower():
            print("  ", line)
    print("  ->", os.path.join(OUT, out_name), "%.1f MB" %
          (os.path.getsize(os.path.join(OUT, out_name)) / 1048576))


def main():
    os.makedirs(OUT, exist_ok=True)
    admin = os.path.join(SRC, "admin.manifest")
    user = os.path.join(SRC, "user.manifest")
    write_text(admin, ADMIN_MANIFEST)
    write_text(user, USER_MANIFEST)

    zp = make_zip()
    if os.environ.get("SKIP_CSC") == "1":
        # 从 Python 里调 csc 写 uninstall.exe 会被系统拒绝，改用 bash compile.sh 编译
        print("SKIP_CSC=1：只打 payload.zip，exe 交给 compile.sh 编译")
        return
    uninst = os.path.join(OUT, "uninstall.exe")
    csc("uninstall.exe", [os.path.join(SRC, "Uninstall.cs")], admin)
    csc("Setup-test.exe", [os.path.join(SRC, "Setup.cs")], user,
        extra=["/resource:" + zp + ",payload.zip", "/resource:" + uninst + ",uninstall.exe"])
    csc("Setup.exe", [os.path.join(SRC, "Setup.cs")], admin,
        extra=["/resource:" + zp + ",payload.zip", "/resource:" + uninst + ",uninstall.exe"])


if __name__ == "__main__":
    main()
