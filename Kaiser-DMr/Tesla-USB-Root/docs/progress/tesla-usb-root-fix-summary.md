# Tesla-USB-Root 优化记录（已完成）

- PR：https://github.com/Kaiser-DMr/Tesla-USB-Root/pull/1 — MERGED，merge commit `d32b6bb`
- 提交：`f9f7615`（安全加固）+ `abf32f0`（CI / v1.0.1 / id_rev 轮换）
- 标签：`v1.0.1` → `d32b6bb`
- 发布：https://github.com/Kaiser-DMr/Tesla-USB-Root/releases/tag/v1.0.1
- CI：PR run 51820349262 success（ubuntu + macos）；main run 51822542187 success（ubuntu + macos）
- 本地 main 已是 `d32b6bb`，工作区干净

## 已改

- 本地 HTTP API：`Host` / `Origin` / `Sec-Fetch-Site` 校验 + 每进程随机 `X-Tesla-USB-Root-Token`，POST 只收 `application/json`（`app.py` + `ui/index.html`）。
- fixip.sh：`?t=<随机 token>` 分发，无 token 404，HTTP 只绑所选网卡 IP（`bind_host`），`service_start` 轮换 `id_rev` 密钥。
- 失败写入：`needs_restore` 状态，阻止重试把负载当原扇区备份；`load_backups` / `find_active_backup` / `api_restore` 支持。
- 其它：`api_restore` 设备名比对、`api_unmount` 全程持锁、`api_rootssh_make_usb` 失败回滚服务、`car_kit.stage1_command` 非 ASCII URL 抛 KitError。
- 新增 `.github/workflows/ci.yml`（ubuntu-latest + macos-latest：compileall、unittest、JS/Shell 语法）。
- 版本：`app.py` / `ui/index.html` 1.0.0 → 1.0.1；README 指向 v1.0.1 资产。
- 新增 `tests/test_http_security.py` 等：**132 tests passed, 1 skipped**。

## v1.0.1 发布资产（5 个，SHA256SUMS 已校验）

- `Tesla-USB-Root-v1.0.1.zip` 2,451,194 B — `11f575f317dc55bb3aab7469ca40d3e54c7f0d5c725b2c03e79a402d24070368`
- `Tesla-USB-Root-v1.0.1.tar.gz` 2,435,376 B — `b7c62b491af8e4c3b2de746f672b3fc71f372e18409fe51bf3e327f00a24991b`
- `tailscale-kit-offline-1.106.6-amd64.tar.gz`（未变）
- `tailscale-kit-scripts-1.106.6.tar.gz`（未变）
- `SHA256SUMS.txt`

v1.0.0 旧包（63cf765 快照，缺 LICENSE）保留但已非 latest。重打的 v1.0.1 包含 LICENSE、新测试与 CI，解包后 132 tests 通过。
