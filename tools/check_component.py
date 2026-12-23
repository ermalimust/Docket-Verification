"""Regenerate component times, balancing order and checking input equivalence."""
from check_clients import ROOT,require,export,digest
import statistics as st,json
from collections import Counter
d=ROOT/'evidence/component'
def run():
    cells=[];trials=[];result=[];scripts=set();control=set()
    methods=['empty','regular','once','old_image','new_image']
    for j in range(1,5):
        data=[json.loads(x) for x in (d/f'run{j}.ndjson').read_bytes().splitlines()]
        h=data[0];r=data[1:]
        require(h['rep']==j and h['blocks']==400 and h['cycles']==20 and h['prepared_blocks_compared']==1600,'coverage')
        require(h['driver']==digest((ROOT/'code/component.mjs').read_bytes()),'fixture changed')
        require(h['reference']==digest((ROOT/'code/experiments/code/reference_model/reference_model.mjs').read_bytes()),'reference drift')
        require(len(r)==4 and [t['g'] for t in r]==h['order'] and sorted(h['order'])==[1,4,8,16],'histories')
        require(all(len({x[k] for x in r})==1 for k in ['proposer','identical_except_lists','schedule']),'configuration or scheduler difference')
        require(all(len({x[k] for x in r})==4 for k in ['predecessor','post','bytes']),'history variation')
        scripts.add(h['counterfactual']);control.add(h['probe'])
        for pos,t in enumerate(r):
            n=t['n']
            require(t['blocks']==400 and t['g']*400==n and t['credit']==6400 and t['probe_count']==16,'control workload')
            a=dict(rep=j,before=n,position=pos+1,image_bytes=t['bytes'])
            obs=t['data']
            require(len(obs)==100 and {o[0] for o in obs}==set(range(20)),'duration count')
            for i in range(20):
                sub=[(k,v) for z,k,v in obs if z==i]
                require(set(k for k,v in sub)==set(methods) and len(sub)==5,'treatment')
                shift=(i+10+j-1)%5
                order=[methods[(v+shift)%5] for v in [0,1,4,2,3]]
                if ((i+10)//5)%2:order.reverse()
                require([k for k,v in sub]==order and all(v>0 for k,v in sub),'timing order')
            for k in methods:
                durations=[v/1e6 for i,b,v in obs if b==k]
                require(len(durations)==20,'replications')
                a[k]=st.median(durations)
            a['image_delta']=a['new_image']-a['old_image']
            a['once_reduction_pct']=100*(1-a['once']/a['regular'])
            cells.append(a)
    require(len(scripts)==1 and len(control)==4,'control fingerprints')
    for n in [400,1600,3200,6400]:
        samples=[x for x in cells if x['before']==n]
        require(sorted(x['position'] for x in samples)==[1,2,3,4],'position')
        z=dict(before=n,runs=4,repeats_per_run=20)
        for k in ['image_bytes']+methods+['image_delta','once_reduction_pct']:
            for fn in (st.median,min,max):z[k+'_'+fn.__name__]=fn(x[k] for x in samples)
        result.append(z)
        print(n,*[round(z[k+'_median'],4) for k in ['image_bytes']+methods+['image_delta','once_reduction_pct']])
    export(ROOT/'evidence/tables/component_runs.csv',cells)
    export(ROOT/'evidence/tables/component.csv',result)
if __name__=='__main__':run()
