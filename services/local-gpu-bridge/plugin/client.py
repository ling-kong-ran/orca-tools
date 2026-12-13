"""MCP stdio client, runs on the VPS. Never logs the bridge credential."""
import argparse, base64, hashlib, ipaddress, json, os, pathlib, re, socket, sys, time, urllib.error, urllib.parse, urllib.request, uuid, concurrent.futures
from datetime import datetime, timezone, timedelta
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import tailnet


def receiver_filename(name):
    """Local wall-clock names use the sender's +08:00, then the VPS timezone.

    Only complete calendar date + time tokens are interpreted. Date-only asset
    names, version numbers, UUIDs and the remote handle used for fetching stay
    unchanged. File bytes and commit objects are never rewritten here.
    """
    def convert(match):
        parts=match.groupdict()
        compact=parts.get('compact') is not None
        stamp=parts['compact'] if compact else parts['date'].replace('-','')
        clock=parts['clock'] if compact else parts['hour']+parts['minute']+parts['second']
        try:
            value=datetime.strptime(stamp+clock,'%Y%m%d%H%M%S')
            zone=parts.get('zone')
            offset=timezone(timedelta(hours=8))
            if zone:
                offset=timezone.utc if zone=='Z' else timezone(timedelta(
                    minutes=(1 if zone[0]=='+' else -1)*(int(zone[1:3])*60+int(zone[-2:]))))
            value=value.replace(tzinfo=offset).astimezone()
        except ValueError:return match[0]
        if compact:return value.strftime('%Y%m%d')+parts['join']+value.strftime('%H%M%S')+(value.strftime('%z') if value.utcoffset() else 'Z')
        result=value.strftime('%Y-%m-%d')+parts['join']+value.strftime('%H')+parts['sep1']+value.strftime('%M')+parts['sep2']+value.strftime('%S')
        result+=(parts.get('fraction') or '')+(value.strftime('%z') if value.utcoffset() else 'Z')
        return result
    compact=r'(?<![A-Za-z0-9])(?P<compact>\d{8})(?P<join>[-_T])(?P<clock>\d{6})(?P<zone>Z|[+-]\d{2}:?\d{2})?(?!\d)'
    calendar=r'(?<!\d)(?P<date>\d{4}-\d{2}-\d{2})(?P<join>[T_ -])(?P<hour>\d{2})(?P<sep1>[-:.])(?P<minute>\d{2})(?P<sep2>[-:.])(?P<second>\d{2})(?P<fraction>\.\d+)?(?P<zone>Z|[+-]\d{2}:?\d{2})?(?!\d)'
    return re.sub(calendar,convert,re.sub(compact,convert,name))


def download_receipt(target, size, checksum):
    # This client runs on the VPS: timestamp at completed receipt, not from the
    # Windows sender. Unix mtimes are absolute instants; the ISO receipt includes
    # the receiver's actual timezone so displays cannot mistake UTC for local time.
    saved = datetime.now().astimezone()
    timestamp = saved.timestamp()
    os.utime(target, (timestamp, timestamp))
    return {'path': str(target), 'bytes': size, 'sha256': checksum,
            'saved_at': saved.isoformat(), 'timezone': str(saved.tzinfo),
            'timestamp_source': 'receiver'}

# Required workspace arguments become optional at the MCP boundary. Git and trusted
# project scripts have no meaningful target until the owner registers a repository.
STANDALONE_TOOLS = set()

def user_home():
    # Orca gives each Claude account a separate HOME. Bridge config belongs to the OS user.
    try:
        import pwd
        return pathlib.Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, AttributeError): return pathlib.Path.home()

def schema(properties=None, required=None):
    return {'type': 'object', 'properties': properties or {}, 'required': required or [], 'additionalProperties': False}

def tool(name, description, properties=None, required=None, readonly=True):
    if 'project_id' in (required or []) and name not in ('project_git','run_project_script','project_git_branches','project_git_switch'):
        STANDALONE_TOOLS.add(name)
        required = [field for field in required or [] if field != 'project_id']
    return {'name': name, 'description': description, 'inputSchema': schema(properties, required),
            'annotations': {'readOnlyHint': readonly, 'destructiveHint': False, 'openWorldHint': False}}

STR = {'type': 'string'}
CATALOG_ARGS = {'name': STR, 'query': STR, 'full': {'type':'boolean'}}
COMFYUI_TOOLS = [
    tool('gpu_status', 'Check worker availability and queue counts without returning host, IP, hardware or version info.'),
    tool('list_workflows', 'List workflow IDs and availability. Filter by query, name for exact ID and parameters, or full=true.', CATALOG_ARGS),
    tool('run_workflow', 'Queue one approved ComfyUI workflow; returns job_id immediately. Reuse request_id on uncertain submissions.',
         {'workflow_id': STR, 'project_id':STR, 'parameters': {'type': 'object'}, 'request_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'}}, ['workflow_id'], False),
    tool('list_jobs', 'Recent job summaries (10 by default, at most 100). Use job_status for details.',
         {'offset':{'type':'integer','minimum':0,'maximum':99}, 'limit':{'type':'integer','minimum':1,'maximum':100},'full':{'type':'boolean'}}),
    tool('job_status', 'Refresh a ComfyUI bridge job and list its artifacts.', {'job_id': STR}, ['job_id']),
    tool('cancel_pending_job', 'Cancel a queued bridge job without interrupting running jobs.', {'job_id': STR}, ['job_id'], False),
    tool('upload_input', 'Upload an image, audio, video or 3D file (<=32 MB) from an absolute VPS path to ComfyUI input.', {'path': STR}, ['path'], False),
    tool('fetch_artifact', 'Download a completed ComfyUI artifact to an exclusive VPS file and return its path and SHA-256.',
         {'job_id': STR, 'index': {'type': 'integer', 'minimum': 0}, 'destination_dir': STR}, ['job_id','index'], False)
]

NATIVE_COMMON = [
    tool('local_projects','List approved native rendering projects (id, name and Git settings only).'),
    tool('local_status','Check native editor availability and network-isolation readiness.'),
    tool('session_workspace','Return this session workspace or allocate a new one (new=true) to share a project_id across native engines.',{'new':{'type':'boolean'}},readonly=False),
    tool('project_files','List approved project files, excluding secrets, executables, caches and Git metadata.',{'project_id':STR,'prefix':STR,'offset':{'type':'integer'},'limit':{'type':'integer'}},['project_id']),
    tool('read_project_file','Read a small project text file with local addresses and paths redacted.',{'project_id':STR,'path':STR},['project_id','path']),
    tool('download_project_file','Download an approved project file (GLB, blend, VRM, PNG, etc.) to the VPS.',{'project_id':STR,'path':STR,'destination_dir':STR},['project_id','path']),
    tool('extract_project_archive','Extract a project zip/tar archive into a new project-relative directory asynchronously (<=100000 entries, 32 GiB; no links/executables). Poll via wait_native_job; reuse request_id on uncertain submissions.',{'project_id':STR,'archive_path':STR,'destination':STR,'strip_components':{'type':'integer','minimum':0,'maximum':8},'expected_sha256':{'type':'string','pattern':'^[a-fA-F0-9]{64}$'},'request_id':{'type':'string','pattern':'^[a-f0-9]{32}$'}},['project_id','archive_path','destination'],False),
    tool('project_git','Sync approved local render mirror via Git: status, fetch or pull (pull resets tracked local edits without backup; commit/push on VPS first).',{'project_id':STR,'operation':{'type':'string','enum':['status','fetch','pull']},'request_id':STR},['project_id'],False),
    tool('native_job_status','One-shot status check and artifact list for a native job. Use wait_native_job to wait.',{'job_id':STR},['job_id']),
    tool('wait_native_job','Wait up to 25s (default 15s) for an existing native job. If waiting=true, call again with the same job_id; never use Bash sleep timers or resubmit.',{'job_id':STR,'max_wait_seconds':{'type':'integer','minimum':1,'maximum':25}},['job_id']),
    tool('fetch_native_artifact','Download a native job artifact (including partial_success outputs) to an exclusive VPS file with SHA-256.',{'job_id':STR,'index':{'type':'integer'},'destination_dir':STR},['job_id','index'],False)
]
GIT_BRANCH_TOOLS = [
    tool('project_git_branches', 'List branches on the configured remote for an approved GPU render project.',
         {'project_id': STR}, ['project_id']),
    tool('project_git_switch', 'Switch an approved GPU render project to a branch on its configured remote. Close its editor first. Local changes and conflicting files block the switch.',
         {'project_id': STR, 'branch': STR}, ['project_id','branch'], False),
]
TOOLS = COMFYUI_TOOLS + NATIVE_COMMON + GIT_BRANCH_TOOLS
NATIVE_COMMON_BY_NAME = {t['name']: t for t in NATIVE_COMMON}

GODOT_TOOLS = [
    tool('run_project_script','Run a synchronized Godot GDScript (e.g. tools/shots.gd). Requires allow_scripts and network isolation; collects output_paths (default docs/shots).', {'project_id':STR,'script':STR,'user_args':{'type':'array','items':STR},'timeout_seconds':{'type':'integer'},'output_paths':{'type':'array','items':STR},'project_subdir':STR,'headless':{'type':'boolean'},'request_id':STR},['project_id','script'],False),
    tool('capture_scene','Render an existing Godot scene on GPU and capture a PNG. Supports user_args after --; requires network isolation.',
         {'project_id':STR,'scene':STR,'width':{'type':'integer'},'height':{'type':'integer'},'wait_seconds':{'type':'number'},'user_args':{'type':'array','items':STR},'renderer':{'type':'string','enum':['forward_plus','mobile','gl_compatibility']},'request_id':STR},['project_id'],False)
]

STOP_ARGS = {'project_id':STR,'discard_changes':{'type':'boolean'}}
BLENDER_TOOLS = [
    tool('blender_operation','Run a typed Blender operation or script asynchronously (returns job_id; requires network isolation). Operations: scene_info, open, save, import_asset/export_asset (.glb/.obj/.vrm), create_primitive, set_transform, set_material, set_camera, delete_object, render, viewport_capture, execute_code/run_script (requires allow_scripts), batch (<=32 steps).',
         {'project_id':STR,'operation':{'type':'string','enum':['scene_info','open','save','import_asset','export_asset','create_primitive','set_transform','set_material','set_camera','delete_object','render','execute_code','run_script','viewport_capture','batch']},'arguments':{'type':'object'},'request_id':STR},['project_id','operation'],False),
    tool('blender_tasks','List recent Blender jobs, progress and filtered results, optionally filtered by project.',{'project_id':STR}),
    tool('cancel_blender_task','Cancel a queued Blender task or stop managed Blender for a running task (discards unsaved changes).',{'job_id':STR},['job_id'],False),
    tool('blender_stop','Stop the managed Blender editor for this project after saving wanted changes.',STOP_ARGS,['project_id','discard_changes'],False)
]

VROID_TOOLS = [
    tool('vroid_tools','List supported VRoid Studio operations, argument fields and compatibility details.'),
    tool('vroid_operation','Control managed VRoid Studio (state, status, create, open, edit presets/params, camera, inline previews, save .vroid, export_vrm, set_vrm_license, main_menu). Call vroid_tools first for allowed operations and fields; query status before retrying timed-out edits.',
         {'project_id':STR,'operation':STR,'arguments':{'type':'object'}},['project_id','operation'],False),
    tool('vroid_stop','Stop the managed VRoid Studio editor for this project after saving wanted changes.',STOP_ARGS,['project_id','discard_changes'],False)
]

TRIPO_FILE_TOOLS = [
    tool('tripo_upload','Upload a VPS image or 3D mesh (<=40 MB) for Tripo Studio. Returns a tripo:inputs/... handle.',
         {'path':STR},['path'],False),
    tool('tripo_download','Download a Tripo result handle (tripo:archive/... or tripo:assets/...) to an absolute VPS folder with SHA-256.',
         {'path':STR,'destination_dir':STR},['path','destination_dir'],False),
]
TRIPO_TOOLS = [
    tool('tripo_tools','List Tripo tool names. Use query to search, name for one schema, or full=true.', CATALOG_ARGS),
    tool('tripo_call','Invoke a Tripo Studio tool discovered via tripo_tools. Pass tripo:inputs/... handles for local inputs.',
         {'name':STR,'arguments':{'type':'object'}},['name'],False),
] + TRIPO_FILE_TOOLS
TRIPO_FILE_NAMES = {t['name'] for t in TRIPO_FILE_TOOLS}
TRIPO_STATIC_NAMES = {t['name'] for t in TRIPO_TOOLS}

UNITY_TOOLS = [
    tool('unity_start','Start managed Unity Editor in -automated mode (pulls Git first if configured). Poll unity_editor_state then unity_tools.',{'project_id':STR},['project_id'],False),
    tool('unity_editor_state','Read managed Unity automation mode, Pipeline health and covered blocking dialogs without blocking the main thread.',{'project_id':STR},['project_id']),
    tool('unity_recover','Restart only the managed Unity Editor in automated mode when blocked (requires discard_changes=true; never retries edits). Reuse request_id on uncertain responses.',{'project_id':STR,'discard_changes':{'type':'boolean'},'request_id':{'type':'string','pattern':'^[a-f0-9]{32}$'}},['project_id','discard_changes'],False),
    tool('unity_stop','Stop only the managed Unity Editor for this project. Save scene changes first.',{'project_id':STR},['project_id'],False),
    tool('unity_tools','List operation names. Use query to search names and descriptions, name for one exact input schema, or full=true for the complete catalog.',
         {'project_id':STR,'query':STR,'name':STR,'full':{'type':'boolean'}},['project_id']),
    tool('unity_call','Invoke a tool discovered via unity_tools. Download captured view PNGs via download_project_file; never auto-retry edits.',{'project_id':STR,'name':STR,'arguments':{'type':'object'}},['project_id','name'],False),
]

def vroid_state_result(result, operation):
    if operation not in ('state','status') or result.get('isError'):return result
    for item in result.get('content',[]):
        if item.get('type')!='text':continue
        try:value=json.loads(item.get('text',''))
        except (TypeError,ValueError):continue
        if not isinstance(value,dict):continue
        if operation=='state' and type(value.get('ready'))is bool and type(value.get('in_edit'))is bool:
            value['editor_connected']=True
            value['model_ready']=value.pop('ready')
            if value.get('updating'):
                value['phase']='updating_model'
                value['next_action']='Wait for the current model update; do not repeat its mutation.'
            elif not value['in_edit']:
                value['phase']='awaiting_model'
                value['next_action']='The editor is running. No character is open. Call create(gender=female|male) or open(path) next. Do not wait for model_ready before creating/opening a character.'
            elif value['model_ready']:
                value['phase']='editing'
                value['next_action']='The character is ready for editing, camera operations, previews and saving.'
            else:
                value['phase']='loading_model'
                value['next_action']='A character is opening. Check status/state after a short delay; do not repeat open/create.'
        elif operation=='status':
            value['editor_connected']=True
            value['next_action']='This is the command queue, not model readiness. Use state to decide whether to create/open a character. An empty queue does not mean the editor is still starting.'
        else:continue
        item['text']=json.dumps(value,ensure_ascii=False)
    return result

def source_file_allowed(relative):
    path=pathlib.PurePosixPath(relative)
    deny={'.git','.godot','.svn','node_modules','__pycache__','.ssh','.codex','.claude','.agent_bridge','saves'}
    names={'credentials.json','config.json','settings.json','secrets.json','id_rsa','id_ed25519'}
    suffixes={'.exe','.dll','.bat','.cmd','.ps1','.sh','.vbs','.com','.scr','.lnk','.pem','.key','.pfx','.p12'}
    return bool(relative) and not path.is_absolute() and '\\' not in relative and ':' not in relative and not any(p in ('','..','.') or p.lower() in deny or p.lower() in names or p.lower().startswith('.env') for p in path.parts) and path.suffix.lower() not in suffixes

def file_digest(file):
    h=hashlib.sha256()
    with file.open('rb') as stream:
        for data in iter(lambda:stream.read(1024*1024),b''):h.update(data)
    return h.hexdigest()

class NoCredentialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Endpoint pinning must also apply after the first request. Never forward
        # the Bridge credential to a Location supplied by another endpoint.
        return None


NAMESPACES = {
    'comfyui': ('local-gpu', TOOLS, 'Approved ComfyUI workflows and shared native project, Git, file, archive, job and session_workspace tools. Native dev stays on the VPS: commit/push, then project_git pull. Pass project_id from local_projects or session_workspace to share a workspace across engines.'),
    'godot': ('godot-local', GODOT_TOOLS, 'Godot scene capture and synchronized project scripts. Use local-gpu for local_projects, session_workspace, project_git, file transfers and wait_native_job.'),
    'blender': ('blender-local', BLENDER_TOOLS, 'Managed Blender operations and task control. Use local-gpu for local_projects, session_workspace, project_git, file transfers and wait_native_job.'),
    'vroid': ('vroid-local', VROID_TOOLS, 'Managed VRoid Studio character editing and VRM export. Call vroid_tools for allowed operations; use local-gpu for project files, Git and session_workspace.'),
    'unity': ('unity-local', UNITY_TOOLS, 'Managed Unity Editor lifecycle and Pipeline tools. Call unity_tools then unity_call; use local-gpu for project files, Git and session_workspace.'),
    'tripo': ('tripo-local', TRIPO_TOOLS, 'Tripo Studio 3D workflows via the GPU computer. Call tripo_tools then tripo_call; use tripo_upload and tripo_download for file handles.'),
}

class Client:
    def __init__(self, config_path):
        config = json.loads(pathlib.Path(config_path).read_text(encoding='utf-8'))
        parsed = urllib.parse.urlsplit(config['url'])
        try: host = ipaddress.ip_address(parsed.hostname)
        except ValueError: raise ValueError('Bridge endpoint must use a literal Tailscale IP.') from None
        tailnet.address(str(host))
        if parsed.scheme != 'http' or '@' in parsed.netloc or parsed.query or parsed.fragment or parsed.path not in ('','/') or parsed.port == 0:
            raise ValueError('Use an HTTP endpoint on the Tailscale interface without credentials or a path.')
        if not isinstance(config.get('token'), str) or len(config['token']) < 32: raise ValueError('Invalid bridge credential.')
        self.workspace_session = uuid.uuid4().hex
        self.workspace_id = None
        self.base = config['url'].rstrip('/'); self.token = config['token']
        self.require_private_metadata = sys.platform == 'linux' or config.get('require_private_tailnet_metadata', False)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), tailnet.Handler(), NoCredentialRedirect())
    def privacy_check(self):
        if not self.require_private_metadata: return
        if sys.platform == 'linux' and (os.geteuid() == 0 or set(os.getgroups()) - {os.getgid()}):
            raise ValueError('Use a dedicated unprivileged Linux account with no supplementary groups.')
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            probe.connect('/run/tailscale/tailscaled.sock')
        except PermissionError: return
        except OSError:
            raise ValueError('Network privacy could not be verified. Check the local Tailscale service and the root privacy setup.') from None
        else:
            raise ValueError('Privacy prerequisite is not satisfied: this VPS account can query public Tailscale endpoints. Run the supplied root privacy setup before enabling GPU access.')
        finally: probe.close()
    def request(self, route, body=None, stream=False, timeout=None):
        self.privacy_check()
        request = urllib.request.Request(self.base+route, data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization': 'Bearer '+self.token, 'Content-Type': 'application/json'})
        try:
            response = self.opener.open(request, timeout=timeout if timeout is not None else 620 if route.startswith('/v1/tripo/') else 300 if route=='/v1/vroid/call' else 90 if stream or body is not None else 20)
            if stream: return response
            with response: return json.load(response)
        except urllib.error.HTTPError as error:
            if 300 <= error.code < 400:
                error.close(); raise ValueError('Bridge redirects are not allowed; check the configured endpoint.') from None
            if error.code == 403:
                error.close(); raise ValueError('Bridge access denied. Check the configured token and allowed Tailscale peer.') from None
            try: detail = json.loads(error.read(8192)).get('error', 'Bridge request failed.')
            except (ValueError, AttributeError): detail = 'Bridge request failed.'
            finally: error.close()
            raise ValueError(str(detail)[:2000]) from None
        except (urllib.error.URLError, TimeoutError):
            raise ValueError('The local GPU computer is unreachable. Check that this computer, Tailscale and Local GPU Bridge are running; keep the same request_id when retrying a submission.') from None
    def tripo_catalog(self):
        response = self.request('/v1/tripo/tools')
        listed = [t for t in response.get('tools', [])
                  if isinstance(t, dict) and str(t.get('name', '')).startswith('tripo_') and t['name'] not in TRIPO_STATIC_NAMES]
        listed.sort(key=lambda t: t['name'])
        result = {'tools': listed}
        if isinstance(response.get('paths'), str):
            result['paths'] = response['paths']
        return result
    def tripo_tools(self):
        try: listed = Client.tripo_catalog(self)['tools']
        except ValueError: listed = []
        return TRIPO_FILE_TOOLS + listed
    def wait_native_job(self,args):
        ident=args.get('job_id');seconds=args.get('max_wait_seconds',15)
        if not isinstance(ident,str) or not re.fullmatch('[a-f0-9]{32}',ident):raise ValueError('Invalid job id.')
        if type(seconds)is not int or not 1<=seconds<=25 or set(args)-{'job_id','max_wait_seconds'}:raise ValueError('max_wait_seconds must be 1 to 25.')
        start=time.monotonic();deadline=start+seconds;value=None
        while time.monotonic()<deadline:
            try:value=self.request('/v1/native/jobs/'+ident,timeout=max(.05,min(20,deadline-time.monotonic())))
            except ValueError:
                if value is not None and time.monotonic()>=deadline:break
                raise
            if value.get('status') not in ('queued','running'):break
            remaining=deadline-time.monotonic()
            if remaining>0:time.sleep(min(3,remaining))
        waiting=value is not None and value.get('status') in ('queued','running')
        return {'job':value,'waiting':waiting,'waited_seconds':round(time.monotonic()-start,1),'next_action':('Call wait_native_job again with this same job_id. Do not start background sleep timers or resubmit the render.' if waiting else 'Inspect the job status, result and artifacts. No background wait timer is needed.')}
    def tripo_upload(self, args):
        file = pathlib.Path(args['path'])
        if not file.is_absolute() or not file.is_file() or file.stat().st_size > 40*1024**2: raise ValueError('Upload an absolute existing file of at most 40 MB.')
        name = re.sub(r'[^A-Za-z0-9._-]', '_', file.name).lstrip('.')[-100:] or 'input' + file.suffix.lower()
        return self.request('/v1/tripo/upload', {'filename': name, 'content_base64': base64.b64encode(file.read_bytes()).decode()})
    def tripo_download(self, args):
        handle = args['path']
        if not re.fullmatch(r'tripo:(archive|assets|inputs)/[^\x00-\x1f]{1,512}', handle): raise ValueError('Use a tripo:archive/... or tripo:assets/... path.')
        folder = pathlib.Path(args['destination_dir'])
        if not folder.is_absolute(): raise ValueError('destination_dir must be absolute.')
        folder.mkdir(parents=True, exist_ok=True)
        name = re.sub(r'[^A-Za-z0-9._+-]', '_', receiver_filename(pathlib.PurePosixPath(handle.split('/', 1)[1]).name)).lstrip('.')[:150] or 'tripo.bin'
        partial = folder/('.'+uuid.uuid4().hex+'.part'); digest = hashlib.sha256(); size = 0
        try:
            with self.request('/v1/tripo/file?'+urllib.parse.urlencode({'path': handle}), stream=True) as response, partial.open('xb') as output:
                expected = int(response.headers.get('Content-Length', '-1'))
                if not 0 <= expected <= 2*1024**3: raise ValueError('Invalid Tripo file size.')
                while data := response.read(1024*1024):
                    size += len(data)
                    if size > expected: raise ValueError('File exceeded announced size.')
                    output.write(data); digest.update(data)
                if size != expected: raise ValueError('File transfer was truncated.')
            for attempt in range(10000):
                target = folder/(name if attempt == 0 else str(attempt)+'-'+name)
                try: os.link(partial, target); break
                except FileExistsError: continue
            else: raise ValueError('No unused output filename is available.')
            return download_receipt(target, size, digest.hexdigest())
        finally: partial.unlink(missing_ok=True)
    def catalog(self, args, source, field='tools', key='name'):
        query = args.get('query', '').strip()
        name = args.get('name')
        full = args.get('full', False)
        if sum((bool(query), name is not None, full)) > 1:
            raise ValueError('Choose one of query, name, or full.')
        if name is not None and not name.strip():
            raise ValueError('Specify an exact operation name.')
        catalog = source()
        if full:
            return catalog
        entries = catalog[field]
        if name is not None:
            matches = [entry for entry in entries if entry[key] == name]
        else:
            terms = query.casefold().split()
            matches = []
            for entry in entries:
                searchable = ' '.join(str(entry.get(k, '')) for k in ('id','name','description')).casefold()
                if all(term in searchable for term in terms):
                    matches.append(entry[key] if field == 'tools' else
                                   {k:entry[k] for k in ('id','name','available') if k in entry})
        return {**catalog, field: matches}

    def unity_catalog(self, args):
        return self.catalog(args, lambda: self.request('/v1/unity/tools', {'project_id': args['project_id']}))

    def call(self, name, args):
        if name=='session_workspace' and args.get('new') is True:
            return self.request('/v1/native/workspace',{'session_id':uuid.uuid4().hex})
        if name=='session_workspace' or (name in STANDALONE_TOOLS and 'project_id' not in args):
            if self.workspace_id is None:
                self.workspace_id = self.request('/v1/native/workspace',{'session_id':self.workspace_session})['project_id']
            if name=='session_workspace':return {'project_id':self.workspace_id}
            args={**args,'project_id':self.workspace_id}
        if name in ('blender_stop','vroid_stop'):
            return self.request('/v1/native/stop-editor',{'engine':name.split('_')[0],**args})
        if name=='unity_editor_state':return self.request('/v1/unity/editor-state',args)
        if name=='unity_recover':
            body=dict(args);body.setdefault('request_id',uuid.uuid4().hex)
            try:return self.request('/v1/unity/recover',body)
            except ValueError as e:raise ValueError(str(e)+' request_id='+body['request_id']) from None
        if name=='unity_tools':return self.unity_catalog(args)
        if name in ('unity_start','unity_stop','unity_call'):
            return self.request('/v1/unity/'+name[6:],args)
        if name=='tripo_tools':return self.catalog(args, self.tripo_catalog)
        if name=='tripo_call':
            target = args['name']
            if not isinstance(target, str) or not target.startswith('tripo_') or target in TRIPO_STATIC_NAMES:
                raise ValueError('This Tripo tool is not exposed.')
            return self.request('/v1/tripo/call', {'name': target, 'arguments': args.get('arguments') or {}})
        if name=='tripo_upload':return self.tripo_upload(args)
        if name=='tripo_download':return self.tripo_download(args)
        if name=='vroid_tools':return self.request('/v1/vroid/tools')
        if name=='vroid_operation':return vroid_state_result(self.request('/v1/vroid/call',args),args['operation'])
        if name=='blender_tasks':return self.request('/v1/native/blender-tasks',args)
        if name=='cancel_blender_task':
            if not re.fullmatch('[a-f0-9]{32}',args['job_id']):raise ValueError('Invalid job id.')
            return self.request('/v1/native/blender-cancel',{'ident':args['job_id']})
        if name=='local_projects':return self.request('/v1/native/projects')
        if name=='local_status':return self.request('/v1/native/status')
        if name=='project_files':return self.request('/v1/native/files',args)
        if name=='read_project_file':return self.request('/v1/native/read',args)
        if name=='extract_project_archive':
            body=dict(args);body.setdefault('request_id',uuid.uuid4().hex)
            try:return self.request('/v1/native/extract',body)
            except ValueError as e:raise ValueError(str(e)+' request_id='+body['request_id']) from None
        if name=='download_project_file':return self.download_project(args)
        if name=='project_git_branches':return self.request('/v1/native/git-branches',args)
        if name=='project_git_switch':return self.request('/v1/native/git-switch',args,timeout=930)
        if name=='project_git':
            body=dict(args)
            if body.get('operation','status')!='status':body.setdefault('request_id',uuid.uuid4().hex)
            try:return self.request('/v1/native/git',body)
            except ValueError as e:raise ValueError(str(e)+(' request_id='+body['request_id'] if 'request_id' in body else '')) from None
        if name=='native_job_status':
            if not re.fullmatch('[a-f0-9]{32}',args['job_id']):raise ValueError('Invalid job id.')
            return self.request('/v1/native/jobs/'+args['job_id'])
        if name=='wait_native_job':return self.wait_native_job(args)
        if name in ('capture_scene','run_project_script','blender_operation'):
            body={'project_id':args['project_id'],'engine':'blender' if name=='blender_operation' else 'godot','operation':('capture' if name=='capture_scene' else 'script') if name!='blender_operation' else args['operation'],
                  'arguments':{k:v for k,v in args.items() if k in ('scene','width','height','wait_seconds','renderer','user_args')} if name=='capture_scene' else {k:v for k,v in args.items() if k in ('script','user_args','timeout_seconds','output_paths','project_subdir','headless')} if name=='run_project_script' else args.get('arguments',{}),'request_id':args.get('request_id') or uuid.uuid4().hex}
            try:return self.request('/v1/native/jobs',body)
            except ValueError as e:raise ValueError(str(e)+' request_id='+body['request_id']) from None
        if name == 'gpu_status': return self.request('/v1/status')
        if name == 'list_workflows':
            return self.catalog(args, lambda: self.request('/v1/workflows'), 'workflows', 'id')
        if name == 'list_jobs':
            offset, limit = args.get('offset', 0), args.get('limit', 100 if args.get('full') else 10)
            if not 0 <= offset <= 99 or not 1 <= limit <= 100:
                raise ValueError('Invalid job range.')
            jobs = self.request('/v1/jobs')['jobs']
            page = jobs[offset:offset+limit]
            if not args.get('full'):
                page = [{k:j[k] for k in ('id','workflow_id','status') if k in j} for j in page]
            return {'jobs':page, 'total':len(jobs)}
        if name == 'run_workflow':
            args = dict(args); args.setdefault('parameters', {}); args.setdefault('request_id', uuid.uuid4().hex)
            try: return self.request('/v1/jobs', args)
            except ValueError as error: raise ValueError(str(error) + ' request_id=' + str(args['request_id'])) from None
        ident = args.get('job_id', '')
        if name in ('job_status','cancel_pending_job','fetch_artifact','fetch_native_artifact') and not re.fullmatch('[a-f0-9]{32}',ident): raise ValueError('Invalid job id.')
        if name == 'job_status': return self.request('/v1/jobs/'+ident)
        if name == 'cancel_pending_job': return self.request('/v1/jobs/'+ident+'/cancel', {})
        if name == 'upload_input':
            file = pathlib.Path(args['path'])
            if not file.is_absolute() or not file.is_file() or file.stat().st_size > 32*1024**2: raise ValueError('Input must be an absolute existing file of at most 32 MB.')
            # Unicode filenames are normalized to a portable name; bytes are unchanged.
            suffix = file.suffix.lower(); filename = 'input-' + uuid.uuid4().hex + suffix
            return self.request('/v1/assets', {'filename': filename, 'content_base64': base64.b64encode(file.read_bytes()).decode()})
        if name in ('fetch_artifact','fetch_native_artifact'):
            prefix='/v1/native' if name=='fetch_native_artifact' else '/v1'
            index = args['index']
            if type(index) is not int or index < 0: raise ValueError('Invalid artifact index.')
            job = self.request(prefix+'/jobs/'+ident)
            artifact = next((a for a in job['artifacts'] if a['index'] == index), None)
            ready = job['status']=='succeeded' or name=='fetch_native_artifact' and job['status']=='failed' and job.get('result',{}).get('partial_success') is True
            if not ready or not artifact: raise ValueError('Artifact is not ready.')
            folder = pathlib.Path(args.get('destination_dir') or str(pathlib.Path.cwd()/'local-gpu-outputs'))
            if not folder.is_absolute(): raise ValueError('destination_dir must be absolute.')
            folder.mkdir(parents=True, exist_ok=True)
            safe_name = re.sub(r'[^A-Za-z0-9._+-]', '_', receiver_filename(artifact['filename']))[:150].lstrip('.') or 'output.bin'
            target = folder/(ident[:8]+'-'+str(index)+'-'+safe_name)
            partial = folder/('.'+uuid.uuid4().hex+'.part'); digest = hashlib.sha256(); size = 0
            try:
                with self.request(prefix+'/artifacts/'+ident+'/'+str(index), stream=True) as response, partial.open('xb') as output:
                    expected = int(response.headers.get('Content-Length', '-1'))
                    if expected < 0 or expected > 2*1024**3: raise ValueError('Invalid artifact size.')
                    while True:
                        chunk = response.read(1024*1024)
                        if not chunk: break
                        size += len(chunk)
                        if size > expected: raise ValueError('Artifact exceeded the announced size.')
                        output.write(chunk); digest.update(chunk)
                    if size != expected: raise ValueError('Artifact was truncated.')
                    output.flush(); os.fsync(output.fileno())
                # An exclusive hard link never overwrites a pre-existing output.
                attempt = 0
                while True:
                    candidate = target if attempt == 0 else target.with_name(target.stem+'-'+str(attempt)+target.suffix)
                    try: os.link(partial,candidate); target=candidate; break
                    except FileExistsError: attempt += 1
                return download_receipt(target, size, digest.hexdigest())
            finally: partial.unlink(missing_ok=True)
        raise ValueError('Unknown tool: '+name)

    def download_project(self,args):
        relative=args['path']
        if not source_file_allowed(relative):raise ValueError('This project file is not exposed.')
        folder=pathlib.Path(args.get('destination_dir') or str(pathlib.Path.cwd()/'local-project-files'))
        if not folder.is_absolute():raise ValueError('destination_dir must be absolute.')
        folder.mkdir(parents=True,exist_ok=True)
        name=re.sub('[^A-Za-z0-9._+-]','_',receiver_filename(pathlib.PurePosixPath(relative).name)).lstrip('.')[:150] or 'file.bin'
        partial=folder/('.'+uuid.uuid4().hex+'.part');digest=hashlib.sha256();size=0
        route='/v1/native/project-file?'+urllib.parse.urlencode({'project_id':args['project_id'],'path':relative})
        try:
            with self.request(route,stream=True) as response,partial.open('xb') as output:
                expected=int(response.headers.get('Content-Length','-1'))
                if not 0<=expected<=2*1024**3:raise ValueError('Invalid project file size.')
                while data:=response.read(1024*1024):
                    size+=len(data)
                    if size>expected:raise ValueError('File exceeded announced size.')
                    output.write(data);digest.update(data)
                if size!=expected:raise ValueError('File transfer was truncated.')
            for attempt in range(10000):
                target=folder/(name if attempt==0 else str(attempt)+'-'+name)
                try:os.link(partial,target);break
                except FileExistsError:continue
            else:raise ValueError('No unused output filename is available.')
            return download_receipt(target, size, digest.hexdigest())
        finally:partial.unlink(missing_ok=True)

def check_args(definition, args):
    if not isinstance(args, dict): raise ValueError('Tool arguments must be an object.')
    fields = definition['inputSchema']['properties']
    if set(args)-set(fields): raise ValueError('Unexpected tool arguments.')
    if any(key not in args for key in definition['inputSchema']['required']): raise ValueError('Required tool argument is missing.')
    for key,value in args.items():
        kind = fields[key]['type']
        if kind == 'string' and not isinstance(value,str) or kind == 'integer' and type(value) is not int or kind == 'object' and not isinstance(value,dict): raise ValueError('Wrong type for '+key)
        if kind=='boolean' and type(value)is not bool or kind=='array' and not isinstance(value,list) or kind=='number' and type(value)not in (int,float):raise ValueError('Wrong type for '+key)
        if 'enum' in fields[key] and value not in fields[key]['enum']:raise ValueError('Invalid option for '+key)

def serve(client,tools=None,namespace=None):
    if namespace is None:
        if tools is None or tools is TOOLS: namespace='comfyui'
        elif tools is GODOT_TOOLS: namespace='godot'
        elif tools is BLENDER_TOOLS: namespace='blender'
        elif tools is VROID_TOOLS: namespace='vroid'
        elif tools is UNITY_TOOLS: namespace='unity'
        elif tools is TRIPO_TOOLS or callable(tools): namespace='tripo'
        else: namespace='comfyui'
    server_name, default_tools, instructions = NAMESPACES[namespace]
    tools = default_tools if tools is None else tools
    compat_tools = NATIVE_COMMON if namespace in ('godot','blender','vroid','unity') else ()
    import threading
    writes = threading.Lock()
    available = threading.Condition()
    running = set()

    def reply(message):
        with writes:
            print(json.dumps(message,ensure_ascii=False,separators=(',',':')),flush=True)

    def handle(raw):
        request = None
        try:
            if len(raw) > 1024*1024: raise ValueError('MCP message is too large.')
            request = json.loads(raw)
            if not isinstance(request, dict): raise ValueError('Expected a JSON-RPC object.')
            ident = request.get('id'); method = request.get('method'); params = request.get('params') or {}
            if 'id' not in request: return
            if method == 'initialize':
                version = params.get('protocolVersion')
                if version not in ('2024-11-05','2025-03-26','2025-06-18'): version='2025-03-26'
                result = {'protocolVersion':version,'capabilities':{'tools':{}},'serverInfo':{'name':server_name,'version':'1.12.0'},
                          'instructions':instructions}
            elif method == 'ping': result = {}
            elif method == 'tools/list': result = {'tools': tools() if callable(tools) else tools}
            elif method == 'tools/call':
                name = params.get('name')
                # Keep direct tripo_* calls working for sessions that cached older tool lists.
                passthrough = (namespace == 'tripo' or callable(tools)) and isinstance(name, str) and name.startswith('tripo_') and name not in TRIPO_STATIC_NAMES
                exposed = TRIPO_TOOLS if callable(tools) else tools
                definition = None if passthrough else next((t for t in exposed if t['name'] == name), None)
                if not passthrough and not definition and compat_tools:
                    definition = next((t for t in compat_tools if t['name'] == name), None)
                if not passthrough and not definition: raise ValueError('Unknown tool.')
                try:
                    args = params.get('arguments') or {}
                    if passthrough:
                        if not isinstance(args, dict): raise ValueError('Tool arguments must be an object.')
                        result = client.request('/v1/tripo/call', {'name': name, 'arguments': args})
                    else:
                        check_args(definition,args)
                        value = client.call(definition['name'],args)
                        result = value if definition['name'] in ('vroid_operation','tripo_call') else {'content':[{'type':'text','text':json.dumps(value,ensure_ascii=False,separators=(',',':'))}], 'isError':False}
                except Exception as error:
                    detail = str(error)[:1200] if isinstance(error, ValueError) else 'Tool failed. Check the local service before retrying.'
                    result = {'content':[{'type':'text','text':detail}], 'isError':True}
            else:
                reply({'jsonrpc':'2.0','id':ident,'error':{'code':-32601,'message':'Method not found'}}); return
            reply({'jsonrpc':'2.0','id':ident,'result':result})
        except Exception:
            ident = request.get('id') if isinstance(request,dict) else None
            reply({'jsonrpc':'2.0','id':ident,'error':{'code':-32600,'message':'Invalid request'}})

    def worker(raw):
        try:
            handle(raw)
        finally:
            with available:
                running.discard(threading.current_thread())
                available.notify_all()

    for raw in sys.stdin.buffer:
        with available:
            available.wait_for(lambda:len(running)<32)
            thread = threading.Thread(target=worker,args=(raw,),name='mcp-request')
            running.add(thread)
            thread.start()
    with available:
        available.wait_for(lambda:not running)


def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config',default=str(user_home()/'.config/local-gpu-bridge/client.json'));parser.add_argument('--self-test',action='store_true');parser.add_argument('--namespace',choices=list(NAMESPACES),default='comfyui');args=parser.parse_args()
    try:
        client=Client(args.config)
        if args.self_test:
            print(json.dumps({'status':client.call('gpu_status',{}),'catalog':client.call('list_workflows',{})},ensure_ascii=False));return
        serve(client,namespace=args.namespace)
    except Exception as error:
        print('Local GPU plugin: '+str(error)[:500],file=sys.stderr);sys.exit(1)

if __name__=='__main__': main()
