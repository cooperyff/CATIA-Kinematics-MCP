"""Confirm discovery and guarded live calls from *an ephemeral* Codex app-server (no config changes)."""
from pathlib import Path
import json,queue,sys,subprocess,threading,time
if __name__ != '__main__':
    raise RuntimeError('Run this integration check as a standalone test')
here=Path(__file__).resolve().parent
root=here.parent
sys.path.insert(0,str(root))
from codex_setup import cli, override, check, NAME
name=NAME
registered='--registered' in sys.argv
if registered:
    check()
config=[] if registered else ['-c',override()]
errors=subprocess.DEVNULL
proc=subprocess.Popen([*cli(),*config,'app-server'],cwd=root,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=errors,text=True,encoding='utf8',bufsize=1)
inbox=queue.Queue()
def feed():
    try:
        for text in proc.stdout:
            inbox.put(json.loads(text))
    finally:inbox.put(None)
threading.Thread(target=feed,daemon=True).start()
counter=0
def request(method,params=None,notify=False):
    global counter
    counter+=1
    d={'method':method,'params':params or {}}
    if not notify:d['id']=counter
    proc.stdin.write(json.dumps(d)+'\n')
    proc.stdin.flush()
    if notify:return
    deadline=time.monotonic()+160
    while time.monotonic()<deadline:
        msg=inbox.get(timeout=deadline-time.monotonic())
        if msg is None:raise RuntimeError('Connection closed')
        if msg.get('id')==counter and 'method' not in msg:
            if 'error' in msg:raise RuntimeError(msg['error'])
            return msg['result']
        if msg.get('method') and 'id' in msg:raise RuntimeError('Interactive approval requested: '+msg['method'])
    raise RuntimeError('app-server timeout')
def tool(key,**kwargs):
    result=request('mcpServer/tool/call',dict(server=name,threadId=tid,tool=key,arguments=kwargs))
    if result.get('isError'):raise ValueError(str(result)[:450])
    print('tool ok',key,flush=True)
    return result['structuredContent']
try:
    request('initialize',{'clientInfo':{'name':'b32_motion_check','title':'B32 motion check','version':'0.4.0'}})
    request('initialized',notify=True)
    data=request('thread/start',{'ephemeral':True,'cwd':str(root)})
    tid=data['thread']['id']
    print('Codex thread ready', 'registered user config' if registered else 'temporary override')
    status=request('mcpServerStatus/list',dict(serverName=name,threadId=tid,detail='toolsAndAuthOnly'))
    server,=[s for s in status['data'] if s['name']==name]
    print('Discovered',server['name'],list(server['tools']))
    from live_mcp import TOOLS
    if set(server['tools'])!=TOOLS:raise RuntimeError('Unexpected tool set')
    report={'cli':subprocess.check_output([*cli(),'--version'],text=True).strip(),'scope':('registered server, ephemeral thread' if registered else 'ephemeral only, CLI -c; no config edit'),
            'server':name,'tool_names':sorted(server['tools']),'health':tool('kin_capabilities')}
    if Path(report['health']['workspace']).resolve()!=root/'workspace':raise RuntimeError('Unexpected MCP workspace')
    if not report['health']['catia']['authorized']['KIN.prd']:raise RuntimeError('KIN not authorized')
    if '--native-dmu' in sys.argv:
        from native_live import run
        report['native']=run(tool,capture='--capture' in sys.argv)
        report['passed']=True
        path=root/'workspace'/('codex_native_dmu_'+str(time.time_ns())+'.json')
        with path.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,ensure_ascii=False,allow_nan=False)
        print('PASS live Codex native DMU',path)
    elif '--linkage-copies' in sys.argv:
        from trajectory_copies import run
        report['copies']=run(tool)
        report['passed']=True
        path=root/'workspace'/('codex_linkage_copies_'+str(time.time_ns())+'.json')
        with path.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,ensure_ascii=False,allow_nan=False)
        print('PASS live Codex copied linkages',path)
    elif '--trajectories' in sys.argv:
        from trajectory_live import exercise
        for kind in ('revolute','prismatic','four_bar','serial_2r'):
            report[kind]=exercise(tool,kind)
        report['passed']=True
        path=root/'workspace'/('codex_trajectories_'+str(time.time_ns())+'.json')
        with path.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,ensure_ascii=False,allow_nan=False)
        print('PASS live Codex trajectories',path)
    elif '--studies' in sys.argv:
        from codex_study import check_one
        for kind in ('revolute','prismatic'):
            report[kind]=check_one(tool,kind)
        report['passed']=True
        path=root/'workspace'/('codex_studies_'+str(time.time_ns())+'.json')
        with path.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,ensure_ascii=False,allow_nan=False)
        print('PASS live Codex studies',path)
    elif '--verify' in sys.argv:
        demo=tool('kin_create_demo',kind='hinge',lever_mm=100.)
        lease=demo.pop('lease')
        report['demo']=demo
        try:
            report['mechanisms']=tool('kin_list_mechanisms',document=demo['document'])
            info=tool('kin_inspect',document=demo['document'])
            report['info']=info
            mover,=[i for i,k in enumerate(info['mechanism']['members'],1) if k!=info['mechanism']['fixed']]
            report['driven']=tool('kin_drive',lease=lease,angle_deg=30.)
            report['pose']=tool('kin_read_pose',document=demo['document'],member=mover)
            assert abs(report['pose']['placement'][1]-0.5)<1e-6
            report['sweep']=tool('kin_sweep',lease=lease,angles_deg=list(range(0,91,3)),capture=True)
            assert report['sweep']['count']==31 and report['sweep']['max_error_mm']<1e-5
            assert report['sweep']['restore_commands']==[30.]
            report['home']=tool('kin_restore',lease=lease)
        finally:
            report['verified']=tool('kin_finish_demo',lease=lease)
        assert report['verified']['reopened'] and report['verified']['checked_zero']
        path=root/'workspace'/('codex_'+str(time.time_ns())+'.json')
        with path.open('x',encoding='utf8') as f:json.dump(report,f,indent=2,ensure_ascii=False)
        print('PASS live Codex client',path)
    else:print('PASS discover and read license',report['health']['catia'],report['health']['workspace'])
finally:
    proc.stdin.close()
    try:proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.terminate()
        proc.wait(timeout=10)
