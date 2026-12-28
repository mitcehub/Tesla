#!/bin/bash
# 一键发布到 GitHub：创建仓库 → 上传文档/源码 → 创建 Release → 上传 IPA 附件
# 用法: GH_TOKEN=ghp_xxx ./publish.sh [public|private]
set -euo pipefail

OWNER="981773252"
REPO="${REPO:-tesla-root-ios-live-camera-ipa}"
VISIBILITY="${1:-public}"
TITLE="特斯拉root-手机iPhone的iOS开启远程实时摄像头功能栏，安装包ipa"
TAG="v5"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
IPA_DIR="${IPA_DIR:-$ROOT/../../ios-livecam/out}"
API="https://api.github.com"

: "${GH_TOKEN:?请先设置 GH_TOKEN（GitHub Personal Access Token，需 repo 权限）}"

auth() { curl -sS -H "Authorization: Bearer $GH_TOKEN" -H "Accept: application/vnd.github+json" "$@"; }

echo "== 检查账号 =="
auth "$API/user" | python3 -c "import json,sys; d=json.load(sys.stdin); print('登录为', d.get('login'), '|', d.get('message',''))"

echo "== 创建仓库 $OWNER/$REPO ($VISIBILITY) =="
STATUS=$(auth -o /tmp/gh_create.json -w "%{http_code}" -X POST "$API/user/repos" \
  -d "{\"name\":\"$REPO\",\"description\":\"$TITLE\",\"private\":$( [ "$VISIBILITY" = private ] && echo true || echo false ),\"has_issues\":true,\"has_wiki\":false}" )
[ "$STATUS" = "201" ] || [ "$STATUS" = "422" ] || { echo "创建失败 ($STATUS):"; cat /tmp/gh_create.json; exit 1; }
echo "HTTP $STATUS"

echo "== 上传仓库文件（Contents API）=="
python3 - "$ROOT" "$OWNER" "$REPO" "$GH_TOKEN" <<'PY'
import base64, json, os, sys, urllib.request
root, owner, repo, token = sys.argv[1:5]
skip = {'.git', '.gitignore', 'release'}
files = []
for dp, dns, fns in os.walk(root):
    dns[:] = [d for d in dns if d not in skip]
    for fn in fns:
        p = os.path.join(dp, fn)
        rel = os.path.relpath(p, root)
        if rel.startswith('release/'): continue
        files.append((rel, p))
for rel, p in sorted(files):
    data = open(p, 'rb').read()
    body = json.dumps({"message": "docs: " + rel, "content": base64.b64encode(data).decode()}).encode()
    req = urllib.request.Request(
        f"https://api.github.com/repos/{owner}/{repo}/contents/{rel}",
        data=body, method="PUT",
        headers={"Authorization": "Bearer " + token, "Accept": "application/vnd.github+json",
                 "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            print("  OK", rel, r.status)
    except Exception as e:
        print("  FAIL", rel, e)
PY

echo "== 创建 Release $TAG =="
auth -o /tmp/gh_rel.json -X POST "$API/repos/$OWNER/$REPO/releases" \
  -d "{\"tag_name\":\"$TAG\",\"name\":\"$TITLE\",\"body\":\"Tesla App iOS 4.63.5 中国区实时摄像头入口 + 钥匙串修复注入程序。安装教程见 README.md\",\"draft\":false,\"prerelease\":false}" >/dev/null
REL_ID=$(python3 -c "import json; print(json.load(open('/tmp/gh_rel.json'))['id'])")
echo "release id=$REL_ID"

echo "== 上传 Release 附件（大文件，可能耗时）=="
for f in "$IPA_DIR/Tesla-4.63.5-LiveCam-v5.ipa" "$IPA_DIR/Tesla-4.63.5-LiveCam-v5.zip"; do
  [ -f "$f" ] || { echo "缺少 $f，跳过"; continue; }
  n=$(basename "$f")
  echo "  上传 $n ($(du -h "$f" | cut -f1))"
  curl -sS --fail --progress-bar -X POST \
    -H "Authorization: Bearer $GH_TOKEN" -H "Content-Type: application/octet-stream" \
    --data-binary "@$f" \
    "https://uploads.github.com/repos/$OWNER/$REPO/releases/$REL_ID/assets?name=$n" \
    -o /tmp/gh_asset.json
done

echo
echo "完成: https://github.com/$OWNER/$REPO"
echo "下载: https://github.com/$OWNER/$REPO/releases/tag/$TAG"
