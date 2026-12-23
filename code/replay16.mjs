
// Extra runs for the observed h16 divergence. Each repetition has its own keys.
// Compute the h16 leader on the common no-timeout prefix, then silence only that
// validator for that height, or leave all active. Never write keys to the evidence.
import {currentProposer,makeTimeoutQC,finalizeCommittedBlock} from "../code/reference_model/reference_model.mjs";
function advance(state,tc=[]){
  const proposer=currentProposer(state,tc);
  return [proposer,finalizeCommittedBlock(state,{proposer,timeout_qcs:tc})];
}
function expected16(genesis){
  let s=genesis;
  for(let h=1;h<16;h++)s=advance(s)[1];
  return currentProposer(s);
}
const ordinal=Number(process.env.ORDINAL), cell=expandCases()[ordinal-1];
demand(cell && cell.case_id===process.env.CASE_ID && cell.n===16,"wrong cell");
const validators=Array.from({length:cell.n},(_,i)=>generateSigningIdentity("v"+(i+1)));
const policy=generateSigningIdentity("policy-main");
const keys=Object.fromEntries(validators.map(e=>[e.identity_id,e.private_key_pem]));
let branch,gen;
const records=[], expected={};
for (const tag of process.env.ORDER.split(",")){
  branch=tag.slice(-1);
  const arm=tag.slice(0,-1);
  const result=await runCase(cell,ordinal,validators,policy,arm);
  const audit=auditRun(arm,cell,result);
  const lines=fs.readFileSync("trace_"+arm+".csv","utf8").trim().split("\n").slice(1);
  const columns=lines.map(line=>line.split(","));
  const path0=columns.map(v=>[v[6],Number(v[3]),v[8],v[7]]);
  const full=path.join(runsDir,branch,arm,cell.case_id,"v1.config.json");
  const g=JSON.parse(fs.readFileSync(full,"utf8")).genesis_state;
  gen??=g;
  demand(gen.state_root===g.state_root,"different genesis");
  demand(audit.timeout_heights===Number(branch),"unscheduled timeout");
  if(!expected[branch]){
    let s=gen;
    expected[branch]=path0.map((t,i)=>{
      const tc=branch==="1" && i===15 ? [makeTimeoutQC(s,[],keys)] : [];
      const [who,next]=advance(s,tc); s=next;
      return [who,tc.length,s.state_root];
    });
  }
  demand(JSON.stringify(path0.map(t=>t.slice(0,3)))===JSON.stringify(expected[branch]),"model replay");
  records.push({tag,audit,authorization:result.authorization_hash,blocks:path0});
}
demand(new Set(records.map(r=>r.authorization)).size===1,"different authorization");
const limit=5050;
let orig=gen, shift=gen,different=0,authors=0,previous=null,explained=0;
for(let h=1;h<=limit;h++){
  const tc=h===16?[makeTimeoutQC(shift,[],keys)]:[];
  const [a,x]=advance(orig),[b,y]=advance(shift,tc);
  orig=x;shift=y;
  if(x.state_root!==y.state_root)different++;
  if(a!==b)authors++;
  if(h<16 ? a===b : (h===16 ? expected["0"][16][0]===b : previous===a))explained++;
  previous=b;
  demand((h<16)===(a===b && x.state_root===y.state_root),"simulated fork");
}
demand(different===5035 && authors===5035 && explained===limit,"unexpected shift");
fs.writeFileSync("checked.json",JSON.stringify({ordering:process.env.ORDER,genesis:gen.state_root,
  records,model:{limit,different,authors,explained,regular:orig.state_root,timeout:shift.state_root}}));
