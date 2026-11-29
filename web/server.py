"""slsolver api.

Two deploy shapes, one file:
    fly / local   keeps a chrome process warm, so only the first job pays the
                  ~20s Cloudflare challenge (cf_clearance is reused)
    vercel        BROWSER_PERSIST=0 + CDP_WS to a remote browser, job state in
                  Upstash Redis, client polls /api/progress/<job>

POST /api/solve      {url, job}  blocks until done, writes progress as it goes
GET  /api/progress/<job>         {events, done, result}
GET  /api/health
"""
import json
import os
import sys
import threading
import time
import urllib.request
from urllib.parse import urlparse

from flask import Flask, jsonify, request, send_from_directory

BASE = os.path.dirname(os.path.abspath(__file__))
UI_DIST = os.path.join(BASE, 'ui', 'dist')
sys.path.insert(0, os.path.dirname(BASE))

import slsolver as S

app = Flask(__name__, static_folder=UI_DIST if os.path.isdir(UI_DIST) else None,
            static_url_path='')

# UI may be served from a different origin (Vercel) than the API.
CORS_ORIGIN = os.getenv('CORS_ORIGIN', '*')


@app.after_request
def cors(resp):
    resp.headers['Access-Control-Allow-Origin'] = CORS_ORIGIN
    resp.headers['Access-Control-Allow-Headers'] = 'Content-Type'
    resp.headers['Access-Control-Allow-Methods'] = 'GET, POST, OPTIONS'
    return resp


# --------------------------------------------------------------- support
# Shown in the UI so the input does not look like it accepts anything.
SUPPORT = [
    {'host': 'sfl.gl', 'name': 'SafelinkU', 'kind': 'safelink',
     'note': 'replay api session/verify/go, lalu ikuti halaman hop'},
    {'host': 'safelinku', 'name': 'SafelinkU', 'kind': 'safelink',
     'note': 'replay api session/verify/go, lalu ikuti halaman hop'},
    {'host': 'move2link.co', 'name': 'Move2link', 'kind': 'tugas',
     'note': 'Turnstile + 3 halaman tugas, lalu gate go.move2link.co'},
    {'host': 'go.move2link.co', 'name': 'Move2link gate', 'kind': 'gate',
     'note': 'link beku: klik Continue to Destination'},
]

def detect(url):
    host = (urlparse(url).hostname or '').lower()
    for item in SUPPORT:
        if item['host'] in host:
            return item
    return {'host': host, 'name': 'redirect', 'kind': 'umum',
            'note': 'ikuti rantai redirect sampai stabil'}

# --------------------------------------------------------------- job store
REDIS_URL = (os.getenv('UPSTASH_REDIS_REST_URL') or '').rstrip('/')
REDIS_TOKEN = os.getenv('UPSTASH_REDIS_REST_TOKEN') or ''
MEM = {}


def _redis(cmd_path, body=None):
    req = urllib.request.Request(f'{REDIS_URL}/{cmd_path}',
                                 data=body.encode() if body is not None else None,
                                 method='POST' if body is not None else 'GET',
                                 headers={'Authorization': f'Bearer {REDIS_TOKEN}'})
    with urllib.request.urlopen(req, timeout=5) as r:
        return json.loads(r.read().decode())


def store_put(job, payload):
    MEM[job] = payload
    if REDIS_URL and REDIS_TOKEN:
        try:
            _redis(f'set/job:{job}?EX=1800', json.dumps(payload))
        except Exception:
            pass  # memory copy above still serves a single-instance deploy


def store_get(job):
    if REDIS_URL and REDIS_TOKEN:
        try:
            got = _redis(f'get/job:{job}').get('result')
            if got:
                return json.loads(got)
        except Exception:
            pass
    return MEM.get(job)


# --------------------------------------------------------------- browser
PERSIST = os.getenv('BROWSER_PERSIST', '1') != '0'
BUSY = threading.Lock()
WARM = {'browser': None}


def acquire_browser():
    """Return (browser, owned). Owned means the caller closes it.

    Only called while BUSY is held, so no second lock here.
    """
    if not PERSIST:
        return S.Browser().open(), True
    if WARM['browser'] is None:
        WARM['browser'] = S.Browser().open()
    return WARM['browser'], False


def drop_browser():
    if WARM['browser'] is not None:
        try:
            WARM['browser'].close()
        except Exception:
            pass
        WARM['browser'] = None


# --------------------------------------------------------------- routes
@app.get('/api/support')
def support():
    return jsonify(SUPPORT)

@app.get('/api/health')
def health():
    return jsonify(status='ok', warm=WARM['browser'] is not None,
                   redis=bool(REDIS_URL), persist=PERSIST)


@app.get('/api/progress/<job>')
def progress(job):
    return jsonify(store_get(job) or {'events': [], 'done': False})


@app.post('/api/solve')
def solve():
    data = request.get_json(silent=True) or {}
    url = (data.get('url') or '').strip()
    if not url:
        return jsonify(error='url required'), 400
    if not url.startswith(('http://', 'https://')):
        url = 'https://' + url
    job = (data.get('job') or '').strip() or f'{int(time.time() * 1000)}'
    S.DIRECT = bool(data.get('direct'))  # jobs are serialized, so a module flag is safe

    if not BUSY.acquire(blocking=False):
        store_put(job, {'events': [], 'done': True, 'result': {'error': 'busy'}})
        return jsonify(error='busy'), 409

    events = []
    store_put(job, {'events': [], 'done': False})

    def hook(ev):
        events.append(ev)
        store_put(job, {'events': list(events), 'done': False})

    t0 = time.time()
    owned = False
    browser = None
    try:
        browser, owned = acquire_browser()
        S.HOOK = hook
        res = S.solve(url, browser=browser)
    except Exception as exc:
        res = {'error': str(exc)}
        if owned or PERSIST:
            drop_browser()  # a dead warm browser must not poison the next job
    finally:
        S.HOOK = None
        if owned and browser is not None:
            try:
                browser.close()
            except Exception:
                pass
        BUSY.release()

    res['provider'] = detect(url)
    res['elapsed'] = round(time.time() - t0, 1)
    store_put(job, {'events': list(events), 'done': True, 'result': res})
    return jsonify(res)


# SPA fallback, only when this process also serves the build
if os.path.isdir(UI_DIST):
    @app.get('/', defaults={'path': ''})
    @app.get('/<path:path>')
    def spa(path):
        if path and os.path.exists(os.path.join(UI_DIST, path)):
            return send_from_directory(UI_DIST, path)
        return send_from_directory(UI_DIST, 'index.html')


if __name__ == '__main__':
    port = int(os.getenv('PORT', '8787'))
    print(f'server -> http://127.0.0.1:{port}')
    app.run(host='0.0.0.0', port=port, threaded=True)
