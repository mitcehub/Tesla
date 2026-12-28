#!/bin/bash
# 用 macOS Command Line Tools 的 clang 交叉编译 arm64 iOS 注入 dylib，无需 iOS SDK。
set -euo pipefail
cd "$(dirname "$0")"

SDK=$(xcrun --show-sdk-path)
echo "SDK: $SDK"

clang -target arm64-apple-ios17.0 \
  -isysroot "$SDK" \
  -I. -fPIC -O2 -dynamiclib \
  -Wl,-install_name,@executable_path/TeslaKeychainFix.dylib \
  -o TeslaKeychainFix.dylib hook.c \
  -Wl,-undefined,dynamic_lookup \
  -Wl,-platform_version,ios,17.0,17.0 \
  2>&1 | grep -v "using sysroot\|Wincompatible-sysroot\|deprecated on iOS\|linking in dylib" || true

file TeslaKeychainFix.dylib
otool -l TeslaKeychainFix.dylib | grep -A3 "LC_ID_DYLIB" | grep name
echo "undefined symbols:"; nm -u TeslaKeychainFix.dylib || true
echo "OK -> $(pwd)/TeslaKeychainFix.dylib"
