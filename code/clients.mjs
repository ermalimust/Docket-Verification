  // end of boot helpers. Each process started above belongs to this run.
  const byKey=new Map(items.map((w,i)=>[w.work_id,i]));
  const shots=items.map((w,i)=>({index:i,recipient:1+i%peers.length,target_ms:round(1000*i/rate),
      dispatch_ms:null,ack_ms:null,status:'planned',height:null,observed_ms:null,latency_ms:null}));
  const deadline=seconds*1000, stopAt=deadline+allowance*1000;
  let start, polls=0, offset=0, tip=0, beginHeight=0, lastPoll=0, peak=0, active=0, baseline;
  const t=()=>performance.now()-start;
  const pause=n=>new Promise(r=>setTimeout(r,n));
  async function sample(){
    const state=await request(peers[0],"/client/committed?since="+offset);
    const now=t();
    if(now>stopAt)return;
    lastPoll=round(now);polls++;
    demand(state.accepted_ids_count===offset+state.changes.length,"notification count");
    demand(Number(state.height)>=tip,"decreasing height");
    tip=Number(state.height);
    for(const [key,h] of state.changes){
      const i=byKey.get(key);
      demand(Number.isInteger(i),"unplanned observation");
      const r=shots[i];
      demand(r.dispatch_ms!==null && r.observed_ms===null && Number(h)<=tip,"unsolicited or duplicate");
      r.height=Number(h);r.observed_ms=round(now);r.latency_ms=round(r.observed_ms-r.dispatch_ms);
      offset++;
    }
  }
  async function watch(){
    while(t()<stopAt){
      await sample();
      if(t()>=deadline && offset===shots.length)return;
      await pause(10);
    }
  }
  async function send(i){
    const row=shots[i];
    row.dispatch_ms=round(t());
    active++;peak=Math.max(peak,active);
    try {
      const result=await request(peers[i%peers.length],"/client/work","POST",items[i]);
      row.status=result.ok?"ok":"declined";
    }catch {row.status="no_ack";}
    finally {row.ack_ms=round(t());active--;}
  }
  async function launch(){
    const flight=[];
    for(let i=0;i<shots.length;i++){
      while(t()<shots[i].target_ms) await pause(Math.max(.25,shots[i].target_ms-t()));
      flight.push(send(i));
    }
    await Promise.all(flight);
  }
  let final=[];
  try{
    const a=await waitFor(async ()=>{
      const s=await statuses();return s.every(x=>x.ready && x.height==="0")?s:false;
    },15000,"ready");
    demand(new Set(a.map(x=>x.authorization_hash)).size===1,"initial authorization");
    baseline=a[0].authorization_hash;
    await Promise.all(peers.map(p=>request(p,"/control/drive","POST",{})));
    const init=await waitFor(async ()=>{
      const s=await statuses();return s.every(x=>Number(x.height)>=5)?s:false;
    },18000,"warmup");
    beginHeight=Number(init[0].height);
    start=performance.now()+40;
    await Promise.all([watch(),launch()]);
    final=await statuses();
    demand(final.every(x=>x.ready && x.authorization_hash===baseline),"authorization changed");
  }finally{await stopAll();}
  // Consistency is checked through the last height seen on all replicas.
  // Stopping an auto-driven test can leave a few later heights on a subset.
  const histories=[],post=[],causes={},auth=baseline;
  for(const [name,folder] of Object.entries(dataDirs)){
    const ev=fs.readFileSync(path.join(folder,'events.ndjson'),'utf8').trim().split(/\r?\n/).map(JSON.parse);
    const h=ev.filter(x=>x.type==='COMMITTED');
    demand(h.length>0 && h.every((x,i)=>Number(x.height)===i+1),"commit sequence");
    for(const x of ev){
      if(x.type==='PERSIST_FAILED'||x.type==="METRICS_WRITE_FAILED"||x.type==='RENAME_RETRY'||
          (x.type==='REQUEST_REJECTED' && /EPERM|EACCES|EBUSY|rename|ENOSPC/i.test(x.error||''))){
        const k=x.type+(x.code?' '+x.code:'');
        causes[k]=(causes[k]||0)+1;
      }
    }
    if(arm==="new"){
      const ok=ev.filter(x=>x.type==='PERSIST_OK' && Number(x.height)>0);
      demand(ok.length===h.length && ok.every((x,i)=>x.state_root===h[i].state_root && x.height===h[i].height),"readback");
    }
    const end=JSON.parse(fs.readFileSync(path.join(folder,'state.json'),'utf8'));
    demand(end.state_root===stateRoot(end) && end.state_root===h.at(-1).state_root,"terminal image");
    if(name==='v1'){
      const ids=new Set(end.lambda.accepted_ids);
      demand(shots.every(x=>x.height===null || ids.has(items[x.index].work_id)),"observation absent on disk");
      demand([...ids].every(id=>byKey.has(id)),"unknown item on disk");
    }
    histories.push(h);post.push({replica:name,height:h.length,accepted:end.lambda.accepted_ids.length});
  }
  const lengths=histories.map(h=>h.length);
  const common=Math.min(...lengths),maximum=Math.max(...lengths);
  const prefix=[];
  for(let i=0;i<maximum;i++){
    const a=histories.filter(h=>h.length>i).map(h=>h[i]);
    demand(new Set(a.map(e=>[e.proposer,e.round,e.proposal_digest,e.state_root,e.observed_items].join('|'))).size===1,"replicas disagree");
    const z=a[0];
    prefix.push({height:i+1,author:z.proposer,round:Number(z.round),items:z.observed_items,
      replicas:a.length,root:z.state_root,digest:z.proposal_digest});
  }
  demand(prefix.filter(x=>x.height<=tip).reduce((s,x)=>s+x.items,0)===offset,"commit accounting");
  demand(shots.every(x=>x.status!=="planned"),"unlaunched request");
  const times=shots.filter(x=>x.observed_ms!==null).map(x=>x.latency_ms);
  const controls=shots.filter(x=>x.dispatch_ms<=deadline);
  const pace=shots.map(x=>round(x.dispatch_ms-x.target_ms));
  const measured=shots.filter(x=>x.observed_ms!==null && x.observed_ms<=deadline);
  const summary={arm,rate,seconds,rep,allowance,items:items.length,
     input_hash:crypto.createHash("sha256").update(JSON.stringify(items)).digest("hex"),auth,
     beginHeight,polls,common,maximum,post,tip,lastPoll,peak,causes,
     by_target:controls.length,ack:shots.filter(x=>x.status==="ok").length,
     final:times.length,by_deadline:measured.length,pending:shots.length-measured.length,
     observed_rate:measured.length/seconds,after_allowance:shots.length-times.length,
     p50:percentile(times,.5),p95:percentile(times,.95),p99:percentile(times,.99),
     lag_p99:percentile(pace,.99),lag_max:Math.max(...pace),round_changes:prefix.filter(x=>x.round>0).length};
  fs.writeFileSync(arm+'.json',JSON.stringify({summary,shots,prefix}),{flag:'wx'});
  return summary;
}
function demand(ok,msg){if(!ok)throw new Error(msg);}
function round(x){return Math.round(x*1000)/1000;}
const rate=Number(process.env.RATE),seconds=Number(process.env.DURATION),rep=Number(process.env.REP),
      allowance=Number(process.env.ALLOWANCE);
const arms=process.env.ARMS.split(",");
const config={case_id:'client-'+rate+'-'+rep,strategy:'B4_FULL',n:7,network:'LAN',batch:16};
const validators=Array.from({length:7},(_,i)=>generateSigningIdentity("v"+(i+1)));
const policy=generateSigningIdentity("policy-main");
const items=Array.from({length:rate*seconds},(_,i)=>freshWork(config,policy,"v"+(1+(i+1)%7),10000000));
demand(new Set(items.map(x=>x.work_id)).size===items.length,"duplicate input");
for(const arm of arms){
  demand(["old","new"].includes(arm),"arm");
  const result=await runCase(config,1,validators,policy,arm);
  console.log(JSON.stringify({rate,rep,arm,by_deadline:result.by_deadline,final:result.final,p99:result.p99}));
}
