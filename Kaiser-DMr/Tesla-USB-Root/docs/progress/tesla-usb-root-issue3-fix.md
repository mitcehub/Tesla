# Tesla-USB-Root issue #3 修复记录

- Issue：#3「无法连接本地服务 1.0.1 Windows问题」（z777za，2026-12-26 03:52Z）
- 结论：**确认是 v1.0.1 的 token 注入 bug，且不是 Windows 专属，全平台都有**。
- 修复 PR：#5 → 已合并，merge commit `b420a6b`（修复 commit `1b856d4`）
- 新版本：`v1.0.2` — https://github.com/Kaiser-DMr/Tesla-USB-Root/releases/tag/v1.0.2
- 已在 issue 下回复并关闭（COMPLETED）；v1.0.1 release 顶部已加 ⚠️ 提示。

## 根因

`app.py` 的 `UI_INDEX.read_text(...).replace("__TESLA_API_TOKEN__", API_TOKEN)` 是**全局 replace**。
`ui/index.html` 的 JS 里还有一句 `meta.content !== "__TESLA_API_TOKEN__"`，它也被换成了真 token，
条件永远为假 → 前端 `API_TOKEN` 永远是空字符串 → 所有 `/api/*` 请求被 403「请求令牌无效」。
（此前 `tests/test_http_security.py` 只断言 token 出现在 HTML 里，没断言只出现 1 次，所以没抓到。）

## 修改

- `app.py`: 只替换 `<meta name="tesla-api-token" content="__TESLA_API_TOKEN__">` 的 content 属性（literal replace, count=1）
- `ui/index.html`: JS 比较字面量拆成 `"__TESLA_API_" + "TOKEN__"`，避免被模板替换
- `tests/test_http_security.py`: `html.count(token) == 1` + JS 字面量断言
- 版本 1.0.1 → 1.0.2

## 验证

- 本地：132 tests passed, 1 skipped；模拟 JS 获取 token 非空。
- CI：PR #5 的 pull_request run 51899871891 success（ubuntu+macos）；main run 51900673742 success。
- v1.0.2 release 5 个 assets，`shasum -a 256 -c SHA256SUMS.txt` 全 OK：
  - zip 2,451,453 B / sha256 74551d7b…a484c
  - tar.gz 2,435,631 B / sha256 02b4ed43…bfc1a
