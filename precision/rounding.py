"""Compare reward allocation with the accepted work held fixed.
View the old measurements as context. Never pool across designs.
"""
from pathlib import Path
from collections import Counter
import argparse,base64,csv,gzip,hashlib,json
root=Path(__file__).resolve().parent
def checked(f,h):
    a=f.read_bytes()
    assert hashlib.sha256(a).hexdigest()==h
    return json.loads(gzip.decompress(a))
def decode(v):return json.loads(base64.b64decode(v,validate=True))
def earlier():
    folder,=list((root.parent/'regional/results').glob('long-*/records'))
    counts=Counter()
    for raw in (folder/'runs.ndjson').read_bytes().splitlines():
        v=json.loads(raw)
        assert v['status']=='ok' and v['seconds']==24
        row=checked(folder/v['file'],v['sha256'])
        eligible=[b for b in row['Blocks'] if 0<=b['Us']<=24000000]
        counts['all']+=len(row['Blocks'])
        counts['in_window']+=len(eligible)
        assert all(b['Round']==0 for b in row['Blocks'])
        if v['arm']!='T' or v['rate']!=512:continue
        inputs=checked(folder/('input-%d.json.gz'%v['rep']),v['fixture'])['inputs']
        state=decode(row['Initial'])
        assert state['baseline']==1 and state['cap']==64
        work={a['address']:a['work']for a in state['validators']}
        assert len(work)==4 and not any(work.values())
        seen=set()
        for b in eligible:
            weights={1+min(64,v) for v in work.values()}
            counts['initial' if weights=={1}else 'full' if weights=={65}else 'unequal' if len(weights)>1 else 'other']+=1
            for index in (b['Users'] or []):
                assert index not in seen
                seen.add(index)
                u=decode(inputs[index]);work[u['subject']]+=u['amount']
            assert len(seen)==b['Accepted']
    assert counts==dict(initial=7,full=147,unequal=4,all=3524,in_window=3013)
    return dict(counts)
def period(folder,rho):
    result=Counter();series=[]
    with (folder/'tables'/'periods.csv').open(encoding='utf8',newline='')as f:
        for row in csv.DictReader(f):
            if row['suite']!='compare' or row['arm']!='work':continue
            assert (row['n'],row['rate'],row['seconds'],row['budget'])==('4','512','32','3')
            n=int(row['count'])
            result['blocks']+=n
            weights=list(map(int,row['weights'].split()))
            if int(row['first'])==1:
                assert weights==[rho]*4
                continue
            units=[2*v for v in map(int,row['previous_by_address'].split())]
            assert len(units)==4 and sum(units)>=3
            def bonus(r):
                return [3*r*v//sum(units)for v in units]
            assert weights==[rho+v for v in bonus(rho)]
            result['post']+=n
            if len(set(weights))>1:result['unequal']+=n
            if row['complete']=='1':result['full_periods']+=1
            b1=bonus(1);b16=bonus(16)
            assert sum(b16)>=16*sum(b1)
            series.append(dict(group=int(row['group']),first=int(row['first']),in_window=n,
                               admitted=units,bonus1=b1,bonus16=b16,
                               issued1=sum(b1),issued16=sum(b16),slots=int(row['beneficiary_slots'])))
    result['settlements']=len(series)
    result['recipients1']=sum(v>0 for q in series for v in q['bonus1'])
    result['recipients16']=sum(v>0 for q in series for v in q['bonus16'])
    for r in (1,16):
        result['issued'+str(r)]=sum(z['issued'+str(r)]for z in series)
        result['available'+str(r)]=len(series)*3*r
    assert len({q['group']for q in series})==4
    return dict(counts=dict(result),periods=series)
def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--record',action='store_true')
    parser.add_argument('--historical',action='store_true')
    a=parser.parse_args()
    if not __debug__:raise RuntimeError("Do not disable assertions.")
    doc=dict(cumulative=earlier(),rho1=period(root.parent/'period',1))
    c=doc['rho1']['counts'];assert c['blocks']==324 and c['unequal']==269
    if not a.historical:
        doc['rho16']=period(root,16)
        out=root/'rounding.json'
        if a.record:
            with out.open('x',encoding='utf8',newline='\n')as f:json.dump(doc,f,indent=2);f.write('\n')
        else:assert json.loads(out.read_bytes())==doc
    for k,z in doc.items():print(k,z.get('counts',z))
if __name__=='__main__':main()

