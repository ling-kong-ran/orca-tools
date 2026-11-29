"""Project-scoped synchronization and typed native MCP operations; no shell API."""
import base64,copy,hashlib,ipaddress,json,math,os,pathlib,re,shutil,socket,stat,subprocess,threading,time,uuid
from contextlib import contextmanager, nullcontext
from render_capacity import RenderCapacity
from native_process import EgressGuard,ManagedProcess
from remote_privacy import remote_json, remote_text

HEX=re.compile(r'^[a-f0-9]{32}$');SHA=re.compile(r'^[a-f0-9]{64}$')
DENY_PARTS={'.git','.godot','.svn','node_modules','__pycache__','.ssh','.codex','.claude','.agent_bridge','saves',
            'library','temp','obj','logs','usersettings'}
DENY_SUFFIX={'.exe','.dll','.bat','.cmd','.ps1','.sh','.vbs','.com','.scr','.lnk','.pem','.key','.pfx','.p12','.log'}
DENY_NAMES={'credentials.json','config.json','settings.json','secrets.json','id_rsa','id_ed25519'}
def atomic(file,value):
    file.parent.mkdir(parents=True,exist_ok=True);temp=file.with_name(file.name+'.'+uuid.uuid4().hex+'.tmp');temp.write_text(json.dumps(value,ensure_ascii=False),encoding='utf-8');os.replace(temp,file)
def digest(file):
    if not file.is_file():return None
    h=hashlib.sha256()
    with file.open('rb') as source:
        for chunk in iter(lambda:source.read(1024*1024),b''):h.update(chunk)
    return h.hexdigest()
def clean_relative(value):
    if not isinstance(value,str) or not value or len(value)>500 or '\\' in value or ':' in value or value.startswith('/') or '\x00' in value:raise ValueError('Use a project-relative path.')
    parts=value.split('/')
    if any(p in ('','.','..') or p.endswith(('.', ' ')) or p.lower() in DENY_PARTS or p.lower() in DENY_NAMES or p.lower().startswith('.env') or re.match(r'^(con|nul|prn|aux|com[1-9]|lpt[1-9])(\.|$)',p,re.I) for p in parts):raise ValueError('This project path is not exposed.')
    if pathlib.PurePosixPath(value).suffix.lower() in DENY_SUFFIX:raise ValueError('Executable/system/credential files are not exposed.')
    return value
def inside(root,relative):
    clean_relative(relative);file=root/relative
    for part in [file,*file.parents]:
        if part==root:break
        if part.exists() and (part.is_symlink() or getattr(part.stat(),'st_file_attributes',0)&0x400):raise ValueError('Links and reparse points are not exposed.')
    if not file.resolve().is_relative_to(root.resolve()):raise ValueError('Path is outside the project.')
    return file
PRIVATE_KEYS={'path_absolute','filepath','device','devices','gpu','gpus','cpu','cpus','vram','ram','hostname','computername','username','ip','ipv4','ipv6','public_ip','private_ip','address','mac','mac_address','network','networks','interfaces','adapters','hardware','hardware_info','hardware_model','device_name','adapter_name','environment','system_info','system','platform','os','version','driver','driver_version','serial','serial_number','log','logs','stdout','stderr'}
PACKAGE_JSON_NAMES={'manifest.json','packages-lock.json','package.json','package-lock.json'}
def private_text(value):
    value=re.sub(r'(?i)\b[A-Z]:[\\/][^\n\r\"\']*','[local path]',value)
    value=re.sub(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])','[address]',value)
    value=re.sub(r'(?i)\b(?:[0-9a-f]{2}[:-]){5}[0-9a-f]{2}\b','[network identifier]',value)
    def ipv6(match):
        try:ipaddress.IPv6Address(match[0].split('%')[0]);return '[address]'
        except ValueError:return match[0]
    value=re.sub(r'(?<!\w)(?:[0-9a-fA-F]{0,4}:){2,}[0-9a-fA-F:.%]*(?!\w)',ipv6,value)
    for name in {socket.gethostname(),os.environ.get('COMPUTERNAME',''),os.environ.get('USERNAME','')}:
        if len(name)>=3:value=re.sub(r'(?i)(?<!\w)'+re.escape(name)+r'(?!\w)','[local identity]',value)
    value=re.sub(r'(?i)\b(?:NVIDIA\s+(?:GeForce\s+)?(?:RTX|GTX|Tesla|Quadro)[^\n\r\"\',;]*|AMD\s+Radeon[^\n\r\"\',;]*|Intel\s+(?:Arc|Core|Xeon)[^\n\r\"\',;]*)','[hardware]',value)
    return remote_json(value)
def private_result(value,keep_package_versions=False):
    # Results never include app logs, executable paths, system versions or arbitrary tool output.
    denied=PRIVATE_KEYS-{'version'} if keep_package_versions else PRIVATE_KEYS
    if isinstance(value,dict):return remote_json({k:private_result(v,keep_package_versions) for k,v in value.items() if k.lower() not in denied})
    if isinstance(value,list):return [private_result(v,keep_package_versions) for v in value[:1000]]
    if isinstance(value,str):
        return private_text(value)[:16000]
    return value

BLENDER_FIELDS={
 'scene_info':set(),'open':{'path'},'save':{'path','replace'},'import_asset':{'path'},'export_asset':{'path','replace'},
 'create_primitive':{'kind','name','location','rotation','scale'},'set_transform':{'name','location','rotation','scale'},
 'set_material':{'name','color','roughness','metallic'},'set_camera':{'location','target','lens'},
 'delete_object':{'name'},'render':{'engine','width','height','samples'}
 ,'execute_code':{'code','parameters','timeout_seconds','output_paths'},'run_script':{'path','user_args','parameters','timeout_seconds','output_paths'},
 'viewport_capture':{'width','height'},'batch':{'steps','continue_on_error','timeout_seconds'}
}

from job_reuse import latest_attempt, attempt_fields

class NativeControl:
    def __init__(self,config,save_config=None,guard=None,process_factory=ManagedProcess):
        self.config=config;self.root=pathlib.Path(config['data_dir'])/'native';self.root.mkdir(parents=True,exist_ok=True)
        media_settings=self.root/'media-tools.json'
        if media_settings.is_file():
            config.setdefault('native',{})['media_tools']=json.loads(media_settings.read_text(encoding='utf-8'))
        self.save_config=save_config;self.guard=guard or EgressGuard(config.get('native',{}));self.process_factory=process_factory
        self.lock = threading.RLock()
        self.capacity = RenderCapacity(config.get('native', {}).get('render_concurrency', 2))
        self.blenders = {}
        self.jobs={};self.plans={}
        from native_vroid import VroidProjects
        self.vroid=VroidProjects(self)
        from native_unity import UnityProjects
        self.unity=UnityProjects(self)
        self.privacy_setup={'status':'idle'}
        for f in (self.root/'jobs').glob('*.json'):
            try:
                value=json.loads(f.read_text(encoding='utf-8'))
                if value.get('status') in ('queued','running'):value.update(status='unknown',message='Bridge restarted; inspect local app before repeating this operation.')
                self.jobs[value['id']]=value
            except (ValueError,KeyError):pass
        for f in (self.root/'plans').glob('*.json'):
            try:value=json.loads(f.read_text(encoding='utf-8'));self.plans[value['id']]=value
            except (ValueError,KeyError):pass
    def projects(self,local=False):
        values=[]
        entries=list(self.config.get('native',{}).get('projects',[]))
        if local:
            entries += [self.project(root.name, touch=False)[0] for root in (self.root/'workspaces').glob('scratch.*')
                        if re.fullmatch(r'scratch\.[a-f0-9]{32}',root.name) and (root/'ready').is_file()]
        for p in entries:
            row={k:p[k] for k in ('id','name','enabled')}
            row['sync_policy']=p.get('sync_policy','local_review')
            row['allow_scripts']=p.get('allow_scripts',False)
            if p['id'] in self.config.get('native',{}).get('media_tools',{}).get('project_ids',[]) and row['allow_scripts']:
                row['media_tools']=['python','node','ffmpeg','ffprobe','chromium']
            row['git']={k:p.get('git',{}).get(k,d) for k,d in [('enabled',False),('remote','origin'),('branch','main'),('auto_pull_before_render',False)]}
            row['sync_method']='git' if row['git']['enabled'] else 'disabled'
            if local:
                row['scratch']=p['id'].startswith('scratch.')
                row['blender_running']=p['id'] in self.running_blenders()
                row['vroid_running']=self.vroid.running(pathlib.Path(p['root']).resolve())
                row.update(root=p['root'],godot_subdir=p.get('godot_subdir','client'),unity_subdir=p.get('unity_subdir',''),project_types=[])
                root=pathlib.Path(p['root']).resolve()
                for engine,subdir in [('godot',row['godot_subdir']),('godot',''),('unity',row['unity_subdir'])]:
                    try:
                        folder=inside(root,subdir) if subdir else root
                        valid=(folder/'project.godot').is_file() if engine=='godot' else all((folder/name).is_dir() for name in ('Assets','Packages','ProjectSettings'))
                        if valid and engine not in row['project_types']:row['project_types'].append(engine)
                    except (OSError,ValueError):pass
            values.append(row)
        return values
    def workspace(self, session_id):
        if not isinstance(session_id,str) or not HEX.fullmatch(session_id):
            raise ValueError('A session workspace requires a 32-character id.')
        ident = 'scratch.'+session_id
        root = self.root/'workspaces'/ident
        with self.lock:
            if not (root/'ready').is_file():
                if root.exists():
                    raise ValueError('Workspace creation was interrupted. Use a new session id.')
                # Publish only a fully initialized workspace; never seed it from user repositories.
                import tempfile
                root.parent.mkdir(parents=True,exist_ok=True)
                with tempfile.TemporaryDirectory(dir=root.parent) as staging:
                    source = pathlib.Path(staging)/'project'
                    for folder in ('outputs','client/scenes','unity/Assets','unity/Packages','unity/ProjectSettings'):
                        (source/folder).mkdir(parents=True)
                    (source/'client/project.godot').write_text('config_version=5\n[application]\nconfig/name="Render workspace"\nrun/main_scene="res://scenes/main.tscn"\n',encoding='utf-8')
                    (source/'client/scenes/main.tscn').write_text('[gd_scene format=3]\n[node name="Workspace" type="Node2D"]\n',encoding='utf-8')
                    atomic(source/'unity/Packages/manifest.json',{'dependencies':{'com.unity.pipeline':'0.9.1-exp.1'}})
                    editor = pathlib.Path(self.config.get('native',{}).get('unity_executable',''))
                    version = next((p.name for p in editor.parents if re.fullmatch(r'\d+\.\d+\.\d+[abfp]\d+',p.name)),None)
                    if version:
                        (source/'unity/ProjectSettings/ProjectVersion.txt').write_text('m_EditorVersion: '+version+'\n',encoding='utf-8')
                    (source/'ready').touch()
                    source.rename(root)
            self.touch_workspace(root)
        return {'project_id':ident}

    @staticmethod
    def touch_workspace(root):
        marker = root/'.last-used'
        try:
            if time.time() - marker.stat().st_mtime < 60:
                return
        except FileNotFoundError:
            pass
        marker.touch()

    def project(self, ident, *, touch=True):
        item=next((p for p in self.config.get('native',{}).get('projects',[]) if p['id']==ident and p.get('enabled')),None)
        if not item and isinstance(ident,str) and re.fullmatch(r'scratch\.[a-f0-9]{32}',ident):
            root=self.root/'workspaces'/ident
            if (root/'ready').is_file():
                item={'id':ident,'root':str(root),'enabled':True,'allow_scripts':False,
                      'unity_subdir':'unity','godot_subdir':'client','name':'Session workspace'}
        if not item:raise ValueError('Project access is disabled or unknown.')
        root=pathlib.Path(item['root']).resolve()
        if not root.is_dir():raise ValueError('The approved project directory is unavailable.')
        if touch and ident.startswith('scratch.'):
            self.touch_workspace(root)
        return item,root

    def reap_editors(self):
        self.unity.reap()
        self.vroid.reap()
        with self.lock:
            running = {job['project_id'] for job in self.jobs.values()
                       if job['engine'] == 'blender' and job['status'] == 'running'}
            for ident, process in tuple(self.blenders.items()):
                if ident not in running and process.poll() is not None:
                    process.close()
                    del self.blenders[ident]

    def prune_workspace_caches(self, cutoff):
        """Remove only rebuildable engine caches in an idle, Bridge-owned workspace."""
        def plain_directory(path):
            try:
                info = path.lstat()
            except FileNotFoundError:
                return False
            return (stat.S_ISDIR(info.st_mode) and
                    not getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)

        workspaces = self.root/'workspaces'
        if not plain_directory(workspaces):
            return
        for root in workspaces.glob('scratch.*'):
            if not re.fullmatch(r'scratch\.[a-f0-9]{32}', root.name) or not plain_directory(root):
                continue
            try:
                with self.capacity.operation(root.resolve(), busy_timeout=0):
                    with self.lock:
                        if self.capacity.occupied(root.resolve(), include_operation=False):
                            continue
                        if any(job['project_id'] == root.name and job['status'] in ('queued', 'running')
                               for job in self.jobs.values()):
                            continue
                        if not (root/'ready').is_file():
                            continue
                        marker = root/'.last-used'
                        if not marker.exists():
                            # Adopt workspaces created before activity was recorded.
                            self.touch_workspace(root)
                            continue
                        if marker.stat().st_mtime >= cutoff:
                            continue
                    godot = root/'client'
                    if plain_directory(godot) and plain_directory(godot/'.godot'):
                        shutil.rmtree(godot/'.godot')
                    unity = root/'unity'
                    if plain_directory(unity) and plain_directory(unity/'Library'):
                        from native_unity import startup_lock
                        with startup_lock(unity):
                            shutil.rmtree(unity/'Library')
            except (OSError, ValueError):
                # This workspace is busy or a local app still has files open.
                continue
    @contextmanager
    def operation(self, project_id, engine=None, **options):
        """Resolve the authorized workspace again after admission; never run against a moved project."""
        _, root = self.project(project_id)
        key = (engine,root,project_id) if engine else None
        with self.capacity.operation(root, key, **options):
            project, current = self.project(project_id)
            if current != root:
                raise ValueError('Project location changed while waiting.')
            yield project, root

    def manage_project(self,value):
        if set(value)-{'id','name','root','godot_subdir','unity_subdir','enabled','sync_policy','allow_scripts','git'}:raise ValueError('Unexpected project settings.')
        if not re.fullmatch('[a-z0-9][a-z0-9_-]{0,63}',value.get('id','')):raise ValueError('Invalid project id.')
        if not isinstance(value.get('root'),str) or not pathlib.Path(value['root']).is_absolute():raise ValueError('Use an absolute local project directory.')
        root=pathlib.Path(value['root']).resolve()
        if not root.is_dir() or root.parent==root or len(root.parts)<3:raise ValueError('Select a specific existing project folder.')
        sub=clean_relative(value.get('godot_subdir','client'))
        item={'id':value['id'],'name':str(value.get('name') or value['id'])[:100],'root':str(root),'godot_subdir':sub,'enabled':bool(value.get('enabled',True))}
        with self.lock:
            projects=self.config.setdefault('native',{}).setdefault('projects',[])
            previous=next((p for p in projects if p['id']==item['id']),None)
            unity_subdir=value.get('unity_subdir',(previous or {}).get('unity_subdir',''))
            item['unity_subdir']=clean_relative(unity_subdir) if unity_subdir else ''
            item['sync_policy']=value.get('sync_policy',(previous or {}).get('sync_policy','local_review'))
            if item['sync_policy'] not in ('remote_wins','local_review'):raise ValueError('Invalid sync policy.')
            if 'allow_scripts' in value and type(value['allow_scripts'])is not bool:raise ValueError('allow_scripts must be boolean.')
            item['allow_scripts']=value.get('allow_scripts',(previous or {}).get('allow_scripts',False))
            item['git']=copy.deepcopy(value.get('git',(previous or {}).get('git',{})))
            git=item['git']
            if not isinstance(git,dict) or set(git)-{'enabled','remote','branch','auto_pull_before_render'}:raise ValueError('Invalid Git settings.')
            if any(k in git and type(git[k])is not bool for k in ('enabled','auto_pull_before_render')):raise ValueError('Git switches must be boolean.')
            if not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,63}',git.get('remote','origin')):raise ValueError('Invalid Git remote name.')
            branch=git.get('branch','main')
            if not isinstance(branch,str) or not branch or len(branch)>200 or branch.startswith('-') or '..' in branch or any(c in branch for c in '\\:~^?*['):raise ValueError('Invalid Git branch.')
            if previous and (not item['enabled'] or root != pathlib.Path(previous['root']).resolve()
                             or item['unity_subdir'] != previous.get('unity_subdir', '')):
                if self.capacity.occupied(pathlib.Path(previous['root']).resolve()):
                    raise ValueError('Stop active project tasks and editors before changing its location or disabling it.')
            if previous:projects.remove(previous)
            projects.append(item)
            if self.save_config:self.save_config()
        return {'saved':True}
    def set_render_capacity(self, maximum):
        maximum = self.capacity.validate(maximum)
        with self.lock:
            settings = self.config.setdefault('native', {})
            previous = dict(settings)
            settings['render_concurrency'] = maximum
            try:
                if self.save_config:
                    self.save_config()
            except Exception:
                settings.clear()
                settings.update(previous)
                raise
            self.capacity.configure(maximum)
        return self.capacity.status()

    def status(self,local=False):
        native=self.config.get('native',{});engines=[]
        for engine in ('godot','blender'):
            configured=pathlib.Path(native.get(engine+'_executable','')).is_file()
            row={'engine':engine,'installed':configured,'network_isolated':configured and self.guard.ready(engine)}
            if engine=='blender':row['connected']=bool(self.running_blenders())
            engines.append(row)
        engines.append(self.vroid.status())
        engines.append(self.unity.status())
        result={'engines':engines,'projects':self.projects(local),'shell_exposed':False,'raw_code_tool_exposed':any(p.get('allow_scripts') for p in self.projects()),'project_code_executes_locally':True}
        if local:
            result['render_capacity']=self.capacity.status()
            result['setup_script']=str(pathlib.Path(__file__).parent/'Setup-Native-Privacy.ps1')
            result['privacy_setup']=dict(self.privacy_setup)
        return result
    def setup_privacy(self):
        with self.lock:
            if self.privacy_setup['status'] in ('checking','awaiting_permission'):return {'requested':True,'message':'Windows network privacy setup is already running.'}
            self.privacy_setup={'status':'checking'}
        def setup():
            try:
                engines=[engine for engine in ('godot','blender','vroid','unity','unity-cli') if self.config.get('native',{}).get(engine.replace('-','_')+'_executable')]
                if self.config.get('native',{}).get('go_executable'):engines.append('go')
                engines+=['media-'+name for name in ('python','node','ffmpeg','ffprobe','chromium') if self.config.get('native',{}).get('media_tools',{}).get(name+'_executable')]
                engines+=['server-'+key for key in self.config.get('native',{}).get('server_executables',{})]
                if all(self.guard.ready(engine) for engine in engines):
                    self.privacy_setup={'status':'ready'};return
                self.privacy_setup={'status':'awaiting_permission'}
                script=str(pathlib.Path(__file__).parent/'Setup-Native-Privacy.ps1')
                command="$ErrorActionPreference='Stop'; try { $nativeSetup = Start-Process -FilePath 'powershell.exe' -Verb RunAs -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File','\""+script.replace("'","''")+"\"') -WindowStyle Hidden -Wait -PassThru; exit $nativeSetup.ExitCode } catch { exit 1 }"
                p=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',command],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x08000000,timeout=600)
                ready=p.returncode==0 and all(self.guard.ready(engine) for engine in engines)
                self.privacy_setup={'status':'ready' if ready else 'failed','message':'Network privacy is ready.' if ready else 'Windows administrator permission was not granted or setup failed. Select Set up network privacy to retry.'}
            except Exception:
                import logging;logging.exception('Automatic native privacy setup failed')
                self.privacy_setup={'status':'failed','message':'Windows network privacy setup did not finish. Select Set up network privacy to retry.'}
        threading.Thread(target=setup,daemon=True).start()
        return {'requested':True,'message':'Network privacy setup runs automatically. Approve the Windows administrator prompt if shown.'}
    def files(self,project_id,prefix='',offset=0,limit=100):
        _,root=self.project(project_id)
        if prefix:folder=inside(root,prefix)
        else:folder=root
        if not folder.is_dir():raise ValueError('Folder is unavailable.')
        if type(offset)is not int or offset<0 or type(limit)is not int or not 1<=limit<=300:raise ValueError('Invalid page.')
        rows=[]
        for current,dirs,files in os.walk(folder,followlinks=False):
            dirs[:]=[d for d in sorted(dirs) if d.lower() not in DENY_PARTS and not (pathlib.Path(current)/d).is_symlink() and not getattr((pathlib.Path(current)/d).stat(),'st_file_attributes',0)&0x400]
            for name in sorted(files):
                f=pathlib.Path(current)/name;relative=f.relative_to(root).as_posix()
                try:inside(root,relative)
                except ValueError:continue
                rows.append({'path':relative,'bytes':f.stat().st_size})
                if len(rows)>=10000:break
            if len(rows)>=10000:break
        return {'files':rows[offset:offset+limit],'next_offset':offset+limit if offset+limit<len(rows) else None,'total':len(rows)}
    def read_file(self,project_id,path):
        _,root=self.project(project_id);file=inside(root,path)
        if not file.is_file() or file.stat().st_size>256*1024:raise ValueError('Text file is unavailable or exceeds 256 KB.')
        try:text=file.read_text(encoding='utf-8-sig')
        except UnicodeError:raise ValueError('Use artifact download for binary files.') from None
        # File transfer must not become a way to query local secrets or network records.
        if file.suffix.lower()=='.json':
            try:text=json.dumps(private_result(json.loads(text),file.name in PACKAGE_JSON_NAMES),ensure_ascii=False,indent=2)
            except ValueError:pass
        return {'path':path,'sha256':digest(file),'text':private_text(text)}
    def project_download(self,project_id,path):
        _,root=self.project(project_id);file=inside(root,path)
        if not file.is_file() or file.stat().st_size>2*1024**3:raise ValueError('Project file is unavailable or exceeds the transfer limit.')
        if file.suffix.lower() in {'.json','.txt','.md','.csv','.yaml','.yml','.toml','.ini','.gd','.py','.go','.cfg','.godot','.tscn','.tres','.html','.js','.css'}:
            if file.stat().st_size>8*1024**2:raise ValueError('Text files exceeding 8 MB require a smaller export for privacy filtering.')
            try:text=file.read_text(encoding='utf-8-sig')
            except UnicodeError:raise ValueError('This text file cannot be privacy-filtered.') from None
            if file.suffix.lower()=='.json':
                try:text=json.dumps(private_result(json.loads(text),file.name in PACKAGE_JSON_NAMES),ensure_ascii=False,indent=2)
                except ValueError:pass
            data=private_text(text).encode('utf-8');folder=self.root/'filtered-downloads';folder.mkdir(exist_ok=True)
            target=folder/(hashlib.sha256(data).hexdigest()+file.suffix.lower())
            with self.capacity.operation(('filtered-download',target)):
                if not target.exists():
                    temporary=target.with_suffix('.'+uuid.uuid4().hex+'.part')
                    try:
                        temporary.write_bytes(data)
                        temporary.replace(target)
                    finally:
                        temporary.unlink(missing_ok=True)
            return target
        return file
    def sync_plan(self,body):
        ident=body.get('project_id');_,root=self.project(ident);files=body.get('files')
        if ident.startswith('scratch.'):raise ValueError('File synchronization requires a registered project.')
        if self.config.get('native',{}).get('git_only_sync'):raise ValueError('Project sync now uses Git. Commit and push on the VPS, then call project_git(operation="pull").')
        if not isinstance(files,list) or not 1<=len(files)<=10000:raise ValueError('Provide 1 to 10000 files.')
        state_file=self.root/'sync-state'/(ident+'.json')
        state=json.loads(state_file.read_text()) if state_file.exists() else {}
        rows=[];seen=set()
        for item in files:
            relative=clean_relative(item.get('path'));file=inside(root,relative);sha=item.get('sha256');size=item.get('bytes')
            if relative.casefold() in seen or not isinstance(sha,str) or not SHA.fullmatch(sha) or type(size)is not int or not 0<=size<=512*1024**2:raise ValueError('Invalid or duplicate file manifest.')
            if file.exists() and not file.is_file():raise ValueError('A sync destination is not a file.')
            seen.add(relative.casefold());current=digest(file)
            status='same' if current==sha else 'add' if current is None else 'update' if state.get(relative)==current else 'conflict'
            rows.append({'path':relative,'sha256':sha,'bytes':size,'previous_sha256':current,'status':status})
        plan={'id':uuid.uuid4().hex,'project_id':ident,'created_at':time.time(),'status':'planned','files':rows,'conflicts_approved':False}
        with self.lock:self.plans[plan['id']]=plan;atomic(self.root/'plans'/(plan['id']+'.json'),plan)
        return self.public_plan(plan)
    def public_plan(self,plan):
        result={k:copy.deepcopy(plan[k]) for k in ('id','project_id','created_at','status','files','conflicts_approved')}
        project=next((p for p in self.config.get('native',{}).get('projects',[]) if p['id']==plan['project_id']),{})
        result['sync_policy']=project.get('sync_policy','local_review')
        return result
    def upload_chunk(self,body):
        if self.config.get('native',{}).get('git_only_sync'):raise ValueError('Project sync now uses Git. Commit and push on the VPS, then call project_git(operation="pull").')
        sha=body.get('sha256');size=body.get('bytes');offset=body.get('offset')
        if not isinstance(sha,str) or not SHA.fullmatch(sha) or type(size)is not int or not 0<=size<=512*1024**2 or type(offset)is not int or offset<0:raise ValueError('Invalid upload.')
        try:data=base64.b64decode(body.get('data',''),validate=True)
        except Exception:raise ValueError('Invalid upload encoding.') from None
        if len(data)>4*1024**2 or offset+len(data)>size:raise ValueError('Invalid upload chunk size.')
        with self.lock:
            allowed=any(p['status']=='planned' and any(f['sha256']==sha and f['bytes']==size and f['status']!='same' for f in p['files']) for p in self.plans.values())
            if not allowed:raise ValueError('Create a sync plan before uploading files.')
        with self.capacity.operation(('blob',sha)):
            folder=self.root/'blobs';folder.mkdir(exist_ok=True);target=folder/sha
            if target.exists():
                if target.stat().st_size!=size:raise ValueError('Upload manifest size does not match its hash.')
                return {'offset':target.stat().st_size,'complete':True}
            part=folder/(sha+'.part');current=part.stat().st_size if part.exists() else 0
            if offset!=current:return {'offset':current,'complete':False}
            with part.open('ab') as stream:stream.write(data)
            current+=len(data)
            if current==size:
                if digest(part)!=sha:part.unlink();raise ValueError('Upload hash mismatch; resend the file.')
                part.replace(target)
            return {'offset':current,'complete':current==size}
    def apply_sync(self,ident,approve_conflicts=False):
        if self.config.get('native',{}).get('git_only_sync'):raise ValueError('Project sync now uses Git. Commit and push on the VPS, then call project_git(operation="pull").')
        with self.lock:
            plan=self.plans.get(ident)
            if not plan:raise ValueError('Unknown sync plan.')
        with self.operation(plan['project_id']) as (project,root):
            if plan['status']=='applied':return self.public_plan(plan)
            if plan['status']!='planned':raise ValueError('This plan is no longer applicable.')
            remote_wins=project.get('sync_policy','local_review')=='remote_wins'
            with self.lock:
                if any(j['project_id']==plan['project_id'] and j['status'] in ('queued','running') for j in self.jobs.values()):raise ValueError('Wait for active native tasks before applying sync.')
            if approve_conflicts:plan['conflicts_approved']=True
            if not remote_wins and any(f['status']=='conflict' for f in plan['files']) and not plan['conflicts_approved']:raise ValueError('Local files differ. Review this sync plan and approve conflicts on the local management page.')
            changed=[f for f in plan['files'] if f['status']!='same']
            for f in plan['files']:
                target=inside(root,f['path'])
                if target.exists() and not target.is_file():raise ValueError('A sync destination is not a file.')
                if digest(target)!=f['previous_sha256'] and (not remote_wins or f['status']=='same'):raise ValueError('A local file changed after preview. Create a new sync plan.')
                if f['status']!='same':
                    blob=self.root/'blobs'/f['sha256']
                    if not blob.is_file() or digest(blob)!=f['sha256']:raise ValueError('Some files have not finished uploading.')
            applied=[];backup=self.root/'backups'/plan['id']
            try:
                for f in changed:
                    target=inside(root,f['path']);target.parent.mkdir(parents=True,exist_ok=True)
                    saved=backup/f['path']
                    if target.exists():saved.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(target,saved)
                    temp=target.with_name('.'+target.name+'.'+plan['id']+'.part');shutil.copyfile(self.root/'blobs'/f['sha256'],temp);os.replace(temp,target);applied.append((target,saved))
            except Exception:
                for target,saved in reversed(applied):
                    if saved.exists():os.replace(saved,target)
                    elif target.exists():target.unlink()
                raise ValueError('Sync failed and written files were rolled back. Check the local log.') from None
            state_file=self.root/'sync-state'/(plan['project_id']+'.json');state=json.loads(state_file.read_text()) if state_file.exists() else {}
            state.update({f['path']:f['sha256'] for f in plan['files']});atomic(state_file,state)
            plan['status']='applied';atomic(self.root/'plans'/(ident+'.json'),plan)
            return self.public_plan(plan)
    def public_job(self,job):return private_result({k:copy.deepcopy(job[k]) for k in ('id','project_id','engine','operation','status','created_at','updated_at','result','error','error_stage','artifacts','attempt','retry_of','progress') if k in job})
    def blender_scripts(self,operation,args):
        return operation in ('execute_code','run_script') or (operation=='batch' and any(self.blender_scripts(s['operation'],s.get('arguments',{})) for s in args['steps']))
    def save_job(self,job):job['updated_at']=time.time();atomic(self.root/'jobs'/(job['id']+'.json'),job)
    def extract_project_archive(self,project_id,archive_path,destination,strip_components=0,expected_sha256=None,request_id=None):
        from native_archive import validate_request
        _,root=self.project(project_id)
        if project_id.startswith('scratch.') and not clean_relative(destination).startswith('outputs/'):
            raise ValueError('Extract standalone archives into a new folder under outputs/.')
        args=dict(archive_path=archive_path,destination=destination,strip_components=strip_components,expected_sha256=expected_sha256)
        if request_id is not None and (not isinstance(request_id,str) or not HEX.fullmatch(request_id)):
            raise ValueError('request_id must contain 32 lowercase hexadecimal characters.')
        request_id=request_id or uuid.uuid4().hex
        fingerprint=hashlib.sha256(json.dumps({'project_id':project_id,'engine':'archive',**args},sort_keys=True).encode()).hexdigest()
        with self.lock:
            previous=latest_attempt(self.jobs,request_id,fingerprint)
            if previous:return self.public_job(previous)
            validate_request(root,**args)
            if sum(j['status'] in ('queued','running') for j in self.jobs.values())>=max(8,self.capacity.maximum * 2):raise ValueError('Native task queue is full.')
            job={'id':uuid.uuid4().hex,'request_id':request_id,'fingerprint':fingerprint,'project_id':project_id,'engine':'archive','operation':'extract','arguments':args,'status':'queued','created_at':time.time(),'artifacts':[]}
            self.jobs[job['id']]=job;self.save_job(job)
            threading.Thread(target=self.run_archive,args=(job,),daemon=True).start()
            return self.public_job(job)
    def run_archive(self,job):
        from native_archive import extract_archive
        try:
            with self.operation(job['project_id']) as (_,root):
                with self.lock:job['status']='running';self.save_job(job)
                result=extract_archive(root,**job['arguments'])
                with self.lock:job.update(status='succeeded',result=result);self.save_job(job)
        except Exception as exc:
            # Never return paths, filenames embedded in OS errors, or raw tracebacks.
            message=str(exc) if type(exc) is ValueError else 'Archive extraction failed. Check the archive and available disk space locally.'
            with self.lock:job.update(status='failed',error=private_text(message));self.save_job(job)
    def project_git(self,project_id,operation='status',request_id=None):
        project,root=self.project(project_id)
        if operation=='status':
            from native_git import git_for
            with self.operation(project_id) as (project,root):
                return git_for(self,project,root).status()
        if operation not in ('pull','fetch'):raise ValueError('Only Git status, fetch and pull are exposed.')
        return self.queue({'project_id':project_id,'engine':'git','operation':operation,'arguments':{},'request_id':request_id or uuid.uuid4().hex})

    def remote_git_branch(self, operation, project_id, branch=None):
        if isinstance(branch, str) and remote_text(branch) != branch:
            raise ValueError('This branch name is available only in the local project manager.')
        result = self.manage_git_branch(project_id, operation, branch)
        if operation == 'branches':
            result['branches'] = [name for name in result['branches'] if remote_text(name) == name]
        return result

    def manage_git_branch(self, project_id, operation, branch=None):
        """List or change the checkout of an approved render project."""
        from native_git import git_for
        from native_unity import startup_lock

        with self.operation(project_id, busy_timeout=0) as (project, root):
            git = git_for(self, project, root)
            if operation == 'branches' and branch is None:
                return git.branch_options()
            if operation != 'switch_branch':
                raise ValueError('Select a Git branch operation.')
            if self.capacity.occupied(root, include_operation=False):
                raise ValueError('Close the active project editor before switching branches.')

            before, target, paths = git.prepare_switch(branch)
            previous_subdir = project.get('unity_subdir', '')
            marker = 'ProjectSettings/ProjectVersion.txt'
            path_set = set(paths)
            unity_dirs = []
            for path in paths:
                if path != marker and not path.endswith('/' + marker):
                    continue
                prefix = path[:-len(marker)]
                if prefix + 'Packages/manifest.json' in path_set and any(
                    name.startswith(prefix + 'Assets/') for name in paths
                ):
                    unity_dirs.append(prefix.rstrip('/'))
            unity_subdir = previous_subdir
            if unity_dirs and previous_subdir not in unity_dirs:
                if len(unity_dirs) != 1:
                    raise ValueError('Select the Unity subfolder in project settings before switching to a branch with multiple Unity projects.')
                unity_subdir = clean_relative(unity_dirs[0]) if unity_dirs[0] else ''

            original_unity = inside(root, previous_subdir) if previous_subdir else root
            has_unity = (original_unity / marker).is_file()
            changed = before['branch'] != branch or before['head'] != target
            updated = {**project, 'git': {**project['git'], 'branch': branch}, 'unity_subdir': unity_subdir}
            with startup_lock(original_unity) if has_unity else nullcontext():
                if changed:
                    git.checkout_branch(branch, target)
                try:
                    with self.lock:
                        records = self.config['native']['projects']
                        index = next((i for i, item in enumerate(records) if item is project), None)
                        if index is None:
                            raise ValueError('Project settings changed during the switch. Refresh and try again.')
                        records[index] = updated
                        try:
                            if self.save_config:
                                self.save_config()
                        except Exception:
                            records[index] = project
                            raise
                except Exception:
                    if changed:
                        try:
                            git.checkout_branch(before['branch'], before['head'])
                        except ValueError:
                            raise ValueError('Project settings could not be saved and Git could not restore the previous branch. Inspect the local project before retrying.') from None
                    raise ValueError('Project settings could not be saved. The original Git checkout was preserved.') from None
            return {'branch': branch, 'head': target, 'unity_subdir': unity_subdir, 'changed': changed}

    def queue(self,body):
        project_id=body.get('project_id');project,root=self.project(project_id);engine=body.get('engine');operation=body.get('operation');args=body.get('arguments',{})
        pulls_first=bool(project.get('git',{}).get('enabled') and project.get('git',{}).get('auto_pull_before_render'))
        if engine not in ('godot','blender','git') or not isinstance(args,dict):raise ValueError('Invalid native task.')
        if engine=='git':
            if operation not in ('pull','fetch') or args or not project.get('git',{}).get('enabled'):raise ValueError('Git operation is unavailable for this project.')
        elif engine=='blender':
            self.validate_blender(operation,args,root,allow_missing=pulls_first)
            if self.blender_scripts(operation,args) and not project.get('allow_scripts'):raise ValueError('Project script access is disabled on the local management page.')
        elif operation=='script':
            from native_script import script_request
            script_request(self,project,root,operation,args,allow_missing=pulls_first)
        elif operation!='capture':raise ValueError('Godot operation is not exposed.')
        else:self.validate_godot(project,root,args,allow_missing=pulls_first)
        if engine!='git':self.guard.require(engine)
        request_id=body.get('request_id')
        if not isinstance(request_id,str) or not HEX.fullmatch(request_id):raise ValueError('Provide a 32-character request_id.')
        fingerprint=hashlib.sha256(json.dumps({'project_id':project_id,'engine':engine,'operation':operation,'arguments':args},sort_keys=True).encode()).hexdigest()
        with self.lock:
            previous=latest_attempt(self.jobs,request_id,fingerprint)
            if previous and previous['status']!='failed':
                return self.public_job(previous)
            if sum(j['status'] in ('queued','running') for j in self.jobs.values())>=max(8,self.capacity.maximum * 2):raise ValueError('Native task queue is full.')
            job={'id':uuid.uuid4().hex,'request_id':request_id,'fingerprint':fingerprint,'project_id':project_id,'engine':engine,'operation':operation,'arguments':args,'status':'queued','created_at':time.time(),'artifacts':[]}
            job.update(attempt_fields(previous))
            self.jobs[job['id']]=job;self.save_job(job)
            threading.Thread(target=self.run,args=(job,),daemon=True).start()
            return self.public_job(job)
    def validate_godot(self,project,root,args,allow_missing=False):
        if set(args)-{'scene','width','height','wait_seconds','renderer','user_args'}:raise ValueError('Unexpected Godot capture fields.')
        from native_script import arguments
        arguments(args.get('user_args',[]))
        client=inside(root,project.get('godot_subdir','client'))
        scene=args.get('scene','scenes/main.tscn')
        file=inside(client,scene)
        if file.suffix!='.tscn' or (not file.is_file() and not allow_missing) or file.is_dir():raise ValueError('Select an existing project scene.')
        for key,default in [('width',1280),('height',720)]:
            if type(args.get(key,default))is not int or not 64<=args.get(key,default)<=4096:raise ValueError('Capture dimensions must be 64 to 4096.')
        delay=args.get('wait_seconds',3)
        if type(delay)not in (int,float) or not math.isfinite(delay) or not 0.1<=delay<=60:raise ValueError('Capture delay must be 0.1 to 60 seconds.')
        if args.get('renderer','forward_plus') not in ('forward_plus','mobile','gl_compatibility'):raise ValueError('Unknown renderer.')
    def validate_blender(self,operation,args,root,allow_missing=False):
        fields=BLENDER_FIELDS.get(operation)
        if fields is None or set(args)-fields:raise ValueError('Blender operation or argument is not exposed.')
        if operation=='batch':
            steps=args.get('steps')
            if not isinstance(steps,list) or not 1<=len(steps)<=32:raise ValueError('Provide 1 to 32 batch steps.')
            if 'continue_on_error' in args and type(args['continue_on_error'])is not bool:raise ValueError('continue_on_error must be boolean.')
            for step in steps:
                if not isinstance(step,dict) or set(step)-{'operation','arguments'} or step.get('operation')=='batch' or not isinstance(step.get('arguments',{}),dict):raise ValueError('Invalid batch step; nested batches are not supported.')
                self.validate_blender(step.get('operation'),step.get('arguments',{}),root,allow_missing)
        if 'output_paths' in args:
            paths=args['output_paths']
            if not isinstance(paths,list) or len(paths)>32:raise ValueError('Provide at most 32 output paths.')
            for name in paths:inside(root,name)
        required={'open':{'path'},'save':{'path'},'import_asset':{'path'},'export_asset':{'path'},'create_primitive':{'kind'},'set_transform':{'name'},'set_material':{'name','color'},'set_camera':{'location'},'delete_object':{'name'},'execute_code':{'code'},'run_script':{'path'}}.get(operation,set())
        if not required.issubset(args):raise ValueError('Required Blender fields are missing.')
        if 'path' in args:inside(root,args['path'])
        if operation=='run_script':
            file=inside(root,args['path'])
            if file.suffix!='.py' or (not file.is_file() and not allow_missing) or file.is_dir():raise ValueError('Select an existing project .py script.')
            from native_script import arguments
            arguments(args.get('user_args',[]))
        if operation=='execute_code' and (not isinstance(args['code'],str) or not 1<=len(args['code'])<=256000):raise ValueError('Provide Python code of at most 256 KB.')
        if 'parameters' in args and not isinstance(args['parameters'],dict):raise ValueError('parameters must be an object.')
        if 'timeout_seconds' in args and (type(args['timeout_seconds'])is not int or not 10<=args['timeout_seconds']<=7200):raise ValueError('Script timeout must be 10 to 7200 seconds.')
        if operation in ('open','save') and pathlib.PurePosixPath(args['path']).suffix.lower()!='.blend':raise ValueError('Select a .blend file.')
        for key in ('name',):
            if key in args and (not isinstance(args[key],str) or not 1<=len(args[key])<=120):raise ValueError('Invalid object name.')
        for key in ('location','rotation','scale','target'):
            if key in args and (not isinstance(args[key],list) or len(args[key])!=3 or not all(type(v) in (int,float) and math.isfinite(v) and abs(v)<=1e6 for v in args[key])):raise ValueError('Invalid transform vector.')
        for key,default,minimum,maximum in [('width',1280,64,4096),('height',720,64,4096),('samples',32,1,512)]:
            if key in args and (type(args[key])is not int or not minimum<=args[key]<=maximum):raise ValueError('Invalid render dimensions or sample count.')
        if operation=='render' and args.get('engine','cycles') not in ('cycles','eevee'):raise ValueError('Only GPU render engines are exposed.')
        if 'lens' in args and (type(args['lens'])not in (int,float) or not 1<=args['lens']<=500):raise ValueError('Invalid camera lens.')
        if 'replace' in args and type(args['replace'])is not bool:raise ValueError('replace must be boolean.')
    def run(self,job):
        if job['status']=='cancelled':return
        stage='operation'
        root=self.root
        try:
            ident=job['project_id']
            engine = job['engine'] if job['engine']!='git' else None
            with self.operation(ident,engine,queue=True,cancelled=lambda:job['status']=='cancelled') as (project,root):
                if job['engine']!='git':self.guard.require(job['engine'])
                with self.lock:
                    if job['status']=='cancelled':return
                    job['status']='running';self.save_job(job)
                output_dir=self.root/'artifacts';output_dir.mkdir(exist_ok=True)
                git_update=None
                if job['engine']=='git':
                    stage='git_sync'
                    from native_git import git_for
                    git=git_for(self,project,root)
                    job['result']=git.pull(job['id']) if job['operation']=='pull' else {'fetched':True,'head':git.fetch()}
                    with self.lock:job['status']='succeeded';self.save_job(job)
                    return
                if project.get('git',{}).get('enabled') and project['git'].get('auto_pull_before_render') and (job['engine']=='godot' or job['operation'] in ('open','execute_code','run_script','render','batch')):
                    stage='git_sync'
                    from native_git import git_for
                    git_update=git_for(self,project,root).pull(job['id'])
                    stage='operation'
                if job['engine']=='blender' and self.blender_scripts(job['operation'],job['arguments']) and not project.get('allow_scripts'):raise ValueError('Project script access is disabled.')
                if job['engine']=='godot' and job['operation']=='script':
                    from native_script import run_script
                    self.import_godot(job,project,root)
                    run_script(self,job,project,root,output_dir)
                    if job.get('result',{}).get('partial_success'):
                        if git_update is not None:job['result']['git_update']=git_update
                        with self.lock:
                            job['status']='failed';job['error_stage']='script'
                            job['error']='Some screenshots completed; '+str(len(job['artifacts']))+' artifacts are available. Retry only the failed screenshots listed in result.failed_screenshots.'
                            self.save_job(job)
                        return
                elif job['engine']=='godot':self.run_godot(job,project,root,output_dir)
                else:
                    self.validate_blender(job['operation'],job['arguments'],root)
                    self.run_blender(job,root,output_dir)
                if git_update is not None:job.setdefault('result',{})['git_update']=git_update
                with self.lock:
                    if job['status']!='cancelled':job['status']='failed' if job['engine']=='blender' and (job.get('result',{}).get('executed') is False or job.get('result',{}).get('partial_success')) else 'succeeded'
                    if job['status']=='failed':job['error']='Blender reported an operation failure. See result for filtered diagnostics.';job['error_stage']='operation'
                    self.save_job(job)
        except Exception as error:
            import logging;logging.exception('Native task failed')
            with self.lock:
                if job['status']=='cancelled':return
                if job['engine']=='blender' and stage=='operation':
                    from native_blender_output import diagnostic
                    job.setdefault('result',{})['diagnostic']=private_result(diagnostic(error,root))
                job['status']='failed'
                job['error']='Project Git synchronization failed before the native operation started. Check the local Git connection and proxy, then retry.' if stage=='git_sync' else 'Native operation failed. Check the local management page and application log.'
                job['error_stage']=stage
                self.save_job(job)
    def import_godot(self,job,project,root):
        client=inside(root,project.get('godot_subdir','client'));folder=self.root/'runs'/job['id'];folder.mkdir(parents=True,exist_ok=True)
        executable=self.config['native']['godot_executable']
        # Import synchronized textures/models before opening the runtime scene.
        # Recovery mode keeps editor tool scripts/plugins disabled during import.
        importer=self.process_factory([executable,'--headless','--editor','--path',str(client),'--import','--quit','--recovery-mode'],client,folder/'import.log')
        try:
            if importer.wait(timeout=300):raise ValueError('Asset import failed')
        except subprocess.TimeoutExpired:importer.stop();raise ValueError('Asset import timeout') from None
        finally:importer.close()
    def run_godot(self,job,project,root,output_dir):
        args=job['arguments'];client=inside(root,project.get('godot_subdir','client'));self.validate_godot(project,root,args)
        folder=self.root/'runs'/job['id'];folder.mkdir(parents=True,exist_ok=True);output=output_dir/(job['id']+'.png')
        request={'scene':args.get('scene','scenes/main.tscn'),'width':args.get('width',1280),'height':args.get('height',720),'wait_seconds':args.get('wait_seconds',3),'output':str(output)}
        atomic(folder/'capture.json',request);self.import_godot(job,project,root)
        executable=self.config['native']['godot_executable']
        command=[executable,'--path',str(client),'--audio-driver','Dummy','--rendering-method',args.get('renderer','forward_plus'),'--position','-32000,-32000','--script',str(pathlib.Path(__file__).parent/'native_godot.gd'),'--',str(folder/'capture.json'),*args.get('user_args',[])]
        process=self.process_factory(command,client,folder/'application.log')
        try:
            code=process.wait(timeout=240)
            if code or not output.is_file():raise ValueError('Capture failed')
        except subprocess.TimeoutExpired:process.stop();raise ValueError('Capture timeout') from None
        finally:process.close()
        job['artifacts']=[{'index':0,'filename':'godot-capture.png','file':output.name}];job['result']={'captured':True,'hardware_render':True}
    def run_blender(self,job,root,output_dir):
        if job['status']=='cancelled':return
        ident=job['project_id']
        spool=self.root/'blender-spool'/hashlib.sha256(ident.encode()).hexdigest()
        spool.mkdir(parents=True,exist_ok=True)
        with self.lock:
            process=self.blenders.get(ident)
            if process and process.poll() is not None:
                process.close()
                del self.blenders[ident]
                process=None
            if job['status']=='cancelled':return
            job['_blender_started']=True
        if not process:
            ready=spool/'ready.json'
            if ready.exists():ready.unlink()
            for old in spool.glob('*.request.json'):old.replace(old.with_suffix('.abandoned'))
            atomic(spool/'settings.json',{'project':str(root),'spool':str(spool),'outputs':str(output_dir)})
            command=[self.config['native']['blender_executable'],'--factory-startup','--disable-autoexec','--python',str(pathlib.Path(__file__).parent/'native_blender.py'),'--',str(spool/'settings.json')]
            with self.lock:
                if job['status']=='cancelled':return
                process=self.process_factory(command,root,spool/'blender.log',{'BLENDER_SYSTEM_SCRIPTS':str(pathlib.Path(self.config['native']['blender_executable']).parent/'5.2/scripts')})
                self.blenders[ident]=process
            self.capacity.track(('blender',root,ident),process)
            for _ in range(300):
                if job['status']=='cancelled':process.stop();return
                if ready.exists():break
                if process.poll() is not None:raise ValueError('Managed Blender stopped')
                time.sleep(0.1)
            else:
                process.stop()
                raise ValueError('Managed Blender startup timeout')
        atomic(spool/(job['id']+'.request.json'),{'command':job['operation'],'arguments':job['arguments']})
        response=spool/(job['id']+'.response.json')
        for _ in range(10*job['arguments'].get('timeout_seconds',1800 if job['operation'] in ('execute_code','run_script','batch') else 240)):
            if job['status']=='cancelled':return
            if response.exists():break
            if process.poll() is not None:raise ValueError('Managed Blender stopped')
            progress=spool/(job['id']+'.progress.json')
            if progress.exists() and progress.stat().st_size<=16384:
                try:job['progress']=private_result(json.loads(progress.read_text(encoding='utf-8')))
                except (ValueError,OSError):pass
            time.sleep(0.1)
        else:
            process.stop()
            raise ValueError('Managed Blender operation timeout')
        data=json.loads(response.read_text(encoding='utf-8'))
        from remote_privacy import remote_json
        job['result']=private_result(remote_json(data['result'] if data.get('ok') else {'executed':False,'diagnostic':data.get('diagnostic',{})}))
        names=job['result'].pop('artifacts',[])
        if job['result'].get('artifact'):names.append(job['result'].pop('artifact'))
        for name in names:
            if not isinstance(name,str) or not re.fullmatch(job['id']+r'(?:-\d+)?(?:-output-\d+)?\.(png|jpg|jpeg|webp|glb|gltf|obj|vrm|blend|mp4|webm|json|wav|ogg|fbx|abc)',name):raise ValueError('Invalid Blender artifact.')
            file=output_dir/name
            if not file.is_file() or file.is_symlink():raise ValueError('Rendered artifact missing')
            if file.suffix=='.json':
                if file.stat().st_size>1024*1024:raise ValueError('JSON artifact exceeds 1 MB; split it into smaller files.')
                atomic(file,private_result(remote_json(json.loads(file.read_text(encoding='utf-8')))))
            job['artifacts'].append({'index':len(job['artifacts']),'filename':'blender-'+str(len(job['artifacts']))+file.suffix,'file':name})
        if job['operation']=='batch':job['progress']={'completed':job['result'].get('completed',0),'total':job['result'].get('total',0)}
    def blender_tasks(self,project_id=None):
        if project_id:self.project(project_id)
        allowed={p['id'] for p in self.config.get('native',{}).get('projects',[]) if p.get('enabled')}
        if project_id:allowed.add(project_id)
        with self.lock:return {'jobs':[self.public_job(j) for j in sorted(self.jobs.values(),key=lambda j:j['created_at'],reverse=True) if j['engine']=='blender' and j['project_id'] in allowed and (project_id is None or j['project_id']==project_id)][:100]}
    def cancel_blender(self,ident):
        with self.lock:
            job=self.jobs.get(ident)
            if not job or job['engine']!='blender':raise ValueError('Unknown Blender task.')
            self.project(job['project_id'])
            if job['status'] in ('queued','running'):
                job['status']='cancelled'
                if job.get('_blender_started'):
                    process=self.blenders.pop(job['project_id'],None)
                    if process:
                        process.stop()
                        process.close()
                self.save_job(job)
            return self.public_job(job)
    def job_status(self,ident):
        with self.lock:
            if ident not in self.jobs:raise ValueError('Unknown native task.')
            self.project(self.jobs[ident]['project_id'])
            return self.public_job(self.jobs[ident])
    def artifact(self,ident,index):
        with self.lock:
            job=self.jobs.get(ident)
            ready=job and (job['status']=='succeeded' or job['status']=='failed' and job.get('result',{}).get('partial_success') is True)
            if not ready or type(index)is not int or not 0<=index<len(job['artifacts']):raise ValueError('Artifact is not available.')
            self.project(job['project_id'])
            file=self.root/'artifacts'/job['artifacts'][index]['file']
            if not re.fullmatch(ident+r'(?:-\d+)?(?:-output-\d+)?\.(png|jpg|jpeg|webp|glb|gltf|obj|vrm|blend|mp4|webm|json|wav|ogg|fbx|abc)',file.name) or not file.is_file():raise ValueError('Invalid artifact.')
            return file
    def running_blenders(self):
        with self.lock:
            return [ident for ident, process in self.blenders.items() if process.poll() is None]

    def stop_blender(self,project_id=None):
        with self.lock:
            if project_id is None:
                running=self.running_blenders()
                if len(running)>1:raise ValueError('Select the Blender project to stop.')
                project_id=next(iter(running),None)
            if any(j['engine']=='blender' and j['project_id']==project_id and j['status']=='running' for j in self.jobs.values()):
                raise ValueError('Wait for the current Blender operation to finish.')
            process=self.blenders.pop(project_id,None)
            if process:
                process.stop()
                process.close()
            return {'stopped':True}
