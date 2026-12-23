"use strict";
// Deterministic arithmetic cross-check. Indices in schedules are zero-based.
const emit=x=>console.log(JSON.stringify(x));
const gcd = (x,y) => y ? gcd(y,x%y) : x;
function requireFit(x,msg) { if (!x) throw Error(msg); }
function step(z,w,excluded) {
  let p=-1, W=0;
  for (let i=0; i<w.length; ++i) {
    W+=w[i];
    z[i]+=w[i];
    if (excluded && excluded.has(i)) continue;
    if (p<0 || z[i]>z[p]) p=i;
  }
  requireFit(p>=0,"No eligible winner");
  z[p]-=W;
  return p;
}
let profiles=0, opportunities=0, lowWins=0, formulas=0;
for (let n=2;n<=12;n++) for (let b=1;b<=12;b++)
for (let c=1;c<=64;c++) for (let k=1;k<n;k++) {
  const m=n-k, W=n*b+k*c, P=W/gcd(b,c);
  for (let cut=0;cut<=m;cut++) {
    const w=Array.from({length:n},(_,i)=>b+(i>=cut && i<cut+k ? c:0));
    const z=Array(n).fill(0);
    let run=0, longest=0, s=0, high=0, last=0;
    for (let t=1;t<=2*P;t++) {
      const p=step(z,w);
      opportunities++;
      if (t===P) requireFit(z.every(v=>v===0),"period");
      if (w[p]>b) {
        ++high;
        longest=Math.max(longest,++run);
      } else {
        ++s;
        ++lowWins;
        const j=(s-1)%m+1, numer=s*c+W*Math.floor((s-1)/m);
        const u=Math.ceil(numer/(n*b))+Number(numer%(n*b)===0 && j>cut);
        requireFit(high===k*u && run===k*(u-last),"batch formula");
        last=u;
        run=0;
      }
    }
    requireFit(s===2*m*b/gcd(b,c),"outsider count");
    requireFit((longest-2*k)*2*n*b<k*(3*k+1)*c,"general bound");
    if (b===1 && k*c%n!==0) {
      const target=k*(2+Math.floor(c/n)+Math.floor(k*c/n));
      requireFit(longest===target,"closed form");
      ++formulas;
    }
    ++profiles;
  }
}
emit({profiles,opportunities,lowWins,formulas});

function exhaustive(n,b,c,h) {
  const paths=[];
  const generate=prefix=>{
    if (prefix.length===h) { paths.push(prefix); return; }
    for (let a=prefix.length?prefix.at(-1):b;a<=b+c;++a)
      generate([...prefix,a]);
  };
  generate([]);
  const maxMask=2**n-2;
  const size=Array.from({length:maxMask+1},(_,x)=>x.toString(2).split("1").length-1);
  let traceCount=0, checks=0;
  const runList=rows=>{
    if (rows.length<n) {
      for (const path of paths) runList([...rows,path]);
      return;
    }
    const z=Array(n).fill(0), w=Array(n), runs=Array(maxMask+1).fill(0);
    for (let t=0;t<h;++t) {
      for (let i=0;i<n;++i) w[i]=rows[i][t];
      const p=step(z,w);
      for (let mask=1;mask<=maxMask;++mask) {
        const k=size[mask];
        runs[mask]=mask&(1<<p) ? runs[mask]+1:0;
        requireFit((runs[mask]-2*k)*2*n*b<k*(3*k+1)*c,"dynamic");
        ++checks;
      }
    }
    ++traceCount;
  };
  runList([]);
  return {n,b,c,h,traceCount,checks};
}
emit(exhaustive(4,1,2,6));
emit(exhaustive(4,2,1,16));

function trace(w,k) {
  let z=w.map(()=>0), s="", run=0, longest=0;
  const W=w.reduce((a,b)=>a+b);
  for (let t=0;t<2*W;++t) {
    const p=step(z,w);
    if (t<W) s+=p;
    run=p<k ? run+1:0;
    longest=Math.max(longest,run);
  }
  return {s,longest};
}
emit(trace([7,7,1,1,1,1,1],2));
emit(trace([7,6,1,1,1,1,1],2));
emit(trace([5,5,2,2,2,2,2],2));

let instances=0, actions=0;
for (let m=2;m<=128;++m) for (let d=1;d<m;++d) {
  let a=m-d, w=Array.from({length:m},(_,i)=>i<a?2:1);
  let z=w.map(()=>0), excluded=new Set();
  function turn(timeout) {
    if (excluded.size===m) excluded.clear();
    const p=step(z,w,excluded);
    if (timeout) excluded.add(p);
    ++actions;
    return p;
  }
  for (let i=0;i<a;++i) requireFit(turn(false)===i,"first high");
  for (let i=0;i<d;++i) requireFit(turn(true)===a+i,"exclude responsive");
  requireFit(z.every((x,i)=>x===(i<a?d:-a)),"starting vector");
  for (let i=0;i<a;++i) requireFit(turn(true)===i,"first cycle");
  requireFit(z.every(x=>x===0),"reset");
  for (let i=0;i<a;++i) requireFit(turn(true)===i,"second cycle");
  requireFit(turn(false)===a,"responsive");
  ++instances;
}
emit({instances,actions});
function startup(credit,order,nHeights,warmup) {
  const z=[0,0,0,0], ids=order, s=[], outsiders=[];
  let longest=0, run=0, initial=null, repeat=null;
  const period=4+credit;
  const off=Number(warmup);
  for(let h=1;h<=nHeights;++h) {
    const w=ids.map(i=>1+(i===1 && h>off ? credit : 0));
    const p=ids[step(z,w)];
    s.push(p);
    if (h===off) initial=z.slice();
    if (h===period+off) repeat=z.slice();
    if (h<=period+off+20 && p!==1) outsiders.push([h,p]);
    if (h<=off) continue;
    run=p===1 ? run+1:0;
    longest=Math.max(longest,run);
  }
  if (!initial) initial=[0,0,0,0];
  requireFit(initial.every((x,i)=>x===repeat[i]),"priority recurrence");
  for(let t=off;t+period<s.length;++t) requireFit(s[t]===s[t+period],"winner recurrence");
  let delays=[], delay=0;
  for(let t=s.length-1;t>=off;--t) {
    delay=s[t]===1 ? delay+1:0;
    delays[t-off]=delay;
  }
  delays=delays.slice(0,delays.length-longest-1).sort((a,b)=>a-b);
  const quantiles=[0.50,0.95,0.99].map(q=>delays[Math.ceil(q*delays.length)-1]);
  return {count:s.slice(off).filter(i=>i===1).length,longest,quantiles,outsiders};
}
emit(startup(64,[2,3,4,1],2000,true));
emit(startup(64,[2,3,4,1],20000,false));
emit(startup(8,[4,2,1,3],10000,true));
for (const c of [1,4,16,64,256,4096]) {
  const Z=trace([1+c,1,1,1,1,1,1],1);
  requireFit(Z.longest===2+2*Math.floor(c/7),"cap");
  emit({c,longest:Z.longest});
}
function capBounds(n,k,b,targetNumerator,targetDenominator,L) {
  const share=Math.floor(b*(n*targetNumerator-k*targetDenominator)/(k*(targetDenominator-targetNumerator)));
  const run=Math.floor(2*n*b*(L+1-2*k)/(k*(3*k+1)));
  return {n,k,b,L,share,run,cap:Math.min(share,run)};
}
for(const [L,cap] of [[5,3],[4,2]]){
  const x=capBounds(7,2,2,1,2,L);
  requireFit(x.cap===cap,"joint budget");
  emit(x);
}
