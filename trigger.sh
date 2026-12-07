#!/usr/bin/env bash
# Disaridan tetikleme (curl). Kullanim: GH_PAT=xxx ./trigger.sh
set -euo pipefail
REPO="${GH_REPO:-gokhan1/bitget-signal-bot}"
WORKFLOW="${GH_WORKFLOW:-signal.yml}"
: "${GH_PAT:?GH_PAT gerekli}"

curl -sS -X POST \
  -H "Authorization: Bearer ${GH_PAT}" \
  -H "Accept: application/vnd.github+json" \
  -H "X-GitHub-Api-Version: 2022-11-28" \
  -H "User-Agent: bitget-signal-bot-trigger" \
  "https://api.github.com/repos/${REPO}/actions/workflows/${WORKFLOW}/dispatches" \
  -o /dev/null -w "HTTP %{http_code}\n"
