"""Repeat selected upstream tests with T disabled. Windows-only test fixture fix.
Use go test's overlay. No edit to the upstream sources or compiled node.
"""
import os,re,sys,tempfile,json,subprocess,hashlib
from pathlib import Path
def run(root,space=False):
    engine=root/'external/cometbft-v0.39.3'
    f=engine/'consensus/common_test.go'
    label='^Test(WALMsgProto|WALSelectiveFsync|HandshakeReplay(All|Some|One|None)|StateLock.*|SetValidBlockOnDelayed.*|ProposeValidBlock|ResetTimeoutPrecommitUponNewHeight)$'
    with tempfile.TemporaryDirectory(dir=root,prefix='reg-') as d:
        path=Path(d);env={k:v for k,v in os.environ.items() if not k.startswith('DOCKET_')}
        env.update(TEMP=d,TMP=d,GOTOOLCHAIN='local',GOWORK='off',GOENV='off',CGO_ENABLED='0',GOFLAGS='-buildvcs=false')
        opts=[]
        if space and os.name!='nt':raise ValueError('fixture delay only supported on Windows')
        if os.name=='nt':
            b=f.read_text(encoding='utf8')
            target='privVal = privval.GenFilePV(tempKeyFile.Name(), tempStateFile.Name())'
            if b.count(target)!=1:raise ValueError('unexpected fixture')
            b=b.replace(target,'require.NoError(t,tempKeyFile.Close())\n\t\t\trequire.NoError(t,tempStateFile.Close())\n\t\t\t'+target)
            if space:
                target='func (vs *validatorStub) signVote('
                if b.count(target)!=1:raise ValueError('unexpected mock')
                start=b.index('pubKey, err := vs.GetPubKey()',b.index(target))
                b=b[:start]+'time.Sleep(2*time.Millisecond)\n\t'+b[start:]
            overlay=path/'fixture.go';overlay.write_bytes(b.encode())
            j=path/'overlay.json';j.write_text(json.dumps({'Replace':{str(f):str(overlay)}}))
            opts=['-overlay='+str(j)]
        p=subprocess.run(['go','test',*opts,'-mod=readonly','-count=1','-timeout','5m','-run',label,'-v','./consensus'],env=env,cwd=engine,capture_output=True)
        if p.returncode:
            out=(p.stdout+p.stderr).decode(errors='replace')
            print('\n'.join(s[:300] for s in out.splitlines() if 'FAIL' in s or 'panic:' in s or 'Error:' in s or '.go:' in s)[:1800],file=sys.stderr)
            raise SystemExit(p.returncode)
        tests=re.findall(r'(?m)^--- PASS: ([a-zA-Z0-9_]+)',p.stdout.decode(errors='replace'))
        if len(tests)<15:raise RuntimeError('coverage')
        print(json.dumps({'T_enabled':False,'mock_delay_ms':2 if space else 0,'fixture_handle_close':bool(opts),'passed':sorted(tests)}))
if __name__=='__main__':run(Path(sys.argv[1]).resolve(),'--space-stubs' in sys.argv[2:])
