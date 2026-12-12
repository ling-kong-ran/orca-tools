import json
import pathlib
import subprocess
import sys
import tempfile
import types
import unittest
from unittest.mock import patch
from native_unity import UnityControl, DENIED, preserve_scene_backups, startup_lock


class FakeEditor:
    def __init__(self): self.alive=True;self.process=types.SimpleNamespace(pid=12345)
    def poll(self): return None if self.alive else 0
    def stop(self): self.alive=False
    def close(self): self.alive=False


class UnityTests(unittest.TestCase):
    def test_capture_writes_png_and_returns_only_download_fields(self):
        header = bytes.fromhex('89504e470d0a1a0a0000000d494844520000028000000168')
        def render(method, request):
            args = request['arguments']
            self.assertFalse(args['include_inline_image'])
            path = self.root / args['save_path']
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(header)
            return {'content':[{'type':'image','data':'should never be forwarded'}]}
        with patch.object(self.control, '_send', side_effect=render):
            result = self.control.capture('approved', 'game_view', {'include_inline_image':True})
        self.assertTrue(result['path'].startswith('Assets/Screenshots/'))
        self.assertEqual(result, {'project_id':'approved', 'path':result['path'], 'bytes':24, 'width':640, 'height':360})
        self.assertEqual((self.root/result['path']).read_bytes(), header)
        with patch.object(self.control, '_send', return_value={'isError':True}):
            with self.assertRaises(ValueError):
                self.control.capture('approved', 'game_view', {'save_path':result['path']})
            self.assertEqual((self.root/result['path']).read_bytes(), header)
            with self.assertRaises(ValueError):
                self.control.capture('approved', 'screenshot', {'output':'../outside.png'})

    def test_wait_capture_uses_a_downloadable_nested_project_path(self):
        self.native.project = lambda ident: ({'id':ident, 'unity_subdir':'unity'}, self.root)
        for part in ('Assets','Packages','ProjectSettings'):
            (self.root/'unity'/part).mkdir(parents=True)
        with patch.object(self.control, 'tools', return_value={'tools':[{'name':'wait'}]}), \
                patch.object(self.control, '_send', return_value={'pending':True}) as send:
            r = self.control.call('approved','wait',{'on_met':{'capture':{
                'save_path':'Screenshots/frame.png','include_image':True},'pause':True}})
        action = send.call_args.args[1]['arguments']['on_met']
        self.assertTrue(action['pause'])
        self.assertEqual(action['capture'], {'save_path':'Assets/Screenshots/frame.png','include_image':False})
        self.assertEqual(r, {'pending':True,'capture_path':'unity/Assets/Screenshots/frame.png'})

    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=pathlib.Path(self.temp.name)
        for part in ('Assets','Packages','ProjectSettings'): (self.root/part).mkdir()
        self.config={'native':{'unity_executable':str(self.root/'Unity-LocalGpu.exe'),
            'unity_cli_executable':str(self.root/'unity-cli-local-gpu.exe'),'unity_data_dir':str(self.root/'data')}}
        self.guard=types.SimpleNamespace(require=lambda engine:None,ready=lambda engine:True)
        self.calls=[]
        def process(*args,**kwargs): self.calls.append((args,kwargs));return FakeEditor()
        self.native=types.SimpleNamespace(config=self.config,root=self.root,guard=self.guard,
            project=lambda ident: ({'id':ident},self.root),process_factory=process)
        self.control=UnityControl(self.native);self.addCleanup(self.control.close_rpc)

    def test_managed_editor_pins_project_and_keeps_graphics_enabled(self):
        result=self.control.start('approved')
        self.assertTrue(result['started']);args,kwargs=self.calls[0]
        self.assertEqual(args[0][args[0].index('-projectPath')+1],str(self.root))
        self.assertIn('-automated',args[0]);self.assertTrue(result['automated'])
        self.assertNotIn('-nographics',args[0]);self.assertEqual(kwargs['process_limit'],128)
        self.assertTrue(self.control.start('approved')['already_running'])
        with self.assertRaises(ValueError):self.control.start('different')
        self.control.stop('approved');self.assertFalse(self.control.status()['connected'])

    @unittest.skipUnless(sys.platform == 'win32', 'Windows Unity launch environment')
    def test_unity_restores_package_manager_profile_without_forwarding_secrets(self):
        worker_env = {'PROGRAMDATA': 'D:/SharedData', 'SystemRoot': 'C:/Windows', 'API_KEY': 'test-only'}
        with patch('native_unity.os.environ', worker_env):
            self.control.start('approved')
            env = self.calls[0][0][3]
            self.assertEqual(env['ALLUSERSPROFILE'], 'D:/SharedData')
            self.assertNotIn('API_KEY', env)
            worker_env['ALLUSERSPROFILE'] = 'E:/ConfiguredProfile'
            self.assertEqual(self.control.environment()['ALLUSERSPROFILE'], 'E:/ConfiguredProfile')
            del worker_env['ALLUSERSPROFILE']
            del worker_env['PROGRAMDATA']
            self.assertEqual(pathlib.Path(self.control.environment()['ALLUSERSPROFILE']), pathlib.Path('C:/ProgramData'))

    @unittest.skipUnless(sys.platform == 'win32', 'Windows Unity launch environment')
    def test_unity_restores_vswhere_root_only_when_missing(self):
        worker_env = {'SystemRoot': 'D:/Windows', 'ALLUSERSPROFILE': 'D:/ProgramData'}
        with patch('native_unity.os.environ', worker_env), patch('winreg.OpenKey') as open_key, \
                patch('winreg.QueryValueEx', return_value=('E:/Apps (x86)', 1)):
            self.control.start('approved')
            self.assertEqual(self.calls[0][0][3]['PROGRAMFILES(X86)'], 'E:/Apps (x86)')
            self.assertNotIn('PROGRAMFILES(X86)', worker_env)
            open_key.side_effect = OSError
            self.assertEqual(pathlib.Path(self.control.environment()['PROGRAMFILES(X86)']),
                             pathlib.Path('D:/Program Files (x86)'))
            worker_env['PROGRAMFILES(X86)'] = 'F:/Custom'
            self.assertEqual(self.control.environment()['PROGRAMFILES(X86)'], 'F:/Custom')

    def test_recover_requires_explicit_discard_and_never_repeats_a_request(self):
        self.control.start('approved');old=self.control.editor
        for discard in (False,None,1,'true'):
            with self.assertRaises(ValueError):self.control.recover('approved',discard,'a'*32)
        self.assertTrue(old.alive)
        with self.assertRaises(ValueError):self.control.recover('other',True,'a'*32)
        self.assertTrue(old.alive)
        result=self.control.recover('approved',True,'a'*32)
        self.assertTrue(result['automated']);self.assertFalse(old.alive);self.assertFalse(result['edits_retried'])
        current=self.control.editor
        self.assertTrue(self.control.recover('approved',True,'a'*32)['already_requested'])
        self.assertIs(self.control.editor,current);self.assertEqual(len(self.calls),2)

    def test_editor_state_pins_identity_and_filters_pipeline_details(self):
        import io
        self.control.start('approved')
        file=self.root/'Library/Pipeline/.unity-pipeline-port';file.parent.mkdir(parents=True)
        descriptor={'pid':12345,'projectPath':str(self.root),'port':1234,'evalToken':'private-token','info':'not automated'}
        file.write_text(json.dumps(descriptor))
        class Opener:
            def open(s,req,timeout):
                self.assertEqual(req.full_url,'http://127.0.0.1:1234/api/status')
                self.assertEqual(req.get_header('Authorization'),'Bearer private-token')
                return io.BytesIO(json.dumps({'status':'blocked_by_dialog','gpu':'private hardware','dialog':{'title':'Save?','message':'private@example.test','buttons':['Save',"Don\u0027t Save"],'secret':'private'}}).encode())
        with patch('native_unity.urllib.request.build_opener',return_value=Opener()) as request:
            result=self.control.editor_state('approved')
            self.assertFalse(result['ready']);self.assertFalse(result['automated'])
            self.assertEqual(result['state'],'blocked_by_dialog')
            for secret in ('private-token','private@example.test','private hardware',str(self.root)):
                self.assertNotIn(secret,json.dumps(result))
            descriptor['pid']=999;file.write_text(json.dumps(descriptor));request.reset_mock()
            self.assertEqual(self.control.editor_state('approved')['state'],'unreachable')
            request.assert_not_called()

    def test_editor_state_does_not_need_the_mcp_lock(self):
        self.assertEqual(self.control.editor_state('approved')['state'],'not_running')
        self.control.start('approved')
        self.assertEqual(self.control.editor_state('approved')['state'],'unreachable')

    def test_compile_diagnostics_are_available_without_pipeline_and_filter_private_data(self):
        self.control.start('approved')
        first = r"Assets\UI\HintCard.cs(53,96): error CS1061: Missing method for private@example.invalid at https://secret.invalid/path"
        second = r"Assets\UI\GamepadCursor.cs(138,29): error CS0104: Ambiguous MouseButton with token=sample-secret and /home/local/account"
        self.control.editor_log.write_text('\n'.join([first, second, second,
            'machine info; private info', r'Assets\..\private.cs(9): error CS1001: Should not appear',
            r'C:\private\project.cs(9): error CS1001: Should not appear']), encoding='utf-8')
        with patch.object(self.control, 'ensure_rpc') as cli:
            state = self.control.editor_state('approved')
            self.assertEqual(state['state'], 'error')
            self.assertTrue(state['running'])
            errors = state['diagnostic']['entries']
            self.assertEqual([(e['path'], e['line'], e['code']) for e in errors],
                             [('Assets/UI/HintCard.cs', 53, 'CS1061'), ('Assets/UI/GamepadCursor.cs', 138, 'CS0104')])
            for secret in ('private@example.invalid', 'secret.invalid', 'sample-secret', '/home/local', 'machine info', 'Should not appear'):
                self.assertNotIn(secret, json.dumps(state))
            self.assertEqual(self.control.tools('approved')['diagnostic'], state['diagnostic'])
            reply = self.control.call('approved', 'console.get', {'tail': 1, 'level': 'error'})
            self.assertEqual(json.loads(reply['content'][0]['text'])['entries'], errors[-1:])
            status = self.control.call('approved', 'console.status')
            self.assertEqual(json.loads(status['content'][0]['text'])['error_count'], 2)
            with self.assertRaisesRegex(ValueError, 'HintCard.cs:53 CS1061'):
                self.control.call('approved', 'game_view')
            cli.assert_not_called()

    def test_new_launch_and_healthy_pipeline_ignore_old_compile_errors(self):
        self.control.start('approved')
        old_error = 'Assets/Old.cs(1): error CS1001: Old failure'
        self.control.editor_log.write_text(old_error, encoding='utf-8')
        with patch.object(self.control, 'probe_pipeline', side_effect=lambda root, editor, result:
                          result.update(state='ready', ready=True)):
            self.assertNotIn('diagnostic', self.control.editor_state('approved'))
        self.control.stop('approved')
        self.control.start('approved')
        self.assertEqual(self.control.editor_state('approved')['diagnostic']['code'], 'pipeline_unreachable')
        self.assertEqual(self.control.editor_log.with_name('editor.previous.log').read_text(encoding='utf-8'), old_error)

    def test_dialog_gate_does_not_submit_or_retry_an_edit(self):
        with patch.object(self.control,'editor_state',return_value={'state':'blocked_by_dialog'}),patch.object(self.control,'_send') as send:
            with self.assertRaisesRegex(ValueError,'not submitted'):
                self.control.call('approved','save',{})
            send.assert_not_called()

    def test_network_guard_and_real_project_required(self):
        self.guard.require=lambda engine:(_ for _ in ()).throw(ValueError('not isolated'))
        with self.assertRaisesRegex(ValueError,'not isolated'):self.control.start('approved')
        self.assertFalse(self.calls)
        (self.root/'Assets').rmdir()
        with self.assertRaisesRegex(ValueError,'not a Unity project'):self.control.project('approved')

    def test_scene_recovery_preserves_existing_scenes_and_all_backup_bytes(self):
        old=self.root/'Assets/_Recovery';old.mkdir();(old/'0.unity').write_bytes(b'old scene')
        backups=self.root/'Temp/__Backupscenes';backups.mkdir(parents=True)
        (backups/'0.backup').write_bytes(b'new unsaved scene')
        (backups/'notes').write_bytes(b'metadata')
        result=self.control.start('approved')
        self.assertEqual(result['recovered_scenes'],1)
        self.assertFalse(backups.exists())
        self.assertEqual((old/'0.unity').read_bytes(),b'old scene')
        saved=list(old.glob('bridge-*'));self.assertEqual(len(saved),1)
        self.assertEqual((saved[0]/'0.unity').read_bytes(),b'new unsaved scene')
        self.assertEqual((saved[0]/'notes').read_bytes(),b'metadata')
        self.control.stop('approved')
        self.assertEqual(self.control.start('approved')['recovered_scenes'],0)

    def test_scene_recovery_does_not_touch_a_locked_project(self):
        backups=self.root/'Temp/__Backupscenes';backups.mkdir(parents=True)
        (backups/'0.backup').write_bytes(b'live scene')
        with startup_lock(self.root):
            with self.assertRaisesRegex(ValueError,'locked'):
                self.control.start('approved')
        self.assertFalse(self.calls)
        self.assertEqual((backups/'0.backup').read_bytes(),b'live scene')

    def test_scene_recovery_does_not_overwrite_colliding_files(self):
        backups=self.root/'Temp/__Backupscenes';backups.mkdir(parents=True)
        (backups/'0.backup').write_bytes(b'backup')
        (backups/'0.unity').write_bytes(b'existing')
        self.assertEqual(preserve_scene_backups(self.root),1)
        saved=next((self.root/'Assets/_Recovery').glob('bridge-*'))
        self.assertEqual((saved/'0.backup').read_bytes(),b'backup')
        self.assertEqual((saved/'0.unity').read_bytes(),b'existing')

    def test_running_editor_without_pipeline_is_not_connected(self):
        self.control.start('approved')
        self.assertTrue(self.control.status()['running'])
        self.assertFalse(self.control.status()['connected'])
        self.control.rpc_process=types.SimpleNamespace(poll=lambda:None)
        with patch.object(self.control,'ensure_rpc'),patch.object(self.control,'_send',return_value={'tools':[{'name':'unity-cli-status'}]}):
            self.assertFalse(self.control.tools('approved')['ready'])
        with patch.object(self.control,'ensure_rpc'),patch.object(self.control,'_send',return_value={'tools':[{'name':'scene_info'}]}):
            self.assertTrue(self.control.tools('approved')['ready'])
            self.assertTrue(self.control.status()['connected'])
        with patch.object(self.control,'ensure_rpc'),patch.object(self.control,'_send',side_effect=ValueError('disconnected')):
            with self.assertRaises(ValueError):self.control.tools('approved')
            self.assertFalse(self.control.status()['connected'])
        self.control.rpc_process=None

    def test_no_desktop_fallback_or_inherited_credentials(self):
        with patch.dict('os.environ',{'CLAUDE_SECRET':'hidden','API_KEY':'hidden','UNITY_MCP_DESKTOP_FALLBACK':'1'}):
            env=self.control.environment()
        self.assertNotIn('API_KEY',env);self.assertNotIn('CLAUDE_SECRET',env)
        self.assertNotIn('UNITY_MCP_DESKTOP_FALLBACK',env);self.assertEqual(env['TZ'],'UTC')
        self.assertEqual(pathlib.Path(env['TEMP']).parent,self.root/'data')

    def test_tools_are_allowlisted_and_unmanaged_editors_are_not_used(self):
        for name in ['exec','script.eval','script_eval','script.eval_file','desktop.capture','environment.info']:
            self.assertTrue(DENIED.search(name));
            with self.assertRaises(ValueError):self.control.call('approved',name)
        with self.assertRaisesRegex(ValueError,'unity_start'):self.control.tools('approved')

    def test_mcp_tools_filter_and_call_without_shell(self):
        script=self.root/'fake.py';script.write_text('''import sys,json
for line in sys.stdin:
 m=json.loads(line)
 if 'id' not in m:continue
 r={'tools':[{'name':n,'inputSchema':{'type':'object'}} for n in ['scene_info','exec','script.eval','desktop.capture','batch','invoke_menu','run','run']]} if m['method']=='tools/list' else {'content':[{'type':'text','text':'ok'}]} if m['method']=='tools/call' else {}
 print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':r}),flush=True)
''')
        real_popen=subprocess.Popen
        def spawn(args,**kwargs):
            self.assertIn('--project-path',args);self.assertNotIn('shell',kwargs)
            kwargs.pop('creationflags',None)
            return real_popen([sys.executable,str(script)],**kwargs)
        self.control.start('approved')
        with patch('native_unity.subprocess.Popen',side_effect=spawn):
            names=[t['name'] for t in self.control.tools('approved')['tools']]
            self.assertIn('scene_info',names);self.assertIn('console.get',names)
            self.assertNotIn('run',names);self.assertNotIn('batch',names)
            self.assertFalse(self.control.call('approved','scene_info').get('isError',False))
            with self.assertRaises(ValueError):self.control.call('approved','unknown')
            with self.assertRaises(ValueError):self.control.call('approved','run')
            with self.assertRaises(ValueError):self.control.call('approved','batch')


if __name__=='__main__':unittest.main()
