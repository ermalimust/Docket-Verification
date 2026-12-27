"""Check the original interrupted cloud capture without treating it as a completed trial."""
from pathlib import Path
import argparse,gzip,hashlib,base64,json,tempfile,sys,subprocess
D=Path(__file__).resolve().parent
def check(v,why):
 if not v:raise ValueError(why)
def load(p):return json.loads(gzip.decompress(p.read_bytes()))
def sha(p):
 with p.open('rb')as f:return hashlib.file_digest(f,'sha256').hexdigest()
PROBE=r'''package main
import (
 "bytes"
 "encoding/json"
 "fmt"
 "os"
 "github.com/cometbft/cometbft/types"
 "github.com/cometbft/cometbft/crypto/ed25519"
)
type Entry struct {
 Key []byte
 Sign []byte
 Stage int32
 Vote types.Vote
}
func main(){
 var job struct{Chain string; Items []Entry}
 err:=json.NewDecoder(os.Stdin).Decode(&job);if err!=nil {panic(err)}
 var id types.BlockID
 keys:=map[string]bool{}
 vals:=make([]*types.Validator,0)
 for _,e:=range job.Items {
  if e.Stage==1 {vals=append(vals,types.NewValidator(ed25519.PubKey(e.Key),1))}
 }
 vs:=types.NewValidatorSet(vals)
 if vs.Size()!=16 || len(job.Items)!=32 || job.Chain=="" {panic("fixture")}
 for i,e:=range job.Items {
  pk:=ed25519.PubKey(e.Key)
  v:=e.Vote
  if err:=v.ValidateBasic();err!=nil {panic(err)}
  if err:=v.Verify(job.Chain,pk);err!=nil {panic(err)}
  idx,_:=vs.GetByAddress(pk.Address())
  if i==0 {id=v.BlockID}
  key:=fmt.Sprintf("%X:%d",pk.Address(),e.Stage)
  if keys[key] || idx!=v.ValidatorIndex || !v.BlockID.Equals(id) || id.IsZero() || v.Height!=21 ||
     v.Round!=0 || int32(v.Type)!=e.Stage || !bytes.Equal(types.VoteSignBytes(job.Chain,v.ToProto()),e.Sign) {panic("record")}
  keys[key]=true
 }
 fmt.Println("Matched 16 signed prevotes and 16 signed precommits. No restart request.")
}
'''
def run(tree):
 d=D/'data'/'large'
 a=[json.loads(x) for x in (d/'runs.ndjson').read_bytes().splitlines()]
 check([u['status'] for u in a]==['ok','ok','failed'],'outcomes')
 entry=a[2];path=d/('partial-'+entry['file'])
 check(entry['index']==3 and entry['cell']['case']=='joint' and entry['partial']==sha(path),'partial record')
 check((entry['reason'],entry['line'])==('RuntimeError',51),'worker call site')
 note=json.loads((D/'capture-error.json').read_bytes())
 check(note['capture_sha256']==sha(path) and note['source']=='redacted controller excerpt' and note['path_suffix']=='cs.wal/wal' and note['cause_reported']=='FileNotFoundError'and note['errno']==2,'excerpt')
 x=load(path);m=x['meta']
 check(x['raw'] is None and m['target']==21 and len(x['events'])==16,'no completed client sample')
 start=[v for v in m['actions'] if v['action']=='sender-launch']
 check(len(start)==1 and len(m['actions'])==5,'startup actions')
 actions=m['actions'][-2:];order=m['order']
 check(actions[0]['action']=='held'and actions[0]['gate']=='signed-unsent'and sorted(actions[0]['who'])==list(range(16)),'gate')
 check(actions[1]['action']=='request-stop' and actions[1]['who']==order[11:] and not m['cuts'],'no restart or cut snapshot')
 check([j for j in order if not x['alive'][j]]==order[11:] and all(x['alive'][j]=={'app':None,'val':None}for j in order[:11]),'stopped group')
 fixture=d/'input-1.json.gz';check(sha(fixture)==entry['fixture'],'genesis')
 gen=json.loads(base64.b64decode(load(fixture)['Genesis'],validate=True))
 check(gen['chain_id']==m['rules']['Chain'] and len(gen['validators'])==16,'fixed membership')
 items=[];target=None
 for genesis,events in zip(gen['validators'],x['events']):
  a=[e for e in events if e['h']==21 and e['event'] in ['intent','signed']]
  check([e['event']for e in a[-4:]]==['intent','signed']*2 and events[-1]==a[-1],'events at cut')
  for stage,(e,u) in enumerate(zip(a[-4::2],a[-3::2]),1):
   v=u['data'];z=e['data'];b=v['block_id']
   if target is None:target=b
   check(int(v['height'])==21 and v['round']==0 and v['type']==stage and target==b and b['hash'] and genesis['address']==v['validator_address'],'same value')
   check(z['Kind']=='vote'and z['Height']==21 and z['Round']==0 and z['Step']==stage+1,'intent')
   if stage==2:check(z['Lock']==z['Block']and z['LockRound']==0,'lock position')
   items.append(dict(Key=genesis['pub_key']['value'],Sign=z['Sign'],Stage=stage,Vote=v))
 print('Partial attempt: all 16 reached the gate. Stop requested for five. Controller did not request a restart.',flush=True)
 if tree:
  with tempfile.TemporaryDirectory(prefix='checkvotes-')as tmp:
   src=Path(tmp)/'check.go';src.write_text(PROBE,encoding='utf8',newline='\n')
   subprocess.run(['go','run','-mod=readonly',str(src)],cwd=tree/'external/cometbft-v0.39.3',input=json.dumps(dict(Chain=gen['chain_id'],Items=items)).encode(),check=True)
if __name__=='__main__':
 p=argparse.ArgumentParser();p.add_argument('--src',type=Path)
 run(p.parse_args().src)

