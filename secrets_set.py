#!/usr/bin/env python3
# -*- coding: utf-8 */
"""
GitHub repo secret'larini API ile yazar (GitHub Secrets API, libsodium sealed box).
ctypes ile sistemdeki libsodium.so.23 cagrilir -> ek paket gerekmez.

Kullanim:
  GH_PAT=github_pat_xxx python3 secrets_set.py --repo gokhan1/bitget-signal-bot
"""
import argparse
import base64
import ctypes
import ctypes.util
import json
import os
import sys
import urllib.error
import urllib.request

API = "https://api.github.com"


def _lib():
    path = ctypes.util.find_library("sodium") or "libsodium.so.23"
    lib = ctypes.CDLL(path)
    if lib.sodium_init() < 0:
        raise RuntimeError("sodium_init basarisiz")
    lib.crypto_box_seal.restype = ctypes.c_int
    lib.crypto_box_seal.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                   ctypes.c_ulonglong, ctypes.c_char_p]
    lib.crypto_box_seal_open.restype = ctypes.c_int
    lib.crypto_box_seal_open.argtypes = [ctypes.c_char_p, ctypes.c_char_p,
                                         ctypes.c_ulonglong, ctypes.c_char_p,
                                         ctypes.c_char_p]
    return lib


def seal(message: bytes, public_key: bytes) -> bytes:
    """NaCl sealed box (crypto_box_seal) -> 48 bayt ek + sifreli metin."""
    lib = _lib()
    buf = ctypes.create_string_buffer(len(message) + 48)
    rc = lib.crypto_box_seal(buf, message, len(message), public_key)
    if rc != 0:
        raise RuntimeError("crypto_box_seal basarisiz: %d" % rc)
    return buf.raw[: len(message) + 48]


def seal_open_roundtrip(message: bytes, public_key: bytes, private_key: bytes) -> bytes:
    lib = _lib()
    ct = seal(message, public_key)
    buf = ctypes.create_string_buffer(len(ct))
    rc = lib.crypto_box_seal_open(buf, ct, len(ct), public_key, private_key)
    if rc != 0:
        raise RuntimeError("seal_open basarisiz")
    return buf.raw[: len(message)]


def api(url, method="GET", payload=None, token=None):
    data = json.dumps(payload).encode() if payload is not None else None
    req = urllib.request.Request(
        url, data=data, method=method,
        headers={"Authorization": "Bearer " + token,
                 "Accept": "application/vnd.github+json",
                 "X-GitHub-Api-Version": "2022-11-28",
                 "User-Agent": "bitget-signal-bot-setup"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = resp.read().decode("utf-8", "replace")
            return resp.status, (json.loads(body) if body else {})
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            body = json.loads(body)
        except Exception:
            pass
        return exc.code, body


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", required=True)
    ap.add_argument("--token", default=os.environ.get("GH_PAT", ""))
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args()

    if args.selftest:
        from cryptography.hazmat.primitives.asymmetric.x25519 import (
            X25519PrivateKey, X25519PublicKey)
        from cryptography.hazmat.primitives.serialization import (
            Encoding, PublicFormat, PrivateFormat, NoEncryption)
        sk = X25519PrivateKey.generate()
        pk = sk.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
        msg = b"test-1234"
        back = seal_open_roundtrip(msg, pk, sk.private_bytes(
            Encoding.Raw, PrivateFormat.Raw, NoEncryption()))
        print("sealed box round-trip:", "OK" if back == msg else "FAIL", back)
        return 0 if back == msg else 1

    if not args.token:
        print("GH_PAT gerekli")
        return 2

    code, keydata = api("%s/repos/%s/actions/secrets/public-key" % (API, args.repo),
                        token=args.token)
    if code != 200:
        print("public-key hatasi %s: %s" % (code, str(keydata)[:300]))
        return 1
    key_id = keydata["key_id"]
    pk = base64.b64decode(keydata["key"])

    secrets = {
        "TELEGRAM_BOT_TOKEN": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "TELEGRAM_CHAT_IDS": os.environ.get("TELEGRAM_CHAT_IDS", ""),
        "ACCOUNT_USD": os.environ.get("ACCOUNT_USD", "1000"),
        "RISK_PCT": os.environ.get("RISK_PCT", "1.0"),
        "LEVERAGE": os.environ.get("LEVERAGE", "25"),
        "COOLDOWN_HOURS": os.environ.get("COOLDOWN_HOURS", "6"),
    }
    ok = 0
    for name, value in secrets.items():
        if not value:
            continue
        enc = base64.b64encode(seal(value.encode(), pk)).decode()
        code, body = api("%s/repos/%s/actions/secrets/%s" % (API, args.repo, name),
                        method="PUT",
                        payload={"encrypted_value": enc, "key_id": key_id},
                        token=args.token)
        if code in (201, 204):
            print("  secret yazildi: %s" % name)
            ok += 1
        else:
            print("  HATA %s %s: %s" % (name, code, str(body)[:200]))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
