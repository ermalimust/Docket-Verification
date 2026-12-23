"""Time four-process startup on identical verified height prefixes, Windows.
Run from project root. No requests are submitted to these measurement clusters.
The single 2,000-height run which supplies the shared files is not a timing sample.
"""
from pathlib import Path
import json,time,sys,itertools,subprocess,shutil,statistics,random
import regress as r
import os
from concurrent.futures import ThreadPoolExecutor,wait
class TimedLocal(r.Local):
    # Wait for actual listen() callbacks on the dedicated child pipes. Polling
    # an unopened loopback socket has a multi-second backoff on this system.
    def launch(self):
        r.ports_free(self.port)
        with ThreadPoolExecutor(max_workers=4) as pool:
            start=time.perf_counter_ns()
            for name in r.ids:
                cmd=[r.node,'experiments/code/bft_prototype/replica.mjs','--config',str(self.rd/(name+'.config.json'))]
                self.children.append(subprocess.Popen(cmd,cwd=self.work,env={**r.env,'ACCUCHAIN_CONTROL_TOKEN':self.token},
                    stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.PIPE))
            watchers=[pool.submit(c.stdout.readline) for c in self.children]
            _,late=wait(watchers,timeout=90)
            if late:
                for c in self.children:
                    if c.poll() is None:c.terminate()
                raise RuntimeError('startup timed out')
            ready=time.perf_counter_ns()
            for n,p in zip(r.ids,watchers):
                event=json.loads(p.result())
                r.must(event['status']=='READY' and event['identity_id']==n,'listen callback')
            data=[self.call(i,'status') for i in range(4)]
            finish=time.perf_counter_ns()
            for c in self.children:c.stdout.close()
            return data,ready-start,finish-start
def make_fixture(work):
    r.check_clean(work,True,1)
    folder=work/'experiments'/r.base/'run'
    data={}
    for n in r.ids:
        d=folder/n
        j=(d/'decisions.ndjson').read_bytes().splitlines(keepends=True)
        events=(d/'events.ndjson').read_bytes().splitlines(keepends=True)
        idx=[i for i,e in enumerate(events) if b'"type":"COMMITTED"' in e]
        r.must(len(j)==2001 and len(idx)==2000,'input count')
        cfg=json.loads((folder/(n+'.config.json')).read_bytes())
        data[n]=(cfg,j,events,idx)
    r.extract(work/'prior',False)
    helper="""import fs from "node:fs";
import {finalizeCommittedBlock, currentProposer} from "./experiments/code/reference_model/reference_model.mjs";
const home=process.argv[2], out=process.argv[3];
let state=JSON.parse(fs.readFileSync(home+"/v1.config.json","utf8")).genesis_state;
let rows=fs.readFileSync(home+"/v1/decisions.ndjson","utf8").trim().split("\\n").slice(1).map(JSON.parse);
for (const r of rows) {
  state=finalizeCommittedBlock(state, r.proposal.body);
  if(state.state_root!==r.state_root)throw new Error("root mismatch");
  if (["100","1190","2000"].includes(state.height)) {
    fs.writeFileSync(out+"/"+state.height+".json", JSON.stringify(state,null,2)+"\\n");
    console.log(JSON.stringify({height:state.height,next:currentProposer(state)}));
  }
}
"""
    (work/'image.mjs').write_text(helper,encoding='utf8')
    output=r.run(work,['image.mjs',str(folder),str(work)])
    who={int(x['height']):x['next'] for x in map(json.loads,output.splitlines())}
    r.must(who[1190]=='v4' and who[2000]=='v1','next author')
    return data,who
def bench(work,data,who,h,op,rep,k):
    old=op=='image'
    base=work/'prior' if old else work
    with r.tempdir() as tmp:
        rd=Path(tmp)
        state=(work/f'{h}.json').read_bytes()
        r.must(json.loads(state)['state_root']==r.truth[h-1][4],'wrong image')
        sz=0
        for n,(cfg,j,ev,idx) in data.items():
            d=rd/n
            d.mkdir()
            config={**cfg,'data_dir':str(d),'auto_drive_until_height':str(h)}
            (rd/(n+'.config.json')).write_text(json.dumps(config),encoding='utf8')
            (d/'events.ndjson').write_bytes(b''.join(ev[:idx[h-1]+1]))
            if op!='rebuild':(d/'state.json').write_bytes(state)
            if not old:
                prefix=b''.join(j[:h+1]);sz+=len(prefix)
                (d/'decisions.ndjson').write_bytes(prefix)
        net=TimedLocal(base,rd)
        try:
            rows,ready,elapsed=net.launch()
            r.must(all(x.get('ready') and x['state_root']==r.truth[h-1][4] and
                int(x['height'])==h and x['authorization_hash']==r.orig['authorization_hash'] and
                x['current_proposer']==who[h] and x['consumed_nullifiers']==4 for x in rows),'wrong status')
            if not old:r.must(all(x['persisted_height']==x['journal_height']==str(h) for x in rows),'storage mismatch')
            r.must(all(b==state for b in r.disk(rd)),'image mismatch')
        finally:net.stop()
        for n in r.ids:
            e=r.records((rd/n/'events.ndjson').read_bytes())
            r.must([r.seqkey(x) for x in e if x['type']=='COMMITTED']==r.truth[:h],'unexpected events')
            r.must(sum(x['type']=='REPLAY_INSTALLED' for x in e)==int(op=='rebuild'),'rebuild marker')
        r.report('startup',height=h,arm=op,rep=rep,position=k,ready_ns=ready,ns=elapsed,ms=round(elapsed/1e6,3),
            next=who[h],files_identical=4,observations_per_node=h,root=r.truth[h-1][4],mean_journal_bytes=sz/4,image_bytes=len(state))
def main(pilot):
    with r.tempdir() as tmp:
        work=Path(tmp)
        data,who=make_fixture(work)
        orders=list(itertools.permutations(['image','journal','rebuild']))
        random.Random(823).shuffle(orders)
        for rep,order in enumerate(orders[:1 if pilot else 6],1):
            heights=[100] if pilot else [100,1190,2000]
            random.Random(43+rep).shuffle(heights)
            for h in heights:
                for k,op in enumerate(order,1):bench(work,data,who,h,op,rep,k)
if __name__=='__main__':main('--pilot' in sys.argv)
