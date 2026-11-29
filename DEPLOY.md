# deploy

Two shapes. Same code, different env.

| | full vercel | fly / local |
|---|---|---|
| browser | remote over `CDP_WS` | chromium in the image, kept warm |
| job state | Upstash Redis | process dict |
| progress | `GET /api/progress/<job>` | same |
| first job | ~25s | ~25s |
| later jobs | ~25s (new browser each time) | ~3-6s (cf_clearance reused) |

The 25s is Cloudflare's managed challenge on the shortlink host. Only a warm
profile skips it, and serverless has no warm profile, so that win belongs to
fly/local.

## full vercel

Needs three things serverless cannot provide by itself:

    CDP_WS=wss://production-sfo.browserless.io?token=XXX
    UPSTASH_REDIS_REST_URL=https://xxx.upstash.io
    UPSTASH_REDIS_REST_TOKEN=XXX
    BROWSER_PERSIST=0

`api/index.py` exports the same Flask app; `vercel.json` builds the UI into
`web/ui/dist` and rewrites `/api/*` to the function.

`maxDuration: 300` requires Vercel Pro. On Hobby the cap is 60s, which a cold
job can exceed.

Browserbase needs a session created through their API before you have a ws
url; browserless hands one out per connection at the url above.

## fly

    fly launch --no-deploy --copy-config --name slsolver
    fly deploy

Dockerfile installs Chromium + Xvfb; `SLSOLVER_CHROME=/usr/bin/chromium`.
Keep one machine: the warm browser and the job dict are process-local.

## local

    python restart_server.py     # detached, port 8787
    cd web/ui && npm run build

Then open http://127.0.0.1:8787.

## ui only on vercel

If you keep the backend on fly:

    cd web/ui
    vercel --prod

with `VITE_API_BASE=https://slsolver.fly.dev` set at build time. Vite inlines
it, so changing it needs a rebuild, not a redeploy. `web/ui/vercel.json` has
the SPA rewrite.

## status

Verified locally: cold job ~25s, warm jobs ~3-6s, progress polling, CORS,
`/api/health`. Unverified: the Vercel deploy itself, because it needs the
three paid services above before anything can run.
