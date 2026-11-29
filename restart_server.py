"""Restart the dev api on :8787 detached, then wait for health."""
import json, os, subprocess, sys, time, urllib.request

PORT = 8787
HERE = os.path.dirname(os.path.abspath(__file__))

out = subprocess.run(['netstat', '-ano'], capture_output=True, text=True).stdout
pids = set()
for line in out.splitlines():
    parts = line.split()
    if len(parts) >= 5 and parts[1].endswith(f':{PORT}') and parts[3] == 'LISTENING':
        pids.add(parts[4])
for pid in pids:
    subprocess.run(['taskkill', '/f', '/pid', pid], capture_output=True)
    print('killed', pid)

subprocess.run(['taskkill', '/f', '/im', 'chrome.exe'], capture_output=True)
time.sleep(1)

log = open(os.path.join(HERE, 'web', 'server.log'), 'wb')
err = open(os.path.join(HERE, 'web', 'server.err'), 'wb')
proc = subprocess.Popen([sys.executable, os.path.join(HERE, 'web', 'server.py')],
                        cwd=HERE, stdout=log, stderr=err,
                        creationflags=0x00000008 | 0x00000200)  # DETACHED | NEW_PROCESS_GROUP
print('pid', proc.pid)

for i in range(40):
    try:
        with urllib.request.urlopen(f'http://127.0.0.1:{PORT}/api/health', timeout=2) as r:
            print('health', json.loads(r.read().decode()))
            break
    except Exception:
        time.sleep(0.5)
else:
    print('never came up; see web/server.err')
