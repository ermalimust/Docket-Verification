"""Check final T campaigns as an exclusive, disjoint cohort. Run from this
directory or from the root of the extracted verification archive. This does
not execute the network. Pass --native to also check signed native commits.
"""
from pathlib import Path
from collections import Counter
import sys,json,gzip,hashlib,argparse,csv
here=Path(__file__).resolve().parent
code=here.parent/'recovery3'
sys.path.insert(0,str(code))
from audit import need,aggregate,H,native_id
from paths import measure
from extended import matrix,gaps
from rolling import schedule
def read(p):return json.loads(p.read_bytes())
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def single(xs,k):
    one,=[v for v in xs if v['action']==k]
    return one
def paired(x,name,r):
    ops=x['actions'];height=5;active=single(ops,'reconnected')['members']
    q=2*x['n']//3+1
    need(q==len(set(active)),'size of restarted cohort')
    need([v['node'] for v in ops if v['action']=='restart' and v['at_ms']<single(ops,'decided-before-return')['at_ms']]==[],'premature return')
    need(len([v for v in ops if v['action']=='terminate' and v['at_ms']<=single(ops,'all-stopped')['at_ms']])==2*x['n'],'outage coverage')
    need(len([v for v in ops if v['action']=='proof-held'])==int(name=='repeat'),'hold')
    if name=='repeat':
        start=single(ops,'proof-held')['at_ms'];end=single(ops,'proof-released')['at_ms']
        need(single(ops,'reconnected')['at_ms']<start<end<single(ops,'decided-before-return')['at_ms'] and end-start>=1590,'hold interval')
    r['quorum_nodes']+=q;r['withheld']+=x['n']-q
    for i in active:
        events=[v for v in x['events'][i] if v['h']==height]
        gate=next(j for j,v in enumerate(events)if v['event']=='barrier-open')
        timed=[v for v in events if v['event']=='expiry' and v['r']==0]
        need(len(timed)==1 and timed[0]in events[:gate],'expiry count')
        need(not any(v['event']=='intent-collision' for v in events),'slot rejection')
        sealed=single(ops,'all-stopped')['sealed'][active.index(i)]['guard']['Head']['Entries'][-1]
        again=[v['data'] for v in events[gate+1:] if v['event']=='duplicate-expiry' and v['r']==0]
        for v in again:
            need(v['first']==sealed and v['first']['Sign']==v['again']['Sign'] and not v['replay'],'different timeout digest')
            r['duplicate_callbacks']+=1
            r['changed_view']+=int(v['first']!=v['again'])
        r['nodes_with_duplicate']+=int(bool(again))
def audit(root,native=None):
    f=read(root/'freeze.json')
    for name,h in f['files'].items():need(sha(code/name)==h,'frozen source '+name)
    counts=Counter();methods={};seen=set();by_size={};unplanned=[]
    for name in ('final','cohort','repeat','rolling','lag'):
        folder=root/name;p=read(folder/'plan.json')
        need(p['build']==f['build'] and p['profile']==f['profile']=='T-3','wrong build')
        need(p['runner']==f['files']['run.py'] and all(h==f['files'][k]for k,h in p['scripts'].items()),'driver')
        if name in ('cohort','repeat'):need(p['pause_proof']==(name=='repeat'),'mixing cohort arms')
        if name=='lag':need(p['probe']==sha(here/'lag.py') and p['modes']==['one-held']*12,'lag probe')
        if name=='rolling':need(p['schedule']==[schedule(n,k)for n,_,k in p['matrix']],'schedule')
        arm={'cohort':'mixed-cohort','repeat':'mixed-cohort','lag':'after-finalize','rolling':'rolling'}.get(name)
        want=[[n,c,r]for r in range(1,7 if name=='lag' else 4)for n in (4,7)for c in (matrix[n]+list(gaps)if not arm else [arm])]
        need(p['matrix']==want,'matrix differs')
        rows,s=aggregate(folder,native)
        need(read(folder/'summary.json')==s,'summary mismatch')
        with (folder/'trials.csv').open(encoding='utf8',newline='')as fd:
            need(list(csv.DictReader(fd))==[{k:str(v)for k,v in row.items()}for row in rows],'rows mismatch')
        more=measure(folder)
        need(read(folder/'paths.json')==more,'prefix audit mismatch')
        r=Counter({k:v for k,v in s.items() if isinstance(v,int)})
        r.update({k:v for k,v in more.items() if isinstance(v,int) and k!='heights'})
        if name=='final':need(more['locks_with_prevotes']==s['lock_resumed'],'signed lock support')
        for z in rows:
            x=json.loads(gzip.decompress((folder/z['file']).read_bytes()))
            epoch=H('epoch',x['rules'])
            need(epoch not in seen,'epoch reused between trials');seen.add(epoch)
            if name in ('cohort','repeat'):paired(x,name,r)
            if name=='lag':
                entered=single(x['actions'],'entered')['height'];voted=single(x['actions'],'voted')['height']
                need(6<=entered<=voted<z['heights'],'delayed re-entry')
                r['entry_'+str(entered)]+=1;r['voted_'+str(voted)]+=1
            if name=='rolling':r['confirmed_returns']+=len(x['rolling'])
            if name=='final' and z['scenario'].startswith('gap-'):r['integrated_tails']+=1
            if name=='final' and z['scenario']=='no-quorum':r['threshold_holds']+=1
            if name=='final' and z['scenario']=='lock-conflict':r['conflicts']+=1
            by_size.setdefault(name+'-'+str(z['n']),Counter()).update({k:z[k]for k in ('heights','peer_states','interrupted','lock_resumed','quarantined')})
        for j in map(json.loads,(folder/'runs.ndjson').read_bytes().splitlines()):
            if j['status']!='ok':unplanned.append([name,j['n'],j['case'],j['rep']])
        need(r['completed']==r['trials'] and r['completed']==s['completed'],'trial count')
        methods[name]=dict(r);counts.update(r)
    o=read(root/'origin.json')
    need(o['test_sha256']==sha(here/'origin_test.go')and {x['name']for x in o['traces']}=={f'4_lock-conflict_{k}.json.gz'for k in (1,2,3)}and len(o['traces'])==3,'origin overlay')
    for t in o['traces']:
        need(t['sha256']==sha(root/'final'/t['name'])and len(set(t['passed']))==9,'origin fixture')
    return dict(validator=f['build']['binaries']['recovery.exe'],unique_epochs=len(seen),failed=unplanned,by_campaign=methods,by_size=by_size,total=counts)
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--folder',type=Path,default=here.parents[1]/'evidence/recovery3')
    p.add_argument('--native',type=Path);p.add_argument('--write',action='store_true')
    a=p.parse_args();result=audit(a.folder,a.native);saved=a.folder/'combined.json'
    if a.write:saved.write_bytes((json.dumps(result,indent=2)+'\n').encode())
    else:need(read(saved)==result,'combined results differ')
    print(json.dumps(result['total']))
