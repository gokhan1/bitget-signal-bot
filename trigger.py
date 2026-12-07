#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
GitHub Actions workflow'unu DISARIDAN tetikler.
GitHub'in kendi cron'u ucretsiz hesaplarda guvenilir tetiklenmedigi icin
harici bir zamanlayici (cron-job.org, Cloudflare Worker, UptimeRobot) bu
scripti/dosyayi calistirir.

Kullanim:
    GH_PAT=github_pat_xxx python3 trigger.py
    GH_PAT=... GH_REPO=gokhan1/bitget-signal-bot python3 trigger.py
    GH_PAT=... GH_EVENT=repository_dispatch python3 trigger.py

Gereken PAT yetkisi: Actions -> Read and write (fine-grained) veya
public_repo (classic). Sadece BU repo icin.
"""
import json
import os
import sys
import urllib.error
import urllib.request

REPO = os.environ.get("GH_REPO", "gokhan1/bitget-signal-bot")
WORKFLOW = os.environ.get("GH_WORKFLOW", "signal.yml")
EVENT = os.environ.get("GH_EVENT", "workflow_dispatch")
TOKEN = os.environ.get("GH_PAT", "").strip()


def post(url, payload):
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode(),
        method="POST",
        headers={
            "Authorization": "Bearer " + TOKEN,
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "bitget-signal-bot-trigger",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode("utf-8", "replace")


def main():
    if not TOKEN:
        print("GH_PAT bos.")
        return 2
    if EVENT == "repository_dispatch":
        url = "https://api.github.com/repos/%s/dispatches" % REPO
        code, body = post(url, {"event_type": "run-bot"})
    else:
        url = ("https://api.github.com/repos/%s/actions/workflows/%s/dispatches"
               % (REPO, WORKFLOW))
        code, body = post(url, {"ref": "main"})
    if code in (204, 200, 201):
        print("OK %s -> tetiklendi (%s)" % (REPO, EVENT))
        return 0
    print("HATA %s: %s" % (code, body[:400]))
    return 1


if __name__ == "__main__":
    sys.exit(main())
