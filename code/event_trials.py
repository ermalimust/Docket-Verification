"""Targeted event-log I/O checks with the four-process height-1189 prefix.
Runs in private Windows temporary directories. No established replica is touched.
The event fault is thrown only by the instrumented copy of v1, at 1190.
"""
import argparse, http.client, json, os, secrets, subprocess, sys, time
from pathlib import Path
import regress as r
here=Path(__file__).resolve().parent
base=here/'experiments'
guard=here/'guarded/experiments'
name='code/bft_prototype/replica.mjs'
probes={'receipt':'COMMITTED','after':'COMMITTED','intent':'DECIDED','installed':'PERSIST_OK',
        'partial':'COMMITTED','event_outage':'DECIDED','control':'NONE'}
def instrument(src,mode):
    # One fault. For event_outage, fail subsequent writes to the event stream too.
    one='function event(type, details = {}) {'
    r.must(src.count(one)==1,'event hook')
    pre=r'''let failedEvent = false;
function event(type, details = {}) {
  if (id==="v1" && (
      (!failedEvent && details.height==="1190" && type===EVENTTYPE) ||
      (failedEvent && MODE==="event_outage"))) {
    if (!failedEvent) {
      failedEvent=true;
      fs.writeFileSync("event.hit",type,{flag:"wx"});
      if (MODE==="after")
        fs.appendFileSync(eventPath, JSON.stringify({ts_ms:Date.now(),identity_id:id,type,...details})+"\n","utf8");
      if (MODE==="partial") fs.appendFileSync(eventPath,'{"ts_ms":',"utf8");
    }
    throw Object.assign(new Error("injected event I/O failure"),{code:"EIO"});
  }'''.replace('EVENTTYPE',json.dumps(probes[mode])).replace('MODE',json.dumps(mode))
    return src if mode=='control' else src.replace(one,pre)
def drive(net):
    with net_conn(net) as h:
        h.request('POST','/control/drive',b'{}',{'Authorization':'Bearer '+net.token,
                 'Connection':'close','Content-Type':'application/json'})
        resp=h.getresponse();resp.read()
        r.must(resp.status in [200,400,503],'drive code '+str(resp.status))
        return resp.status
from contextlib import closing
def net_conn(net):return closing(http.client.HTTPConnection('127.0.0.1',net.port,timeout=7))
def start_trial(work,rd,source,mode,rep,kind):
    # One trial uses the same copied prefix at all members. The appended
    # observation may be absent, complete, or torn. Never repair damaged bytes.
    path=work/'experiments'/name
    src=(source/name).read_text(encoding='utf8')
    path.write_bytes(instrument(src,mode).encode('utf8'))
    v=rd/'v1'
    trace=v/'events.ndjson'
    net=r.Local(work,rd)
    marker=work/'event.hit'
    if marker.exists():marker.unlink()
    try:
        r.verify(net.start(),[1189]*4)
        r.must((rd/'v1/state.json').is_file() and not (v/'state.json.tmp').exists(),'prefix failed')
        first=drive(net)
        stop=time.monotonic()+12
        while time.monotonic()<stop:
            a=net.status()
            if (all(p.get('height')=='1190' for p in a[1:]) and
                (not a[0].get('ready') or a[0].get('height')=='1190')):break
            time.sleep(.01)
        else:raise RuntimeError('publication not reached')
        r.must((not marker.exists()) if mode=='control' else marker.read_text()==probes[mode],'injection')
        images=r.disk(rd)
        r.must(len(set(images[1:]))==1 and r.states(images[1:])==[1190]*3,'peers not aligned')
        row=a[0];ready=row['ready']
        failure=row.get('storage_error') or {}
        reported=0 if mode=='partial' else len([e for e in r.commits(trace.read_bytes()) if e['height']=='1190'])
        isguard=kind=='guarded'
        should_ready=mode=='control' or (not isguard and mode in ['receipt','after','partial'])
        r.must(ready==should_ready,'status '+str((mode,kind,ready)))
        if not ready:
            r.must(failure['code']=='EIO' and failure['height']=='1190' and row['recovery_required'],'wrong failure report')
            r.must(drive(net)==503,'did not stop')
        initial=1189 if not isguard and mode in ['intent','event_outage'] else 1190
        r.must(row['journal_height']==row['persisted_height']==str(initial) and r.states(images)[0]==initial,'initial storage')
        if initial==1190:r.must(len(set(images))==1,'terminal bytes')
        r.must(reported==(1 if mode in ['after','control'] else 0),'receipt count')
        if mode=='partial':r.must(b'{"ts_ms":{' in trace.read_bytes() or trace.read_bytes().endswith(b'{"ts_ms":'),'torn trace')
        obs=dict(repeat=rep,source=kind,probe=mode,initial_drive=first,initial_ready=ready,
                 before_restart=initial,peer_height=1190,stage=failure.get('stage'),refused_drive=not ready,
                 receipt_before_restart=reported if mode!='partial' else None)
    finally:
        net.stop()
    path.write_bytes((source/name).read_bytes())
    if mode=='partial' or (not isguard and mode=='intent'):
        for _ in range(2):
            prev={p:p.read_bytes() for p in v.iterdir() if p.is_file()}
            c=subprocess.run([r.node,'experiments/'+name,'--config',str(rd/'v1.config.json')],cwd=work,
                env={**r.env,'ACCUCHAIN_CONTROL_TOKEN':secrets.token_urlsafe(32)},capture_output=True,timeout=30)
            r.must(c.returncode!=0 and (b'SyntaxError' in c.stderr or b'event history' in c.stderr or
                    b'event absent from verified journal' in c.stderr),'unsafe reopen')
            r.must(all(b==p.read_bytes() for p,b in prev.items()),'failed startup wrote files')
        r.report('event_io',**obs,restarts=2,startup='refused',final=None)
        return
    if mode=='event_outage' and not isguard:
        try:
            rows=net.start()
            r.verify(rows,[1189,1190,1190,1190])
            rows=net.restart_first()
            r.verify(rows,[1189,1190,1190,1190])
            r.must(all(e['ready'] for e in rows),'expected the known missing trace')
            r.report('event_io',**obs,restarts=2,startup='stale',final=1189,
                    local_proposer=rows[0]['current_proposer'],peer_proposer=rows[1]['current_proposer'])
        finally:net.stop()
        return
    try:
        r.verify(net.start(),[1190]*4)
        both=net.restart_first()
        r.verify(both,[1190]*4)
        r.must(all(y['ready'] and y['height']==y['journal_height']==y['persisted_height'] for y in both),'recovery')
        logs=r.commits(trace.read_bytes())
        r.must([r.seqkey(e) for e in logs]==r.truth[:1190],'recovery events')
        r.must(bool(logs[-1].get('recovered'))==(reported==0),'recovered receipt')
        r.verify(net.step(1191),[1191]*4)
        r.must(len(set(r.disk(rd)))==1,'1191 disagreement')
        for v2 in r.ids:
            z=r.commits((rd/v2/'events.ndjson').read_bytes())
            r.must([r.seqkey(e) for e in z]==r.truth[:1191],'four-replica trace mismatch')
        r.report('event_io',**obs,restarts=2,startup='recovered',reconstructed=not reported,
                 observations=1,final=1191,next_author=r.truth[1190][2],images=4,matching_records=4764)
    finally:net.stop()
def trials(work,which,count):
    source={'measured':base,'guarded':guard}
    r.COPY=base
    rd=r.checkpoint(work)
    saved={p:p.read_bytes() for i in r.ids for p in [rd/i/f for f in ['events.ndjson','decisions.ndjson','state.json','metrics.json']]}
    for version in which:
        r.report('event_source',source=version,sha=r.sha((source[version]/name).read_bytes()))
    for rep in range(1,count+1):
        for mode in probes:
            for version in which if rep%2 else reversed(which):
                for p,b in saved.items():p.write_bytes(b)
                start_trial(work,rd,source[version],mode,rep,version)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--pilot',action='store_true')
    args=p.parse_args()
    with r.tempdir() as t:trials(Path(t),['measured'] if args.pilot else ['measured','guarded'],1 if args.pilot else 3)
