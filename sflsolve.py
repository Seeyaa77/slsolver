"""sfl.gl shortlink bypass - one run, no clicks.

Chrome is driven over CDP; the safelink API is replayed inside the page (the
session token is an XSRF cookie + a random fingerprint suffix), then the
sfl.gl/ready/go hop page is followed in the tab and its inline destination is
parsed out.

usage: python sflsolve.py <url> [--direct] [--json] [--headless] [--dump]
                          [--keep] [--timeout=SEC]

no pip packages: DevTools websocket is implemented below.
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
import urllib.request
from urllib.parse import urlparse

CHROME = r'C:\Program Files\Google\Chrome\Application\chrome.exe'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
CF_RE = re.compile(r'just a moment|attention required|checking your browser', re.I)

argv = sys.argv[1:]
flags = [a for a in argv if a.startswith('--')]
start_url = next((a for a in argv if not a.startswith('--')), None)
if not start_url:
    sys.exit('usage: python sflsolve.py <url> [--direct] [--json] [--headless] [--dump] [--keep] [--timeout=60]')


def flag(name):
    return ('--' + name) in flags


def opt(name, default):
    for a in flags:
        if a.startswith('--' + name + '='):
            return a.split('=', 1)[1]
    return default


DIRECT = flag('direct')
JSONOUT = flag('json')
DUMP = flag('dump')
KEEP = flag('keep')
TIMEOUT = int(opt('timeout', '60'))
PROFILE = opt('profile', None) or tempfile.mkdtemp(prefix='sflsolve-')
PORT = random.randint(9400, 9800)


def log(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- websocket
class WS:
    """Minimal RFC6455 client: text frames only, masked writes, no extensions."""

    def __init__(self, url):
        u = urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        req = (f'GET {u.path} HTTP/1.1\r\nHost: {u.hostname}:{u.port}\r\n'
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
            raise RuntimeError('websocket handshake rejected: ' + head[:120].decode('latin1'))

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
            if opcode == 0x9:  # ping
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
    def __init__(self, ws_url):
        self.ws = WS(ws_url)
        self.seq = 0

    def send(self, method, params=None):
        self.seq += 1
        self.ws.send_text(json.dumps({'id': self.seq, 'method': method, 'params': params or {}}))
        while True:
            msg = json.loads(self.ws.recv_text())
            if msg.get('id') != self.seq:
                continue
            if 'error' in msg:
                raise RuntimeError(f'{method}: {msg["error"]}')
            return msg.get('result', {})

    def ev(self, expr):
        try:
            r = self.send('Runtime.evaluate', {'expression': expr, 'returnByValue': True, 'awaitPromise': True})
            return r.get('result', {}).get('value')
        except Exception:
            return None

    def state(self):
        raw = self.ev('JSON.stringify({u:location.href,t:document.title,r:document.readyState})')
        try:
            return json.loads(raw) if raw else None
        except ValueError:
            return None

    def close(self):
        self.ws.close()


# ---------------------------------------------------------------- chrome
def http_json(path, method='GET'):
    req = urllib.request.Request(f'http://127.0.0.1:{PORT}{path}', method=method)
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read().decode())


chrome = None


def start_chrome():
    global chrome
    args = [CHROME, f'--remote-debugging-port={PORT}', f'--user-data-dir={PROFILE}',
            '--no-first-run', '--no-default-browser-check',
            '--disable-blink-features=AutomationControlled', '--window-size=400,700']
    if flag('headless'):
        args.append('--headless=new')
    args.append('about:blank')
    chrome = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def stop_chrome():
    if chrome and chrome.poll() is None:
        chrome.terminate()
        try:
            chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            chrome.kill()
    if not KEEP:
        shutil.rmtree(PROFILE, ignore_errors=True)


# ---------------------------------------------------------------- page js
SOLVER = r"""(async () => {
  const ck = (n) => { const m = document.cookie.match(new RegExp('(?:^|; )' + n + '=([^;]*)')); return m ? decodeURIComponent(m[1]) : null; };
  const xsrf = ck('XSRF-TOKEN');
  if (!xsrf) return JSON.stringify({ steps: [], error: 'no XSRF-TOKEN cookie (not a safelink page?)' });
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

# ---------------------------------------------------------------- mediafire
def mediafire_direct(page_url):
    req = urllib.request.Request(page_url, headers={'user-agent': UA, 'accept-language': 'en-US,en;q=0.9'})
    try:
        with urllib.request.urlopen(req, timeout=40) as r:
            html = r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return {'error': f'page http {e.code}'}
    m = re.search(r'id="downloadButton"[^>]*href="([^"]+)"', html) or re.search(r'class="input popsok"[^>]*href="([^"]+)"', html)
    if not m:
        return {'error': 'downloadButton not found'}
    direct = m.group(1).replace('&amp;', '&')
    head = urllib.request.Request(direct, method='HEAD', headers={'user-agent': UA, 'referer': 'https://www.mediafire.com/'})
    try:
        with urllib.request.urlopen(head, timeout=40) as h:
            cd = h.headers.get('content-disposition') or ''
            name = re.search(r'filename="([^"]+)"', cd)
            return {'direct': direct, 'status': h.status, 'type': h.headers.get('content-type'),
                    'size': int(h.headers.get('content-length') or 0), 'filename': name.group(1) if name else None}
    except urllib.error.HTTPError as e:
        return {'direct': direct, 'error': f'head http {e.code}'}


# ---------------------------------------------------------------- main
def main():
    start_chrome()
    for _ in range(120):
        try:
            http_json('/json/version')
            break
        except OSError:
            time.sleep(0.25)
    else:
        raise RuntimeError(f'chrome devtools never came up on {PORT}')

    tab = http_json('/json/new?' + urllib.parse.quote(start_url, safe=''), 'PUT')
    c = CDP(tab['webSocketDebuggerUrl'])
    c.send('Runtime.enable')
    c.send('Page.enable')
    chain = []

    st = None
    for _ in range(90):
        time.sleep(1)
        st = c.state()
        if st and 'khaddavi' in st['u'] and st['r'] == 'complete':
            break
    log('[1] ' + (st['u'] if st else 'no page'))
    chain.append({'step': 'load', 'url': st and st['u']})

    final_url = None
    for _attempt in range(3):
        solved = None
        for _ in range(8):
            raw = c.ev(SOLVER)
            try:
                res = json.loads(raw) if raw else None
            except ValueError:
                res = None
            if res and res.get('url'):
                solved = res['url']
                for s in res['steps']:
                    log('    ' + ' '.join(str(x) for x in s))
                chain.append({'step': 'api', 'calls': res['steps']})
                break
            time.sleep(3)
        if not solved:
            log('    api replay gave no url')
            break
        log('[2] ' + solved)

        c.ev('location.href = ' + json.dumps(solved))
        for i in range(40):
            time.sleep(1)
            st = c.state()
            if not st:
                continue
            if 'mediafire.com' in st['u']:
                final_url = st['u']
                break
            if 'sfl.gl/ready' in st['u'] and st['r'] == 'complete':
                html = c.ev('document.documentElement.outerHTML') or ''
                if DUMP:
                    with open(os.path.join(tempfile.gettempdir(), 'sflsolve-hop.html'), 'w', encoding='utf-8') as f:
                        f.write(html)
                mm = re.search(r'https?://[^\s"\'<>]*mediafire\.com[^\s"\'<>]*', html.replace('\\/', '/'))
                log('    hop: ' + (st['t'] or '') + ' | ' + str(len(html)) + ' bytes | dest=' + (mm.group(0) if mm else 'none'))
                if mm:
                    final_url = mm.group(0)
                    log('[3] ' + final_url + '   (parsed from hop page)')
                break
            if 'khaddavi' in st['u'] and st['r'] == 'complete' and i > 6:
                log('    hop page bounced back to the article; retrying')
                break
        if final_url:
            break

    if not final_url:
        final_url = (st or {}).get('u') or start_url

    direct = mediafire_direct(final_url) if DIRECT and 'mediafire.com' in final_url else None

    if JSONOUT:
        print(json.dumps({'start': start_url, 'chain': chain, 'final': final_url, 'direct': direct}, indent=2))
    else:
        print('\n=== FINAL ===\n' + final_url)
        if direct:
            print('\n=== DIRECT ===')
            if direct.get('error'):
                print('error: ' + direct['error'])
            else:
                print(direct['direct'])
                print('status=%s type=%s size=%s (%.2f MB) name=%s' % (
                    direct['status'], direct['type'], direct['size'], direct['size'] / 1048576, direct['filename']))

    c.close()
    stop_chrome()


if __name__ == '__main__':
    import urllib.parse
    try:
        main()
    except Exception as exc:
        stop_chrome()
        sys.exit('FAIL: ' + str(exc))
