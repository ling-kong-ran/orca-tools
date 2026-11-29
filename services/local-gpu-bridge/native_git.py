"""Fixed Git operations for an approved local render mirror. No shell API."""
import os,pathlib,re,subprocess,time

class ProjectGit:
    def __init__(self,control,project,root):
        self.control=control;self.project=project;self.root=root
        self.settings=project.get('git',{})
        self.exe=control.config.get('native',{}).get('git_executable','git')
        self.remote=self.settings.get('remote','origin');self.branch=self.settings.get('branch','main')
        if not self.settings.get('enabled'):raise ValueError('Git access is disabled for this project.')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]{0,63}',self.remote) or not isinstance(self.branch,str) or self.branch.startswith('-') or '..' in self.branch or any(c in self.branch for c in '\\:~^?*['):raise ValueError('Invalid configured Git remote or branch.')
        top=self.run(['rev-parse','--show-toplevel']).decode('utf-8').strip()
        if pathlib.Path(top).resolve()!=root.resolve():raise ValueError('Git repository must match the approved project root.')
        self.run(['check-ref-format','refs/heads/'+self.branch])
    def run(self,args,timeout=30):
        env={k:v for k,v in os.environ.items() if not k.upper().startswith('GIT_') and not any(t in k.upper() for t in ('TOKEN','SECRET','CREDENTIAL','PASSWORD','ORCA_','CLAUDE_'))}
        # The VPS uses UTC. Never inherit the Windows wall-clock zone for Git
        # diagnostics or future commands. This does not rewrite commit objects.
        env.update(TZ='UTC0',GIT_TERMINAL_PROMPT='0',GCM_INTERACTIVE='Never',GIT_OPTIONAL_LOCKS='0',SSH_ASKPASS_REQUIRE='never',GIT_PAGER='cat')
        nohooks=self.control.root/'git-no-hooks';nohooks.mkdir(exist_ok=True)
        command=[self.exe,'-c','core.hooksPath='+str(nohooks),'-c','log.date=iso-strict-local','-c','core.fsmonitor=false','-c','core.longpaths=true','-c','submodule.recurse=false','-C',str(self.root),*args]
        for attempt in range(4):
            result=subprocess.run(command,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=timeout,creationflags=0x08000000 if os.name=='nt' else 0)
            transient=args[0]=='reset' and result.returncode and any(s in result.stderr.lower() for s in (b'unable to unlink',b'being used by another process',b'invalid argument'))
            if not transient or attempt==3:break
            time.sleep(attempt+1)
        if result.returncode:
            import logging;logging.error('Local Git operation %s failed: %s',args[0],result.stderr.decode('utf-8',errors='replace')[-3000:])
            raise ValueError('Local Git operation failed. Check the local Git log, credentials and configured branch.')
        return result.stdout
    def names(self,args):return [p.decode('utf-8') for p in self.run(args).split(b'\0') if p]
    def status(self):
        # A clone made before the first remote push has an unborn HEAD. This is
        # a valid mirror awaiting its first fetch, not a credential failure.
        head=self.run(['rev-parse','--revs-only','HEAD']).decode().strip() or None
        changes=['diff','--name-only','-z','HEAD'] if head else ['diff','--cached','--name-only','-z']
        return {'branch':self.run(['branch','--show-current']).decode().strip(),'head':head,'tracked_changes':len(self.names(changes)),'untracked_files':len(self.names(['ls-files','--others','--exclude-standard','-z'])),'remote':self.remote,'target_branch':self.branch,'auto_pull_before_render':self.settings.get('auto_pull_before_render',False)}
    def file(self,relative):
        parts=pathlib.PurePosixPath(relative).parts
        if not parts or relative.startswith('/') or '\\' in relative or ':' in relative or any(p in ('.','..','.git') for p in parts):raise ValueError('Unsafe Git project path.')
        file=self.root.joinpath(*parts)
        for p in [file,*file.parents]:
            if p==self.root:break
            if p.is_symlink() or p.exists() and getattr(p.stat(),'st_file_attributes',0)&0x400:raise ValueError('Git mirror contains a link or reparse point.')
        if not file.resolve().is_relative_to(self.root.resolve()):raise ValueError('Git path escapes the approved project.')
        return file
    def fetch(self):
        self.run(['fetch','--no-tags','--',self.remote,'+refs/heads/'+self.branch+':refs/remotes/'+self.remote+'/'+self.branch],timeout=600)
        return self.run(['rev-parse','refs/remotes/'+self.remote+'/'+self.branch]).decode().strip()
    def branch_options(self):
        current = self.run(['branch', '--show-current']).decode().strip()
        rows = self.run(['ls-remote', '--heads', '--', self.remote]).decode().splitlines()
        prefix = 'refs/heads/'
        branches = [ref[len(prefix):] for row in rows
                    if (ref := row.partition('\t')[2]).startswith(prefix)]
        return {'branch': current, 'target_branch': self.branch, 'branches': branches}

    def require_clean(self):
        if self.run(['status', '--porcelain=v1', '--untracked-files=no']):
            raise ValueError('Commit or stash tracked changes before switching branches.')

    def prepare_switch(self, branch):
        if not isinstance(branch, str) or not 1 <= len(branch) <= 200 or branch.startswith('-') or branch in ('HEAD', '@'):
            raise ValueError('Select a valid remote branch.')
        self.run(['check-ref-format', 'refs/heads/' + branch])
        self.require_clean()
        before = self.status()
        if not before['head'] or not before['branch']:
            raise ValueError('Check out an existing local branch before switching this project.')
        local_ref = 'refs/heads/' + branch
        remote_ref = 'refs/remotes/' + self.remote + '/' + branch
        self.run(['fetch', '--no-tags', '--', self.remote, '+' + local_ref + ':' + remote_ref], timeout=600)
        target = self.run(['rev-parse', remote_ref]).decode().strip()
        local = self.run(['rev-parse', '--revs-only', local_ref]).decode().strip()
        if local and local != target:
            base = self.run(['merge-base', '--all', local, target]).decode().splitlines()
            if local not in base:
                raise ValueError('The target local branch has commits absent from the remote. Reconcile it before switching.')
        paths = self.names(['ls-tree', '-rz', '--name-only', target])
        for path in paths:
            self.file(path)
        return before, target, paths

    def checkout_branch(self, branch, revision):
        self.require_clean()
        try:
            # -B updates the branch only after a successful checkout. Preserve
            # ignored files as well as ordinary untracked files on collisions.
            self.run(['checkout', '--no-guess', '--no-overwrite-ignore', '-B', branch, revision], timeout=300)
        except ValueError:
            raise ValueError('Git could not switch branches. Check for conflicting local files, open editors or linked worktrees.') from None

    def pull(self,ident=None):
        before=self.status();target=self.fetch();ref='refs/remotes/'+self.remote+'/'+self.branch
        if before['branch']!=self.branch:raise ValueError('Local branch differs from the configured render branch. Select the matching branch locally first.')
        changed=self.names(['diff','--name-only','-z','HEAD'] if before['head'] else ['diff','--cached','--name-only','-z'])
        # Validate changed and incoming paths before overwriting the render mirror.
        # Local changes are disposable; no archive, patch or backup ref is created.
        for name in changed:self.file(name)
        for name in self.names(['ls-tree','-rz','--name-only',ref]):
            file=self.file(name)
            if file.is_dir():
                for item in file.rglob('*'):self.file(item.relative_to(self.root).as_posix())
        if before['head']==target and not changed:return {'updated':False,'head':target,'tracked_changes_discarded':0,'backup_created':False}
        self.run(['reset','--hard',ref],timeout=300)
        if self.run(['rev-parse','HEAD']).decode().strip()!=target:raise ValueError('Git update could not be verified.')
        return {'updated':True,'head':target,'previous_head':before['head'],'backup_created':False,'tracked_changes_discarded':len(changed),'untracked_files_preserved_unless_obstructing_remote':True}

def git_for(control,project,root):return ProjectGit(control,project,root)
