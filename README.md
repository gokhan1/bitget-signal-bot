# Bitget Sinyal Botu (GitHub Actions + Telegram)

Bitget USDT-FUTURES piyasasini 15dk mumlarla tarayan, sinyal uretirligi
disiplini olan ve Telegram'a mesaj gonderen **tek dosyalik** bot.
GitHub Actions'ta cron ile calisir; **pip gerektirmez** (sadece Python stdlib).

---

## 1. Ne yapar?

* **Evren** — CoinGecko market-cap rank 50'den kucuk + Bitget'te 24s hacmi >= 10M USDT olan
  majorler. Stabilcoin / tokenize hisse-ETF / 3x-5x kaldiracli token'lar elenir.
* **Long** — fiyat 15m EMA20 ve EMA50'nin ustundeyse, geri cekilmede limit giris
  (aday sirasi: EMA50 -> EMA20 -> pivot -> VWAP24, ilk gecerli aday kazanir).
* **Short** — tam ayna mantik.
* **Stop** — son 12 bar icindeki en yakin yapisal swing + 0,35 x ATR tampon;
  0,85-2,2 x ATR bandina sikistirilir, mutlak tavan %2,2.
* **Hedef** — fiyatin USTUNDEKI (long) / ALTINDAKI (short) *kirlmamis* yapi
  (15m pivot + 24s zirve/dip). TP1 her zaman en yakin hedef.
* **R:R** — cikis agirliklari 50/30/20 (harmanlanmis). 1,5R alti reddedilir,
  6R ustu 'uydurma hedef' sayilir ve atilir.
* **Giris mesafesi** — giriş fiyattan %2,0'den uzaksa sinyal **'izle'** listesine
  dustuk (aktif sinyal DEGILDIR, Telegram'a gonderilmez).
* **Cooldown** — ayni sembol + yon icin 6 saat boyunca tekrar gonderilmez.
* **Pozisyon** — `qty = bakiye x risk% / |giris - stop|`, teminat = notional/25x,
  likidasyon `giris x (1 ∓ 1/25 ± 0,005)`.

---

## 2. Kurulum

### 2.1 Secrets (zorunlu)

Repo -> **Settings -> Secrets and variables -> Actions -> New repository secret**

| Secret | Ornek | Aciklama |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | `123456789:AA...` | @BotFather'dan alinan bot token |
| `TELEGRAM_CHAT_IDS` | `8999614844` | virgulle birden fazla sohbet id olabilir |

Istege bagli (varsayilanlar yeterli): `ACCOUNT_USD` (1000), `RISK_PCT` (1.0),
`LEVERAGE` (25), `COOLDOWN_HOURS` (6), `MIN_VOLUME_USDT` (10000000), `MAX_RANK` (50).

### 2.2 Telegram botu

1. Telegram'da **@BotFather** -> `/newbot` -> token'i al.
2. Botuna bir **mesaj at** (`/start`).
3. Chat id'nizi ogrenin: `https://api.telegram.org/bot<TOKEN>/getUpdates` adresini acin,
   icindeki `chat` -> `id` degeri sizin id'nizdir.

### 2.3 Ilk calistirma (manuel)

Repo -> **Actions** sekmesi -> **Bitget Sinyal Botu** -> **Run workflow**.
`dry_run` isaretliyse sadece tarar (Telegram'a gondermez), isaretsizse gonderir.

> Once `dry_run = true` ile bakip, sonra normal calistirin.

---

## 3. Zamanlama — onemli

GitHub'in **kendi cron'u (`schedule:`) ucretsiz hesaplarda guvenilir sekilde
tetiklenmiyor** (Aralik 2026 itibariyla hem ozel hem public repolarda belirgin
gecikmeyle calisiyor ya da hic calismiyor). Bu yuzden workflow uc farkli tetikleyici
destekler:

| Tetikleyici | Guvenilirlik | Nasil |
|---|---|---|
| `workflow_dispatch` (API) | **Yuksek** | harici zamanlayici PAT ile POST atar |
| `repository_dispatch` | **Yuksek** | ayni sekilde `event_type: run-bot` |
| `schedule` (GitHub cron) | Dusuk | yalnizca yedek olarak birakildi |

### 3.1 Harici zamanlayici (cron-job.org — ucretsiz)

1. https://cron-job.org ucretsiz hesap acin (e-posta ile).
2. **New cron job** -> repo olarak `gokhan1/bitget-signal-bot` secin.
3. **Cronjob URL**:
   `https://api.github.com/repos/gokhan1/bitget-signal-bot/actions/workflows/signal.yml/dispatches`
   **Method: POST**, **Header**: `Authorization: Bearer <PAT>`,
   `Accept: application/vnd.github+json`.
4. Schedule: `*/30 * * * *` (30 dakikada bir).
5. **Test edin** -> 'Execute cronjob' ile calistirin.

**PAT olusturma:** GitHub -> Settings -> Developer settings -> Personal access tokens ->
**Fine-grained tokens** -> yeni token, sadece `bitget-signal-bot` reposu,
permissions: **Actions: Read and write**. Classic PAT kullanacaksaniz scope:
`public_repo` + `workflow`.

Elle tetiklemek icin:

```bash
GH_PAT=github_pat_xxx python3 trigger.py
```

### 3.2 Cloudflare Worker (daha sik, 15dk)

`extras/worker.js` hazir. Cloudflare dashboard'ta Worker olusturup
`wrangler.toml` ile `*/15 * * * *` cron'u tanimlayin, `GH_REPO` ve `GH_PAT`
degiskenlerini ekleyin.

---

## 4. Sinyal kartinda ne var?

Giris, stop, TP1/TP2/TP3, R:R, qty, notional, teminat, likidasyon, fonlama
(ve negatif periyot sayisi), taker al/sat orani, long/short hesap orani,
acik pozisyon, RSI15, 24s degisim.

```
qty        = bakiye x risk% / |giris - stop|
notional   = qty x giris
teminat    = notional / 25
liq(long)  = giris x (1 - 1/25 + 0,005)
liq(short) = giris x (1 + 1/25 - 0,005)
```

---

## 5. Komutlar

```bash
python3 bot.py --selftest     # cevrimdisi kendini sinama
python3 bot.py --print        # tara, ekrana bas, Telegram'a gonderme
python3 bot.py --once --send  # tara ve Telegram'a gonder
python3 bot.py --json         # JSON cikti
```

Durum `state/bot_state.json` dosyasinda tutulur (cooldown + gunluk kota).
Workflow bu dosyayi her calistirmada repoya geri yazar; boylece cache
silinse bile cooldown kaybolmaz.

---

## 6. Guvenlik

* Telegram token'i **sadece GitHub Secrets** icinde tutulur, repoya hic girmez.
* Token'i baska yere koyduysaniz (ornegin sohbette paylastiysaniz):
  @BotFather -> `/revoke` ile iptal edip yenisini uretin.
* `.env` dosyasi `.gitignore` icinde, repoya **git add** edilmez.
* Bu bot yatirim tavsiyesi degildir; her sinyali borsada dogrulayin.
