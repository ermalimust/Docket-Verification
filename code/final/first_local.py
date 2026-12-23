"""Audit the interrupted first local comparison without filling missing trials."""
from pathlib import Path
import gl,subprocess,json,sys,argparse
from evaluate import emit,csvblob
from gl import read,readrun,need,sha

def audit(folder,write,node):
    pl=read(folder/'plan.json')
    need(pl==gl.plan(),'prototype or original collector changed')
    logs=list(map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()))
    need([[r['rep'],r['arm']]for r in logs]==pl['arms'][:len(logs)],'attempted prefix')
    failed=[];checked=[];seen=set()
    for r in logs:
        arm=r['arm'];rep=r['rep'];f=folder/r['file']
        need(f.name==f'{arm}{rep}.json.gz','record name')
        need(len(failed)<2,'unexpected continuation after failures')
        if r['status']=='failed':
            need(r['reason']=='ValueError' and not f.exists(),'no evidence from rejected capture')
            failed.append([rep,arm]);continue
        need(r['status']=='ok' and f.is_file() and sha(f)==r['sha256'],'trace')
        x=readrun(f);s=x['results'];version=x['version']
        need(version['profile']==arm and version['local'] and len(x['roles'])==7,'local profile')
        key=x['genesis']['state_root'];need(key not in seen,'genesis repeated');seen.add(key)
        need(s['lambda_target']==10 and s['parameters']['warmup_seconds']==20 and s['parameters']['measurement_seconds']==60,'profile')
        dt=s['timing']['measured_span_seconds']
        need(dt>=60,'window')
        for v in s['committed_height_boundary'].values():
            h=[int(o['height'])for o in v['observations']]
            need(len(h)==7 and min(h)==int(v['minimum'])and max(h)==int(v['maximum']),'measurement')
        nc=s['committed_count_boundary']
        need(nc['end']-nc['start']==nc['delta']and nc['delta']/dt==s['goodput_committed_per_s'],'admissions')
        records=sum(len(role['log'])-1 for role in x['roles'])
        signatures=sum(len(j['votes'])for role in x['roles']for j in role['log'][1:])
        if node:
            z=json.loads(subprocess.check_output(['node',gl.reg/'verify_cell.mjs',f]))
            need([z[k]for k in ('entries','checked_commit_signatures','observed_delta')]==[records,signatures,nc['delta']],'native replay')
        checked.append(dict(rep=rep,arm=arm,seconds=dt,heights=gl.count(s),admissions=nc['delta'],
                         height_rate=round(gl.count(s)/dt,6),admission_rate=round(nc['delta']/dt,6),
                         entries=records,signatures=signatures))
    need(failed==[[1,'G'],[3,'G']]and len(logs)==6 and len(checked)==4,'collector history')
    need({f.name for f in folder.glob('*.json.gz')}=={r['file']for r in logs if r['status']=='ok'},'unexpected journal')
    info=dict(planned=len(pl['arms']),attempted=len(logs),unstarted=len(pl['arms'])-len(logs),failed=failed,
              completed=len(checked),entries=sum(x['entries']for x in checked),signatures=sum(x['signatures']for x in checked))
    emit(folder,'summary.json',(json.dumps(info,indent=1)+'\n').encode(),write)
    emit(folder,'runs.csv',csvblob(checked),write)
    print(json.dumps(info))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('folder',type=Path);p.add_argument('--write',action='store_true');p.add_argument('--node',action='store_true')
    a=p.parse_args();audit(a.folder,a.write,a.node)
