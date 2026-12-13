"""Transport checks shared by the local gateway, GPU bridge and remote stdio clients."""
import http.client
import ipaddress
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import urllib.request

NETWORK = ipaddress.ip_network('100.64.0.0/10')


def address(value):
    if not isinstance(value, str) or ipaddress.ip_address(value) not in NETWORK:
        raise ValueError('A literal Tailscale IPv4 address is required.')
    return value


def status():
    exe = shutil.which('tailscale')
    if not exe:
        candidates = [pathlib.Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Tailscale/tailscale.exe',
                      pathlib.Path('/Applications/Tailscale.app/Contents/MacOS/Tailscale')]
        exe = next((str(p) for p in candidates if p.is_file()), None)
    if not exe:
        raise ValueError('Tailscale CLI unavailable.')
    process = subprocess.run([exe, 'status', '--json'], capture_output=True, timeout=6,
                             creationflags=0x08000000 if os.name == 'nt' else 0)
    if process.returncode:
        raise ValueError('Cannot verify Tailscale status.')
    data = json.loads(process.stdout)
    if data.get('BackendState') != 'Running':
        raise ValueError('Tailscale is offline.')
    def ips(node):
        return [address(ip) for ip in node.get('TailscaleIPs', []) if ':' not in ip]
    own = ips(data['Self'])
    if len(own) != 1:
        raise ValueError('Cannot determine the Tailscale IPv4 address.')
    return own[0], {ip for node in (data.get('Peer') or {}).values() for ip in ips(node)}


def accepts(local, peer):
    try:
        own, peers = status()
        return address(local) == own and address(peer) != own and peer in peers
    except Exception:
        return False


def connect(host, port, timeout):
    """Pin the VPS socket even when tailscaled LocalAPI access is forbidden."""
    address(host)
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        sock.settimeout(timeout)
        if sys.platform == 'linux':
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_BINDTODEVICE, b'tailscale0\0')
        else:
            own, peers = status()
            if host not in peers or host == own:
                raise ValueError('Not a Tailscale peer.')
            sock.bind((own, 0))
        sock.connect((host, port))
        address(sock.getsockname()[0])
        if sock.getsockname()[0] == host:
            raise ValueError('Local MCP connections are disabled.')
        return sock
    except BaseException:
        sock.close()
        raise


class Connection(http.client.HTTPConnection):
    def connect(self):
        self.sock = connect(self.host, self.port, self.timeout)


class Handler(urllib.request.HTTPHandler):
    def http_open(self, req):
        return self.do_open(Connection, req)
