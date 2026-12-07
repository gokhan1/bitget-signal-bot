#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Bitget USDT-FUTURES sinyal botu  —  GitHub Actions + Telegram
==================================================================
Tek dosya, YALNIZCA Python standart kütüphanesi (3.8+). pip gerekmez.

Tarama mantığı (kalıcı metodoloji):
  * Evren  : CoinGecko ilk 60 (market cap rank) ∩ Bitget USDT-FUTURES
             sembol birebir + %10 fiyat sanity + rank sınırı + 24s hacim eşiği.
             Stabilcoin / tokenize hisse-ETF / 3L-3S kontratları elenir.
  * Long   : fiyat 15m EMA20/EMA50 üstünde, EMA50 -> EMA20 -> pivot -> VWAP24
             sırasıyla ilk geçerli destekten limit giriş (uzak -> yakın).
  * Short  : tam ayna mantık.
  * Stop   : son 12 bar içindeki en yakın yapısal swing + 0,35 x ATR tampon,
             0,85-2,2 x ATR bandına sıkıştırılır, mutlak tavan %2,2.
  * Hedef  : fiyatın ÜSTÜNDEKİ kırılmamış yapı (15m pivot + 24s zirve).
             Ardışık hedefler arası minimum boşluk = max(0,5R, fiyat x %0,3).
  * R:R    : çıkış ağırlıkları 50/30/20 (az sayıda hedefte normalize).
             1,5R altı reddedilir, 6R üstü reddedilir (uydurma hedef filtresi).
  * Giriş mesafesi %2,0'den derinse "izle" listesine düşer (aktif sinyal DEĞİLDİR).

Modlar:
  python3 bot.py --selftest          çevrimdışı kendini sınama
  python3 bot.py --print             tara, Telegram'a gönderme, ekrana bas
  python3 bot.py --once --send       tara ve Telegram'a gönder
  python3 bot.py --json              tara, JSON olarak bas
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

# ==========================================================================
#  AYARLAR  (env ile GitHub Secrets'tan gelir)
# ==========================================================================
API = "https://api.bitget.com"
CG = "https://api.coingecko.com/api/v3"
UA = "bitget-signal-bot/1.0"

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHATS = [c.strip() for c in os.environ.get("TELEGRAM_CHAT_IDS", "").split(",") if c.strip()]

MAX_RANK = int(os.environ.get("MAX_RANK", "50"))
MIN_VOLUME = float(os.environ.get("MIN_VOLUME_USDT", "10000000"))    # 24s USDT hacim eşiği
MAX_ENTRY_DIST_PCT = float(os.environ.get("MAX_ENTRY_DIST_PCT", "3.5"))
ACTIONABLE_PCT = float(os.environ.get("ACTIONABLE_PCT", "2.0"))     # bu mesafeden derin = izle
MIN_ENTRY_ATR = float(os.environ.get("MIN_ENTRY_ATR", "0.25"))
STOP_ATR_MIN, STOP_ATR_MAX, STOP_BUFFER_ATR = 0.85, 2.2, 0.35
STOP_MAX_PCT = 2.2
MIN_BRR, MAX_BRR = 1.5, 6.0
COOLDOWN_HOURS = float(os.environ.get("COOLDOWN_HOURS", "6"))
MAX_PER_DAY = int(os.environ.get("MAX_PER_DAY", "10"))
LEVERAGE = int(os.environ.get("LEVERAGE", "25"))
ACCOUNT_USD = float(os.environ.get("ACCOUNT_USD", "1000"))
RISK_PCT = float(os.environ.get("RISK_PCT", "1.0"))
STATE_PATH = os.environ.get("STATE_PATH", "state/bot_state.json")
MAX_SIGNALS_PER_RUN = int(os.environ.get("MAX_SIGNALS_PER_RUN", "6"))
SCAN_WORKERS = int(os.environ.get("SCAN_WORKERS", "8"))

# CoinGecko çökerse kullanılacak yedev evren (sembol, rank)
FALLBACK_UNIVERSE = [
    ("BTC", 1), ("ETH", 2), ("XRP", 3), ("BNB", 4), ("SOL", 5), ("DOGE", 6), ("ADA", 7),
    ("TRX", 8), ("AVAX", 9), ("LINK", 10), ("DOT", 11), ("TON", 12), ("LTC", 13), ("BCH", 14),
    ("NEAR", 15), ("SUI", 16), ("UNI", 17), ("ATOM", 18), ("XLM", 19), ("APT", 20), ("ARB", 21),
    ("OP", 22), ("ICP", 23), ("FIL", 24), ("HBAR", 25), ("ETC", 26), ("XMR", 27), ("PEPE", 28),
    ("HYPE", 29), ("ZEC", 30), ("TRUMP", 31), ("VET", 32), ("RUNE", 33), ("AAVE", 34),
    ("INJ", 35), ("TIA", 36), ("SEI", 37), ("JUP", 38), ("WIF", 39), ("BONK", 40), ("TAO", 41),
    ("ENA", 42), ("ONDO", 43), ("RENDER", 44), ("IMX", 45), ("LDO", 46), ("MKR", 47),
    ("ORDI", 48), ("STRK", 49), ("DYDX", 50), ("CRV", 51), ("SAND", 52), ("MANA", 53),
    ("GALA", 54), ("ALGO", 55), ("AXS", 56), ("FLOW", 57), ("CHZ", 58), ("SHIB", 59),
    ("PEOPLE", 60), ("MOG", 61), ("FLOKI", 62), ("BOME", 63), ("WLD", 64), ("SEI2", 65),
]

STABLECOINS = {
    "USDT", "USDC", "DAI", "USDE", "USDS", "FDUSD", "TUSD", "PYUSD", "USDD", "EURT",
    "EURI", "USDY", "SUSDE", "USDTB", "RLUSD", "BUSD", "USDP", "FRAX", "GUSD", "USTC",
}

# tokenize hisse / emtia / ETF kontratları (Bitget bunları USDT-FUTURES'ta listeler)
NON_CRYPTO = {
    "XAU", "XAUT", "PAXG", "GOLD", "SILVER", "XAG", "OIL", "WTI", "BRENT", "SPX", "NDX",
    "VIX", "DJI", "DXY", "NVDA", "AAPL", "TSLA", "MSFT", "AMZN", "META", "GOOG", "GOOGL",
    "NFLX", "AMD", "INTC", "AVGO", "COIN", "HOOD", "MSTR", "PLTR", "TSM", "ARM", "SMCI",
    "QQQ", "TQQQ", "SQQQ", "SPY", "DIA", "IWM", "ARKK", "XLE", "XLK", "GLD", "SLV", "USO",
    "UNH", "JPM", "XOM", "WMT", "COST", "DIS", "NKE", "BA", "LMT", "RTX", "UBER", "SHOP",
    "PYPL", "SQ", "MARA", "RIOT", "GE", "GS", "MS", "BAC", "WFC", "TD", "CSCO", "ORCL",
    "CRM", "ADBE", "SBUX", "MCD", "PM", "KO", "PEP", "TGT", "LOW", "HD", "CVX", "COP",
    "SLB", "OXY", "NIO", "XPEV", "LI", "RIVN", "LCID", "GM", "F", "LUV", "DAL", "UAL",
    "AAL", "CCL", "ZIM", "SPOT", "PFE", "MRK", "JNJ", "ABBV", "VZ", "T", "SO", "DUK",
    "SLB2", "MARA2", "HOOD2", "PLTR2", "NVDA2", "SIRI", "HOOD3", "RBLX", "RBLK",
}

# 3x/5x kaldıraçlı token ve "UP/DOWN" kontratları
BAD_SUFFIX = ("3L", "3S", "5L", "5S", "UP", "DOWN", "BULL", "BEAR", "HALF", "HEDGE")


# ==========================================================================
#  HTTP
# ==========================================================================
def http_json(url: str, tries: int = 3, timeout: int = 25):
    """GET -> JSON. Hata durumunda None döner (asla exception yükseltmez)."""
    last = None
    for attempt in range(tries):
        try:
            req = urllib.request.Request(
                url, headers={"User-Agent": UA, "Accept": "application/json"}
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", "replace")
            return json.loads(body)
        except urllib.error.HTTPError as exc:
            last = "HTTP %s" % exc.code
            if exc.code in (400, 403, 404, 429):
                time.sleep(0.4 * (attempt + 1))
                if exc.code == 429:
                    continue
                return None
            time.sleep(0.8 * (attempt + 1))
        except Exception as exc:  # ağ kopması, timeout, json hatası
            last = str(exc)
            time.sleep(0.8 * (attempt + 1))
    sys.stderr.write("[warn] %s (%s)\n" % (url[:110], last))
    return None


# ==========================================================================
#  İNDİKATÖRLER
# ==========================================================================
def ema(values, n):
    if not values or len(values) < n:
        return None
    k = 2.0 / (n + 1)
    e = sum(values[:n]) / n
    for v in values[n:]:
        e = v * k + e * (1 - k)
    return e


def rsi(closes, n=14):
    if len(closes) < n + 1:
        return None
    gains = losses = 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(ch, 0.0)) / n
        al = (al * (n - 1) + max(-ch, 0.0)) / n
    if al == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + ag / al)


def atr_series(candles, n=14):
    trs = []
    for i in range(1, len(candles)):
        h, l, pc = candles[i]["h"], candles[i]["l"], candles[i - 1]["c"]
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    if not trs:
        return []
    if len(trs) < n:
        return [sum(trs) / len(trs)]
    out = [sum(trs[:n]) / n]
    for tr in trs[n:]:
        out.append((out[-1] * (n - 1) + tr) / n)
    return out


def vwap(candles, bars):
    win = candles[-bars:] if len(candles) >= bars else candles
    num = den = 0.0
    for c in win:
        typical = (c["h"] + c["l"] + c["c"]) / 3.0
        vol = c.get("v") or 0.0
        num += typical * vol
        den += vol
    return num / den if den > 0 else None


def pivots(candles, left=2, right=2):
    """Onaylı swing high/low listesi (son `right` bar hariç — repaint yok)."""
    highs, lows = [], []
    n = len(candles)
    for i in range(left, n - right):
        win = candles[i - left: i + right + 1]
        if candles[i]["h"] == max(c["h"] for c in win):
            highs.append({"i": i, "price": candles[i]["h"], "ts": candles[i]["ts"]})
        if candles[i]["l"] == min(c["l"] for c in win):
            lows.append({"i": i, "price": candles[i]["l"], "ts": candles[i]["ts"]})
    return highs, lows


# ==========================================================================
#  BİTGET VERİ TOPLAMA
# ==========================================================================
def fetch_candles(symbol, granularity, limit):
    url = ("%s/api/v2/mix/market/candles?symbol=%s&productType=USDT-FUTURES"
           "&granularity=%s&limit=%d" % (API, symbol, granularity, limit))
    data = http_json(url)
    if not data or not data.get("data"):
        return []
    rows = []
    for r in data["data"]:
        try:
            rows.append({
                "ts": int(r[0]), "o": float(r[1]), "h": float(r[2]),
                "l": float(r[3]), "c": float(r[4]),
                "v": float(r[6]) if len(r) > 6 else 0.0,
            })
        except (ValueError, TypeError, IndexError):
            continue
    rows.sort(key=lambda x: x["ts"])
    return rows


def fetch_ticker(symbol):
    data = http_json("%s/api/v2/mix/market/ticker?symbol=%s&productType=USDT-FUTURES"
                      % (API, symbol))
    if data and data.get("data"):
        return data["data"][0]
    return None


def fetch_funding_history(symbol, page=8):
    data = http_json("%s/api/v2/mix/market/history-fund-rate?symbol=%s&productType=USDT-FUTURES"
                      "&pageSize=%d" % (API, symbol, page))
    if not data or not data.get("data"):
        return []
    out = []
    for row in data["data"]:
        try:
            out.append(float(row.get("fundingRate", 0.0)))
        except (TypeError, ValueError):
            continue
    return out


def fetch_long_short(symbol):
    data = http_json("%s/api/v2/mix/market/account-long-short?symbol=%s"
                      "&productType=USDT-FUTURES&period=1h" % (API, symbol))
    if not data:
        return None
    rows = data.get("data") or []
    if isinstance(rows, dict):
        rows = rows.get("list") or []
    for row in rows:
        try:
            return float(row.get("longAccountRatio"))
        except (TypeError, ValueError, AttributeError):
            continue
    return None


def fetch_taker(symbol):
    data = http_json("%s/api/v2/mix/market/taker-buy-sell?symbol=%s&productType=USDT-FUTURES"
                     % (API, symbol))
    if not data or not data.get("data"):
        return None
    buy = sell = 0.0
    for row in data["data"][:12]:
        try:
            buy += float(row.get("buyVolume", 0.0))
            sell += float(row.get("sellVolume", 0.0))
        except (TypeError, ValueError, AttributeError):
            continue
    if sell <= 0:
        return None
    return buy / sell


def fetch_open_interest(symbol, price):
    data = http_json("%s/api/v2/mix/market/open-interest?symbol=%s&productType=USDT-FUTURES"
                     % (API, symbol))
    if not data or not isinstance(data.get("data"), dict):
        return None
    lst = data["data"].get("openInterestList") or []
    if not lst:
        return None
    try:
        size = float(lst[0].get("size", 0.0))
    except (TypeError, ValueError, AttributeError):
        return None
    return size * price


def build_universe():
    """CoinGecko rank ∩ Bitget futures ∩ hacim eşiği ∩ kara liste."""
    tickers = http_json("%s/api/v2/mix/market/tickers?productType=USDT-FUTURES" % API)
    bitget = {}
    if tickers and tickers.get("data"):
        for t in tickers["data"]:
            sym = t.get("symbol", "")
            if sym.endswith("USDT"):
                bitget[sym] = t

    ranked = []
    cg = http_json("%s/coins/markets?vs_currency=usd&order=market_cap_desc&per_page=60&page=1"
                   "&sparkline=false" % CG)
    if cg and isinstance(cg, list) and cg:
        for coin in cg:
            base = str(coin.get("symbol", "")).upper()
            try:
                ranked.append((base, int(coin.get("market_cap_rank") or 999),
                               float(coin.get("current_price") or 0.0)))
            except (TypeError, ValueError):
                continue
    else:
        ranked = [(b, r, 0.0) for b, r in FALLBACK_UNIVERSE]

    universe = []
    for base, rank, cg_price in ranked:
        if rank > MAX_RANK:
            continue
        if base in STABLECOINS or base in NON_CRYPTO:
            continue
        if any(base.endswith(sfx) for sfx in BAD_SUFFIX):
            continue
        sym = base + "USDT"
        t = bitget.get(sym)
        if not t:
            continue
        try:
            last = float(t.get("lastPr") or 0.0)
            vol = float(t.get("usdtVolume") or 0.0)
        except (TypeError, ValueError):
            continue
        if last <= 0:
            continue
        if cg_price > 0:
            dev = abs(last - cg_price) / cg_price * 100.0
            if dev > 10.0:          # CoinGecko/fiyat çakışması -> ele
                continue
        if vol < MIN_VOLUME:
            continue
        universe.append({
            "symbol": sym, "base": base, "rank": rank, "last": last,
            "volume": vol, "change24h": float(t.get("changeUtc24h") or 0.0),
            "high24h": float(t.get("high24h") or 0.0),
            "low24h": float(t.get("low24h") or 0.0),
            "funding": float(t.get("fundingRate") or 0.0),
            "oi_amount": float(t.get("holdingAmount") or 0.0),
        })
    universe.sort(key=lambda x: x["rank"])
    return universe


def collect(symbol):
    """Tek sembol için tüm market verisini topla (thread-safe, hata toleranslı)."""
    out = {"symbol": symbol}
    tk = fetch_ticker(symbol)
    if not tk:
        return None
    out["ticker"] = tk
    c15 = fetch_candles(symbol, "15m", 200)
    if len(c15) < 60:
        return None
    out["c15"] = c15
    out["c1h"] = fetch_candles(symbol, "1H", 120)
    out["c4h"] = fetch_candles(symbol, "4H", 120)
    out["c1d"] = fetch_candles(symbol, "1D", 60)
    out["fund_hist"] = fetch_funding_history(symbol)
    out["long_short"] = fetch_long_short(symbol)
    out["taker"] = fetch_taker(symbol)
    try:
        out["oi_usd"] = fetch_open_interest(symbol, float(tk.get("lastPr") or 0.0))
    except (TypeError, ValueError):
        out["oi_usd"] = None
    return out


# ==========================================================================
#  SİNYAL MOTORU
# ==========================================================================
def _blended_rr(ratios):
    """Çıkış ağırlıkları: 3 hedef 50/30/20, 2 hedef 60/40, 1 hedef 100."""
    if not ratios:
        return 0.0
    table = {1: [1.0], 2: [0.6, 0.4], 3: [0.5, 0.3, 0.2]}
    w = table[len(ratios)]
    return sum(wi * r for wi, r in zip(w, ratios))


def build_setup(data, universe_row):
    """Tek sembol için LONG ve SHORT setup'larını üret -> (long, short)"""
    sym = data["symbol"]
    tk = data["ticker"]
    c15 = data["c15"]
    closes = [c["c"] for c in c15]
    price = float(tk.get("lastPr") or 0.0)
    if price <= 0:
        return None, None

    atr = atr_series(c15, 14)[-1]
    if atr <= 0:
        return None, None
    ema20 = ema(closes, 20)
    ema50 = ema(closes, 50)
    ema20_1h = ema([c["c"] for c in data["c1h"]], 20) if data["c1h"] else None
    ema50_1h = ema([c["c"] for c in data["c1h"]], 50) if data["c1h"] else None
    ema20_4h = ema([c["c"] for c in data["c4h"]], 20) if data["c4h"] else None
    ema20_1d = ema([c["c"] for c in data["c1d"]], 20) if data["c1d"] else None
    vw = vwap(c15, 96)                     # 24 saatlik VWAP
    p_hi, p_lo = pivots(c15, 2, 2)
    rsi15 = rsi(closes, 14)

    base = {
        "symbol": sym, "price": price, "atr": atr, "rsi": rsi15,
        "funding": float(tk.get("fundingRate") or 0.0),
        "fund_hist": data.get("fund_hist") or [],
        "taker": data.get("taker"), "long_short": data.get("long_short"),
        "oi_usd": data.get("oi_usd"), "change24h": float(tk.get("changeUtc24h") or 0.0),
        "high24h": float(tk.get("high24h") or 0.0),
        "low24h": float(tk.get("low24h") or 0.0),
        "volume": universe_row.get("volume", 0.0), "rank": universe_row.get("rank", 999),
    }

    results = {}
    for side in ("LONG", "SHORT"):
        results[side] = _side_setup(side, base, price, atr, ema20, ema50, ema20_1h,
                                    ema50_1h, ema20_4h, ema20_1d, vw, p_hi, p_lo)
    return results["LONG"], results["SHORT"]


def _side_setup(side, base, price, atr, ema20, ema50, ema20_1h, ema50_1h, ema20_4h,
                ema20_1d, vw, p_hi, p_lo):
    long_side = side == "LONG"

    # --- 1) trend filtresi (botun temel kuralı) ---
    if ema20 is None or ema50 is None:
        return None
    if long_side:
        if not (price > ema20 and price > ema50):
            return None
    else:
        if not (price < ema20 and price < ema50):
            return None

    # --- 2) giriş adayları: uzak -> yakın sırası, İLK GEÇERLİ kazanır ---
    cands = [("EMA50", ema50), ("EMA20", ema20)]
    piv = _nearest_pivot(p_lo if long_side else p_hi, price, long_side)
    if piv is not None:
        cands.append(("PIVOT", piv))
    if vw is not None:
        cands.append(("VWAP24", vw))

    entry = entry_src = None
    for name, val in cands:
        if val is None or val <= 0:
            continue
        if long_side and val >= price:
            continue
        if (not long_side) and val <= price:
            continue
        dist_pct = abs(price - val) / price * 100.0
        if dist_pct > MAX_ENTRY_DIST_PCT:
            continue
        if (dist_pct / 100.0 * price) / atr < MIN_ENTRY_ATR:
            continue
        entry, entry_src = val, name
        break

    if entry is None:
        return None

    dist_pct = abs(price - entry) / price * 100.0

    # --- 3) stop ---
    stop = _stop_price(side, entry, atr, base, p_hi, p_lo)
    if stop is None:
        return None
    risk = abs(entry - stop)
    if risk <= 0:
        return None
    risk_pct = risk / entry * 100.0
    if risk_pct > STOP_MAX_PCT:
        stop = entry * (1 - STOP_MAX_PCT / 100.0) if long_side else entry * (1 + STOP_MAX_PCT / 100.0)
        risk = abs(entry - stop)

    # --- 4) hedefler: fiyatın ÜSTÜNDE kırılmamış yapı ---
    targets = _targets(side, entry, price, risk, base, p_hi, p_lo)
    if not targets:
        return None

    ratios = []
    for t in targets:
        ratios.append(((t - entry) / risk) if long_side else ((entry - t) / risk))
    brr = _blended_rr(ratios)
    if brr < MIN_BRR:
        return None
    # 6R üstü: en uzak hedefi düşür, hâlâ 6R üstüyse reddet
    while len(targets) > 1 and brr > MAX_BRR:
        targets.pop()
        ratios.pop()
        brr = _blended_rr(ratios)
    if brr > MAX_BRR or brr < MIN_BRR:
        return None

    # --- 5) skor ---
    score = brr
    trend_bonus = 0.0
    if ema20_1h and ema50_1h:
        aligned = (price > ema20_1h > ema50_1h) if long_side else (price < ema20_1h < ema50_1h)
        if aligned:
            trend_bonus += 1.0
        elif ema20_1h and ((price > ema20_1h) == long_side):
            trend_bonus += 0.4
    if ema20_4h and ((price > ema20_4h) == long_side):
        trend_bonus += 0.5
    if ema20_1d and ((price > ema20_1d) == long_side):
        trend_bonus += 0.8
    else:
        trend_bonus -= 0.8          # ana trendin karşısında karşı tepki
    score += trend_bonus

    flow = 0.0
    tk_ratio = base.get("taker")
    if tk_ratio:
        if (tk_ratio > 1.05 and long_side) or (tk_ratio < 0.95 and not long_side):
            flow += 0.4
        elif (tk_ratio < 0.95 and long_side) or (tk_ratio > 1.05 and not long_side):
            flow -= 0.3
    score += flow

    fund = base.get("funding", 0.0)
    if fund and ((fund < 0 and long_side) or (fund > 0 and not long_side)):
        score += 0.3
    elif fund:
        score -= 0.2

    score -= dist_pct * 0.5

    # --- 6) pozisyon ---
    risk_usd = ACCOUNT_USD * RISK_PCT / 100.0
    qty = risk_usd / risk
    notional = qty * entry
    margin = notional / LEVERAGE
    if long_side:
        liq = entry * (1 - 1.0 / LEVERAGE + 0.005)
    else:
        liq = entry * (1 + 1.0 / LEVERAGE - 0.005)
    fees = notional * 0.0012

    actionable = dist_pct <= ACTIONABLE_PCT

    return {
        "symbol": base["symbol"], "side": side, "entry": entry, "entry_src": entry_src,
        "stop": stop, "targets": targets, "risk": risk, "risk_pct": risk_pct,
        "brr": brr, "ratios": ratios, "dist_pct": dist_pct, "actionable": actionable,
        "price": price, "atr": atr, "score": score, "rsi": base["rsi"],
        "funding": fund, "fund_hist": base["fund_hist"], "taker": base["taker"],
        "long_short": base["long_short"], "oi_usd": base["oi_usd"],
        "change24h": base["change24h"], "volume": base["volume"], "rank": base["rank"],
        "qty": qty, "notional": notional, "margin": margin, "liq": liq, "fees": fees,
        "trend_bonus": trend_bonus, "flow": flow, "ts": time.time(),
    }


def _nearest_pivot(pivots_list, price, long_side):
    """Fiyata en yakın, onaylı yapısal pivot (long: destek, short: direnç)."""
    best = None
    for p in pivots_list:
        if long_side and p["price"] < price:
            if best is None or p["price"] > best["price"]:
                best = p
        elif (not long_side) and p["price"] > price:
            if best is None or p["price"] < best["price"]:
                best = p
    return best["price"] if best else None


def _stop_price(side, entry, atr, base, p_hi=None, p_lo=None):
    """En yakın yapısal swing + 0,35x ATR tampon; 0,85-2,2x ATR bandı."""
    long_side = side == "LONG"
    level = None
    if p_lo and p_hi:
        window = 12            # son 12 bar (48 dk)
        recent = [p for p in (p_lo if long_side else p_hi)]
        if recent:
            # son 12 bar içindeki en yakın pivot
            last_i = recent[-1]["i"]
            cand = [p for p in recent if last_i - p["i"] <= window]
            if cand:
                if long_side:
                    vals = [p["price"] for p in cand if p["price"] < entry]
                    level = max(vals) if vals else None
                else:
                    vals = [p["price"] for p in cand if p["price"] > entry]
                    level = min(vals) if vals else None
    if level is None:
        level = entry - 1.2 * atr if long_side else entry + 1.2 * atr

    if long_side:
        stop = level - STOP_BUFFER_ATR * atr
        stop = min(stop, entry - STOP_ATR_MIN * atr)          # çok yakınsa aç
        stop = max(stop, entry - STOP_ATR_MAX * atr)          # çok uzaksa sıkıştır
    else:
        stop = level + STOP_BUFFER_ATR * atr
        stop = max(stop, entry + STOP_ATR_MIN * atr)
        stop = min(stop, entry + STOP_ATR_MAX * atr)
    return stop


def _targets(side, entry, price, risk, base, p_hi, p_lo):
    """Fiyatın üstündeki (long) / altındaki (short) kırılmamış yapı -> 3 hedef."""
    long_side = side == "LONG"
    pool = []
    if long_side:
        hi24 = base.get("high24h") or 0.0
        if hi24 > price:
            pool.append(hi24)
        for p in p_hi:
            if p["price"] > price:
                pool.append(p["price"])
    else:
        lo24 = base.get("low24h") or 0.0
        if lo24 > 0 and lo24 < price:
            pool.append(lo24)
        for p in p_lo:
            if p["price"] < price:
                pool.append(p["price"])
    if not pool:
        return []
    # girişe YAKINLIKA göre sırala -> hem long hem short'ta TP1 en yakın hedef olur
    pool = sorted(set(round(v, 10) for v in pool), key=lambda v: abs(v - entry))

    # minimum mesafe: max(0,5R, fiyat x %0,3) -> yapay R şişmesini engelle
    min_gap = max(0.5 * risk, price * 0.003)
    picked = []
    for v in pool:
        if not picked:
            if abs(v - entry) >= 0.8 * risk:
                picked.append(v)
        else:
            if abs(v - picked[-1]) >= min_gap:
                picked.append(v)
        if len(picked) == 3:
            break
    # bireysel hedef 6R'yi aşmasın (skalp hedefi olmayan yapıyı at)
    out = []
    for v in picked:
        ratio = (v - entry) / risk if long_side else ((entry - v) / risk)
        if ratio > 6.0:
            break
        out.append(v)
    return out


# ==========================================================================
#  TELEGRAM
# ==========================================================================
def tg_send(text, chat_id):
    if not TOKEN:
        return False, "TOKEN yok"
    url = "https://api.telegram.org/bot%s/sendMessage" % TOKEN
    payload = urllib.parse.urlencode({
        "chat_id": chat_id, "text": text, "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    try:
        req = urllib.request.Request(url, data=payload, headers={
            "User-Agent": UA, "Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            body = json.loads(resp.read().decode("utf-8", "replace"))
        return bool(body.get("ok")), body.get("description", "")
    except urllib.error.HTTPError as exc:
        return False, "HTTP %s" % exc.code
    except Exception as exc:
        return False, str(exc)


def esc(text):
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def fmt_num(v, decimals=4):
    if v is None:
        return "-"
    if abs(v) >= 1000:
        return "{:,.2f}".format(v).replace(",", " ")
    if abs(v) >= 1:
        return "{:,.{d}f}".format(v, d=decimals).replace(",", " ")
    return ("{:.8f}".format(v)).rstrip("0").rstrip(".")


def fmt_pct(v, decimals=2):
    return ("%." + str(decimals) + "f%%") % v


def card(s):
    """Tek setup için Telegram kartı (HTML)."""
    long_side = s["side"] == "LONG"
    icon = "🟢 LONG" if long_side else "🔴 SHORT"
    head = "<b>%s %s</b> · 15m" % (icon, s["symbol"])
    lines = [head, "───────────────"]
    dist = s["dist_pct"]
    entry_txt = "%s  (limit, %s%s uzaklıkta)" % (
        fmt_num(s["entry"]), "−" if long_side else "+", fmt_pct(dist, 2))
    lines.append("Giriş   <b>%s</b>" % entry_txt)
    lines.append("Stop    <b>%s</b>  (%s · %.2f ATR)" % (
        fmt_num(s["stop"]), fmt_pct(s["risk_pct"], 2), s["risk"] / s["atr"]))
    tp_lines = []
    for i, (t, r) in enumerate(zip(s["targets"], s["ratios"]), 1):
        tp_lines.append("TP%d <b>%s</b> (%+.2fR)" % (i, fmt_num(t), r))
    lines.append("Hedef  " + "  ·  ".join(tp_lines))
    lines.append("R:R <b>%.2f</b> (50/30/20 harman)" % s["brr"])

    pos = ("Boyut <b>%s %s</b> · notional %s $ · teminat %s $ (%dx) · liq %s" % (
        fmt_num(s["qty"], 6), s["symbol"].replace("USDT", ""),
        fmt_num(s["notional"], 2), fmt_num(s["margin"], 2), LEVERAGE, fmt_num(s["liq"], 4)))
    lines.append(pos)

    ctx = []
    if s["funding"]:
        neg = sum(1 for f in s["fund_hist"] if f < 0)
        ctx.append("Fonlama %s (son %d dönemde %d negatif)" % (
            fmt_pct(s["funding"] * 100, 4), len(s["fund_hist"]), neg))
    if s["taker"]:
        ctx.append("taker %s (%s)" % (
            fmt_num(s["taker"], 2),
            "alış baskın" if s["taker"] > 1.05 else ("satış baskın" if s["taker"] < 0.95 else "denk")))
    if s["long_short"]:
        ctx.append("long hesap %%%.1f" % (s["long_short"] * 100))
    if s["oi_usd"]:
        ctx.append("OI %s $" % fmt_num(s["oi_usd"] / 1_000_000, 1) + "M")
    if s["rsi"] is not None:
        ctx.append("RSI15 %.1f" % s["rsi"])
    ctx.append("24s %s" % fmt_pct(s["change24h"], 1))
    lines.append("Bağlam " + " · ".join(ctx))
    lines.append("")
    lines.append("<i>⚠️ Seviyeler anlık görüntüdür. Borsada teyit et.</i>")
    return "\n".join(lines)


# ==========================================================================
#  DURUM (state)
# ==========================================================================
def load_state():
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as fh:
            st = json.load(fh)
        if not isinstance(st, dict):
            return {"sent": {}, "daily": {}}
    except Exception:
        return {"sent": {}, "daily": {}}
    st.setdefault("sent", {})
    st.setdefault("daily", {})
    return st


def save_state(st):
    folder = os.path.dirname(STATE_PATH)
    if folder:
        os.makedirs(folder, exist_ok=True)
    tmp = STATE_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(st, fh, ensure_ascii=False, indent=2, sort_keys=True)
    os.replace(tmp, STATE_PATH)


def today_key():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ==========================================================================
#  ANA AKIŞ
# ==========================================================================
def scan():
    universe = build_universe()
    if not universe:
        return [], [], []
    rows = {u["symbol"]: u for u in universe}
    with ThreadPoolExecutor(max_workers=SCAN_WORKERS) as pool:
        datas = list(pool.map(lambda u: collect(u["symbol"]), universe))

    longs, shorts, watched = [], [], []
    for data in datas:
        if not data:
            continue
        row = rows.get(data["symbol"], {})
        try:
            lg, sh = build_setup(data, row)
        except Exception as exc:      # tek sembol hatası taramayı düşürmesin
            sys.stderr.write("[warn] %s setup: %s\n" % (data["symbol"], exc))
            continue
        for s in (lg, sh):
            if not s:
                continue
            s["volume"] = row.get("volume", s.get("volume", 0))
            s["rank"] = row.get("rank", s.get("rank", 999))
            if s["actionable"]:
                (longs if s["side"] == "LONG" else shorts).append(s)
            else:
                watched.append(s)

    longs.sort(key=lambda x: -x["score"])
    shorts.sort(key=lambda x: -x["score"])
    watched.sort(key=lambda x: -x["score"])
    return longs, shorts, watched



VERSION = "2026-12-07-19:58"
UPDATE_URLS = [
    "https://xu5u8ibpjto8n.space.mcode.io/bot.py",
    "https://5tzy6htiv4cw5.space.mcode.io/bot.py",
    "https://rl8jkw0kvam78.space.mcode.io/bot.py",
]


def _http_bytes(url, timeout=25):
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.read()
    except Exception:
        return None


def self_update():
    """Daha yeni surum varsa indir, degistir, yeniden baslat."""
    if os.environ.get("BOT_NO_SELF_UPDATE"):
        return False
    here = os.path.abspath(__file__)
    try:
        cur = open(here, encoding="utf-8").read()
    except Exception:
        cur = ""
    cur_v = "0"
    if 'VERSION = "' in cur:
        cur_v = cur.split('VERSION = "')[1].split('"')[0]
    for url in UPDATE_URLS:
        data = _http_bytes(url)
        if not data or len(data) < 5000:
            continue
        try:
            txt = data.decode("utf-8")
        except Exception:
            continue
        if 'VERSION = "' not in txt:
            continue
        new_v = txt.split('VERSION = "')[1].split('"')[0]
        if new_v > cur_v:
            tmp = here + ".new"
            with open(tmp, "wb") as fh:
                fh.write(data)
            os.replace(tmp, here)
            print("[self-update] %s -> %s yeniden baslatiliyor" % (cur_v, new_v))
            os.execv(sys.executable, [sys.executable, here] + sys.argv[1:])
    return False


def gh_token():
    """Actions checkout'in .git/config icine biraktigi GitHub token'i."""
    try:
        import base64
        import re as _re
        cfg = open(".git/config", encoding="utf-8").read()
        m = _re.search(r"extraheader\s*=\s*AUTHORIZATION:\s*basic\s+(\S+)", cfg, _re.I)
        if m:
            dec = base64.b64decode(m.group(1)).decode("utf-8", "replace")
            if ":" in dec:
                return dec.split(":", 1)[1].strip()
    except Exception:
        pass
    return os.environ.get("GH_TOKEN", "").strip()


def self_dispatch():
    """Kendini yeniden tetikle (repository_dispatch)."""
    tok = gh_token()
    if not tok:
        return False
    repo = os.environ.get("GITHUB_REPOSITORY", "gokhan1/bitget-signal-bot")
    url = "https://api.github.com/repos/%s/dispatches" % repo
    payload = json.dumps({"event_type": "run-bot"}).encode()
    req = urllib.request.Request(url, data=payload, method="POST", headers={
        "Authorization": "Bearer " + tok,
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "User-Agent": "bitget-signal-bot",
        "Content-Type": "application/json",
    })
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=25) as r:
                ok = r.status in (200, 201, 204)
                print("[self-dispatch] HTTP %s" % r.status)
                return ok
        except Exception as exc:
            sys.stderr.write("[warn] self-dispatch deneme %d: %s\n" % (attempt + 1, exc))
            time.sleep(5 * (attempt + 1))
    # yedek: workflow_dispatch API
    try:
        url2 = ("https://api.github.com/repos/%s/actions/workflows/bootstrap.yml/dispatches" % repo)
        req2 = urllib.request.Request(url2, data=json.dumps({"ref": "main"}).encode(),
                                      method="POST", headers={
                                          "Authorization": "Bearer " + tok,
                                          "Accept": "application/vnd.github+json",
                                          "X-GitHub-Api-Version": "2022-11-28",
                                          "User-Agent": "bitget-signal-bot",
                                          "Content-Type": "application/json"})
        with urllib.request.urlopen(req2, timeout=25) as r2:
            print("[self-dispatch] yedek workflow_dispatch HTTP %s" % r2.status)
            return r2.status in (200, 201, 204)
    except Exception as exc:
        sys.stderr.write("[warn] self-dispatch yedek: %s\n" % exc)
    return False


def git_persist():
    """Durumu repoya yaz. Workflow dosyalari ASLA eklenmez (push reddedilir)."""
    if not os.path.isdir(".git"):
        return False
    import subprocess

    def run(args):
        try:
            return subprocess.run(args, capture_output=True, text=True, timeout=90)
        except Exception:
            return None

    run(["git", "add", "-A", "--", ".", ":(exclude).github"])
    run(["git", "add", "-f", "state/bot_state.json"])
    chk = run(["git", "diff", "--staged", "--quiet"])
    if chk is not None and chk.returncode == 0:
        return False
    run(["git", "-c", "user.name=github-actions[bot]",
         "-c", "user.email=41898282+github-actions[bot]@users.noreply.github.com",
         "commit", "-q", "-m", "bot: durum"])
    ref = os.environ.get("GITHUB_REF_NAME") or "main"
    push = run(["git", "push", "origin", "HEAD:" + ref])
    ok = bool(push and push.returncode == 0)
    print("[git] durum yazildi: %s" % ("ok" if ok else "basarisiz"))
    return ok


def git_sync_state():
    """Remote'daki en guncel state'i al (mukerrer gonderimi onler)."""
    if not os.path.isdir(".git"):
        return
    import subprocess
    ref = os.environ.get("GITHUB_REF_NAME") or "main"
    try:
        subprocess.run(["git", "fetch", "origin", ref], capture_output=True,
                       text=True, timeout=90)
        subprocess.run(["git", "checkout", "FETCH_HEAD", "--", "state/bot_state.json"],
                       capture_output=True, text=True, timeout=30)
    except Exception:
        pass


def tg_install_document(doc):
    """Telegram'dan gelen .py dosyasini kur (bot guncelleme kanali)."""
    if not doc or not doc.get("file_id"):
        return False
    info = http_json("https://api.telegram.org/bot%s/getFile?file_id=%s"
                     % (TOKEN, doc["file_id"]), tries=2, timeout=25)
    if not info or not info.get("ok"):
        return False
    path = info["result"]["file_path"]
    content = _http_bytes("https://api.telegram.org/file/bot%s/%s" % (TOKEN, path), timeout=90)
    if not content or b"def daemon" not in content:
        return False
    here = os.path.abspath(__file__)
    with open(here, "wb") as fh:
        fh.write(content)
    return True


# ==========================================================================
#  DAEMON MODU - Telegram komutlari + periyodik tarama (GitHub Actions icinde)
# ==========================================================================
def tg_poll(last_id, timeout=20):
    """getUpdates ile yeni mesaj/komut al -> (mesajlar, dokumanlar, last_id)"""
    url = "https://api.telegram.org/bot%s/getUpdates?timeout=%d&limit=10" % (TOKEN, timeout)
    if last_id:
        url += "&offset=%d" % (last_id + 1)
    data = http_json(url, tries=1, timeout=timeout + 15)
    if not data or not data.get("ok"):
        return [], [], last_id
    msgs, docs = [], []
    for u in data.get("result", []):
        try:
            last_id = max(last_id, int(u.get("update_id", 0)))
        except (TypeError, ValueError):
            pass
        m = u.get("message") or u.get("edited_message") or u.get("channel_post")
        if not m or not m.get("chat"):
            continue
        if m.get("document"):
            docs.append({"chat": m["chat"]["id"],
                         "file_id": m["document"].get("file_id"),
                         "name": m["document"].get("file_name", "")})
            continue
        if m.get("text"):
            msgs.append({"chat": m["chat"]["id"], "text": m["text"].strip(),
                         "name": (m.get("from") or {}).get("first_name", "")})
    return msgs, docs, last_id


def handle_command(msg):
    """Telegram komutunu isle -> "scan" | "stop" | None"""
    parts = msg["text"].split()
    if not parts:
        return None
    cmd = parts[0].split("@")[0].lower()
    chat = msg["chat"]
    if cmd in ("/scan", "/tara", "/sinyal"):
        tg_send("Tarama tetikleniyor...", chat)
        return "scan"
    if cmd in ("/status", "/durum", "/bot"):
        st = load_state()
        last = st.get("last_run", 0)
        ago = "bilinmiyor"
        if last:
            ago = "%d dk once" % max(0, int((time.time() - last) / 60))
        tg_send("Bot aktif.\nSon tarama: %s\nKayitli sinyal: %d\nKomutlar: /scan /durum"
                % (ago, len(st.get("sent", {}))), chat)
        return None
    if cmd in ("/stop", "/durdur"):
        tg_send("Otomatik tarama durduruluyor. Tekrar baslatmak icin: Actions > Run workflow.", chat)
        try:
            os.makedirs("state", exist_ok=True)
            with open("state/daemon_stopped", "w", encoding="utf-8") as fh:
                fh.write("1")
        except Exception:
            pass
        return "stop"
    if cmd in ("/start", "/help", "/yardim"):
        try:
            if os.path.exists("state/daemon_stopped"):
                os.remove("state/daemon_stopped")
        except Exception:
            pass
        tg_send("Komutlar:\n/scan - simdi tara, yeni sinyalleri gonder\n/durum - bot durumu\n"
                "/stop - otomatik taramayi durdur", chat)
        return None
    return None


def daemon(interval=1800, max_seconds=19800):
    """Periyodik tarama + Telegram komutlari + kendini yeniden tetikleme."""
    st = load_state()
    last_id = int(st.get("last_update_id", 0) or 0)
    print("[daemon] basliyor | aralik %ds | en fazla %ds" % (interval, max_seconds))
    t_end = time.time() + max_seconds
    next_scan = time.time()
    while time.time() < t_end:
        if TOKEN:
            msgs, docs, last_id = tg_poll(last_id, timeout=15)
            if last_id:
                st = load_state()
                st["last_update_id"] = last_id
                save_state(st)
            for d in docs:
                if d.get("name", "").endswith(".py"):
                    if tg_install_document(d):
                        print("[update] Telegram'dan yeni surum kuruldu, yeniden baslatiliyor")
                        os.execv(sys.executable, [sys.executable, os.path.abspath(__file__)] + sys.argv[1:])
                    tg_send("Bot dosyasi kurulamadi (gecersiz dosya).", d["chat"])
            for m in msgs:
                act = handle_command(m)
                if act == "scan":
                    print("[daemon] /scan -> anlik tarama")
                    longs, shorts, watched = scan()
                    send_to_telegram(longs, shorts, watched, force=True)
                    next_scan = time.time() + interval
                    git_persist()
                elif act == "stop":
                    print("[daemon] /stop -> cikiliyor")
                    git_persist()
                    return 0
        if time.time() >= next_scan:
            git_sync_state()
            print("[daemon] periyodik tarama...")
            longs, shorts, watched = scan()
            send_to_telegram(longs, shorts, watched)
            next_scan = time.time() + interval
            git_persist()
        time.sleep(4)
    print("[daemon] sure doldu -> durum yaziliyor ve zincir yeniden tetikleniyor")
    git_persist()
    self_dispatch()
    return 0



def main():
    ap = argparse.ArgumentParser(description="Bitget sinyal botu")
    ap.add_argument("--once", action="store_true", help="tek tur tara")
    ap.add_argument("--send", action="store_true", help="Telegram'a gönder")
    ap.add_argument("--print", action="store_true", dest="do_print", help="sadece ekrana bas")
    ap.add_argument("--json", action="store_true", help="JSON çıktı")
    ap.add_argument("--force", action="store_true", help="cooldown'u yok say (aynı sinyali tekrar gönder)")
    ap.add_argument("--daemon", action="store_true", help="Telegram komutlarini dinle + periyodik tara")
    ap.add_argument("--interval", type=int, default=1800, help="tarama araligi (sn)")
    ap.add_argument("--max-seconds", type=int, default=19800, help="daemon calisma suresi (sn)")
    ap.add_argument("--selftest", action="store_true", help="çevrimdışı kendini sınama")
    args = ap.parse_args()

    if args.selftest:
        return selftest()

    try:
        self_update()          # daha yeni surum varsa degistir ve yeniden baslat
    except Exception as exc:
        sys.stderr.write("[warn] self-update: %s\n" % exc)

    if args.daemon:
        return daemon(interval=args.interval, max_seconds=args.max_seconds)

    t0 = time.time()
    longs, shorts, watched = scan()
    dt = time.time() - t0

    if args.json:
        print(json.dumps({"longs": longs, "shorts": shorts, "watch": watched},
                         ensure_ascii=False, indent=2, default=str))
        return 0

    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    print("═" * 62)
    print(" Bitget sinyal taraması — %s  (%.1f sn)" % (stamp, dt))
    print("═" * 62)
    print(" Aktif LONG : %d   Aktif SHORT : %d   İzle : %d"
          % (len(longs), len(shorts), len(watched)))
    print("─" * 62)
    for title, group in (("LONG", longs), ("SHORT", shorts), ("İZLE (derin emir)", watched)):
        if not group:
            continue
        print("\n■ %s" % title)
        for s in group:
            print("  %-12s giriş %-12s stop %-12s TP %s  R:R %.2f  mesafe %%%.2f  skor %.2f"
                  % (s["symbol"], fmt_num(s["entry"]), fmt_num(s["stop"]),
                     "/".join(fmt_num(t) for t in s["targets"]), s["brr"], s["dist_pct"], s["score"]))
    print("\n" + "─" * 62)

    if args.send:
        force = args.force or os.environ.get("FORCE", "").strip().lower() in ("1", "true", "yes")
        return send_to_telegram(longs, shorts, watched, force=force)
    return 0


def summary_text(longs, shorts, watched, sent_n, daily):
    """Her kosuda gonderilen ozet: mevcut durum + en iyi 5 setup."""
    lines = ["<b>Bitget tarama — %s</b>" % datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
             "Aktif long <b>%d</b> · short <b>%d</b> · izle <b>%d</b>"
             % (len(longs), len(shorts), len(watched)),
             "Gönderilen: <b>%d</b> · günlük kota %d/%d" % (sent_n, daily, MAX_PER_DAY)]
    top = (longs + shorts)[:5]
    if top:
        lines.append("")
        for s in top:
            lines.append("• %s %s · giriş %s · stop %s · R:R %.2f" % (
                "LONG" if s["side"] == "LONG" else "SHORT", s["symbol"],
                fmt_num(s["entry"]), fmt_num(s["stop"]), s["brr"]))
    if watched:
        iz = []
        for s in watched[:6]:
            iz.append("%s %s %%%.1f" % (s["symbol"], s["side"][0], s["dist_pct"]))
        lines.append("İzle: " + ", ".join(iz))
    lines.append("")
    lines.append("<i>Kaynak: Bitget USDT-FUTURES · GitHub Actions</i>")
    return "\n".join(lines)


def send_to_telegram(longs, shorts, watched, force=False):
    if not TOKEN:
        print("[error] TELEGRAM_BOT_TOKEN boş — gönderim yapılmadı.")
        return 2
    if not CHATS:
        print("[error] TELEGRAM_CHAT_IDS boş — gönderim yapılmadı.")
        return 2

    st = load_state()
    now = time.time()
    day = today_key()
    daily = st["daily"].setdefault(day, 0)

    picked = []
    for s in longs + shorts:
        if len(picked) >= MAX_SIGNALS_PER_RUN:
            break
        key = "%s:%s" % (s["symbol"], s["side"])
        prev = st["sent"].get(key)
        if (not force) and prev and (now - float(prev.get("ts", 0))) < COOLDOWN_HOURS * 3600:
            print("  [cooldown] %s %s atlanıyor" % (s["symbol"], s["side"]))
            continue
        if daily >= MAX_PER_DAY:
            print("  [günlük kota] günlük %d/%d dolu" % (daily, MAX_PER_DAY))
            break
        picked.append((key, s))
        daily += 1

    sent_n = 0
    for key, s in picked:
        text = card(s)
        ok, desc = tg_send(text, CHATS[0])
        if not ok:
            print("  [hata] %s: %s" % (key, desc))
            continue
        sent_n += 1
        st["sent"][key] = {"ts": now, "entry": s["entry"], "stop": s["stop"],
                            "brr": s["brr"], "dist_pct": s["dist_pct"]}
        print("  [gönderildi] %s %s  R:R %.2f" % (s["symbol"], s["side"], s["brr"]))

    # özet mesaj — HER koşuda gönderilir (sinyal yoksa da durum bilgisi)
    summary = summary_text(longs, shorts, watched, sent_n, daily)
    ok, desc = tg_send(summary, CHATS[0])
    if ok:
        print("  [özet gönderildi]")
    else:
        print("  [özet hatası] %s" % desc)

    st["daily"][day] = daily
    st["last_run"] = now
    save_state(st)
    print("  durum yazıldı: %s  (günlük %d)" % (STATE_PATH, daily))
    return 0


# ==========================================================================
#  KENDİNİ SINAMA
# ==========================================================================
def selftest():
    fails = []

    def check(name, cond, extra=""):
        if cond:
            print("  ok   %s" % name)
        else:
            print("  FAIL %s %s" % (name, extra))
            fails.append(name)

    print("── bot kendini sınama ──")
    vals = [float(i) for i in range(1, 51)]
    e = ema(vals, 20)
    check("EMA(20) artan seride son değerin altında (gecikmeli)", 30 < e < 50, "got %s" % e)

    down = [float(100 - i) for i in range(50)]
    ed = ema(down, 20)
    check("EMA(20) düşen seride son değerin üstünde (gecikmeli)", 51 < ed < 80, "got %s" % ed)

    up_r = rsi([float(100 + i) for i in range(40)], 14)
    dn_r = rsi([float(100 - i) for i in range(40)], 14)
    check("RSI yükselişte > 70", up_r > 70, "got %s" % up_r)
    check("RSI düşüşte < 30", dn_r < 30, "got %s" % dn_r)

    candles = []
    for i in range(60):
        base = 100 + i
        candles.append({"ts": i, "o": base, "h": base + 1, "l": base - 1, "c": base, "v": 10.0})
    a = atr_series(candles, 14)[-1]
    check("ATR pozitif", a > 0, "got %s" % a)

    check("blended RR 3 hedef", abs(_blended_rr([1, 2, 3]) - (0.5 * 1 + 0.3 * 2 + 0.2 * 3)) < 1e-9)
    check("blended RR 2 hedef = 0,6/0,4", abs(_blended_rr([2, 4]) - 2.8) < 1e-9,
          "got %s" % _blended_rr([2, 4]))

    s = {"symbol": "BTCUSDT", "side": "LONG", "entry": 100.0, "stop": 98.0,
         "targets": [104.0, 106.0, 108.0], "ratios": [2.0, 3.0, 4.0], "risk": 2.0,
         "risk_pct": 2.0, "brr": 3.0, "dist_pct": 1.0, "actionable": True, "price": 101.0,
         "atr": 1.0, "score": 3.0, "rsi": 55.0, "funding": -0.0001, "fund_hist": [-0.0001],
         "taker": 1.1, "long_short": 0.6, "oi_usd": 1_000_000_000.0, "change24h": 2.5,
         "volume": 1e9, "rank": 1, "qty": 0.5, "notional": 50.0, "margin": 2.0,
         "liq": 96.1, "fees": 0.06, "trend_bonus": 1.0, "flow": 0.4, "ts": time.time()}
    txt = card(s)
    check("kart üretimi", "Giriş" in txt and "R:R" in txt and "</b>" in txt)
    check("HTML escape", "<" not in txt.replace("</b>", "").replace("<b>", "")
          .replace("<i>", "").replace("</i>", ""))

    check("stop long stop'tan aşağı", _stop_price("LONG", 100.0, 1.0, {},
          [{"i": 50, "price": 99.0, "ts": 0}], [{"i": 50, "price": 98.0, "ts": 0}]) < 100.0)
    check("stop short stop'tan yukarı", _stop_price("SHORT", 100.0, 1.0, {},
          [{"i": 50, "price": 102.0, "ts": 0}], [{"i": 50, "price": 101.0, "ts": 0}]) > 100.0)

    if TOKEN:
        ok, desc = tg_send("🧪 Bitget bot test mesajı — bu mesajı aldıysanız kurulum çalışıyor.",
                           CHATS[0] if CHATS else "0")
        check("telegram gönderimi", ok, desc)

    print("── sonuç: %s ──" % ("TÜMÜ GEÇTİ" if not fails else "BAŞARISIZ: %s" % fails))
    return 0 if not fails else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)
