'use strict';
const path=require('node:path'),os=require('node:os'),fs=require('node:fs'),cp=require('node:child_process');

// Orca intentionally omits APPDATA and LOCALAPPDATA from its worker environment.
// Resolve user folders without relying on those variables; do not alter the host environment.
function windowsRuntime(env=process.env,execPath=process.execPath,home=os.homedir()) {
  const local=env.LOCALAPPDATA||path.join(home,'AppData','Local');
  const roaming=env.APPDATA||path.join(home,'AppData','Roaming');
  const windows=env.SystemRoot||env.SYSTEMROOT||env.WINDIR||'C:\\Windows';
  const system=path.join(windows,'System32');
  const candidates=[path.join(path.dirname(execPath),'resources','bin','orca.exe'),
    path.join(local,'Programs','orca','resources','bin','orca.exe')];
  const cli=candidates.find(file=>fs.existsSync(file));
  if(!cli)throw Error('Cannot locate the Orca CLI. Reinstall Orca with its command-line tools.');
  const childEnv={...env,USERPROFILE:env.USERPROFILE||home,HOME:env.HOME||home,
    LOCALAPPDATA:local,APPDATA:roaming,SystemRoot:windows,
    // Windows OpenSSH exits with code 255 even for -V if PROGRAMDATA is absent.
    PROGRAMDATA:env.PROGRAMDATA||path.join(path.parse(windows).root,'ProgramData')};
  // These belong to the plugin IPC/Electron worker, not the spawned CLI or OS tools.
  for(const key of ['ELECTRON_RUN_AS_NODE','NODE_CHANNEL_FD','NODE_CHANNEL_SERIALIZATION_MODE','NODE_UNIQUE_ID'])delete childEnv[key];
  return {home,local,cli,childEnv,browserArgs:['url.dll,FileProtocolHandler'],ssh:path.join(system,'OpenSSH','ssh.exe'),
    keygen:path.join(system,'OpenSSH','ssh-keygen.exe'),browser:path.join(system,'rundll32.exe'),
    explorer:path.join(windows,'explorer.exe')};
}
async function launch(executable,args,env) {
  const child=cp.spawn(executable,args,{env,windowsHide:true,stdio:'ignore',detached:true});
  await new Promise((resolve,reject)=>{child.once('error',reject);child.once('spawn',resolve);});
  child.unref();
}
function platformRuntime(env=process.env,execPath=process.execPath,home=os.homedir(),platform=process.platform){
  if(platform==='win32')return windowsRuntime(env,execPath,home);
  const mac=platform==='darwin',p=path.posix;
  const local=mac?p.join(home,'Library/Application Support'):env.XDG_DATA_HOME||p.join(home,'.local/share');
  const config=mac?local:env.XDG_CONFIG_HOME||p.join(home,'.config');
  const resources=[process.resourcesPath,p.resolve(p.dirname(execPath),mac?'../Resources':'resources'),
    ...(mac?['/Applications/Orca.app/Contents/Resources',p.join(home,'Applications/Orca.app/Contents/Resources')]:
      ['/opt/Orca/resources','/opt/orca/resources','/usr/lib/orca/resources'])].filter(Boolean);
  const cli=resources.flatMap(root=>['orca','orca-ide'].map(name=>p.join(root,'bin',name))).find(f=>fs.existsSync(f));
  if(!cli)throw Error('Orca CLI missing from the desktop installation.');
  const childEnv={...env,HOME:home,ORCA_USER_DATA_PATH:env.ORCA_USER_DATA_PATH||p.join(config,'orca')};
  for(const key of ['ELECTRON_RUN_AS_NODE','NODE_CHANNEL_FD','NODE_CHANNEL_SERIALIZATION_MODE','NODE_UNIQUE_ID'])delete childEnv[key];
  const browser=mac?'/usr/bin/open':'xdg-open';
  return {home,local,cli,childEnv,ssh:'ssh',keygen:'ssh-keygen',browser,explorer:browser,browserArgs:[]};
}
module.exports={windowsRuntime,platformRuntime,launch};
