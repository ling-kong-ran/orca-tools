import importlib.util
import json
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import private_relay


class RelayTests(unittest.TestCase):
    def test_vm_relay_is_retired(self):
        with self.assertRaisesRegex(SystemExit, 'disabled'):
            private_relay.main()

    def test_redirects_do_not_repeat_credentials(self):
        seen = []
        class Redirect(BaseHTTPRequestHandler):
            def do_POST(self):
                seen.append(self.headers.get('Authorization'))
                self.send_response(302)
                self.send_header('Location', '/v1/status')
                self.end_headers()
            do_GET = do_POST
            def log_message(self, *args): pass
        import socket
        from plugin import client
        with ThreadingHTTPServer(('127.0.0.1', 0), Redirect) as server, tempfile.TemporaryDirectory() as folder:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                path = Path(folder)/'client.json'
                path.write_text(json.dumps({'url':'http://100.64.0.1:18772','token':'x'*40}))
                with patch.object(client.tailnet, 'connect', side_effect=lambda *args: socket.create_connection(server.server_address)):
                    with self.assertRaisesRegex(ValueError, 'redirects are not allowed'):
                        remote = client.Client(path)
                        remote.require_private_metadata = False
                        remote.request('/v1/redirect')
                self.assertEqual(seen, ['Bearer '+'x'*40])
            finally:
                server.shutdown()


class ClientPinTests(unittest.TestCase):
    def test_only_tailscale_addresses_allowed(self):
        spec=importlib.util.spec_from_file_location('desktop_client',Path(__file__).parent/'plugin/client.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            target=Path(folder)/'client.json'
            def load(url,pin=None):
                target.write_text(json.dumps({'url':url,'token':'x'*40,'private_network_peer':pin}))
                return module.Client(target)
            with self.assertRaises(ValueError):load('http://10.20.0.1:18775')
            with self.assertRaises(ValueError):load('http://10.20.0.1:18775','10.20.0.2')
            with self.assertRaises(ValueError):load('http://8.8.8.8:18775','8.8.8.8')
            with self.assertRaises(ValueError):load('http://10.20.0.1:18775/path','10.20.0.1')
            with self.assertRaises(ValueError):load('http://10.20.0.1:18775','10.20.0.1')
            for host in ('0.0.0.0','127.0.0.1','[::1]','localhost','169.254.1.1','100.128.0.1'):
                with self.assertRaises(ValueError):load('http://'+host+':18772')
            self.assertEqual(load('http://100.64.0.1:18775').base,'http://100.64.0.1:18775')


class DesktopInstallTests(unittest.TestCase):
    def test_new_store_location_takes_priority_over_stale_virtualized_path(self):
        path=Path(__file__).resolve().parents[2]/'scripts/install-claude-desktop-gpu.py'
        spec=importlib.util.spec_from_file_location('desktop_paths',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        with tempfile.TemporaryDirectory() as folder:
            local=Path(folder)/'Local'; roaming=Path(folder)/'Roaming'
            current=local/'Claude-Data/claude_example'
            current.mkdir(parents=True);(current/'config.json').write_text('{}')
            (local/'Packages/Claude_example/LocalCache/Roaming/Claude').mkdir(parents=True)
            with patch.dict(module.os.environ,{'LOCALAPPDATA':str(local),'APPDATA':str(roaming)}):
                self.assertEqual(module.desktop_configs(),[current])

    def test_preserves_existing_settings_and_does_not_embed_credentials(self):
        path=Path(__file__).resolve().parents[2]/'scripts/install-claude-desktop-gpu.py'
        spec=importlib.util.spec_from_file_location('desktop_installer',path)
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        original={'preferences':{'theme':'dark'},'mcpServers':{'other':{'command':'existing'}}}
        merged=module.merged_config(original,Path('C:/Private/Gpu'),Path('C:/Python/python.exe'))
        self.assertEqual(merged['mcpServers']['other'],original['mcpServers']['other'])
        self.assertEqual(merged['preferences'],original['preferences'])
        self.assertEqual(len(merged['mcpServers']),7)
        self.assertEqual(len(original['mcpServers']),1)
        for name,value in merged['mcpServers'].items():
            if name.startswith('orca-'):
                self.assertIn('--config',value['args'])
                self.assertEqual(value['env'],{'PYTHONUTF8':'1'})


if __name__ == '__main__':unittest.main()
