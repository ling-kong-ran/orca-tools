import base64, json, pathlib, sys, tempfile, textwrap, unittest, unittest.mock, shutil, subprocess
import native_tripo
from native_tripo import TripoControl, REGIONS

FAKE_MCP = textwrap.dedent('''
    import json, sys
    tools = [{"name": n, "inputSchema": {"type": "object"}} for n in
             ("tripo_get_status", "tripo_start_workflow", "tripo_set_account", "tripo_clear_account", "tripo_open_gallery")]
    for line in sys.stdin:
        msg = json.loads(line)
        if "id" not in msg: continue
        if msg["method"] == "initialize": result = {"serverInfo": {"name": "fake"}}
        elif msg["method"] == "tools/list": result = {"tools": tools}
        else: result = {"content": [{"type": "text", "text": json.dumps(msg["params"]["arguments"])}], "isError": False}
        print(json.dumps({"jsonrpc": "2.0", "id": msg["id"], "result": result}), flush=True)
''')

SERVER = '\n'.join(['var STUDIO_ORIGIN = "https://studio.tripo3d.ai";', 'var STUDIO_API_BASE_URL = "https://api.tripo3d.ai";',
                    'return `TripoStudioMCP:${digest3}:studio.tripo3d.ai`;', 'var TRIPO_ACCOUNT_ORIGIN = "https://www.tripo3d.ai";',
                    'var TRIPO_MCP_HTTP_PORT = 32175;', 'var ALLOWED = ["tripo3d.ai", "tripo3d.com"];',
                    '`tripo-studio-global-server\\0${options2.identity ?? currentUserIdentity()}`',
                    'session2.status().authenticated || credentialStatus?.state === "available"',
                    'if ((options2.platform ?? process.platform) !== "win32") return new InteractionRequiredCredentialStore();',
                    native_tripo.UPLOAD_CLIENT, native_tripo.ACTION_READ] +
                    [old for old, _ in native_tripo.SCHEDULER_PATCHES + native_tripo.WORKFLOW_RECOVERY_PATCHES])

# Pinned upstream snippets: a changed bundle must fail closed rather than receive
# a partial auth patch. Behavioral tests below exercise the replacement itself.
GLOBAL_AUTH = '''    const surface = await this.#openAuthenticationSurface(recoveryGeneration);
    const page = await this.#studioPage(context2);
    const captured = await this.#captureToken(context2, page, true);
  async #studioPage(context2) {
  const studioUrl = `${config2.studioOrigin}/workspace/generate`;'''



class TripoTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = pathlib.Path(self.temp.name)
        self.cache = self.root / 'cache'
        plugin = self.cache / '0.8.0' / 'mcp'; plugin.mkdir(parents=True)
        (plugin / 'server.mjs').write_text(SERVER, encoding='utf-8')
        (plugin / 'bootstrap.mjs').write_text('var TRIPO_MCP_HTTP_PORT = 32175;\n', encoding='utf-8')
        fake = self.root / 'fake_mcp.py'; fake.write_text(FAKE_MCP, encoding='utf-8')
        self.config = {'data_dir': str(self.root / 'bridge'), 'tripo': {'region': 'cn', 'plugin_cache': str(self.cache),
                       'data_dir': str(self.root / 'data'), 'asset_root': str(self.root / 'assets')}}
        self.control = TripoControl(self.config, command=[sys.executable, str(fake)])
        self.addCleanup(self.control.stop)

    def test_environment_pins_edge_when_orca_omits_program_files(self):
        edge = self.root / 'Program Files (x86)/Microsoft/Edge/Application/msedge.exe'
        edge.parent.mkdir(parents=True)
        edge.touch()
        with unittest.mock.patch.dict(native_tripo.os.environ, {'SystemDrive': str(self.root)}, clear=True):
            self.assertEqual(self.control.environment()['TRIPO_CHROME_EXECUTABLE'], str(edge))

    def test_browser_overrides_take_precedence_over_install_defaults(self):
        configured_edge = self.root / 'msedge.exe'
        environment_chrome = self.root / 'chrome.exe'
        configured_edge.touch()
        environment_chrome.touch()
        with unittest.mock.patch.dict(native_tripo.os.environ, {'TRIPO_CHROME_EXECUTABLE': str(environment_chrome)}, clear=True):
            self.assertEqual(native_tripo.find_browser(configured_edge), str(configured_edge))
            self.assertEqual(native_tripo.find_browser(), str(environment_chrome))

    def test_missing_browser_diagnostic_excludes_paths_and_upstream_details(self):
        raw = {'session': {'authenticated': False}, 'watchdog': {'state': 'stopped',
               'last_error': {'code': 'BROWSER_NOT_FOUND', 'message': 'private path', 'stage': 'browser_launch'}}}
        status = self.control.necessary_status({'structuredContent': raw})['structuredContent']
        self.assertEqual(status['watchdog']['last_error']['code'], 'BROWSER_NOT_FOUND')
        self.assertNotIn('private path', json.dumps(status))
        raw['watchdog']['last_error']['code'] = 'UNKNOWN_ERROR'
        status = self.control.necessary_status({'structuredContent': raw})['structuredContent']
        self.assertNotIn('last_error', status['watchdog'])

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for runtime patch tests')
    def test_china_storage_endpoint_is_pinned_and_disables_aws_acceleration(self):
        code = '''const TripoError=Error;const transport={useAccelerateEndpoint:true};
function options(host){const token={host};return {''' + native_tripo.CN_UPLOAD_CLIENT + '''};}
const good=options('https://s3.bj.bcebos.com/');
if(good.endpoint!=='https://s3.bj.bcebos.com'||good.region!=='bj'||!good.forcePathStyle||good.useAccelerateEndpoint)throw Error('Invalid BOS configuration');
for(const host of ['https://example.com','s3.bj.bcebos.com.evil.test','http://s3.bj.bcebos.com','s3.bj.bcebos.com/path']){
let rejected=false;try{options(host)}catch{rejected=true}if(!rejected)throw Error('Unsafe endpoint accepted');}
'''
        subprocess.run(['node', '--input-type=module', '-e', code], check=True, capture_output=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for runtime patch tests')
    def test_recovered_action_reads_resume_only_existing_owned_operations(self):
        code = '''class Recovered {
#index={get:async()=>({})};count=0;status='running';owned=true;
async #backendSnapshot(){return {status:this.status}}
#ownsBindingAccount(){return this.owned}
#observe(){this.count++}
async #publicAction(binding,snapshot){return snapshot}
async get(actionId){''' + native_tripo.RECOVER_ACTION_READ + '''}}
for(const status of ['submitted','queued','running','staged','committing','failed','cancelled','succeeded']){
for(const owned of [true,false]){const r=new Recovered();r.status=status;r.owned=owned;await r.get('existing');
if(r.count!==(owned&&['submitted','queued','running'].includes(status)?1:0))throw Error('Unsafe recovery');}}
'''
        subprocess.run(['node', '--input-type=module', '-e', code], check=True, capture_output=True)

    def test_login_lock_blocks_calls_even_with_a_live_bootstrap(self):
        self.control.ensure_started()
        with unittest.mock.patch.object(self.control, 'login_active', return_value=True):
            with self.assertRaisesRegex(ValueError, 'sign-in is in progress'): self.control.ensure_started()

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for runtime patch tests')
    def test_scheduler_failure_recovery_never_resubmits_or_recovers_other_failures(self):
        code = '''import assert from 'node:assert/strict';
const ActionSchema={parse:x=>x},stepResult=x=>x.result,reportProcessFault=()=>{};
const original=()=>({workflow_id:'workflow',account_fingerprint:'owner',status:'failed',
 failure:{message:'The workflow scheduler state is invalid.',reason:'INVALID_INPUT',retryable:false},
 events:[{phase:'scheduler',code:'INVALID_INPUT'}],
 steps:[{step_id:'mesh',action_id:'paid-once',state:'failed'}]});
class Recovery {
 #actions;#ledger;#now=()=>0;logs=[];reads=0;
 constructor(record,options={}) {
  this.record=record;
  this.#actions={activeAccountFingerprint:()=>options.account??'owner',
   start:()=>{throw Error('MUST NOT SUBMIT')},
   findWorkflowStepAction:async()=>({action_id:options.binding??'paid-once'}),
   get:async()=>{this.reads++;if(options.readFails)throw Error('unavailable');return {
    action_id:options.actionId??'paid-once',state:options.state??'succeeded',
    result:{gallery_files:options.files??['files/existing/model-1'],project_ids:['existing']}}}};
  this.#ledger={update:async(id,mutate)=>{options.beforeUpdate?.(record);mutate(record)}};
 }
 async #log(id,event){this.logs.push(event)}
 async run(){await this.#reconcileSchedulerFailure(structuredClone(this.record))}
''' + native_tripo.SCHEDULER_RECONCILE + '''}
const record=original(),r=new Recovery(record);await r.run();
assert.equal(record.status,'succeeded');assert.equal(record.steps[0].action_id,'paid-once');
assert.deepEqual(record.steps[0].result.gallery_files,['files/existing/model-1']);
assert.equal(record.failure,undefined);assert.equal(r.logs.length,1);
await r.run();assert.equal(r.logs.length,1);assert.equal(r.reads,1);
for(const options of [{account:'different'},{binding:'different'},{actionId:'different'},
 {state:'running'},{state:'failed'},{state:'outcome_unknown'},{files:[]},{readFails:true}]){
 const record=original(),before=structuredClone(record),r=new Recovery(record,options);
 await r.run();assert.deepEqual(record,before);assert.equal(r.logs.length,0);
}
for(const change of [r=>r.failure.message='other',r=>r.failure.reason='CANCELLED',
 r=>r.failure.retryable=true,r=>r.events=[],r=>delete r.steps[0].action_id,
 r=>r.steps.push({step_id:'pending',state:'pending'}),r=>r.status='succeeded']){
 const record=original();change(record);const before=structuredClone(record),r=new Recovery(record);
 await r.run();assert.deepEqual(record,before);assert.equal(r.reads,0);
}
const cancelled=original(),c=new Recovery(cancelled,{beforeUpdate:r=>r.failure.reason='CANCELLED'});
await c.run();assert.equal(cancelled.status,'failed');assert.equal(c.logs.length,0);
'''
        subprocess.run(['node', '--input-type=module', '-e', code], check=True, capture_output=True)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for runtime patch tests')
    def test_scheduler_counters_stay_valid_after_many_acceptances_and_congestions(self):
        patches = dict(native_tripo.SCHEDULER_PATCHES)
        code = '''const current={concurrency_limit:3,consecutive_accepted:0,consecutive_congestion:0};
for(let i=0;i<5000;i++){''' + patches['current.consecutive_accepted += 1;'] + patches['current.consecutive_congestion += 1;'] + '''
if(current.consecutive_accepted>5||current.consecutive_congestion>1000)throw Error('State schema overflow');}
if(current.consecutive_accepted!==5||current.consecutive_congestion!==1000)throw Error('Incorrect saturation');
function legacy(){const document2={accounts:{a:{concurrency_limit:10,consecutive_accepted:5}}};const accountFingerprint='a';const clone8=x=>({...x});const defaultSchedulerState=()=>({});
''' + patches['return clone8(document2.accounts[accountFingerprint] ?? defaultSchedulerState());'] + '''}
if(legacy().concurrency_limit!==3)throw Error('Legacy concurrency was not clamped');
'''
        subprocess.run(['node', '--input-type=module', '-e', code], check=True, capture_output=True)

    def test_public_times_are_utc_and_upload_names_have_no_local_timestamp(self):
        raw = {'created_at': '2026-10-29T11:22:23+08:00', 'timezone': 'Asia/Shanghai',
               'nested': json.dumps({'time': '2026-10-29T12:00:00+08:00'}), 'other': 'keep'}
        public = self.control.public_times(raw)
        self.assertEqual(public['created_at'], '2026-10-29T03:22:23Z')
        self.assertEqual(public['timezone'], 'UTC')
        self.assertEqual(json.loads(public['nested'])['time'], '2026-10-29T04:00:00Z')
        uploaded = self.control.upload('image.png', base64.b64encode(b'png').decode())
        self.assertRegex(uploaded['path'], r'^tripo:inputs/[a-f0-9]{32}-image\.png$')

    def test_legacy_upload_handles_are_opaque_and_still_downloadable(self):
        folder = self.control.roots['inputs']; folder.mkdir(parents=True)
        old = '20261029-031037-concept.png'; (folder / old).write_bytes(b'png')
        returned = json.loads(self.control.to_handles(json.dumps({'path': str(folder / old), 'source_name': old})))
        self.assertNotIn('20261029-031037', json.dumps(returned))
        self.assertEqual(self.control.file(returned['path']).read_bytes(), b'png')
        self.assertEqual(self.control.to_local(returned['path']), str(folder / old))
        restored = TripoControl(self.config)
        self.assertEqual(restored.file(returned['path']).read_bytes(), b'png')
        self.assertEqual(self.control.file('tripo:inputs/' + old).read_bytes(), b'png')

    def test_status_keeps_only_auth_queue_and_credit_information(self):
        raw = {'session': {'authenticated': True, 'source': 'cookie', 'device_id_available': True},
               'gallery': {'local_address': 'http://127.0.0.1:1'}, 'credential': 'native',
               'balance': {'available': True, 'summary': {'member': {'type': 'private'},
                  'wallet': {'total_credit': 12, 'expiring_credit': 2}}},
               'scheduler': {'running': 1, 'queued': 0, 'concurrencyLimit': 3}}
        result = self.control.necessary_status({'structuredContent': raw, 'content': [{'type': 'text', 'text': json.dumps(raw)}]})
        status = result['structuredContent']
        self.assertEqual(status['session'], {'authenticated': True})
        self.assertEqual(status['balance']['credits']['total_credit'], 12)
        self.assertNotIn('gallery', status); self.assertNotIn('credential', status)
        self.assertEqual(json.loads(result['content'][0]['text']), status)

    def test_account_tools_stay_on_the_pc(self):
        listed = self.control.tools()
        names = [t['name'] for t in listed['tools']]
        self.assertEqual(names, ['tripo_get_status', 'tripo_start_workflow'])
        self.assertTrue(json.dumps(listed, ensure_ascii=False).isascii())
        self.assertNotIn('region', listed)
        for name in ('tripo_set_account', 'tripo_clear_account', 'tripo_open_gallery', 'shell', 'get_status'):
            with self.assertRaises(ValueError): self.control.call(name, {})

    def test_gallery_route_ids_resolve_to_downloadable_files(self):
        archive = self.control.roots['archive']; folder = archive / 'items/model_generation--one'
        folder.mkdir(parents=True); (folder / 'model-1.glb').write_bytes(b'glb')
        (archive / 'catalog.json').write_text(json.dumps({'items': {'model_generation--one': {
            'files': [{'file_id': 'model-1', 'relative_path': 'items/model_generation--one/model-1.glb'}]}}}))
        route = 'files/model_generation--one/model-1'
        result = json.loads(self.control.to_handles(json.dumps({'gallery_files': [route]})))
        handle = result['gallery_files'][0]
        self.assertEqual(handle, 'tripo:archive/items/model_generation--one/model-1.glb')
        self.assertEqual(self.control.file(handle).read_bytes(), b'glb')
        self.assertEqual(self.control.file('tripo:archive/' + route).read_bytes(), b'glb')
        nested = json.dumps({'text': json.dumps({'gallery_files': [route]})})
        self.assertEqual(json.loads(json.loads(self.control.to_handles(nested))['text'])['gallery_files'], [handle])
        with self.assertRaises(ValueError): self.control.file('tripo:archive/files/unknown/model-1')

    def test_paths_cross_as_handles(self):
        upload = self.control.upload('concept.png', base64.b64encode(b'png').decode())
        self.assertTrue(upload['path'].startswith('tripo:inputs/'))
        reply = self.control.call('tripo_start_workflow', {'steps': [{'source': {'image_path': upload['path']}}]})
        echoed = reply['content'][0]['text']
        self.assertIn(upload['path'], echoed); self.assertNotIn(str(self.root), echoed)
        local = self.control.to_local(upload['path'])
        self.assertEqual(pathlib.Path(local).read_bytes(), b'png')
        archive = self.root / 'data' / 'archive' / 'w1'; archive.mkdir(parents=True); (archive / 'model.glb').write_bytes(b'glb')
        text = self.control.to_handles(json.dumps({'file': str(archive / 'model.glb')}))
        self.assertEqual(json.loads(text)['file'], 'tripo:archive/w1/model.glb')
        nested = json.dumps({'text': json.dumps({'file': str(archive / 'model.glb'), 'dir': str(archive)})})
        inner = json.loads(json.loads(self.control.to_handles(nested))['text'])
        self.assertEqual(inner, {'file': 'tripo:archive/w1/model.glb', 'dir': 'tripo:archive/w1'})
        self.assertEqual(self.control.file('tripo:archive/w1/model.glb').read_bytes(), b'glb')
        for bad in ('tripo:inputs/../../secret.txt', 'tripo:archive/C:/Windows/win.ini', str(archive / 'model.glb'), 'tripo:other/x'):
            with self.assertRaises(ValueError): self.control.file(bad)
        for name in ('../x.png', 'run.exe', '.hidden.png', 'a b.png'):
            with self.assertRaises(ValueError): self.control.upload(name, base64.b64encode(b'x').decode())

    def test_china_copy_changes_only_the_site_settings(self):
        root = self.control.runtime_root()
        self.assertNotEqual(root, self.cache / '0.8.0')
        server = (root / 'mcp/server.mjs').read_text(encoding='utf-8')
        site = REGIONS['cn']
        for expected in (f'"{site["studio"]}"', f'"{site["api"]}"', f'"{site["account"]}"', ':studio.tripo3d.com`', 'PORT = 32176'):
            self.assertIn(expected, server)
        self.assertIn('["tripo3d.ai", "tripo3d.com"]', server)
        self.assertIn('orca-tripo-cn-server\\0${process.env.TRIPO_DATA_DIR}', server)
        self.assertIn('process.env.TRIPO_REUSE_BROWSER_SESSION === "1"', server)
        self.assertIn('32176', (root / 'mcp/bootstrap.mjs').read_text(encoding='utf-8'))
        self.assertIn('32175', (self.cache / '0.8.0/mcp/bootstrap.mjs').read_text(encoding='utf-8'))
        stamp = (root / '.bridge-patch.json').stat().st_mtime_ns
        self.assertEqual(self.control.runtime_root(), root)
        self.assertEqual((root / '.bridge-patch.json').stat().st_mtime_ns, stamp)
        env = self.control.environment()
        self.assertEqual(env['TRIPO_DATA_DIR'], str(self.root / 'data'))
        self.assertEqual(env['TRIPO_CHROME_CDP_URL'], 'http://127.0.0.1:9223')
        self.assertEqual(env['TRIPO_REUSE_BROWSER_SESSION'], '1')
        self.assertEqual(env['TRIPO_COOKIE_ONLY'],'1')

    def test_changed_plugin_is_refused_not_half_patched(self):
        newer = self.cache / '0.9.0' / 'mcp'; newer.mkdir(parents=True)
        (newer / 'server.mjs').write_text(SERVER.replace('var STUDIO_ORIGIN', 'const STUDIO_ORIGIN'), encoding='utf-8')
        (newer / 'bootstrap.mjs').write_text('var TRIPO_MCP_HTTP_PORT = 32175;\n', encoding='utf-8')
        with self.assertRaisesRegex(ValueError, 'bridge update'): self.control.runtime_root()
        self.assertFalse((self.root / 'bridge/tripo/cn/0.9.0').exists())

    def test_global_region_reuses_login_without_changing_the_site(self):
        control = TripoControl({**self.config, 'tripo': {**self.config['tripo'], 'region': 'global'}})
        source = self.cache / '0.8.0/mcp/server.mjs'
        fixture = SERVER + '\n' + GLOBAL_AUTH
        source.write_text(fixture, encoding='utf-8')
        root = control.runtime_root()
        self.assertNotEqual(root, self.cache / '0.8.0')
        server = (root / 'mcp/server.mjs').read_text(encoding='utf-8')
        self.assertIn('process.env.TRIPO_REUSE_BROWSER_SESSION === "1"', server)
        for setting in ('studio', 'api', 'account'):
            self.assertIn('"' + REGIONS['global'][setting] + '"', server)
        self.assertEqual(source.read_text(encoding='utf-8'), fixture)
        self.assertEqual((root / 'mcp/bootstrap.mjs').read_bytes(), (self.cache / '0.8.0/mcp/bootstrap.mjs').read_bytes())
        self.assertIn('about:blank', server)
        # Region changes must never drop scheduler safety patches again.
        for old, new in native_tripo.SCHEDULER_PATCHES + native_tripo.WORKFLOW_RECOVERY_PATCHES:
            self.assertIn(new, server)
        self.assertNotIn('TRIPO_BROWSER_HEADLESS', control.environment())
        self.assertNotIn('TRIPO_BROWSER_HEADLESS', self.control.environment())
        with self.assertRaises(ValueError): TripoControl({'tripo': {'region': 'eu'}})

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for runtime patch tests')
    def test_cookie_renewal_verifies_both_origins_without_navigating(self):
        code = '''import assert from 'node:assert/strict';
const STUDIO_ORIGIN='https://studio.tripo3d.ai',STUDIO_API_BASE_URL='https://api.tripo3d.ai';
const AUTH_VERIFICATION_URL=STUDIO_API_BASE_URL+'/v2/studio/user/profile/payment';
const AUTH_URL='https://auth.tripo3d.ai/sessions/whoami?tokenize_as=default_jwt';
const MAX_AUTH_VERIFICATION_BYTES=1024;
class TripoError extends Error {constructor(code,message,details){super(message);this.code=code}}
const normalizeBearerToken=token=>({token,expiresAtMs:token==='expired'?0:Date.now()+3600000});
const apiEnvelopeSchema={safeParse:data=>({success:Number.isInteger(data?.code),data})};
class Capture {
#config={studioOrigin:STUDIO_ORIGIN,apiBaseUrl:STUDIO_API_BASE_URL,requestTimeoutMs:30000,deviceId:'test-device'};
constructor(options){Object.assign(this.#config,options)}
async run(context){return await this.#captureCookieSession(context)}
''' + native_tripo.COOKIE_SESSION_METHOD + '''
}
async function attempt(options={}) {
 const calls=[],raws=[],disposed=[];
 const context={request:{get:async(url,opts)=>{
  const auth=url===AUTH_URL;
  assert.ok(auth||url===AUTH_VERIFICATION_URL);
  assert.equal(opts.maxRedirects,0);assert.ok(opts.timeout<=15000);
  assert.equal(opts.headers.origin,STUDIO_ORIGIN);
  assert.equal(opts.headers.Cookie,undefined);assert.equal(opts.headers.cookie,undefined);
  if(auth)assert.equal(opts.headers.authorization,undefined);
  else {assert.equal(opts.headers.authorization,'Bearer test-token');assert.equal(opts.headers['x-tripo-device-id'],'test-device')}
  calls.push(url);
  const raw=Buffer.from(auth?(options.authBody??JSON.stringify({active:true,tokenized:'test-token'})):(options.proofBody??'{"code":0,"data":{}}'));
  const tracked={raw,consumed:false};raws.push(tracked);
  return {status:()=>auth?(options.authStatus??200):(options.proofStatus??200),
   url:()=>auth?(options.authUrl??url):(options.proofUrl??url),headers:()=>options.headers??{},
   body:async()=>{tracked.consumed=true;return raw},dispose:async()=>{disposed.push(url)}};
 }},pages(){throw Error('Cookie renewal must not inspect or reload pages')}};
 try {return {result:await new Capture(options.config).run(context),calls}}
 finally {assert.equal(disposed.length,calls.length);for(const {raw,consumed} of raws) {
  // A rejected status/URL never consumes a body. Every consumed body is wiped.
  if(consumed)assert.ok(raw.every(x=>x===0));
 }}
}
const good=await attempt();assert.equal(good.result.authorization,'Bearer test-token');
assert.deepEqual(good.calls,[AUTH_URL,AUTH_VERIFICATION_URL]);
for(const options of [
 {authStatus:401},{authStatus:403},{authStatus:302},
 {authUrl:'https://evil.test/'},{authBody:'invalid'}, {authBody:' '.repeat(1025)},
 {authBody:'{"active":false,"tokenized":"test-token"}'},{authBody:'{"active":true}'},
 {authBody:JSON.stringify({active:true,tokenized:'x'.repeat(16385)})},
 {authBody:'{"active":true,"tokenized":"expired"}'},
 {proofStatus:401},{proofStatus:403},{proofStatus:302},
 {proofUrl:'https://evil.test/'},{proofBody:'{"code":1}'},{proofBody:'invalid'},
 {proofBody:' '.repeat(1025)}, {headers:{'content-length':'999999'}},
 {config:{studioOrigin:'https://evil.test'}},{config:{apiBaseUrl:'https://evil.test'}}
])await assert.rejects(()=>attempt(options));
'''
        result = subprocess.run(['node', '--input-type=module', '-e', code], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    @unittest.skipUnless(shutil.which('node'), 'Node.js is required for runtime patch tests')
    def test_cookie_recovery_never_opens_a_login_surface_or_falls_back_to_password(self):
        pairs = dict(native_tripo.patches('global')['mcp/server.mjs'])
        code = '''import assert from 'node:assert/strict';
class TripoError extends Error {}
class Recovery {
checks=0;interrupts=0;authenticated=true;
#provider={refresh:async()=>({authenticated:this.authenticated})};
#assertPinnedConfiguration(){this.checks++}
#throwIfAutomaticRecoveryInterrupted(){this.interrupts++}
async #openAuthenticationSurface(){throw Error('Must not load Studio')}
async run(recoveryGeneration){this.#assertPinnedConfiguration();
''' + pairs['    const surface = await this.#openAuthenticationSurface(recoveryGeneration);'] + '''
return surface;
}}
process.env.TRIPO_REUSE_BROWSER_SESSION='1';
const r=new Recovery();assert.equal((await r.run(1)).method,'cookie');
assert.equal(r.checks,1);assert.equal(r.interrupts,1);
r.authenticated=false;await assert.rejects(()=>r.run(1),TripoError);
'''
        subprocess.run(['node', '--input-type=module', '-e', code], check=True, capture_output=True)

    def test_login_profile_is_marked_for_the_plugin(self):
        profile = self.control.profile_dir()
        marker = json.loads((profile / native_tripo.MARKER).read_text(encoding='utf-8'))
        self.assertEqual(marker['schema_version'], 1); self.assertEqual(len(marker['ownership_token']), 43)
        self.assertEqual(self.control.profile_dir(), profile)

    def test_old_bootstrap_cannot_stop_or_release_new_requests(self):
        import io, threading, types
        current=self.control.ensure_started()
        old=types.SimpleNamespace(stdout=io.BytesIO(b''))
        waiting={'process':current,'event':threading.Event(),'value':None}
        self.control.pending['new-request']=waiting
        try:
            self.control._read(old)
            self.control.stop(expected=old)
            self.assertFalse(waiting['event'].is_set())
            self.assertIs(self.control.process,current)
            self.assertIsNone(current.poll())
        finally:
            self.control.pending.pop('new-request')

    def test_stopped_backend_restarts_and_repeats_only_reads(self):
        gone = {'content': [{'type': 'text', 'text': 'The Bootstrap could not connect to its local backend.'}], 'isError': True}
        fine = {'content': [{'type': 'text', 'text': '{}'}], 'isError': False}
        with unittest.mock.patch.object(self.control, '_call', side_effect=[(object(),gone), (object(),fine)]) as call, unittest.mock.patch.object(self.control, 'stop') as stop:
            self.assertFalse(self.control.call('tripo_get_status', {})['isError'])
            self.assertEqual(call.call_count, 2); stop.assert_called_once()
        with unittest.mock.patch.object(self.control, '_call', side_effect=[(object(),gone), (object(),fine)]) as call, unittest.mock.patch.object(self.control, 'stop') as stop:
            self.assertTrue(self.control.call('tripo_start_workflow', {})['isError'])
            self.assertEqual(call.call_count, 1); stop.assert_called_once()

    def test_descriptions_reach_the_vps_in_english(self):
        tool = native_tripo.english_tool({'name': 'tripo_get_status', 'description': '\u67e5\u770b\u72b6\u6001',
                                          'inputSchema': {'type': 'object', 'properties': {'page': {'type': 'integer', 'description': '\u9875\u7801'}}}})
        self.assertTrue(tool['description'].startswith('Show the Studio'))
        self.assertNotIn('description', tool['inputSchema']['properties']['page'])
        caps = {'operations': [{'name': 'model.generate', 'description': '\u751f\u6210', 'input_schema': {'title': '\u6a21\u578b', 'type': 'object'}}]}
        result = native_tripo.english_capabilities({'structuredContent': caps, 'content': [{'type': 'text', 'text': json.dumps(caps)}]})
        self.assertTrue(json.dumps(result, ensure_ascii=False).isascii())
        self.assertEqual(result['structuredContent']['operations'][0]['description'], native_tripo.OPERATION_TEXT['model.generate'])
        for name in native_tripo.TOOL_TEXT: self.assertTrue(native_tripo.TOOL_TEXT[name].isascii())

    def test_keepalive_waits_for_a_login(self):
        listed = self.control.tools()['tools']; self.control.stop()
        self.control.runtime_dir.mkdir(parents=True, exist_ok=True)
        self.control.login_lock().write_text(str(__import__('os').getpid()), encoding='utf-8')
        self.assertTrue(self.control.login_active())
        with self.assertRaisesRegex(ValueError, 'sign-in is in progress'): self.control.call('tripo_get_status', {})
        self.assertEqual(self.control.tools()['tools'], listed)
        self.control.login_lock().write_text('999999999', encoding='utf-8')
        self.assertFalse(self.control.login_active()); self.assertFalse(self.control.login_lock().exists())

    def test_vps_client_lists_only_tripo_tools(self):
        import io
        sys.path.insert(0, str(pathlib.Path(__file__).parent / 'plugin'))
        import client
        self.assertEqual([t['name'] for t in client.TRIPO_TOOLS], ['tripo_tools', 'tripo_call', 'tripo_upload', 'tripo_download'])
        fake = unittest.mock.Mock()
        fake.request.return_value = {'tools': [{'name': 'tripo_start_workflow'}, {'name': 'tripo_get_status'}, {'name': 'run_workflow'}, {'name': 'tripo_upload'}, {'name': 'tripo_call'}, 'bad']}
        catalog = client.Client.tripo_catalog(fake)
        self.assertEqual([t['name'] for t in catalog['tools']], ['tripo_get_status', 'tripo_start_workflow'])
        self.assertEqual([t['name'] for t in client.Client.tripo_tools(fake)], ['tripo_upload', 'tripo_download', 'tripo_get_status', 'tripo_start_workflow'])
        fake.request.side_effect = ValueError('offline')
        self.assertEqual([t['name'] for t in client.Client.tripo_tools(fake)], ['tripo_upload', 'tripo_download'])
        # Static tripo_call and legacy direct tripo_* calls both forward to /v1/tripo/call.
        real = client.Client.__new__(client.Client)
        real.request = unittest.mock.Mock(return_value={'content': [{'type': 'text', 'text': '{"ok":true}'}], 'isError': False})
        messages = [
            {'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call', 'params': {'name': 'tripo_call', 'arguments': {'name': 'tripo_get_status', 'arguments': {}}}},
            {'jsonrpc': '2.0', 'id': 2, 'method': 'tools/call', 'params': {'name': 'tripo_get_status', 'arguments': {}}},
            {'jsonrpc': '2.0', 'id': 3, 'method': 'tools/call', 'params': {'name': 'tripo_call', 'arguments': {'name': 'tripo_call', 'arguments': {}}}},
        ]
        incoming = type('Input', (), {'buffer': io.BytesIO(('\n'.join(json.dumps(m) for m in messages) + '\n').encode())})()
        output = io.StringIO()
        with unittest.mock.patch.object(client.sys, 'stdin', incoming), unittest.mock.patch.object(client.sys, 'stdout', output):
            client.serve(real, namespace='tripo')
        replies = {r['id']: r['result'] for r in map(json.loads, output.getvalue().splitlines())}
        self.assertFalse(replies[1]['isError'])
        self.assertFalse(replies[2]['isError'])
        self.assertTrue(replies[3]['isError'])
        self.assertEqual(real.request.call_count, 2)


if __name__ == '__main__':
    unittest.main()
