#!/bin/sh
# 构建 RootSSH.app（编译 SwiftUI + 打包脚本/依赖 + ad-hoc 签名）
set -e
cd "$(dirname "$0")"
APP="app/RootSSH.app"
BIN="app/RootSSH/main.swift app/RootSSH/DiskWriter.swift"
SCRIPTS="$APP/Contents/Resources/scripts"

echo "[1/5] 编译 SwiftUI ..."
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
# 目标 macOS 13.0：deployment target 不能跟着本机 SDK 走（2026 的 Xcode 26 默认
# 产物 minos 26.0，macOS 15 直接拒绝启动）。同时出 arm64 + x86_64 做 universal。
DEPLOY=13.0
SDK="$(xcrun --show-sdk-path)"
BIN_ARM="$(mktemp -u).arm64"
BIN_X86="$(mktemp -u).x86_64"
swiftc -swift-version 5 -parse-as-library -O \
    -target arm64-apple-macosx$DEPLOY -sdk "$SDK" \
    -framework SwiftUI -framework AppKit $BIN -o "$BIN_ARM"
swiftc -swift-version 5 -parse-as-library -O \
    -target x86_64-apple-macosx$DEPLOY -sdk "$SDK" \
    -framework SwiftUI -framework AppKit $BIN -o "$BIN_X86"
lipo -create "$BIN_ARM" "$BIN_X86" -output "$APP/Contents/MacOS/RootSSH"
rm -f "$BIN_ARM" "$BIN_X86"

echo "[2/5] 拷贝后端脚本 ..."
mkdir -p "$SCRIPTS"
cp agent_server.py rev_ssh_server.py fixip.template.sh a.sh \
   usbdisk.py netinfo.py make_fixip.py make_usb.py car_config.py catalog.tsv \
   mcu_mod.py qtcarserver.py car_patch.py tesla_groups.py \
   sr_enhance.py lane_smooth_data.py eap_mod.py restore.py trs_state.py \
   lvm_usb.py "$SCRIPTS/"
cp -R ssh "$SCRIPTS/"
cp -R lvm "$SCRIPTS/"

echo "[3/5] 安装运行依赖到 _vendor ..."
.venv/bin/pip install -q --target "$SCRIPTS/_vendor" asyncssh
find "$SCRIPTS/_vendor" -name '__pycache__' -type d -exec rm -rf {} + 2>/dev/null || true

echo "[4/5] Info.plist + 图标 ..."
cp app/Info.plist "$APP/Contents/Info.plist"
cp AppIcon.icns "$APP/Contents/Resources/AppIcon.icns"

echo "[5/5] 签名（持久证书，保证 TCC 授权跨版本有效）..."
if [ -x "$(dirname "$0")/sign.sh" ]; then
    sh "$(dirname "$0")/sign.sh" "$APP"
else
    echo "  ⚠️ 找不到 sign.sh，退回 ad-hoc 签名（每次重建都会让「完全磁盘访问」授权失效）"
    codesign --force --deep --sign - "$APP"
fi
codesign --verify --verbose=2 "$APP" 2>&1 | tail -2
echo "  · designated requirement:"
codesign -d -r- "$APP" 2>&1 | tail -1

echo "[✓] 构建完成: $APP"
du -sh "$APP"
