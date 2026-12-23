"""No network operations. Test private endpoint, identity and packaging checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from copy import deepcopy
import json,sys,subprocess
from kit import names,stage,layout,need
from role import read,digest

def test():
    inv=Path(__file__).with_name('inventory.example.json')
    hosts=layout(inv);failures=0;count=0
    with TemporaryDirectory(prefix='stage-') as d:
        tmp=Path(d);badfile=tmp/'bad.json'
        for k in ['reused','id','region','short','public','loopback','wildcard','reserved','shared','v6']:
            obj=deepcopy(read(inv));first=obj['validators'][0]
            if k=='reused':first['host']=obj['loadgen']['host']
            elif k=='region':first['region']='shenzhen'
            elif k=='id':first['id']='v6'
            elif k=='short':obj['validators'].pop()
            else:first['host']={'public':'198.51.100.12','loopback':'127.0.0.1','wildcard':'0.0.0.0','reserved':'224.0.0.1','shared':'100.64.1.2','v6':'::1'}[k]
            badfile.write_text(json.dumps(obj))
            try:layout(badfile)
            except ValueError:failures+=1
            else:raise ValueError('accepted '+k)
        for profile in 'GL':
            out=tmp/profile;stage(out,profile,inv)
            try:stage(out,profile,inv)
            except ValueError:failures+=1
            else:raise ValueError('overwrote existing cell')
            keys=set();tokens=set()
            for i,k in enumerate(names+['loadgen']):
                home=out/k;m=read(home/'manifest.json')
                need(m['profile']==profile and m['role']==k and m['local']==False,'label')
                for f,v in m['hashes'].items():need(digest(home/f)==v,'changed '+f)
                tokens.add(digest(home/'control-token.txt'))
                if i<7:
                    c=read(home/'config.json')
                    need(c['bind_host']==hosts[i] and [x['host'] for x in c['peers']]==hosts[:7] and c['port']==19400,'wrong endpoints')
                    need(not (home/'policy-key.json').exists(),'issuer material sent to validator')
                    need((home/'provision.mjs').is_file()==(profile=='L'),'wrong provisioner')
                    keys.add(c['private_key_pem'])
                else:
                    need((home/'targets.txt').read_text().strip().split(',')==[h+':19400' for h in hosts[:7]],'targets')
                    need(not (home/'config.json').exists(),'validator material sent to load generator')
                    keys.add(read(home/'policy-key.json')['private_key_pem'])
                count+=1
            need(len(tokens)==1 and len(keys)==8,'role credentials')
            # info is local even with a non-local manifest. Never start, dial or stop these roles.
            h=out/'v1';z=subprocess.check_output([sys.executable,'-B','role.py','info'],cwd=h)
            need(json.loads(z)['role']=='v1','host inventory')
            (h/'config.json').write_text('{}')
            p=subprocess.run([sys.executable,'-B','role.py','info'],cwd=h,capture_output=True)
            need(p.returncode!=0 and b'role file mismatch' in p.stderr,'ignored changed role')
            failures+=1
    print(json.dumps(dict(roles_checked=count,rejections=failures,network_actions=0)))
if __name__=='__main__':test()
