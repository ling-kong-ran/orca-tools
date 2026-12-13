import importlib.util
import json
import io
from pathlib import Path
import socket
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import urllib.request
import urllib.error
import gateway as g
import policy
import relay
import tailnet


class Tests(unittest.TestCase):
    def test_real_stdio_default_deny_and_revocation(self):
        backend = g.LocalServer([sys.executable, '-B', str(g.HERE/'sample.py')])
        self.addCleanup(backend.close)
        app = g.Gateway(backend, None)
        self.assertEqual(app.handle('tools/list', {}), {'tools': []})
        args = {'name': 'sample_status'}
        with self.assertRaises(ValueError):
            app.handle('tools/call', args)
        app.preferences({'rules': {'sample_status': 'summary'}, 'budget': 1024})
        self.assertNotIn('description', str(app.handle('tools/list', {})))
        self.assertEqual(json.loads(app.handle('tools/call', args)['content'][0]['text']), {'count': 3, 'status': 'ready'})
        self.assertTrue(app.state()['before'] > app.state()['after'])
        app.preferences({'rules': {}, 'budget': 1024})
        with self.assertRaises(ValueError):
            app.handle('tools/call', args)
        with self.assertRaises(ValueError):
            app.handle('resources/read', {})

    def test_results_metadata_and_budget(self):
        private = {'hostname': 'workstation', 'dns': ['resolver.intranet'], 'raw_logs': 'trace-secret',
                   'deviceId': 'private-device', 'nested': json.dumps({'vpn': '100.70.0.33', 'device_info': 'xx'}),
                   'note': 'fe80::1%en0 00:12:aa:bb:cc:11 https://private.office/abc',
                   'status': 'ready', 'message': 'ship asset'}
        raw = {'structuredContent': private, '_meta': {'note': 'attachment'}, 'content': [
            {'type': 'image', 'data': 'image-private'}, {'type': 'text', 'text': 'duplicated'}]}
        result = policy.compact(policy.result(raw, True))
        for text in ('workstation', 'resolver', 'device', 'trace-secret', '100.70', 'fe80', '00:12', 'private.office',
                     'attachment', 'image-private', 'duplicated'):
            self.assertNotIn(text, result)
        self.assertIn('ship asset', result)
        self.assertNotIn('ship asset', policy.compact(policy.result(raw)))
        self.assertNotIn('ship asset', policy.compact(policy.result(dict(raw, isError=True), True)))
        self.assertIn('limited', str(policy.result({'structuredContent': {'message': '云'*400}}, True, 512)))

    def test_bad_schema_is_excluded(self):
        for bad in ({'properties': {'device_id': {'type': 'string'}}}, {'enum': ['pc.local']},
                    {'$ref': 'https://private.example/'}, {'const': '192.0.2.90'}):
            with self.assertRaises(ValueError):
                policy.public_tool({'name': 'example', 'inputSchema': {'type': 'object', **bad}})

    def test_only_distinct_known_tailnet_peers(self):
        with patch.object(tailnet, 'status', return_value=('100.64.0.5', {'100.70.0.3'})):
            self.assertTrue(tailnet.accepts('100.64.0.5', '100.70.0.3'))
            for ip in ('100.64.0.5', '100.64.0.6', '127.0.0.1', '8.8.8.8', '10.0.0.3', 'pc.local'):
                self.assertFalse(tailnet.accepts('100.64.0.5', ip))
            self.assertFalse(tailnet.accepts('100.70.0.3', '100.64.0.5'))
        with patch.object(tailnet, 'status', side_effect=OSError):
            self.assertFalse(tailnet.accepts('100.64.0.5', '100.70.0.3'))

    def test_remote_adapter_round_trip_over_fixture_connection(self):
        backend = g.LocalServer([sys.executable, '-B', str(g.HERE/'sample.py')])
        self.addCleanup(backend.close)
        app = g.Gateway(backend, None)
        app.preferences({'rules': {'sample_status':'filtered'}, 'budget':1024})
        app.config = {'peer':'127.0.0.1', 'token':'a'*64}
        with g.Server(('127.0.0.1', 0), g.handler(app, None)) as server, \
                patch.object(tailnet,'accepts',return_value=True), \
                patch.object(tailnet,'address',side_effect=lambda value:value), \
                patch.object(tailnet,'connect',side_effect=lambda host,port,timeout:socket.create_connection(server.server_address)), \
                patch.object(relay,'restricted',return_value=True), patch.object(relay.os,'geteuid',return_value=1001,create=True):
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                cfg = {**app.config, 'host':'127.0.0.1','uid':1001,'port':server.server_port}
                self.assertEqual(relay.forward(cfg,'tools/list',{})['tools'][0]['name'], 'sample_status')
                value = relay.forward(cfg,'tools/call',{'name':'sample_status'})
                self.assertEqual(json.loads(value['content'][0]['text']),{'status':'ready','count':3})
                with self.assertRaises(ValueError):
                    relay.forward({**cfg, 'token':'wrong'},'tools/list',{})
            finally:
                server.shutdown()

    def test_linux_socket_pinning_mandatory(self):
        with patch.object(tailnet.sys, 'platform', 'linux'), patch.object(socket, 'socket') as factory, \
                patch.object(socket, 'SO_BINDTODEVICE', 25, create=True):
            sock = factory.return_value
            sock.setsockopt.side_effect = PermissionError()
            with self.assertRaises(PermissionError):
                tailnet.connect('100.68.1.11', 18779, 4)
            sock.connect.assert_not_called()
            sock.close.assert_called_once()

    def test_admin_and_remote_routes_are_separate(self):
        app = g.Gateway(SimpleNamespace(tools=[]), None)
        app.config = {'peer':'127.0.0.1','token':'a'*64}
        for session in (None, 'b'*64):
            with g.Server(('127.0.0.1', 0), g.handler(app, session)) as server:
                threading.Thread(target=server.serve_forever, daemon=True).start()
                url = 'http://127.0.0.1:' + str(server.server_port)
                def post(path, headers, data=b'{"method":"tools/list"}'):
                    req = urllib.request.Request(url + path, data=data,
                          headers={'Content-Type': 'application/json', **headers})
                    try:
                        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=4) as res:
                            self.assertIsNone(res.headers.get('Server'))
                            return res.status
                    except urllib.error.HTTPError as err:
                        err.close()
                        return err.code
                try:
                    auth = {'Authorization':'Bearer ' + 'a'*64}
                    self.assertEqual(post('/mcp', {}), 403)
                    self.assertEqual(post('/deploy', auth), 403)
                    with patch.object(tailnet, 'accepts', return_value=False):
                        self.assertEqual(post('/mcp', auth), 403)
                    with patch.object(tailnet, 'accepts', return_value=True):
                        self.assertEqual(post('/mcp', auth), 403 if session else 200)
                        self.assertEqual(post('/client-update', {}), 403)
                        self.assertEqual(post('/client-update', auth, b'{"revision":0}'), 403 if session else 200)
                        self.assertEqual(post('/client-update', dict(auth, Origin=url), b'{"revision":0}'), 403)
                        self.assertEqual(post('/mcp', dict(auth, Origin=url)), 403)
                        self.assertEqual(post('/state', {'X-Session': 'b'*64, 'Origin':url}), 200 if session else 403)
                finally:
                    server.shutdown()

    def test_deployment_requires_approved_host_and_exact_account(self):
        app = g.Gateway(SimpleNamespace(tools=[]), None)
        data = {'peer':'100.65.0.3', 'worker':'limited', 'admin':'root', 'port':22}
        with patch.object(tailnet, 'status', return_value=('100.65.0.2', {data['peer']})), \
                patch('transport.probe', return_value={'fingerprint':'SHA256:fixture'}), patch('transport.SSH') as ssh:
            for changes in ({'worker':'root'}, {'confirmed':False}, {'worker':'other'}, {'port':2222}):
                fp = app.deploy(data, True)
                with self.assertRaises(ValueError):
                    app.deploy({**data, **fp, 'confirmed':True, **changes}, False)
            ssh.assert_not_called()

    def test_privileged_accounts_refused(self):
        with patch.dict(sys.modules, {'fcntl': Mock(), 'grp':Mock(), 'pwd':Mock()}):
            spec = importlib.util.spec_from_file_location('installer', g.HERE/'provision.py')
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
        user = SimpleNamespace(pw_name='worker', pw_uid=1001, pw_gid=1001)
        mod.grp.getgrgid.return_value = SimpleNamespace(gr_name='worker', gr_mem=[])
        mod.pwd.getpwall.return_value = [user]
        with patch.object(mod.os,'getgrouplist',create=True,return_value=[1001]) as groups, \
             patch.object(mod,'run') as run, patch.object(Path,'exists',lambda p: p.as_posix()=='/usr/bin/sudo'):
            run.return_value = SimpleNamespace(returncode=1, stdout=b'not allowed to run sudo', stderr=b'')
            mod.validate_account(user, '')
            for operator in ('worker','1001'):
                with self.assertRaises(mod.Refused):
                    mod.validate_account(user, operator)
            run.return_value.returncode = 0
            with self.assertRaises(mod.Refused):
                mod.validate_account(user, '')
            groups.return_value = [1001, 999]
            with self.assertRaises(mod.Refused):
                mod.validate_account(user, '')
            run.return_value.returncode = 4
            with self.assertRaises(mod.Refused):
                mod.check_access('worker')

    def test_deploy_and_callback_use_distinct_identities(self):
        body = {'peer':'100.65.0.3', 'worker':'limited', 'admin':'root', 'port':22, 'password':'fixture-secret'}
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(tailnet,'status',return_value=('100.65.0.2', {body['peer']})), \
                patch('transport.probe',return_value={'fingerprint':'SHA256:fixture'}), patch('transport.SSH') as ssh:
            app = g.Gateway(SimpleNamespace(tools=[]), Path(tmp))
            transport = ssh.return_value.client.get_transport.return_value
            for code in (1,0):
                deploy, callback = Mock(), Mock()
                transport.open_session.side_effect = [deploy, callback]
                deploy.makefile.return_value = io.BytesIO(b'{"worker":"limited","command":"launch"}')
                deploy.recv_exit_status.return_value = 0
                callback.exit_status_ready.return_value = True
                callback.recv_exit_status.return_value = code
                fp = app.deploy(body,True)
                with patch.object(app,'serve_peer'):
                    result = app.deploy({**body, **fp, 'confirmed': True},False)
                self.assertEqual('error' in result, bool(code))
                self.assertNotIn(body['password'],str(deploy.sendall.call_args))
                self.assertNotIn(body['password'],(Path(tmp)/'connection.json').read_text())
                self.assertIn('runuser -u limited --',callback.exec_command.call_args.args[0])
                self.assertIn('--check',callback.exec_command.call_args.args[0])

    def test_relay_rejects_accessible_or_missing_management_socket(self):
        with patch.object(relay.os,'geteuid',return_value=1002,create=True) as uid, \
                patch.object(relay.os,'getgroups',return_value=[1002],create=True) as groups, \
                patch.object(relay.os,'getgid',return_value=1002,create=True), \
                patch.object(socket,'socket') as factory, patch.object(socket,'AF_UNIX',1,create=True):
            s = factory.return_value.__enter__.return_value
            self.assertFalse(relay.restricted())
            s.connect.side_effect = FileNotFoundError()
            self.assertFalse(relay.restricted())
            s.connect.side_effect = PermissionError()
            self.assertTrue(relay.restricted())
            groups.return_value = [1002,27]
            self.assertFalse(relay.restricted())
            uid.return_value = 0
            self.assertFalse(relay.restricted())


if __name__ == '__main__':
    unittest.main()
