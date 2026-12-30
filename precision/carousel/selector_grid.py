"""Finite conformance test for the election function in the frozen source.

No hosts, keys, workload, module downloads or signing are needed. Requires Go
and Python 3.11+. This checks selector logic on synthetic views only.
"""
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from itertools import product
from hashlib import sha256
import subprocess, json, os

HERE = Path(__file__).resolve().parent
# Produce the same fields the real function logs under the consensus lock.
MAIN = r"""
func main() {
    in := json.NewDecoder(bufio.NewReader(os.Stdin))
    out := bufio.NewWriter(os.Stdout)
    defer out.Flush()
    enc := json.NewEncoder(out)
    for {
        var row struct{ Authors, Slots, Order, Voters []int; Retry int32 }
        err := in.Decode(&row)
        if err == io.EOF {return}
        if err != nil { panic(err) }
        var hist []carouselHead
        for i,a := range row.Authors {
            hist = append(hist, carouselHead{author:a,slot:int64(row.Slots[i])})
        }
        if err := enc.Encode(carouselSelect(hist,row.Retry,row.Order,row.Voters)); err != nil {panic(err)}
    }
}
"""

def samples():
    ranks=list(range(7))
    quorums=[[v for v in ranks if mask&(1<<v)] for mask in range(128) if mask.bit_count()>=5]
    # The three fixed public-key orders span monotone, reversed and mixed ranks.
    for order in [ranks,ranks[::-1],[3,6,2,0,4,1,5]]:
        for length in range(4):
            for authors in product(ranks,repeat=length):
                for steps in product([1,3],repeat=length):
                    slots=[sum(steps[:end]) for end in range(1,length+1)]
                    for retry in [0,1,2,6]:
                        for votes in quorums if length and retry==0 else [None]:
                            yield dict(Authors=authors,Slots=slots,Order=order,Voters=votes,Retry=retry)

def reference(case):
    authors,slots,order,voters=(case[x] for x in ('Authors','Slots','Order','Voters'))
    slot=(slots or [0])[-1]+1+case['Retry']
    if not voters:
        return (len(authors)+1,case['Retry'],slot,'rr',[],0,order,order[slot%7])
    # Use the most recent occurrence of each distinct author.
    last={u:i for i,u in enumerate(authors)}
    exclude=sorted(last,key=last.get,reverse=True)[:2]
    remaining=set(voters)-set(exclude)
    first=last[exclude[-1]] if len(exclude)==2 else 0
    ancestor=slots[first-1] if first else 0
    pool=sorted(remaining,key=order.index)
    if len(pool)<3:raise ValueError('candidate lower bound')
    return (len(authors)+1,case['Retry'],slot,'endorsers',exclude,ancestor,pool,pool[ancestor%len(pool)])

def main():
    src=HERE/'carousel.go'
    spec=json.loads((HERE/'protocol.json').read_bytes())
    if sha256(src.read_bytes()).hexdigest()!=spec['source'][src.name]:
        raise ValueError('different selector source')
    raw=src.read_text('utf8')
    # Copy the named types and the pure function verbatim, omitting only the
    # surrounding CometBFT state adapter. check.py tests the latter on traces.
    select=raw[raw.index('type carouselHead struct'):raw.index('// Called under the consensus state lock')]
    counts=Counter()
    with TemporaryDirectory() as d:
        d=Path(d)
        source=d/'main.go'
        source.write_text('package main\nimport ("bufio"; "encoding/json"; "io"; "os")\n'+select+MAIN,'utf8')
        exe=d/('select.exe' if os.name=='nt' else 'select')
        env=dict(os.environ,GO111MODULE='off',GOWORK='off',GOENV='off',GOTOOLCHAIN='local',GOPROXY='off',GOFLAGS='',CGO_ENABLED='0')
        env.pop('GOOS',None);env.pop('GOARCH',None)
        subprocess.run(['go','build','-o',exe,source],env=env,cwd=d,check=True)
        with (d/'inputs').open('wb') as ip:
            for row in samples():ip.write(json.dumps(row,separators=(',',':')).encode()+b'\n')
        with (d/'inputs').open('rb') as ip,(d/'choices').open('wb') as out:
            subprocess.run([exe],cwd=d,stdin=ip,stdout=out,check=True)
        with (d/'choices').open('rb') as out:
            for row,reply in zip(samples(),out,strict=True):
                result=json.loads(reply)
                got=(result['h'],result['r'],result['slot'],result['mode'],
                     result['removed'] or [],result['at'],result['pool'],result['leader'])
                if got!=reference(row):raise ValueError((row,result))
                counts[got[3]]+=1
    print(json.dumps(dict(total=sum(counts.values()),**counts),sort_keys=True))
if __name__=='__main__':
    main()

