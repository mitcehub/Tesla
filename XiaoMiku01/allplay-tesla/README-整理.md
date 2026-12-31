# XiaoMiku01/allplay-tesla · 整理索引

> 统一命名：每个仓库根目录内均为 `README-整理.md`，工作区根目录为 `README.md`。本文件为本地整理新增，未改动上游源码。

## 1. 基本信息

| 项目 | 内容 |
|---|---|
| 源地址 | https://github.com/XiaoMiku01/allplay-tesla |
| 本地路径 | `C:/Users/Ming/Desktop/特斯拉/XiaoMiku01/allplay-tesla` |
| 定位 | 直接运行在特斯拉车机上的无线 CarPlay（无需外接盒子），含 AirPlay / DLNA 驻车投屏、OTA 屏蔽与服务模式地理围栏解除 |
| 语言 / 许可 | C++ / CMake / GPL-3.0（附 `LICENSE`） |
| 规模 | 465 个受跟踪文件（约 17 MB） |
| 最近提交 | `37a2c25 2026-12-31`（增加 2026.26.300.12 构建配置） |
| 发布产物 | 无 GitHub Release |

## 2. 目录速查

```
allplay-tesla/
├── README.md / DEVELOPMENT.md / AI_AGENT_GUIDE.md / OFFSETS.md   使用、开发、AI 适配与偏移说明
├── LICENSE                       GPL-3.0
├── CMakeLists.txt / Dockerfile
├── assets/                       logo、demo.gif、app.conf 等
├── cmake/                        AppBox / buildids / layout 与固件版本 2026.2.11、2026.26.300.12 配置
├── core/                         bplist、common、crypto（AES-CTR/ChaCha20-Poly1305/Ed25519/SRP6a 等）、platform、port、projection/
├── src/                          common、plugin、receiver、rootd（新增 rootd_service.c/.h）、supervisor、usb、view
├── host/                         media、software
├── platform/posix/
├── special/                      appbox-inject、legacy
├── scripts/                      build.sh、build-ffmpeg.sh 等编译脚本
├── tests/ / tools/ / third_party/
```

## 3. 关键要点

1. **运行方式**：车机端原生进程，不需要额外 CarPlay 盒子或转接设备；配对一次后 iPhone 靠近自动重连，支持全屏/分屏与双指手势、方向盘按键映射、驻车 P 挡下的 AirPlay / DLNA 投屏。
2. **固件与硬件绑定**：当前偏移量仅适用于 **AMD 车型、CN 构建版、固件 2026.26.200.11**；ATOM 车型暂未适配；Qt 头文件必须与固件一致（Qt 4.8.7），项目不提供头文件。最新提交新增 `cmake/2026.26.300.12/` 的 AppBox / buildids / layout 配置（README 适配说明仍以 200.11 为准）。
3. **构建部署**：`./scripts/build-ffmpeg.sh` → `export QT4_INCLUDE=...` → `./scripts/build.sh`（macOS 自动走 Docker）→ `cmake --install` 打包 → 整个 `dist/allplay-tesla` 复制到车机 `/tmp/allplay-tesla`（路径不可改）→ `/tmp/allplay-tesla/restart_media.sh` 启动。
4. **临时性**：程序放 `/tmp`，对系统目录的改动为临时 `mount --bind`，车机重启后恢复原状、需重新部署，配对状态也可能丢失。
5. **高级功能**：默认开启的 AllPlay 后台服务可屏蔽 OTA 下载提示、云端 `Rboot` / `PROC_ICE_X_REBOOT` 强制重启任务，并修复了唤醒恢复热点时原厂自动关闭 Wi-Fi、TCU 热点开启 SIM 流量共享后无法上网等问题；另有「解除服务模式地理围栏」开关与固定窗口大小开关，均可在设置页关闭。
6. **MFi 身份**：可选，车机有可用 MFi 芯片时自动使用；否则需自备合法授权的 `identity.pk8` 与 `certificate.p7b` 放入 `identity/`。

## 4. 注意事项

1. **需要 root**：运行本项目必须已有车机 root 权限，本项目不提供获取方法。
2. **禁止分发私钥**：打包产物若含 MFi 私钥（`identity.pk8`）切勿分享；README 有明确警告。
3. **安全影响**：屏蔽 OTA 可能影响车辆安全更新，解除地理围栏可能影响车辆安全，需自行判断。
4. **GPL-3.0**：二次分发须遵守 GPL-3.0 协议。
5. **兼容性**：车型硬件差异大，无法保证适配所有车辆；项目提供 `AI_AGENT_GUIDE.md` 辅助按日志自行适配。

## 5. 关联文档

- 工作区总览：`../../README.md`
- 上游说明：`README.md`、`DEVELOPMENT.md`、`AI_AGENT_GUIDE.md`、`OFFSETS.md`
- 同类项目：`../../ZZctines/carplay-qca-tesla/README-整理.md`
