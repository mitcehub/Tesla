# Tesla-USB-Root：中国大陆「远程哨兵 / 实时摄像头」原理笔记

已把截图内容提取并加进项目 `main`：

- PR #6（merge `107d992`）：新增 `docs/webcam-locale-patch.md`，README 新增「附：中国大陆『远程哨兵 / 实时摄像头』原理（hasWebcamLocale 补丁）」小节并链接
- PR #7（merge `4391927`）：按第二张截图补充「还要开 `FEATURE_CamViewerServiceEnabled`」到文档与 README

## 提取到的 hasWebcamLocale 补丁内容

| 文件 | 车机路径 | 文件偏移 | 函数 |
| --- | --- | --- | --- |
| GUI 库 | `/usr/tesla/UI/lib/libQtCarGUI.so.1.0.0` | `0x3736ba0`（57895840） | `VehicleUtils::hasWebcamLocale()` |
| VAPI 库 | `/usr/tesla/UI/lib/libQtCarVAPI.so.1.0.0` | `0x6ed0c0`（7262400） | `VehicleUtils::hasWebcamLocale()` |
| QtCarServer | 动态查找（通常 `/usr/tesla/UI/bin/QtCarServer`） | `0xb7f2e0`（12055264） | 同一函数的 Server 副本 |

三个二进制各改一处函数入口，原字节相同，全部替换为 `b0 01 c3 90 90`（`mov al,1; ret; nop; nop`）→ 函数恒返回 true。

## 第二张截图：还要开的配置开关

`FEATURE_CamViewerServiceEnabled`（功能开关 / 娱乐/媒体 → 摄像头实时查看服务）**也要打开为 true**。
截图显示车机当前值为「关 (false)」、初读值尚未读取车机；在「车机 Root SSH → ② 车机配置开关」里选中后点「已打开 (true)」。
同屏参考：`FEATURE_webcamEnabled`、`FEATURE_SentryMode`、`FEATURE_cameraEnabled`。
