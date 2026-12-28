# dylib/ — 钥匙串修复注入程序

| 文件 | 说明 |
|---|---|
| `TeslaKeychainFix.dylib` | 预编译成品，arm64 iOS 17.0，65 KB，可直接拿去轻松签「添加注入 → Dylib 文件」 |
| `hook.c` | 源码 |
| `build.sh` | 编译脚本（macOS Command Line Tools 即可，不需要 iOS SDK） |

## 解决什么问题

免费个人 Apple ID 用轻松签 / ESign 重签脱壳 IPA 时，原包的 `keychain-access-groups` 被剥掉，Tesla 把登录 token 和手机钥匙密钥写进 `<TeamID>.xxx.SharedKeychainAccess` 会报 `-34018`：

- 每次冷启动退出 App 都要重新登录
- 手机钥匙行显示「启动蓝牙以便使用手机钥匙」，无法设置

## 原理

Tesla 主程序使用 **dyld chained fixups**（`LC_DYLD_CHAINED_FIXUPS`，没有传统 `__la_symbol_ptr`），普通 fishhook 在这里不生效。本 dylib 在 constructor 里直接改写 `__DATA_CONST,__got` 中已绑定的 4 个 `SecItem*` 指针（只改数据页，COW 允许），把它们指向自己的 hook 函数：

- `SecItemAdd` — 槽位 `0x3b7a808`（相对 Mach-O 头）
- `SecItemCopyMatching` — `0x3b7a810`
- `SecItemDelete` — `0x3b7a818`
- `SecItemUpdate` — `0x3b7a820`

hook 从参数字典中移除 `kSecAttrAccessGroup`（`"agrp"`）键，Security.framework 回退到默认钥匙串组（`application-identifier`，任何签名都有），绕开未授权的 `.SharedKeychainAccess` 组。

槽位偏移由 `dyld_info -fixups` 静态解出，重签名不会改变，因此不需要知道你的 Team ID、不需要改 entitlements、不需要越狱。

## 编译

```bash
./build.sh
```

等价命令：

```bash
SDK=$(xcrun --show-sdk-path)
clang -target arm64-apple-ios17.0 -isysroot "$SDK" -I. -fPIC -O2 -dynamiclib \
  -Wl,-install_name,@executable_path/TeslaKeychainFix.dylib \
  -o TeslaKeychainFix.dylib hook.c \
  -Wl,-undefined,dynamic_lookup -Wl,-platform_version,ios,17.0,17.0
```

用 macOS 的 clang 交叉编译到 arm64 iOS，`-Wl,-undefined,dynamic_lookup` 避免链接 SDK 中不存在的符号。编译后可用 `file` / `otool -l` / `nm -u` 检查。

## 使用

1. 轻松签 → 插件库 → **添加注入 → Dylib 文件** → 选本 dylib
2. 目标选**主程序 Tesla**（不是扩展）
3. 重新签名 → 卸载旧包 → 安装

「权限」页保持默认，**不要**导入 entitlements plist，也不要选「保留原包权限」，两条路不要混用。

## 回退

注入后若闪退，去掉该 dylib 重签即可，**IPA 本身一个字节没改**，零成本回退。

若你用的是付费开发者账号 / TrollStore，能保留原包完整 entitlements，可以不用这个 dylib。
