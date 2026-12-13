"""Offline publisher helper. Only the public key, signatures and signed metadata are distributed."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import sys
from cryptography.hazmat.primitives.serialization import load_pem_private_key

ROOT = Path(__file__).resolve().parents[1]
GATEWAY = ROOT/'services/mcp-gateway'
sys.path.insert(0, str(GATEWAY))
import updates


def sign(record):
    key = load_pem_private_key((Path.home()/'.private-mcp/release-key.pem').read_bytes(), password=None)
    body = json.dumps(record, sort_keys=True, separators=(',', ':')).encode()
    packet = json.dumps(dict(body=base64.b64encode(body).decode(),
                             signature=base64.b64encode(key.sign(body)).decode()), separators=(',', ':'))
    updates.verify(packet)
    return packet


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--client', action='store_true')
    parser.add_argument('--assets', type=Path)
    args = parser.parse_args()
    if args.client:
        (GATEWAY/'relay.signed').write_text(sign(updates.client_record(GATEWAY)), encoding='ascii')
    if args.assets:
        assets = {}
        for kind in ('Windows-x86_64.zip', 'macOS-arm64.zip', 'Linux-x86_64.tar.gz', 'web.zip'):
            path = args.assets/('mcp-harbor-'+kind)
            if path.is_symlink() or not path.is_file() or not 0 < path.stat().st_size <= updates.MAX_SIZE:
                raise ValueError(kind)
            assets[kind] = hashlib.sha256(path.read_bytes()).hexdigest()
        (args.assets/'harbor.json').write_text(sign(dict(version=updates.VERSION, assets=assets)), encoding='ascii')


if __name__ == '__main__':
    main()
