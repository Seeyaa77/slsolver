# slsolver

Bypass shortlink ke tujuan asli (MediaFire, dll).

## Provider yang didukung
Dua provider safelink: **SafelinkU** dan **Move2link**.

| Input | Provider | Alur |
|---|---|---|
| `sfl.gl/...`, `*.safelinku` | SafelinkU | replay api session → verify → go, lalu baca halaman hop |
| `move2link.co/<slug>` | Move2link | Turnstile + 3 halaman tugas (didiami ~13.5s/halaman), track/finalize dipanggil langsung dari halaman |
| `go.move2link.co/?to=...` | Move2link gate | link beku: tunggu Turnstile, klik Continue to Destination |
| lainnya | redirect | ikuti rantai redirect sampai URL stabil |

## Fitur
- **Destinasi final** — mengembalikan URL tujuan asli dari shortlink
- **Direct link MediaFire (opsional)** — ambil tautan unduhan langsung tanpa probe HEAD yang membakar token one-shot
- **Browser warm** — simpan sesi Chrome antara request, job ke-2+ melewati Cloudflare (~9s vs ~24s cold); cf_clearance dipertahankan per host jadi ganti-ganti provider tidak bayar challenge lagi
- **Cepat di move2link** — halaman tugas cuma perlu dibuka dan didiami ~13.5s; tidak ada klik tombol sama sekali, 98s → ~40-44s
- **CLI + Web UI** — pakai lewat terminal atau browser

## Arsitektur
- `slsolver.py` — core solver (stdlib-only, CDP via subprocess Chrome)
- `web/server.py` — Flask API + job store (in-memory atau Upstash Redis)
- `web/ui/` — React + Vite + Motion, polling progress 350ms

## Install (lokal)
```bash
cd slsolver
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
cd web/ui && npm install && npm run build
cd ../..
python restart_server.py
# buka http://127.0.0.1:8787
```

## Pakai CLI
```bash
# hanya destinasi final
python slsolver.py "https://sfl.gl/xxx"

# + direct link MediaFire
python slsolver.py "https://sfl.gl/xxx" --direct

# headless (default offscreen, bukan --headless=new agar Turnstile jalan)
python slsolver.py "https://sfl.gl/xxx" --headless

# output JSON
python slsolver.py "https://sfl.gl/xxx" --json
```

Opsi:
```
--headless     jalankan Chrome offscreen (-2400,-2400)
--direct       ambil direct link MediaFire
--json         output JSON ke stdout
--timeout=SEC  batas waktu total (default 90)
--profile=DIR  direktori profil Chrome; yang disebut namanya disimpan antar run,
               jadi run berikutnya pakai cf_clearance lama (~30s lebih cepat)
--cookies=FILE dump cookies sfl.gl/khaddavi/litetekno ke file JSON
```

## Pakai Web UI
1. `python restart_server.py`
2. Buka `http://127.0.0.1:8787`
3. Tempel shortlink, centang "Ambil tautan unduhan langsung (MediaFire)" jika perlu
4. Klik Solve → lihat progress real-time

## Deploy

### Fly.io (server + warm browser)
```bash
fly launch --copy-config --name slsolver --region sin
fly secrets set CDP_WS=wss://... UPSTASH_REDIS_REST_URL=... UPSTASH_REDIS_REST_TOKEN=...
fly deploy
```
- `BROWSER_PERSIST=1` (default di fly.toml) → satu browser hangat, job berikutnya ~3s
- Butuh remote Chrome (browserless.io, dll) via `CDP_WS`

### Vercel (serverless, cold tiap request)
```bash
vercel link
vercel env add CDP_WS
vercel env add UPSTASH_REDIS_REST_URL
vercel env add UPSTASH_REDIS_REST_TOKEN
vercel env add BROWSER_PERSIST 0
vercel deploy
```
- Setiap request cold (~25s) karena tidak ada browser persist
- `api/index.py` + `vercel.json` sudah siap
- UI build otomatis via `web/ui/vercel.json`

## Variabel Lingkungan
| Variabel | Deskripsi |
|---|---|
| `CDP_WS` | WebSocket endpoint remote Chrome (wss://...) |
| `UPSTASH_REDIS_REST_URL` | URL REST Upstash Redis |
| `UPSTASH_REDIS_REST_TOKEN` | Token Upstash Redis |
| `BROWSER_PERSIST` | `1` = warm browser (Fly/local), `0` = per-request (Vercel) |
| `CORS_ORIGIN` | Origin UI yang diizinkan (default `*`) |

## Catatan Teknis
- Cloudflare Turnstile di sfl.gl butuh ~20 detik. Browser warm melewatinya lewat `cf_clearance` cookie.
- Gate move2link diukur, bukan ditebak: server cuma mau melangkahi token kalau halaman tugasnya benar-benar dibuka **dan** didiami. Replay API murni (tanpa buka halaman) selalu dapat tujuan placeholder walau didiami 18s; dengan halaman dibuka, 11.0-11.5s masih gagal 2 dari 6 run, 13.5s stabil. Klik tombol tidak perlu — `PUT /views/track` dan `POST /views/finalize` boleh dipanggil langsung dari halaman artikel.
- Token move2link adalah JWT HS256 yang ditandatangani server, jadi step tidak bisa dipalsukan atau dilompati; tiga halaman tugas itu wajib, masing-masing ~13.5s.
- MediaFire juga di belakang Cloudflare → direct link **harus** dibaca dari tab browser hidup, bukan `urllib`. Token di `href` one-shot, jadi jangan HEAD-probe.
- `slsolver.py` zero-dep (stdlib + subprocess Chrome). Chrome path otomatis deteksi Windows/Linux.
- Di container root: tambah `--no-sandbox` via env `SLSOLVER_CHROME` atau biarkan auto-deteksi.

## Struktur
```
slsolver.py              # core solver (CLI + library)
restart_server.py        # kill port 8787 + start Flask detached
web/server.py            # Flask API + SSE → polling + warm browser
web/ui/                  # React + Vite frontend
api/index.py             # Vercel entry point
fly.toml                 # Fly.io config
Dockerfile               # multi-stage build (UI + Python + Chromium)
.env.example             # template variabel
```

## Lisensi
MIT — lihat [LICENSE](LICENSE). Copyright (c) 2026 lieyrism.
