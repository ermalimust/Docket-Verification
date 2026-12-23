"""Run on Windows from the project root, after regress.py storage.
Only exits instrumented test processes. All copied code and trial data reside
in an isolated temporary tree. The non-instrumented recovery path is the
same as in the measurements. These are process interruptions, not power loss.
"""
from pathlib import Path
import json, time, os, subprocess, shutil, secrets, sys, http.client
import regress as r
from repair import repair
TARGET=1190
def splice(s,needle,guard):
    r.must(s.count(needle)==1,'cut point drift '+needle)
    # Pause without yielding to the JS event loop. The parent terminates
    # this exact subprocess using its owned process handle after seeing the marker.
    return s.replace(needle,needle+'\n    if ('+guard+') {\n'
        '      fs.writeFileSync("cut.reached","v1-1190",{flag:"wx"});\n'
        '      Atomics.wait(new Int32Array(new SharedArrayBuffer(4)),0,0,30000);\n'
        '      throw new Error("cut watchdog expired");\n    }')
def instrument(work,point):
    proto=work/'experiments/code/bft_prototype'
    for name in ['replica.mjs','checkpoint.mjs']:
        s=(r.COPY/'code/bft_prototype'/name).read_text(encoding='utf8')
        if name=='replica.mjs':
            if point=='intent':s=splice(s,'event("DECIDED", { ...details, proposal_digest: proposal.digest });',
                 'id==="v1" && next.height==="1190"')
            if point=='published':s=splice(s,'commit_signers: acceptedVotes.map((v) => v.signer_id).sort(utf8Compare)\n  });',
                 'id==="v1" && state.height==="1190"')
        else:
            cuts={'journal':'this.lastJournaled = next.height;',
                'staged':'fs.writeFileSync(this.tmp, bytes, { flush: true });',
                'renamed':'this.phase = "readback";',
                'checked':'this.lastStored = next.height;',
                'observed':'this.emit("PERSIST_OK", { height: next.height, state_root: next.state_root });'}
            if point in cuts:
                s=splice(s,cuts[point],'this.node==="v1" && next.height==="1190"')
        (proto/name).write_text(s,encoding='utf8')
def cease(net):
    for i,p in enumerate(net.children):
        if p.poll() is None:
            try:net.call(i,'stop')
            except OSError:pass
    for i,p in enumerate(net.children):
        try:p.wait(timeout=8)
        except subprocess.TimeoutExpired:
            p.terminate();p.wait(timeout=8)
        if p.stderr:p.stderr.close()
    net.children=[]
def negative_cases(gen,rd,out):
    peer=rd/'v2/decisions.ndjson'
    orig=peer.read_bytes()
    entire=orig.splitlines(keepends=True)
    cases={}
    for kind in ['earlier','other_id','repeated_vote','wrong_root','missing_proof','unsigned_proposal']:
        o=json.loads(entire[-1])
        if kind=='other_id':o['proposal']['digest']='0'*64
        if kind=='repeated_vote':o['votes'][1]=o['votes'][0]
        if kind=='wrong_root':o['state_root']='0'*64
        if kind=='missing_proof':o['votes']=o['votes'][:-1]
        if kind=='unsigned_proposal':o['proposal']['signature']=''
        witness=out/'witness'/(kind+'.ndjson')
        witness.parent.mkdir(exist_ok=True)
        witness.write_bytes(b''.join(entire[:-1])+(b'' if kind=='earlier' else json.dumps(o).encode()+b'\n'))
        # Use a different directory for output than the witness.
        dst=out/'checks'/kind
        dst.parent.mkdir(exist_ok=True)
        try:repair(gen,rd/'v1',witness,dst,'v1')
        except ValueError as e:
            expected={'earlier':'no matching peer height','other_id':'decision evidence differs',
                      'wrong_root':'decision evidence differs'}.get(kind,
                      'candidate failed signed replay or the second recovery check')
            r.must(str(e)==expected,'unexpected rejection stage '+kind+' '+str(e))
            cases[kind]=str(e)
        else:raise RuntimeError('unexpected admission '+kind)
        r.must(not dst.exists(),'invalid output')
    r.report('offline_negatives',cases=cases)
def execute(work,copies):
    rd=r.checkpoint(work)
    v1=rd/'v1'
    saved={p:p.read_bytes() for i in r.ids for p in [rd/i/nn for nn in ('state.json','events.ndjson','decisions.ndjson','metrics.json')]}
    config=rd/'v1.config.json'
    cfg=json.loads(config.read_bytes())
    genesis=work/'public_genesis.json';genesis.write_text(json.dumps(cfg['genesis_state']),encoding='utf8')
    for rep in range(1,copies+1):
        for cut in ['intent','journal','staged','renamed','checked','observed','published']:
            net=r.Local(work,rd)
            for p,b in saved.items():p.write_bytes(b)
            config.write_text(json.dumps(cfg),encoding='utf8')
            r.must(not (v1/'state.json.tmp').exists(),'stale trial file')
            instrument(work,cut)
            try:
                r.verify(net.start(),[1189]*4)
                try:net.call(0,'drive')
                except (OSError,http.client.HTTPException):pass
                mark=work/'cut.reached'
                child=net.children[0]
                deadline=time.monotonic()+18
                while not mark.exists() and child.poll() is None and time.monotonic()<deadline:
                    time.sleep(.003)
                if child.poll() is not None:
                    raise RuntimeError('early v1 exit at '+cut+' '+str(child.returncode)+' '+child.stderr.read().decode('utf8','replace')[-650:])
                r.must(mark.is_file(),'missing marker at '+cut)
                child.kill()
                r.must(child.wait(timeout=8)!=0 and mark.read_text()=='v1-1190','no abrupt exit')
                mark.unlink()
                deadline=time.monotonic()+10
                while time.monotonic()<deadline:
                    if all(net.call(i,'status')['height']=='1190' for i in [1,2,3]):break
                    time.sleep(.03)
                images=r.disk(rd)
                r.must(r.states(images[1:])==[1190]*3 and len(set(images[1:]))==1,'peer commit')
                before=r.states(images)[0]
                r.must(before==(1189 if cut in ('intent','journal','staged') else 1190),'unexpected local image')
            finally:cease(net)
            instrument(work,'release')
            active=v1
            if cut=='intent':
                # A local DECIDED without a journal entry must prevent normal startup.
                p=subprocess.run([r.node,'experiments/code/bft_prototype/replica.mjs','--config',str(config)],
                    cwd=work,capture_output=True,env={**r.env,'ACCUCHAIN_CONTROL_TOKEN':secrets.token_urlsafe(32)},timeout=60)
                r.must(p.returncode and b'event absent from verified journal' in p.stderr,'readiness on insufficient evidence')
                frozen={p:p.read_bytes() for p in v1.iterdir() if p.is_file()}
                repair_base=work/('rebuild'+str(rep))
                repair_base.mkdir()
                if rep==1:negative_cases(genesis,rd,repair_base)
                active=repair_base/'candidate'
                info=repair(genesis,v1,rd/'v2/decisions.ndjson',active,'v1')
                r.must(info['height']=='1190' and info['state_root']==r.truth[1189][-1],'reconstruction')
                r.must(all(p.read_bytes()==b for p,b in frozen.items()),'source changed')
                config.write_text(json.dumps({**cfg,'data_dir':str(active)}),encoding='utf8')
            try:
                rows=net.start();r.verify(rows,[1190]*4)
                r.must(all(r0['ready'] and r0['persisted_height']==r0['journal_height']=='1190' for r0 in rows),'false readiness')
                r.must((active/'state.json').read_bytes()==images[1] and not (active/'state.json.tmp').exists(),'recovery bytes')
                r.verify(net.restart_first(),[1190]*4)
                log=r.commits((active/'events.ndjson').read_bytes())
                r.must([r.seqkey(e) for e in log]==r.truth[:1190],'expected one commit notification')
                r.must(bool(log[-1].get('recovered'))==(cut!='published'),'publication marker')
                r.verify(net.step(1191),[1191]*4)
                r.must(all((active/'state.json').read_bytes()==(rd/v/'state.json').read_bytes() for v in r.ids[1:]),'next snapshot differs')
                r.report('abrupt_exit',repeat=rep,cut=cut,before=before,peer_height=1190,
                    local_only_ready=cut!='intent',offline_verified_candidate=cut=='intent',
                    unique_observation=True,replayed_notification=bool(log[-1].get('recovered')),
                    ready_after_two_starts=True,exact_image=True,agreement_height=1191,next_author=r.truth[1190][2])
            finally:
                time.sleep(.2)
                net.stop()
if __name__=='__main__':
    with r.tempdir() as t:execute(Path(t),1 if '--pilot' in sys.argv else 3)
