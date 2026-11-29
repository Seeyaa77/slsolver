"""slsolver - safelink bypass: api replay + hop parse. no clicks, no ui walking.

made by lieyrism

browser:
    local   spawns chrome, then talks raw CDP over websocket
    remote  set CDP_URL (http base) or CDP_WS (browser websocket) and it
            connects instead. needed on any host without a chrome binary.

usage:
    python slsolver.py                       # interactive prompt
    python slsolver.py <shortlink>           # headless by default
    python slsolver.py <shortlink> --headed  # watch the browser

flags: --headed --json --direct --dump --timeout=SEC --profile=DIR
       --cdp=URL --cdp-ws=WS

a --profile=DIR you name is kept between runs, so the second run reuses
cf_clearance and skips the ~30s Cloudflare challenge.
"""
import base64
import json
import os
import random
import re
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import urlparse

def decode_jwt_payload(token):
    """Decode JWT payload (middle part) without verification."""
    try:
        parts = token.split('.')
        if len(parts) != 3:
            return None
        payload = parts[1]
        # base64url decode: add padding, replace -/_, then decode
        payload += '=' * (-len(payload) % 4)
        payload = payload.replace('-', '+').replace('_', '/')
        return json.loads(base64.b64decode(payload))
    except Exception:
        return None

CHROME_CANDIDATES = [
    r'C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe',
    r'C:\\Program Files (x86)\\Google\\Chrome\\Application\\chrome.exe',
    r'C:\\Program Files (x86)\\Microsoft\\Edge\\Application\\msedge.exe',
    '/usr/bin/chromium',
    '/usr/bin/chromium-browser',
    '/usr/bin/google-chrome',
    '/usr/bin/google-chrome-stable',
]
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
HOOK = None

# Images, fonts and media carry no information we need and dominate load time on
# the ad-heavy article page. Ad networks are dropped for the same reason.
BLOCK = [
    '*.png', '*.jpg', '*.jpeg', '*.gif', '*.webp', '*.svg', '*.ico',
    '*.woff', '*.woff2', '*.ttf', '*.otf', '*.mp4', '*.webm',
    '*googlesyndication*', '*doubleclick*', '*adservice*', '*pagead2*',
    '*google_vignette*', '*tolaneration*', '*pawawaugend*', '*histats*',
    '*cloudflareinsights*', '*facebook.net*', '*analytics*',
]

SKIP_HOSTS = ('sfl.gl', 'safelinku', 'khaddavi', 'litetekno', 'google', 'gstatic',
              'googleapis', 'doubleclick', 'googlesyndication', 'facebook', 'twitter',
              'whatsapp', 'w3.org', 'jsdelivr', 'cdnjs', 'unpkg', 'bootstrapcdn',
              'cloudflare', 'monetag', 'propellerads', 'onclickalgo', 'adsterra')

DEST_RE = re.compile(r'https?://[^\s\"\'<>()\\]+')

argv = sys.argv[1:]
flags = [a for a in argv if a.startswith('--')]
start_url = next((a for a in argv if not a.startswith('--')), None)

def flag(name):
    return ('--' + name) in flags

def opt(name, default):
    for a in flags:
        if a.startswith('--' + name + '='):
            return a.split('=', 1)[1]
    return default

HEADED = flag('headed')
JSONOUT = flag('json')
DIRECT = flag('direct')
DUMP = flag('dump')
BUDGET = int(opt('timeout', '90'))
PROFILE = opt('profile', None) or tempfile.mkdtemp(prefix='slsolver-')
PORT = random.randint(9400, 9800)
CDP_URL = (os.getenv('CDP_URL') or opt('cdp', None) or '').strip() or None
CDP_WS = (os.getenv('CDP_WS') or opt('cdp-ws', None) or '').strip() or None
POLL = 0.06

def enable_vt():
    try:
        sys.stdout.reconfigure(encoding='utf-8', errors='replace')
        sys.stderr.reconfigure(encoding='utf-8', errors='replace')
    except Exception:
        pass
    if os.name == 'nt':
        try:
            import ctypes
            k = ctypes.windll.kernel32
            k.SetConsoleOutputCP(65001)
            k.SetConsoleMode(k.GetStdHandle(-11), 7)
        except Exception:
            pass

TTY = sys.stdout.isatty() and not JSONOUT
enable_vt()
if TTY:
    R, B, D, C, G, Y, RD = '\033[0m', '\033[1m', '\033[2m', '\033[36m', '\033[32m', '\033[33m', '\033[31m'
else:
    R = B = D = C = G = Y = RD = ''

BANNER = f"""{C}{B}
   \u250c\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2510
   \u2502   \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557\u2588\u2588\u2557     \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557 \u2588\u2588\u2588\u2588\u2588\u2588\u2557 \u2588\u2588\u2557    \u2588\u2588\u2557  \u2502
   \u2502   \u2588\u2588\u2554\u2550\u2550\u2550\u2550\u255d\u2588\u2588\u2551     \u2588\u2588\u2554\u2550\u2550\u2550\u2550\u255d\u2588\u2588\u2554\u2550\u2550\u2550\u2588\u2588\u2557\u2588\u2588\u2551    \u2588\u2588\u2551  \u2502
   \u2502   \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557\u2588\u2588\u2551     \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557\u2588\u2588\u2551   \u2588\u2588\u2551\u2588\u2588\u2551 \u2588\u2557 \u2588\u2588\u2551  \u2502
   \u2502   \u255a\u2550\u2550\u2550\u2550\u2588\u2588\u2551\u2588\u2588\u2551     \u255a\u2550\u2550\u2550\u2550\u2588\u2588\u2551\u2588\u2588\u2551   \u2588\u2588\u2551\u2588\u2588\u2551\u2588\u2588\u2588\u2557\u2588\u2588\u2551  \u2502
   \u2502   \u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2551\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2557\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2588\u2551\u255a\u2588\u2588\u2588\u2588\u2588\u2588\u2554\u255d\u255a\u2588\u2588\u2588\u2554\u2588\u2588\u2588\u2554\u255d  \u2502
   \u2502   \u255a\u2550\u2550\u2550\u2550\u2550\u2550\u255d\u255a\u2550\u2550\u2550\u2550\u2550\u2550\u255d\u255a\u2550\u2550\u2550\u2550\u2550\u2550\u255d \u255a\u2550\u2550\u2550\u2550\u2550\u255d  \u255a\u2550\u2550\u255d\u255a\u2550\u2550\u255d   \u2502
   \u2502{R}{C}{B}            safelink bypass  \u00b7  api mode          {R}{C}{B}\u2502
   \u2502{R}{D}                  made by lieyrism                 {R}{C}{B}\u2502
   \u2514\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2500\u2518{R}
"""
FRAMES = '\u280b\u2819\u2839\u2838\u283c\u2834\u2826\u2827\u2807\u280f'

def hook(kind, **kw):
    if HOOK is None:
        return
    try:
        HOOK(dict(type=kind, **kw))
    except Exception:
        pass

def banner():
    if TTY:
        print(BANNER)

def step(n, total, text):
    hook('stage', n=n, total=total, text=text)
    if TTY:
        print(f"{D}[{n}/{total}]{R} {text}")
    else:
        print(f'[{n}/{total}] {text}')

def ok(msg):
    hook('ok', text=msg)
    print(f"  {G}\u2714{R} {msg}" if TTY else f'  OK  {msg}', flush=True)

def info(msg):
    hook('info', text=msg)
    print(f"  {D}\u00b7 {msg}{R}" if TTY else f'      {msg}', flush=True)

def bad(msg):
    hook('bad', text=msg)
    print(f"  {RD}\u2718{R} {msg}" if TTY else f'  ERR {msg}', flush=True)

def spin(msg, fn, timeout, interval=POLL):
    t0 = time.time()
    i = 0
    while time.time() - t0 < timeout:
        got = fn()
        if got:
            if TTY:
                sys.stdout.write('\r' + ' ' * (len(msg) + 12) + '\r')
                sys.stdout.flush()
            return got
        if TTY:
            sys.stdout.write(f"\r  {Y}{FRAMES[i % 10]}{R} {msg} {D}{time.time() - t0:.1f}s{R} ")
            sys.stdout.flush()
        i += 1
        time.sleep(interval)
    if TTY:
        sys.stdout.write('\r' + ' ' * (len(msg) + 12) + '\r')
        sys.stdout.flush()
    return None

class WS:
    def __init__(self, url):
        u = urlparse(url)
        secure = u.scheme == 'wss'
        self.sock = socket.create_connection((u.hostname, u.port or (443 if secure else 80)), timeout=30)
        if secure:
            import ssl
            self.sock = ssl.create_default_context().wrap_socket(self.sock, server_hostname=u.hostname)
        path = u.path or '/'
        if u.query:
            path += '?' + u.query
        key = base64.b64encode(os.urandom(16)).decode()
        host = u.hostname if u.port in (None, 80, 443) else f'{u.hostname}:{u.port}'
        req = (f'GET {path} HTTP/1.1\r\nHost: {host}\r\n'
               f'Upgrade: websocket\r\nConnection: Upgrade\r\n'
               f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n')
        self.sock.sendall(req.encode())
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = self.sock.recv(1)
            if not chunk:
                raise RuntimeError('websocket handshake closed')
            head += chunk
        if b' 101 ' not in head.split(b'\r\n')[0]:
            raise RuntimeError('websocket handshake rejected: ' + head[:160].decode('latin1'))

    def _read(self, n):
        buf = b''
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise RuntimeError('websocket closed')
            buf += chunk
        return buf

    def send_text(self, text):
        payload = text.encode()
        header = bytearray([0x81])
        n = len(payload)
        if n < 126:
            header.append(0x80 | n)
        elif n < 65536:
            header.append(0x80 | 126)
            header += struct.pack('>H', n)
        else:
            header.append(0x80 | 127)
            header += struct.pack('>Q', n)
        mask = os.urandom(4)
        header += mask
        self.sock.sendall(bytes(header) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def recv_text(self):
        data = b''
        while True:
            b1, b2 = self._read(2)
            fin, opcode = b1 & 0x80, b1 & 0x0F
            length = b2 & 0x7F
            if length == 126:
                length = struct.unpack('>H', self._read(2))[0]
            elif length == 127:
                length = struct.unpack('>Q', self._read(8))[0]
            payload = self._read(length) if length else b''
            if opcode == 0x9:
                self.sock.sendall(b'\x8a\x80' + os.urandom(4))
                continue
            if opcode == 0x8:
                raise RuntimeError('websocket closed by peer')
            data += payload
            if fin:
                return data.decode('utf-8', 'replace')

    def close(self):
        try:
            self.sock.close()
        except OSError:
            pass

class CDP:
    """Browser-level CDP. Commands carry a sessionId to reach a target."""

    def __init__(self, ws_url):
        self.ws = WS(ws_url)
        self.seq = 0

    def send(self, method, params=None, session_id=None):
        self.seq += 1
        msg = {'id': self.seq, 'method': method, 'params': params or {}}
        if session_id:
            msg['sessionId'] = session_id
        self.ws.send_text(json.dumps(msg))
        while True:
            reply = json.loads(self.ws.recv_text())
            if reply.get('id') != self.seq:
                continue
            if 'error' in reply:
                raise RuntimeError(f'{method}: {reply["error"]}')
            return reply.get('result', {})

    def close(self):
        self.ws.close()

class Tab:
    def __init__(self, cdp):
        self.cdp = cdp
        self.target_id = cdp.send('Target.createTarget', {'url': 'about:blank'})['targetId']
        self.sid = cdp.send('Target.attachToTarget',
                            {'targetId': self.target_id, 'flatten': True})['sessionId']

    def send(self, method, params=None):
        return self.cdp.send(method, params, self.sid)

    def ev(self, expr):
        try:
            r = self.send('Runtime.evaluate',
                          {'expression': expr, 'returnByValue': True, 'awaitPromise': True})
            return r.get('result', {}).get('value')
        except Exception:
            return None

    def state(self):
        raw = self.ev('JSON.stringify({u:location.href,t:document.title,r:document.readyState,'
                      'x:document.cookie.indexOf("XSRF-TOKEN")>-1})')
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def close(self):
        try:
            self.cdp.send('Target.closeTarget', {'targetId': self.target_id})
        except Exception:
            pass

def cdp_endpoint(base, path):
    if '?' in base:
        head, query = base.split('?', 1)
        return head.rstrip('/') + path + '?' + query
    return base.rstrip('/') + path

def http_json(url, method='GET'):
    req = urllib.request.Request(url, method=method)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read().decode())

class Browser:
    """One browser, local or remote. Local is spawned and torn down here."""

    def __init__(self):
        self.proc = None
        self.cdp = None

    def open(self):
        if CDP_WS:
            self.cdp = CDP(CDP_WS)
            return self
        base = CDP_URL or self._spawn()
        self.cdp = CDP(http_json(cdp_endpoint(base, '/json/version'))['webSocketDebuggerUrl'])
        return self

    def _spawn(self):
        exe = os.getenv('SLSOLVER_CHROME') or next((p for p in CHROME_CANDIDATES if os.path.exists(p)), None)
        if not exe:
            raise RuntimeError('no chrome found; set CDP_URL or SLSOLVER_CHROME')
        args = [exe, f'--remote-debugging-port={PORT}', f'--user-data-dir={PROFILE}',
                '--no-first-run', '--no-default-browser-check',
                '--disable-blink-features=AutomationControlled', '--window-size=400,700']
        if os.name != 'nt' and os.geteuid() == 0:
            args.append('--no-sandbox')
        if flag('headless'):
            args.append('--headless=new')
        elif not HEADED:
            args += ['--window-position=-2400,-2400', '--disable-backgrounding-occluded-windows',
                     '--disable-renderer-backgrounding', '--disable-features=CalculateNativeWinOcclusion']
        args.append('about:blank')
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        base = f'http://127.0.0.1:{PORT}'
        deadline = time.time() + 40
        while time.time() < deadline:
            try:
                http_json(base + '/json/version')
                return base
            except OSError:
                time.sleep(0.1)
        raise RuntimeError(f'devtools never came up on port {PORT}')

    def close(self):
        if self.cdp:
            try:
                self.cdp.close()
            except Exception:
                pass
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if opt('profile', None) is None:
            shutil.rmtree(PROFILE, ignore_errors=True)

SOLVER = r"""(async () => {
  const ck = (n) => { const m = document.cookie.match(new RegExp('(?:^|; )' + n + '=([^;]*)')); return m ? decodeURIComponent(m[1]) : null; };
  const xsrf = ck('XSRF-TOKEN');
  if (!xsrf) return JSON.stringify({ steps: [], error: 'no XSRF-TOKEN cookie' });
  const post = async (p, b) => {
    const r = await fetch(p, { method: 'POST', credentials: 'include', headers: { 'content-type': 'application/json', accept: 'application/json, text/plain, */*', 'x-xsrf-token': xsrf, 'x-requested-with': 'XMLHttpRequest' }, body: JSON.stringify(b) });
    let j = null; try { j = await r.json(); } catch (e) {}
    return { status: r.status, body: j };
  };
  const token = () => {
    const hex = [...crypto.getRandomValues(new Uint8Array(48))].map((x) => x.toString(16).padStart(2, '0')).join('');
    const tail = '#' + btoa(hex);
    return xsrf.slice(0, 128 - tail.length) + tail;
  };
  const out = { steps: [] };
  const s = await post('/api/session', { _token: token() });
  out.steps.push(['session', s.status, s.body && (s.body.step !== undefined ? 'step=' + s.body.step : JSON.stringify(s.body).slice(0, 60))]);
  if (s.body && s.body.step === 1) {
    const v = await post('/api/verify', { _a: 0 });
    out.steps.push(['verify', v.status, v.body && v.body.target ? 'target' : JSON.stringify(v.body || {}).slice(0, 60)]);
    if (v.body && v.body.target) {
      const rr = await fetch(v.body.target, { credentials: 'include', redirect: 'follow' });
      out.steps.push(['follow', rr.status, '']);
      const s2 = await post('/api/session', { _token: token() });
      out.steps.push(['session2', s2.status, s2.body && s2.body.step !== undefined ? 'step=' + s2.body.step : '']);
    }
  }
  const k = Math.floor(Math.random() * 1000);
  const size = (window.innerWidth + k) * 2 + '.' + (window.innerHeight + k) * 2;
  const g = await post('/api/go', { key: k, size, ado: localStorage.getItem('ado') });
  out.steps.push(['go', g.status, g.body && g.body.url ? 'url' : JSON.stringify(g.body || {}).slice(0, 60)]);
  if (g.body && g.body.url) out.url = g.body.url;
  return JSON.stringify(out);
})()"""

def skipped(host):
    return any(s in host for s in SKIP_HOSTS)

def extract_dest(html):
    for u in DEST_RE.findall(html.replace('\\/', '/')):
        u = u.rstrip('.,;:')
        host = (urlparse(u).hostname or '').lower()
        if host and not skipped(host):
            return u
    return None

MF_EXPR = """(() => {
  const a = document.querySelector('#downloadButton') || document.querySelector('a.input.popsok');
  if (!a) return null;
  const lab = document.querySelector('.dl-btn-label');
  const size = (document.querySelector('.details li span') || {}).textContent || '';
  return JSON.stringify({href: a.href, name: (lab && lab.title) || null, size: size.trim(),
                         text: (document.body.innerText || '').slice(0, 1200)});
})()"""

UNITS = {'KB': 1024, 'MB': 1024 ** 2, 'GB': 1024 ** 3}

def mediafire_direct(tab, page_url):
    """Read the download href out of the live page.

    urllib cannot do this: MediaFire sits behind Cloudflare and answers a plain
    request with 403 "Just a moment..." for some files, while this browser
    already holds the clearance. The href carries a one-shot token, so it is
    read and never probed.
    """
    tab.send('Page.navigate', {'url': page_url})
    deadline = time.time() + 45
    got = None
    # the href shows up before the details block, so give the size 3s more
    size_deadline = None
    while time.time() < deadline:
        st = tab.state()
        if st and st.get('r') == 'complete':
            raw = tab.ev(MF_EXPR)
            if raw:
                try:
                    cand = json.loads(raw)
                except ValueError:
                    cand = None
                if cand and cand.get('href'):
                    got = cand
                    if cand.get('size'):
                        break
                    size_deadline = size_deadline or time.time() + 1.5
                    if time.time() > size_deadline:
                        break
        time.sleep(0.1)
    if not got:
        return {'error': 'tombol download tidak ketemu'}
    size = got.get('size') or ''
    if not size:
        # layout varies: the details list is absent on some variants, but the
        # button itself always reads DOWNLOAD (896.41MB)
        found = re.search(r'DOWNLOAD\s*\(([\d.]+\s*[KMG]B)\)', got.get('text') or '', re.I)
        size = found.group(1) if found else ''
    m = re.match(r'([\d.]+)\s*([KMG]B)', size, re.I)
    return {'direct': got['href'],
            'status': 200, 'type': 'application/octet-stream',
            'size': int(float(m.group(1)) * UNITS[m.group(2).upper()]) if m else 0,
            'size_text': f'{m.group(1)} {m.group(2).upper()}' if m else None,
            'filename': got.get('name')}

def probe(url):
    req = urllib.request.Request(url, method='HEAD', headers={'user-agent': UA})
    try:
        with urllib.request.urlopen(req, timeout=20) as h:
            return {'status': h.status, 'type': h.headers.get('content-type'),
                    'size': int(h.headers.get('content-length') or 0)}
    except Exception:
        return None

def wipe(tab, keep_host):
    """Drop every cookie that is not the shortlink host's.

    cf_clearance survives on every host: it is domain-scoped and valid, so a
    run for another provider no longer throws away the warm browser. The
    article session and XSRF token are stale and would make the replay return
    nothing, so they go.
    """
    try:
        cookies = tab.send('Network.getAllCookies').get('cookies', [])
    except Exception:
        return 0
    killed = 0
    for c in cookies:
        if c.get('name') == 'cf_clearance':
            continue
        if keep_host not in c.get('domain', ''):
            try:
                tab.send('Network.deleteCookies', {'name': c['name'],
                                                   'domain': c['domain'],
                                                   'path': c.get('path', '/')})
                killed += 1
            except Exception:
                pass
    return killed


M2L_API = 'https://m2l-api.siendu.com/api/v1'
M2L_CSRF = 'f62i45iojk53j53kjqnfa'

M2L_GOOD = ['Gratis Dengan Iklan', 'Lanjutkan \u2192', 'Lanjutkan', 'Proceed now',
            'Continue Here', "I'm not a robot", 'Continue', 'Continue Now',
            'Teruskan', 'Open', 'Tap Here', 'Get Link', 'Go', 'Go on',
            'Lanjut', 'Buka', 'Klik di Sini', 'Klik']

M2L_PICK = r"""(function(G){
  var bs=[].slice.call(document.querySelectorAll('button')).filter(function(x){return x.offsetParent!==null;});
  var n=function(t){return (t||'').replace(/\s+/g,' ').trim();};
  if(/Waiting\s+\d+\s+seconds/.test(document.body.innerText||'')){return JSON.stringify({wait:true});}
  var tgt=null,lab=null;
  for(var i=0;i<G.length;i++){var f=bs.filter(function(x){return n(x.innerText)===G[i];})[0];if(f){tgt=f;lab=G[i];break;}}
  if(!tgt){return JSON.stringify({btns: bs.map(function(x){return n(x.innerText);}).filter(Boolean).slice(0,18)});}
  tgt.click();
  return JSON.stringify({clicked: lab});
})(%s)"""

M2L_GOOD = ['Gratis Dengan Iklan', 'Lanjutkan \u2192', 'Lanjutkan', 'Proceed now',
            'Continue Here', "I'm not a robot", 'Continue', 'Continue Now',
            'Teruskan', 'Open', 'Tap Here', 'Get Link', 'Go', 'Go on',
            'Lanjut', 'Buka', 'Klik di Sini', 'Klik', 'Access']

# Signature of the current task page: step text, countdown, visible button labels.
M2L_SIG = r"""(function(){
  var n=function(t){return (t||'').replace(/\s+/g,' ').trim();};
  var bs=[].slice.call(document.querySelectorAll('button')).filter(function(x){return x.offsetParent!==null;});
  var step=(document.body.innerText.match(/Step:\s*\d+\s*\/\s*\d+/i)||[''])[0];
  var waiting=/Waiting\s+\d+\s+seconds/.test(document.body.innerText||'');
  return JSON.stringify({step:step, waiting:waiting,
    btns:bs.map(function(x){return n(x.innerText);}).filter(Boolean)});
})()"""

M2L_CLICK = r"""(function(L){
  var n=function(t){return (t||'').replace(/\s+/g,' ').trim();};
  var b=[].slice.call(document.querySelectorAll('button')).filter(function(x){return x.offsetParent!==null;})
        .filter(function(x){return n(x.innerText)===L;})[0];
  if(!b){return 'no';}
  b.click();
  return 'ok';
})(%s)"""

def _sig(tab):
    raw = tab.ev(M2L_SIG)
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}

# The real step button (component P) always carries the variant ring class
# "focus:!ring-*"; the decoy ad buttons (component T) never do. So we click by
# structure, not by label, and the ad popups are neutered.
M2L_PICK = r"""(function(){
  var n=function(t){return (t||'').replace(/\s+/g,' ').trim();};
  var bs=[].slice.call(document.querySelectorAll('button')).filter(function(x){return x.offsetParent!==null;});
  var ps=bs.filter(function(x){return (x.className||'').indexOf('focus:!ring-')>=0;});
  var p=ps[0];
  if(p && !p.disabled){p.click();return JSON.stringify({did:'P',label:n(p.innerText)});}
  var free=bs.filter(function(x){return n(x.innerText)==='Gratis Dengan Iklan';})[0];
  if(free){free.click();return JSON.stringify({did:'free'});}
  var lanj=bs.filter(function(x){return n(x.innerText)==='Lanjutkan \u2192';})[0];
  if(lanj){lanj.click();return JSON.stringify({did:'lanjut'});}
  if(p){return JSON.stringify({did:'disabled'});}
  return JSON.stringify({did:'none',btns:bs.map(function(x){return n(x.innerText);}).filter(Boolean).slice(0,14)});
})()"""

NOOPEN = "(function(){try{window.open=function(){return null;};}catch(e){}})()"

# Each task page holds every label behind a 2/7/12s countdown. Halving timers
# >=1s cuts the ~21s per article to ~10.5s and keeps the real destination.
# Verified: /2 gives the mcaddon 3/3 runs, /2.5 and /3 fall back to the dead
# MP3 placeholder, so the server wants roughly 10s of dwell per article.
M2L_SCALE = r"""(function(){
  if(window.__slscale){return "already";}
  window.__slscale=1;
  var si=window.setInterval, st=window.setTimeout;
  var f=function(d){return typeof d==="number"&&d>=1000?Math.max(1,Math.round(d/2)):d;};
  window.setInterval=function(a,d){return si(a,f(d));};
  window.setTimeout=function(a,d){return st(a,f(d));};
  return "ok";
})()"""

def solve_move2link(tab, start_url, chain, budget, total):
    """move2link.co -> Turnstile -> artikel siendu -> step machine UI (klik) lintas
    artikel -> go.move2link.co/?to=... -> tujuan asli. Jalur klik inilah yang bikin
    server ngasih file asli; track/finalize langsung (tanpa klik tugas) cuma kasih
    placeholder mati (MP3)."""
    import base64

    step(2, total, 'menunggu sesi siendu (setelah Turnstile)')

    def wait_session():
        s = tab.state()
        if not s or s['u'].startswith('about:'):
            return None
        u = s['u']
        host = (urlparse(u).hostname or '').lower()
        if 'siendu.com' in host and '/blog/' in u and 'token=' not in u:
            if tab.ev("!!(document.cookie.split('; ').find(c=>c.startsWith('SESSION=')))"):
                return s
        return None

    st = spin('menunggu sesi siendu', wait_session, 90)
    if not st:
        bad('sesi siendu timeout')
        return None
    chain.append({'step': 'siendu', 'url': st['u']})
    ok('sesi siendu terbuka')

    # Speed: after the challenge is done it is safe to compress the page timers.
    tab.ev(M2L_SCALE)
    tab.send('Page.addScriptToEvaluateOnNewDocument', {'source': M2L_SCALE})

    # Mobile viewport: this is the layout the task flow expects.
    tab.send('Emulation.setDeviceMetricsOverride',
             {'width': 400, 'height': 900, 'deviceScaleFactor': 2, 'mobile': True})
    tab.send('Page.addScriptToEvaluateOnNewDocument', {'source': NOOPEN})
    tab.ev(NOOPEN)

    step(3, total, 'menelusuri halaman tugas (klik)')
    clicks = 0
    last = None
    same = 0
    deadline = time.time() + 150
    while time.time() < deadline:
        s = tab.state() or {}
        u = s.get('u', '')
        host = (urlparse(u).hostname or '').lower()
        if 'go.move2link.co' in host:
            q = urllib.parse.parse_qs(urlparse(u).query)
            to = (q.get('to') or [''])[0]
            dest = None
            if to:
                try:
                    dest = base64.b64decode(to).decode('utf-8', 'replace')
                except Exception:
                    dest = None
            if dest:
                chain.append({'step': 'go', 'url': u, 'to': dest})
                ok('tujuan asli: ' + dest)
                return dest
            info('go.move2link.co tanpa to, lanjut')
        if 'mediafire.com' in host:
            chain.append({'step': 'dest', 'url': u})
            ok('tujuan: ' + u)
            return u

        raw = tab.ev(M2L_PICK)
        try:
            p = json.loads(raw) if raw else {}
        except ValueError:
            p = {}
        did = p.get('did')
        if did in (None, 'none'):
            time.sleep(0.06)
            continue
        if did == 'disabled':
            time.sleep(0.08)
            continue
        key = (did, p.get('label'))
        if key == last:
            same += 1
        else:
            same = 1
            last = key
        if same >= 8:
            info('macet di %s \u00b7 btns=%s' % (key, p.get('btns')))
            same = 1
        clicks += 1
        if clicks % 12 == 0:
            info('%d klik \u00b7 %s' % (clicks, p.get('label') or did))
        time.sleep(0.12)
    bad('alur tugas timeout setelah %d klik' % clicks)
    return None

def solve_go(tab, chain, total):
    """go.move2link.co/?to=... -> Turnstile -> klik Continue to Destination
    -> tujuan (sudah ter-encode di parameter to)."""
    step(2, total, 'menunggu Turnstile go.move2link.co')

    def gate():
        s = tab.state()
        if not s:
            return None
        has = tab.ev("(()=>{const b=[...document.querySelectorAll('button')].find(x=>/Continue to Destination|Lanjut|Continue/i.test(x.innerText||''));return !!b})()")
        return s if has else None

    st = spin('menunggu gate go.move2link', gate, BUDGET)
    if not st:
        bad('gate go.move2link timeout')
        return None
    chain.append({'step': 'go_gate', 'url': st['u']})
    ok('gate terbuka')

    step(3, total, 'klik Continue to Destination')
    clicked = tab.ev("(()=>{const b=[...document.querySelectorAll('button')].find(x=>/Continue to Destination|Lanjut|Continue/i.test(x.innerText||''));if(!b)return 'no';b.scrollIntoView({block:'center'});b.click();return 'ok'})()")
    if clicked != 'ok':
        bad('tombol Continue tidak ketemu')
        return None

    step(4, total, 'menunggu tujuan')

    def done():
        s = tab.state()
        if not s:
            return None
        host = (urlparse(s['u']).hostname or '').lower()
        return s if host and host != 'go.move2link.co' else None

    st2 = spin('menunggu tujuan', done, BUDGET)
    if not st2:
        bad('tujuan tidak tercapai')
        return None
    ok('tujuan: ' + st2['u'])
    chain.append({'step': 'go_dest', 'url': st2['u']})
    return st2['u']

def solve(url, browser=None):
    total = 4
    chain = []
    own = browser is None
    if own:
        browser = Browser().open()
    tab = None
    try:
        step(1, total, 'membuka shortlink')
        tab = Tab(browser.cdp)
        tab.send('Network.enable')
        # Page.enable is required for Page.addScriptToEvaluateOnNewDocument to
        # apply to later navigations (the task pages after the first article).
        tab.send('Page.enable')
        start_host = (urlparse(url).hostname or '').lower()
        # Don't block images/fonts on move2link.co - they are needed for Turnstile
        if 'move2link.co' in start_host:
            # Only block ads/analytics, allow images/fonts for Turnstile
            tab.send('Network.setBlockedURLs', {'urls': [u for u in BLOCK if not u.startswith('*.')]})
        else:
            tab.send('Network.setBlockedURLs', {'urls': BLOCK})
        wiped = wipe(tab, start_host)
        if wiped:
            info(f'{wiped} cookie lama dibuang \u00b7 cf_clearance dipakai ulang')
        tab.send('Page.navigate', {'url': url})
        if 'go.move2link.co' in start_host:
            final = solve_go(tab, chain, total)
            if final:
                return _finish(url, chain, final, total, tab)
            return {'start': url, 'chain': chain, 'final': None, 'direct': None}

        def ready():
            s = tab.state()
            if not s or s['u'].startswith('about:'):
                return None
            host = (urlparse(s['u']).hostname or '').lower()
            # XSRF-TOKEN lands while still on the shortlink page, so the article
            # host must be reached before the replay has a valid origin.
            # For non-safelink redirects (no XSRF), just wait for host change.
            if host and host != start_host:
                return s
            return s if s['x'] and host and host != start_host else None

        # The session cookie arrives with the document headers, long before
        # images and ads finish, so readiness is the cookie, not readyState.
        st = spin('menunggu halaman safelink siap', ready, BUDGET)
        if not st:
            s = tab.state() or {}
            bad('halaman tidak pernah siap \u00b7 ' + (s.get('t') or s.get('u') or '?'))
            return {'start': url, 'chain': chain, 'final': s.get('u'), 'direct': None}
        chain.append({'step': 'load', 'url': st['u']})

        # Check for move2link.co - special handling
        if 'move2link.co' in start_host:
            final = solve_move2link(tab, url, chain, BUDGET, total)
            if final:
                return _finish(url, chain, final, total, tab)
            else:
                return {'start': url, 'chain': chain, 'final': None, 'direct': None}

        if not st['x']:
            ok('bukan safelink \u00b7 ' + st['u'])
            # follow redirects until URL stabilizes
            final = st['u']
            for _ in range(10):
                tab.send('Page.navigate', {'url': final})
                time.sleep(2)
                s2 = tab.state()
                if not s2 or s2['u'] == final:
                    break
                final = s2['u']
            return _finish(url, chain, final, total, tab)

        ok('safelink terbuka \u00b7 ' + (st['t'] or '')[:52])
        step(2, total, 'replay api (session \u2192 verify \u2192 go)')
        raw = tab.ev(SOLVER)
        try:
            res = json.loads(raw) if raw else None
        except ValueError:
            res = None
        if not res or not res.get('url'):
            bad('api tidak memberi url \u00b7 ' + str((res or {}).get('error') or 'empty'))
            return {'start': url, 'chain': chain, 'final': None, 'direct': None}
        chain.append({'step': 'api', 'calls': res['steps']})
        for name, status, note in res['steps']:
            info(f'{name:<9} {status}  {note}')
        ok('token diterima')
        solved = res['url']

        step(3, total, 'mengikuti halaman hop')
        tab.send('Page.navigate', {'url': solved})

        def hop():
            s = tab.state()
            if not s:
                return None
            host = (urlparse(s['u']).hostname or '').lower()
            if host and not skipped(host):
                return {'url': s['u']}
            html = tab.ev('document.documentElement.outerHTML') or ''
            found = extract_dest(html)
            if found:
                if DUMP:
                    with open(os.path.join(tempfile.gettempdir(), 'slsolver-hop.html'),
                              'w', encoding='utf-8') as f:
                        f.write(html)
                return {'url': found, 'hop': True}
            return None

        got = spin('menunggu destinasi', hop, BUDGET)
        if not got:
            s = tab.state() or {}
            bad('destinasi tidak ketemu \u00b7 ' + (s.get('u') or '?'))
            return {'start': url, 'chain': chain, 'final': s.get('u'), 'direct': None}
        final = got['url']
        ok(('dari hop page \u00b7 ' if got.get('hop') else '') + final)
        chain.append({'step': 'hop', 'url': final})
        return _finish(url, chain, final, total, tab)
    finally:
        if tab:
            tab.close()
        if own:
            browser.close()

def _finish(url, chain, final, total, tab):
    step(4, total, 'resolve tautan akhir')
    host = (urlparse(final).hostname or '').lower()
    direct = None
    if DIRECT and 'mediafire.com' in host and tab is not None:
        direct = mediafire_direct(tab, final)
        chain.append({'step': 'mediafire', 'result': direct})
        if direct and not direct.get('error'):
            ok(f"{direct['status']} \u00b7 {direct.get('size_text') or '?'} \u00b7 {direct['filename']}")
        else:
            bad('direct link gagal: ' + str((direct or {}).get('error')))
    elif 'mediafire.com' in host:
        info('mediafire \u00b7 tambah --direct kalau perlu tautan unduhan')
    else:
        pr = probe(final)
        chain.append({'step': 'probe', 'result': pr})
        if pr:
            size = f" \u00b7 {pr['size'] / 1048576:.2f} MB" if pr.get('size') else ''
            ok(f"{pr['status']} \u00b7 {pr['type'] or 'unknown'}{size}")
        else:
            info('host tanpa probe')
    return {'start': url, 'chain': chain, 'final': final, 'direct': direct}

def render(result):
    final = result.get('final')
    direct = result.get('direct')
    w = 62
    line = '\u2500' * w
    print(f"\n{C}{B}\u250c{line}\u2510{R}" if TTY else '\n' + '=' * (w + 2))
    if TTY:
        print(f"{C}{B}\u2502{R} {B}HASIL{R}")
        print(f"{C}{B}\u251c{line}\u2524{R}")
        print(f"{C}\u2502{R} {D}destination{R}  {(final or '-')[:w]}")
        if final:
            print(f"{C}\u2502{R} {D}host       {R}  {(urlparse(final).hostname or '-')}")
        if direct and not direct.get('error'):
            print(f"{C}{B}\u251c{line}\u2524{R}")
            print(f"{C}\u2502{R} {G}{B}direct link{R}")
            print(f"{C}\u2502{R} {direct['direct']}")
            print(f"{C}\u2502{R} {D}{direct.get('size_text') or '?'} \u00b7 {direct['filename']}{R}")
        print(f"{C}{B}\u2514{line}\u2518{R}")
    else:
        print(f"FINAL  {final}")
        if direct and not direct.get('error'):
            print(f"DIRECT {direct['direct']}")
            print(f"       {direct.get('size_text') or '?'}  {direct['filename']}")

def main():
    url = start_url
    if not url:
        banner()
        try:
            url = input(f" {C}\u25b8{R} tempel shortlink  {D}>{R} ").strip()
        except (EOFError, KeyboardInterrupt):
            sys.exit()
        if not url:
            sys.exit('link kosong')
    else:
        banner()
    if not re.match(r'^https?://', url):
        url = 'https://' + url
    if TTY:
        print(f" {D}target{R} {url}\n")

    try:
        result = solve(url)
        render(result)
        if JSONOUT:
            print(json.dumps(result, indent=2))
    except KeyboardInterrupt:
        sys.exit('\n  dibatalkan')
    except Exception as exc:
        sys.exit(f'\n  FAIL: {exc}')

if __name__ == '__main__':
    main()
