#!/usr/bin/env bash
# GitHub'a tek komutla yayinlama: repo olustur -> push -> secret'lari yaz.
# Kullanim:  GH_PAT=github_pat_xxx ./deploy.sh
set -euo pipefail
REPO_NAME="${GH_REPO_NAME:-bitget-signal-bot}"
DESCRIPTION="${GH_REPO_DESC:-Bitget USDT-FUTURES sinyal botu (GitHub Actions + Telegram)}"
VISIBILITY="${GH_REPO_VISIBILITY:-public}"

: "${GH_PAT:?GH_PAT gerekli (fine-grained: Actions RW + Secrets RW / classic: public_repo+workflow)}"

echo "== 1/4 Kimlik dogrulama =="
curl -sS -H "Authorization: Bearer ${GH_PAT}" -H "Accept: application/vnd.github+json" \
  https://api.github.com/user | python3 -c "import json,sys; d=json.load(sys.stdin); print('  oturum:', d.get('login'), '| tip:', d.get('type'))"

echo "== 2/4 Repo =="
CODE=$(curl -sS -o /tmp/repo.json -w '%{http_code}' -X POST \
  -H "Authorization: Bearer ${GH_PAT}" -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  https://api.github.com/user/repos \
  -d "{\"name\":\"${REPO_NAME}\",\"description\":\"${DESCRIPTION}\",\"private\":$( [ "${VISIBILITY}" = "private" ] && echo true || echo false ),\"auto_init\":false}")
if [ "${CODE}" = "201" ]; then
  echo "  olusturuldu: https://github.com/$(python3 -c "import json;print(json.load(open('/tmp/repo.json'))['full_name'])")"
elif [ "${CODE}" = "422" ]; then
  echo "  repo zaten var, devam ediliyor"
else
  echo "  HATA ${CODE}:"; head -c 400 /tmp/repo.json; echo; exit 1
fi

echo "== 3/4 Push =="
cat > /tmp/askpass.sh <<'EOF'
#!/bin/bash
case "$1" in
  *sername*) echo "x-access-token" ;;
  *) echo "$GH_PAT" ;;
esac
EOF
chmod +x /tmp/askpass.sh
git push -u "https://github.com/${GH_REPO_FULL_NAME:-gokhan1/${REPO_NAME}}.git" main
rm -f /tmp/askpass.sh

echo "== 4/4 Secrets =="
python3 secrets_set.py --repo "${GH_REPO_FULL_NAME:-gokhan1/${REPO_NAME}}" ||   echo "  (secret'lar API ile yazilamadi -> README'deki 2 sekmeyi elle ekle)"
echo "== TAMAM =="
