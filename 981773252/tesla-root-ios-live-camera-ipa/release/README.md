# Releases 附件说明

> 🚨 **下载前请先完成车机侧刷入**：[tesla-cn-live-camera-mod](https://github.com/981773252/tesla-cn-live-camera-mod) → 车机 root shell 执行 `sh /tmp/car/apply_all.sh` → 开启哨兵模式与「通过手机应用程序查看摄像头」，**然后再签名安装本仓库的 IPA**。详见 [README 第四章](../README.md#四前置车机侧先刷入务必先做)。车机未就绪会导致「入口有、画面没有」。

GitHub 普通仓库文件上限 100 MB，成品 IPA（649 MB）**只能作为 Release 附件**提供，不能提交进 git。本仓库的 git 历史里不含任何 Tesla 二进制文件。

## 附件清单

| 文件 | 大小 | 内容 |
|---|---|---|
| `Tesla-4.63.5-LiveCam-v5.ipa` | 649 MB | 打好补丁的成品包，用于轻松签导入 |
| `Tesla-4.63.5-LiveCam-v5.zip` | 649 MB | 隔空投送用；zip 根目录含上面这个 IPA + `TeslaKeychainFix.dylib` |

zip 用 `zip -0`（不压缩）打包，因为 IPA 本身已是 zip，再压只是白费时间，iPhone 上「文件」App 解压也更快。

## 校验

```bash
md5 -q Tesla-4.63.5-LiveCam-v5.ipa        # 打包后的 IPA
unzip -tq Tesla-4.63.5-LiveCam-v5.ipa
unzip -p Tesla-4.63.5-LiveCam-v5.ipa Payload/TeslaV4Unreal.app/main.jsbundle | md5
# 期望 4306efc42e047554a87ccfbd95469e93
```

## 上传命令（维护者用）

```bash
gh release create v5 \
  --title "特斯拉root-手机iPhone的iOS开启远程实时摄像头功能栏，安装包ipa" \
  --notes "Tesla App iOS 4.63.5 中国区实时摄像头入口 + 钥匙串修复注入程序" \
  Tesla-4.63.5-LiveCam-v5.ipa Tesla-4.63.5-LiveCam-v5.zip
```

> 单个 Release asset 上限 2 GB，649 MB 可直接上传；上传大文件建议使用 `gh`（GitHub CLI）而非浏览器。
