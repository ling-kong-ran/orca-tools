"""VPS-side updater. Runs only with the same restricted UID as the stdio adapter."""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile

import tailnet

KEY = 'MCowBQYDK2VwAyEAbeStuCfZeyXfMcJHF4D+/qPoWEat23qH9T8EYugsmV0='
LIMIT = 256 * 1024


def verify(packet):
    if len(packet) > LIMIT:
        raise ValueError()
    data = json.loads(packet)
    body = base64.b64decode(data['body'], validate=True)
    sig = base64.b64decode(data['signature'], validate=True)
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        (root/'key').write_bytes(base64.b64decode(KEY))
        (root/'sig').write_bytes(sig)
        (root/'body').write_bytes(body)
        subprocess.run(['/usr/bin/openssl', 'pkeyutl', '-verify', '-pubin', '-keyform', 'DER',
                        '-inkey', root/'key', '-sigfile', root/'sig', '-rawin', '-in', root/'body'],
                       capture_output=True, check=True, timeout=5, env={'PATH':'/usr/bin:/bin'})
    record = json.loads(body)
    if (record.get('type') != 'harbor-relay-v1' or type(record['revision']) is not int
            or not 0 < record['revision'] < 2**31 or not isinstance(record['source'], str)):
        raise ValueError()
    return record


def request(config, revision):
    conn = tailnet.Connection(tailnet.address(config['host']), config['port'], timeout=6)
    try:
        conn.request('POST', '/client-update', json.dumps({'revision':revision}).encode(),
                     {'Authorization':'Bearer '+config['token'], 'Content-Type':'application/json'})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError()
        return response.read(LIMIT + 1)
    finally:
        conn.close()


def refresh(config, restricted, current, cache):
    """A failed check never invalidates a working adapter. The cache is reverified at startup."""
    if not restricted() or config['uid'] != os.geteuid():
        raise PermissionError()
    selected = None
    for local in (True, False):
        try:
            if local:
                if not cache.is_file() or cache.stat().st_size > LIMIT:
                    continue
                packet = cache.read_bytes()
            else:
                packet = request(config, current)
                if packet == b'{}':
                    continue
            record = verify(packet)
            if record['revision'] <= current:
                continue
            # Only execute a release signed by our pinned publisher, never a command from MCP.
            namespace = {'__name__':'harbor_relay', '__file__':str(Path(__file__).with_name('relay.py'))}
            exec(compile(record['source'], 'signed-relay.py', 'exec'), namespace)
            if namespace['REVISION'] != record['revision'] or not callable(namespace['respond']):
                continue
            if not local:
                cache.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                with tempfile.NamedTemporaryFile(dir=cache.parent, delete=False) as stream:
                    stream.write(packet)
                os.replace(stream.name, cache)
            current = record['revision']
            selected = current, namespace['respond']
        except Exception:
            continue
    return selected
