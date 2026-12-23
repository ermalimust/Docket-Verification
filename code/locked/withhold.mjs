// Test-only loopback transport for the first phase of split.mjs.
// Suppress incoming prepares at a fixed cohort. Never create or modify a vote.
const raw=globalThis.fetch;
const list=new Set((process.env.DOCKET_DELAY_PORTS||'').split(','));
if(!/DocketLock_/.test(process.cwd())||![...list].every(x=>/^2149[1-7]$/.test(x)))throw Error('expected local split fixture');
globalThis.fetch=async function(url,options){
 const u=new URL(url);
 if(u.hostname!=='127.0.0.1'||!/^2149[1-7]$/.test(u.port)||u.pathname!=='/message')throw Error('loopback only');
 if(list.has(u.port)&&JSON.parse(options.body).type==='PREPARE')throw Error('withheld prepare in split experiment');
 return raw(url,options);
};
