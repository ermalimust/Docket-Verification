// Appended only to the isolated campaign runner. Collect every replica by height.
function demand(ok, message) { if (!ok) throw new Error(message); }
function middle(values) {
  const a = values.filter(Number.isFinite).sort((a,b) => a-b);
  if (!a.length) return null;
  return (a[(a.length-1)>>1]+a[a.length>>1])/2;
}
function auditRun(arm, cell, result) {
  const id = cell.case_id;
  const dir = path.join(runsDir, arm, id);
  const sustained = result.warmup_heights !== undefined;
  const end = sustained ? result.final_height : result.commit_success ? 2 : 1;
  const start = sustained ? 1 + result.warmup_heights : 1;
  let received=0, retries=0, sticky=0, missing=0, errors=0, overdue=0, readbacks=0;
  const elapsed=Array.from({length:end},()=>[]);
  const order=[], offsets=[], work=[], due=[], photos=new Set();
  let sumJ=0, maxImage=0;
  for(let i=1;i<=cell.n;i++){
    const data=path.join(dir,'v'+i);
    const hashes=crypto.createHash("sha256");
    const events=fs.readFileSync(path.join(data,"events.ndjson"),"utf8").trim().split(/\r?\n/).map(JSON.parse);
    const history=events.filter(e=>e.type==="COMMITTED");
    demand(history.length===end,"committed length");
    let latest=null, count=0;
    for(const ev of events){
      if(ev.type==="PERSIST_OK" && Number(ev.height)>0){latest=ev;readbacks++;}
      if(ev.type==="RENAME_RETRY")retries++;
      if(ev.type==="PERSIST_FAILED"||ev.type==="METRICS_WRITE_FAILED")sticky++;
      if(ev.type.includes("ERROR") || ev.type==="SEND_REJECTED")errors++;
      if(ev.type!=="COMMITTED")continue;
      const index=count++;
      demand(Number(ev.height)===index+1,"height alignment");
      if(arm==="new")demand(latest && latest.height===ev.height && latest.state_root===ev.state_root,"readback before commit");
      if(i===1){
        offsets.push(ev.ts_ms);
        work.push(ev.audit_items);
        due.push(Number(ev.round));
        order.push([ev.proposer,ev.round,ev.proposal_digest,ev.state_root].join('|'));
      }else demand(order[index]===[ev.proposer,ev.round,ev.proposal_digest,ev.state_root].join('|') && work[index]===ev.audit_items,"nonidentical replica");
      if(Number.isFinite(ev.audit_elapsed))elapsed[index].push(ev.audit_elapsed);
      else if(index+1>=start)missing++;
      received++;
    }
    const image=fs.readFileSync(path.join(data,"state.json"));
    const last=JSON.parse(image);
    if(Number(last.height)!==end || last.state_root!==history.at(-1).state_root)overdue++;
    photos.add(hashes.update(image).digest('hex'));
    maxImage=Math.max(maxImage,image.length);
    if(arm==="new")sumJ+=fs.statSync(path.join(data,"decisions.ndjson")).size;
  }
  if(arm==="new")demand(!overdue && photos.size===1 && readbacks===received && !sticky,'storage checks');
  const wallSpanMs=offsets.at(-1)-offsets[start-1];
  const hobs=elapsed.slice(start-1);
  const aligned=hobs.map(e=>sustained?middle(e):percentile(e,.50));
  const good=aligned.filter(Number.isFinite);
  const items=work.slice(start).reduce((a,b)=>a+b,0);
  if(sustained){
    demand(wallSpanMs>0 && work.every(x=>x===result.batch),"unexpected batch");
    demand(work.reduce((a,b)=>a+b,0)===result.throughput.consumed_nullifiers,'unexpected cumulative work');
    demand(wallSpanMs===result.throughput.steady_span_ms,"wrong timing span");
    demand(result.throughput.work_admissions_per_s===items*1000/wallSpanMs,'misaligned numerator');
  }
  const header="height,v1_ms,items,round,observations,latency_ms,proposer,proposal_digest,state_root";
  const csv=[header,...order.map((entry,i)=>{
     const [p,r,d,s]=entry.split('|');
     return [i+1,offsets[i]-offsets[0],work[i],r,elapsed[i].length,sustained?middle(elapsed[i]):percentile(elapsed[i],.50),p,d,s].join(',');
  })].join('\n')+'\n';
  const hash = str=>crypto.createHash('sha256').update(str).digest('hex');
  fs.writeFileSync('trace_'+arm+'.csv',csv,{flag:'wx'});
  const audit={arm,start,end,received,retries,sticky,missing,errors,overdue,readbacks,
    images:photos.size,maxImage,bytesJournal:sumJ,trace:hash(order.join('\n')),sample_hash:hash(csv),
    timeout_heights:due.filter(x=>x>0).length,first_rate_items:items,wallSpanMs,
    measured:good.length,partial:hobs.filter(a=>a.length!==cell.n).length,
    p50:percentile(good,.5),p95:percentile(good,.95),p99:percentile(good,.99),p999:percentile(good,.999),
    max:good.length?Math.max(...good):null};
  if(!sustained) {
    audit.h1=aligned[0];audit.h2=aligned[1]??null;
    audit.h1_complete=elapsed[0].length===cell.n;
    audit.h2_complete=end===2 && elapsed[1].length===cell.n;
    demand(audit.h2===result.height_2_metrics.commit_latency_ms_median_replica || missing>0,"short sample");
  }
  return audit;
}
const ordinal=Number(process.env.ORDINAL), cell=expandCases()[ordinal-1];
demand(cell && cell.case_id===process.env.CASE_ID,"campaign order");
const validators=Array.from({length:cell.n},(_,i)=>generateSigningIdentity("v"+(i+1)));
const policy=generateSigningIdentity("policy-main");
const collected=[];
for(const arm of process.env.ARMS.split(",")){
  demand(["old","new"].includes(arm),"unknown arm");
  if(typeof workCounter!=="undefined")workCounter=Number(process.env.PRIOR_WORK);
  const result=await runCase(cell,ordinal,validators,policy,arm);
  const audit=auditRun(arm,cell,result);
  const entry={...result,audit};
  fs.appendFileSync("pair.ndjson",JSON.stringify(entry)+'\n');
  collected.push(entry);
}
const [a,b]=collected;
demand(a.authorization_hash===b.authorization_hash,"authorization divergence");
demand(a.commit_success===b.commit_success,"success mismatch");
console.log(JSON.stringify({case_id:cell.case_id,pair_match:a.audit.trace===b.audit.trace,
  serializations:collected.map(e=>e.audit.images)}));
