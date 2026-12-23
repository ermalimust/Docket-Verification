// Instrumentation for isolated experiments only, loaded into a fresh copy.
import fsView from "node:fs";
const armView=process.env.DOCKET_BENCH;
const memoView=new Map();
function readView(h){
  if(h===0)return {r:1,signers:[],author:null};
  if(!memoView.has(h)){
    const v=JSON.parse(fsView.readFileSync("views/"+h+".json","utf8"));
    need(v.height===h && v.signers.length>=3 && new Set(v.signers).size===v.signers.length,"observer history");
    memoView.set(h,v);
  }
  return memoView.get(h);
}
export function schedulerOpportunity(state,prioritiesInput,excludedInput=[]){
  const h=Number(state.height);
  const prev=readView(h);
  const ids=state.gamma.validators.map(v=>v.identity_id);
  const viewRound=prev.r+excludedInput.length;
  if(armView==="oracle"){
    const weights={v1:String(1+Math.min(48,h)),v2:String(1+Math.max(0,h-48)),v3:"1",v4:"1"};
    return originalSWRR({...state,omega:{...state.omega,scheduler_weights:weights}},prioritiesInput,excludedInput);
  }
  if(armView==="RR" || armView==="history"){
    // Adapted Algorithm 2, f=1. The previous committed block has a common
    // observer certificate. A failed slot uses the global round-robin fallback.
    let candidates=[];
    if(armView==="history" && h && !excludedInput.length){
      candidates=prev.signers.filter(i=>i!==prev.author).sort();
    }
    const order=ids.map((_,i)=>ids[(viewRound+i)%ids.length]);
    const proposer=candidates.length?candidates[viewRound%candidates.length]:
      order.find(i=>!excludedInput.includes(i));
    need(proposer!==undefined,"no eligible author");
    return {proposer,priorities:clone(prioritiesInput)};
  }
  return originalSWRR(state,prioritiesInput,excludedInput);
}
