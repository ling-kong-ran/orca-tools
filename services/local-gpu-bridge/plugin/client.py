"""MCP stdio client, runs on the VPS. Never logs the bridge credential."""
import argparse, base64, hashlib, ipaddress, json, os, pathlib, re, socket, sys, time, urllib.error, urllib.parse, urllib.request, uuid, concurrent.futures
from datetime import datetime, timezone, timedelta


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
        description += ' Omit project_id to use this MCP session’s private workspace.'
    return {'name': name, 'description': description, 'inputSchema': schema(properties, required),
            'annotations': {'readOnlyHint': readonly, 'destructiveHint': False, 'openWorldHint': False}}

STR = {'type': 'string'}
TOOLS = [
    tool('gpu_status', 'Check worker availability and queue counts. Does not return IP addresses, hostnames, hardware models, memory sizes or software versions.'),
    tool('list_workflows', 'List saved local ComfyUI workflows and imported workflows, availability, required asset parameters, and editable parameter types and bounds. Saved workflows are discovered automatically.'),
    tool('run_workflow', 'Queue one approved local ComfyUI workflow. Returns a job id immediately. Only exposed parameters can change. Reuse request_id to recover an uncertain submission without duplicating it.',
         {'workflow_id': STR, 'project_id':STR, 'parameters': {'type': 'object'}, 'request_id': {'type': 'string', 'pattern': '^[a-f0-9]{32}$'}}, ['workflow_id'], False),
    tool('list_jobs', 'List the last 100 jobs created through this bridge.'),
    tool('job_status', 'Refresh a bridge job and list the artifacts produced by that job.', {'job_id': STR}, ['job_id']),
    tool('cancel_pending_job', 'Cancel only this bridge job if it is still queued. Running jobs are not interrupted.', {'job_id': STR}, ['job_id'], False),
    tool('upload_input', 'Copy an image, audio, video or 3D asset from an absolute VPS path to the ComfyUI input folder, up to 32 MB. Returns a reference for exposed image/input parameters.', {'path': STR}, ['path'], False),
    tool('fetch_artifact', 'Download one completed job artifact onto the VPS using an exclusive filename. Returns the absolute saved path and SHA-256.',
         {'job_id': STR, 'index': {'type': 'integer', 'minimum': 0}, 'destination_dir': STR}, ['job_id','index'], False)
]

GIT_BRANCH_TOOLS = [
    tool('project_git_branches', 'List branches on the configured remote for an approved GPU render project.',
         {'project_id': STR}, ['project_id']),
    tool('project_git_switch', 'Switch an approved GPU render project to a branch on its configured remote. Close its editor first. Local changes and conflicting files block the switch.',
         {'project_id': STR, 'branch': STR}, ['project_id','branch'], False),
]
TOOLS += GIT_BRANCH_TOOLS

NATIVE_COMMON = [
    tool('local_projects','List approved local rendering projects. Names, Git settings and ids only; no local absolute paths.'),
    tool('local_status','Check native editor availability and network-isolation readiness. No hardware or public network information.'),
    tool('project_files','List approved project files, excluding secrets, executables, caches and Git metadata.',{'project_id':STR,'prefix':STR,'offset':{'type':'integer'},'limit':{'type':'integer'}},['project_id']),
    tool('read_project_file','Read one small project text file. Local addresses and absolute paths are redacted.',{'project_id':STR,'path':STR},['project_id','path']),
    tool('download_project_file','Download one approved local project file, such as a generated GLB, blend scene or screenshot, onto the VPS. Does not expose arbitrary local files.',{'project_id':STR,'path':STR,'destination_dir':STR},['project_id','path']),
    tool('extract_project_archive','Extract an archive already downloaded to an approved GPU project into a NEW project-relative directory. Supports zip, tar, tar.gz, tgz, tar.bz2, tar.xz, tar.zst (Python 3.14+). Never overwrites or deletes the source. Rejects links, protected paths and executable files; limits 100000 entries/32 GiB. Returns a native job id immediately: poll native_job_status or wait_native_job. strip_components=1 removes a containing top-level folder. Optional expected_sha256 verifies the archive first. Reuse request_id after uncertain submissions.',{'project_id':STR,'archive_path':STR,'destination':STR,'strip_components':{'type':'integer','minimum':0,'maximum':8},'expected_sha256':{'type':'string','pattern':'^[a-fA-F0-9]{64}$'},'request_id':{'type':'string','pattern':'^[a-f0-9]{32}$'}},['project_id','archive_path','destination'],False),
    tool('project_git','Git is the only project sync path. status reads branch/head/change counts. fetch updates the configured remote branch. pull fetches then resets the local render mirror to that branch, discarding local tracked edits without backup. Commit and push development changes on the VPS before rendering; local tracked edits may be discarded. pull/fetch return a native task id. No shell, arbitrary Git args, remote URL changes, commit or push are exposed.',{'project_id':STR,'operation':{'type':'string','enum':['status','fetch','pull']},'request_id':STR},['project_id'],False),
    tool('native_job_status','Check a native render task once and list artifacts. To wait, use wait_native_job with the same job_id; do not create background sleep timers.',{'job_id':STR},['job_id']),
    tool('wait_native_job','Wait for an existing native task for up to 25 seconds (default 15), then return its latest status. If waiting=true, call this tool again with the SAME job_id. Never create Bash sleep commands, background wait timers or duplicate submissions to wait for rendering. This tool does not stop or restart any render.',{'job_id':STR,'max_wait_seconds':{'type':'integer','minimum':1,'maximum':25}},['job_id']),
    tool('fetch_native_artifact','Download a registered native render artifact to an exclusive file on the VPS and verify SHA-256. Failed batches with result.partial_success=true retain successful artifacts; download these and retry only result.failed_screenshots.',{'job_id':STR,'index':{'type':'integer'},'destination_dir':STR},['job_id','index'],False)
]
GODOT_TOOLS = NATIVE_COMMON + [
    tool('run_project_script','Execute a synchronized project GDScript, including tools/shots.gd screenshot galleries. Project script access and native network isolation are required. user_args follow --; use project_subdir=client for a client-rooted script. output_paths selects generated project artifacts to collect (default docs/shots). Gallery Godot/Go/server process calls are brokered; no generic shell is exposed.', {'project_id':STR,'script':STR,'user_args':{'type':'array','items':STR},'timeout_seconds':{'type':'integer'},'output_paths':{'type':'array','items':STR},'project_subdir':STR,'headless':{'type':'boolean'},'request_id':STR},['project_id','script'],False),
    tool('capture_scene','Run an existing scene from the approved local Godot project using its GPU, then capture a PNG. Supports scene-specific user_args such as --outfits and --view; these follow the Godot -- separator. Use run_project_script for project screenshot galleries or custom GDScript. Project scripts run locally; only synchronize trusted project code. Requires native network isolation.',
         {'project_id':STR,'scene':STR,'width':{'type':'integer'},'height':{'type':'integer'},'wait_seconds':{'type':'number'},'user_args':{'type':'array','items':STR},'renderer':{'type':'string','enum':['forward_plus','mobile','gl_compatibility']},'request_id':STR},['project_id'],False)
]
BLENDER_TOOLS = NATIVE_COMMON + [
    tool('blender_operation','Control the dedicated local Blender instance using typed operations or Python. execute_code {code,parameters?} executes Python with bpy, project_root, parameters; returns filtered result JSON (set result=...), bounded messages and diagnostics; output_paths registers project-relative generated files as downloadable artifacts; run_script {path,user_args?,parameters?} runs a synchronized project .py file. Script access must be enabled. No generic shell tool. Arguments: scene_info {} returns objects and capabilities.vrm_import/vrm_export; open/save {path relative to project, replace? for save}; import_asset {path, including .vrm with the installed VRM extension}; export_asset {path .glb, .obj or .vrm,replace?}; create_primitive {kind:cube|sphere|plane|cylinder|cone|torus|monkey,name?,location?,rotation?,scale?}; set_transform {name,location?,rotation?,scale?}; set_material {name,color:[r,g,b,a],roughness?,metallic?}; set_camera {location,target?,lens?}; delete_object {name}; render {engine:cycles|eevee,width?,height?,samples?}. Vectors have three numbers; rotations are radians. viewport_capture {width?,height?} captures only the 3D viewport. batch {steps:[{operation,arguments}],continue_on_error?,timeout_seconds?} runs up to 32 sequential steps, preserves successful artifacts and reports progress. Nested batches are not supported. Returns a task id. Requires native network isolation.',
         {'project_id':STR,'operation':{'type':'string','enum':['scene_info','open','save','import_asset','export_asset','create_primitive','set_transform','set_material','set_camera','delete_object','render','execute_code','run_script','viewport_capture','batch']},'arguments':{'type':'object'},'request_id':STR},['project_id','operation'],False)
]

BLENDER_TOOLS += [
    tool('blender_tasks','List the latest Blender jobs, progress and filtered results. Optionally filter by project.',{'project_id':STR}),
    tool('cancel_blender_task','Cancel a queued Blender task, or stop the managed Blender process for a running task. Running cancellation discards unsaved scene changes. Save first when possible. Does not stop Unity, Godot or VRoid.',{'job_id':STR},['job_id'],False)
]

VROID_TOOLS = NATIVE_COMMON[:5] + [t for t in NATIVE_COMMON if t['name'] in ('project_git','extract_project_archive','native_job_status','wait_native_job')] + [
    tool('vroid_tools','List supported VRoid operations and their argument fields. VRoid Studio uses a managed local editor; Toolkit export_vrm supports VRM 1.0 and 0.x after installing the Studio export extension.'),
    tool('vroid_operation','Control local VRoid Studio: create/open characters, face/body/hair/outfit presets, sliders and colors, camera, preview-only screenshots, save .vroid, and export_vrm. export_vrm requires {path: project-relative .vrm, title, author, format:1.0|0.0 (default 1.0), replace?:boolean}; it exports the current character without a dialog and returns to editing. Metadata has restrictive license defaults and no saved local contact details. Fetch with download_project_file, or use Blender import_asset. First read vroid_tools for the current server operation allowlist; use help for details. If an older session rejects export_vrm, call operation=save with exactly the same .vrm path/title/author/format/replace arguments; this is the same exporter, with no session restart. state reports editor_connected, model_ready and phase: awaiting_model means the editor is running WITHOUT an open character. Call create or open next; waiting cannot load a character. open/save paths are relative to an approved project. save requires path; replace=true allows overwrite. main_menu requires discard_changes=true after saving. screenshot/previews only mode=inline. Text metadata is filtered; images contain only the model preview. No shell, raw commands or whole-window screenshots. A timed-out edit may still be running: query status before repeating.',
         {'project_id':STR,'operation':STR,'arguments':{'type':'object'}},['project_id','operation'],False)
]

STOP_ARGS = {'project_id':STR,'discard_changes':{'type':'boolean'}}
BLENDER_TOOLS.append(tool('blender_stop','Stop this project editor after saving wanted changes.',STOP_ARGS,['project_id','discard_changes'],False))
VROID_TOOLS.append(tool('vroid_stop','Stop this project editor after saving wanted changes.',STOP_ARGS,['project_id','discard_changes'],False))

# tripo-local lists the GPU computer's Tripo Studio tools at run time; these two move files.
TRIPO_FILE_TOOLS = [
    tool('tripo_upload','Send a VPS file (concept PNG/JPG/WEBP, or a GLB/GLTF/OBJ/FBX/STL mesh, at most 40 MB) to the GPU computer for Tripo Studio. Returns a tripo:inputs/... path: pass it wherever a workflow step asks for a local image_path, front/left/back/right, reference_images or model_path.',
         {'path':STR},['path'],False),
    tool('tripo_download','Download a Tripo result file (a tripo:archive/... or tripo:assets/... path returned by tripo_get_workflow or tripo_get_model) into an absolute VPS folder; checks the size and returns its SHA-256.',
         {'path':STR,'destination_dir':STR},['path','destination_dir'],False),
]
TRIPO_FILE_NAMES = {t['name'] for t in TRIPO_FILE_TOOLS}

UNITY_TOOLS = NATIVE_COMMON + [
    tool('unity_start','Start the managed Unity Editor in automated mode (-automated), keeping graphics enabled. Pulls Git first if configured. Import may take time; use unity_editor_state and unity_tools afterwards. Already-open editors need unity_recover to change startup mode. No desktop screenshot fallback.',{'project_id':STR},['project_id'],False),
    tool('unity_editor_state','Read managed Unity automation mode and Pipeline health without waiting on the Editor main thread. Reports covered blocking dialogs with filtered text. Detection is Pipeline-only: older Editors, OS file pickers and third-party dialogs may be missed even when ready=true. No tokens, ports, hardware or local paths are returned.',{'project_id':STR},['project_id']),
    tool('unity_recover','Restart ONLY the approved managed Unity Editor in automated mode when blocked. Requires discard_changes=true: unsaved edits are lost; save wanted changes first. Does not restart GPU Bridge or Blender and never retries the interrupted edit. Returns immediately after launch; poll unity_editor_state then unity_tools. Do not repeatedly restart a compiling/importing Editor. Reuse request_id after an uncertain response within the same Bridge session; after a Bridge restart inspect state first.',{'project_id':STR,'discard_changes':{'type':'boolean'},'request_id':{'type':'string','pattern':'^[a-f0-9]{32}$'}},['project_id','discard_changes'],False),
    tool('unity_stop','Stop only the managed Unity Editor for this project. Save scene changes through an exposed Editor tool first.',{'project_id':STR},['project_id'],False),
    tool('unity_tools','List operation names. Use query to search names and descriptions, name for one exact input schema, or full=true for the complete catalog.',
         {'project_id':STR,'query':STR,'name':STR,'full':{'type':'boolean'}},['project_id']),
    tool('unity_call','Invoke a tool discovered with unity_tools. For game_view or scene_view, use the returned project_id and path with download_project_file to stream the PNG. No automatic retry of edits.',{'project_id':STR,'name':STR,'arguments':{'type':'object'}},['project_id','name'],False),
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


for namespace in (GODOT_TOOLS,BLENDER_TOOLS,VROID_TOOLS,UNITY_TOOLS):
    namespace.append(tool('session_workspace','Return this session workspace or allocate an independent workspace to run another task in parallel. Pass its project_id to any native tool.',{'new':{'type':'boolean'}},readonly=False))

class Client:
    def __init__(self, config_path):
        config = json.loads(pathlib.Path(config_path).read_text(encoding='utf-8'))
        parsed = urllib.parse.urlsplit(config['url'])
        try: host = ipaddress.ip_address(parsed.hostname)
        except ValueError: raise ValueError('Bridge endpoint must use a literal Tailscale IP.') from None
        private_networks = ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16')
        pinned_private = (config.get('private_network_peer') == str(host) and
                          any(host in ipaddress.ip_network(net) for net in private_networks))
        if parsed.scheme not in ('http', 'https') or (host not in ipaddress.ip_network('100.64.0.0/10') and not host.is_loopback and not pinned_private) or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/'):
            raise ValueError('Bridge endpoint must be a loopback/Tailscale URL without credentials or a path.')
        if not isinstance(config.get('token'), str) or len(config['token']) < 32: raise ValueError('Invalid bridge credential.')
        self.workspace_session = uuid.uuid4().hex
        self.workspace_id = None
        self.base = config['url'].rstrip('/'); self.token = config['token']
        self.require_private_metadata = config.get('require_private_tailnet_metadata', False)
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoCredentialRedirect())
    def privacy_check(self):
        if not self.require_private_metadata: return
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
    def tripo_tools(self):
        try: listed = self.request('/v1/tripo/tools').get('tools', [])
        except ValueError: listed = []
        return TRIPO_FILE_TOOLS + [t for t in listed if isinstance(t, dict) and str(t.get('name', '')).startswith('tripo_') and t['name'] not in TRIPO_FILE_NAMES]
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
    def unity_catalog(self, args):
        query = args.get('query', '').strip()
        name = args.get('name')
        full = args.get('full', False)
        if sum((bool(query), name is not None, full)) > 1:
            raise ValueError('Choose one of query, name, or full.')
        if name is not None and not name.strip():
            raise ValueError('Specify an exact operation name.')
        catalog = self.request('/v1/unity/tools', {'project_id': args['project_id']})
        if full:
            return catalog
        entries = catalog['tools']
        if name is not None:
            matches = [entry for entry in entries if entry['name'] == name]
        else:
            terms = query.casefold().split()
            matches = []
            for entry in entries:
                searchable = (entry['name'] + ' ' + entry.get('description', '')).casefold()
                if all(term in searchable for term in terms):
                    matches.append(entry['name'])
        return {**catalog, 'tools': matches}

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
        if name == 'list_workflows': return self.request('/v1/workflows')
        if name == 'list_jobs': return self.request('/v1/jobs')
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

def serve(client,tools=None):
    tools=TOOLS if tools is None else tools
    import threading
    writes = threading.Lock()
    available = threading.Condition()
    running = set()

    def reply(message):
        with writes:
            print(json.dumps(message,ensure_ascii=False),flush=True)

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
                result = {'protocolVersion':version,'capabilities':{'tools':{}},'serverInfo':{'name':'local-gpu','version':'1.11.0'},
                          'instructions':'Use only listed workflows/projects and exposed tools. Native development stays on the VPS: commit and push on the VPS, then use project_git pull or automatic Git update before rendering. Git is the only project synchronization method; local tracked edits are disposable and discarded without backup before reset. Project GDScript and Blender Python are available when allow_scripts is enabled. No generic shell is exposed. Run native rendering only after network isolation is ready. Scripts run with local user file access; do not query host identity or network metadata. Poll job status with reasonable delays. Do not interrupt unrelated local jobs.'}
            elif method == 'ping': result = {}
            elif method == 'tools/list': result = {'tools': tools() if callable(tools) else tools}
            elif method == 'tools/call':
                name = params.get('name')
                # Tripo Studio tools are validated by the GPU computer's plugin against its own schemas.
                passthrough = callable(tools) and isinstance(name, str) and name.startswith('tripo_') and name not in TRIPO_FILE_NAMES
                definition = None if passthrough else next((t for t in (TRIPO_FILE_TOOLS if callable(tools) else tools) if t['name'] == name), None)
                if not passthrough and not definition: raise ValueError('Unknown tool.')
                try:
                    args = params.get('arguments') or {}
                    if passthrough:
                        if not isinstance(args, dict): raise ValueError('Tool arguments must be an object.')
                        result = client.request('/v1/tripo/call', {'name': name, 'arguments': args})
                    else:
                        check_args(definition,args)
                        value = client.call(definition['name'],args)
                        result = value if definition['name']=='vroid_operation' else {'content':[{'type':'text','text':json.dumps(value,ensure_ascii=False)}], 'isError':False}
                except Exception as error:
                    result = {'content':[{'type':'text','text':str(error)[:2400]}], 'isError':True}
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
    parser=argparse.ArgumentParser();parser.add_argument('--config',default=str(user_home()/'.config/local-gpu-bridge/client.json'));parser.add_argument('--self-test',action='store_true');parser.add_argument('--namespace',choices=['comfyui','godot','blender','vroid','tripo','unity'],default='comfyui');args=parser.parse_args()
    try:
        client=Client(args.config)
        if args.self_test:
            print(json.dumps({'status':client.call('gpu_status',{}),'catalog':client.call('list_workflows',{})},ensure_ascii=False));return
        serve(client,{'comfyui':TOOLS,'godot':GODOT_TOOLS,'blender':BLENDER_TOOLS,'vroid':VROID_TOOLS,'unity':UNITY_TOOLS,'tripo':client.tripo_tools}[args.namespace])
    except Exception as error:
        print('Local GPU plugin: '+str(error)[:500],file=sys.stderr);sys.exit(1)

if __name__=='__main__': main()
