#!/usr/bin/env bash
# 编译安装器（bash 下调用 csc 才稳定；从 Python 里调 csc 写 uninstall.exe 会被拒）
set -u
CSC="/c/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe"
FW='C:\Windows\Microsoft.NET\Framework64\v4.0.30319'
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/../.." && pwd)"                  # 仓库根目录
BUILD="${CC_BUILD:-$ROOT/build/installer_build}"   # 与 build_exe_step*.py 的产物目录一致
OUT="$(cygpath -w "$BUILD/out")"
SRC="$(cygpath -w "$HERE")"
ICON="$(cygpath -w "$ROOT/2.0.0/static/favicon.ico")"
PAYLOAD="$OUT\payload.zip"
UNINST="$OUT\uninstall.exe"

REFS=(/r:"$FW\\System.dll" /r:"$FW\\System.Core.dll" /r:"$FW\\System.Drawing.dll"
      /r:"$FW\\System.Windows.Forms.dll" /r:"$FW\\System.IO.Compression.dll"
      /r:"$FW\\System.IO.Compression.FileSystem.dll")
BASE=(/nologo /target:winexe /platform:anycpu /optimize+ /codepage:65001)

run() {
  local name="$1"; shift
  echo "== 编译 $name =="
  "$@" 2>&1 | grep -v "^$" | head -20
  local rc=${PIPESTATUS[0]}
  if [ ! -f "$BUILD/out/$name" ]; then
    echo "!! 编译失败：$name"; return 1
  fi
  echo "   -> $(ls -la "$BUILD/out/$name" | awk '{print $5" bytes"}')"
}

run uninstall.exe "$CSC" "${BASE[@]}" /win32icon:"$ICON" /win32manifest:"$SRC\\admin.manifest" \
    "${REFS[@]}" /out:"$OUT\\uninstall.exe" "$SRC\\Uninstall.cs" || exit 1

RES=(/resource:"$PAYLOAD",payload.zip /resource:"$UNINST",uninstall.exe)

run Setup-test.exe "$CSC" "${BASE[@]}" /win32icon:"$ICON" /win32manifest:"$SRC\\user.manifest" \
    "${REFS[@]}" "${RES[@]}" /out:"$OUT\\Setup-test.exe" "$SRC\\Setup.cs" || exit 1

run Setup.exe "$CSC" "${BASE[@]}" /win32icon:"$ICON" /win32manifest:"$SRC\\admin.manifest" \
    "${REFS[@]}" "${RES[@]}" /out:"$OUT\\Setup.exe" "$SRC\\Setup.cs" || exit 1

ls -la "$BUILD/out"
