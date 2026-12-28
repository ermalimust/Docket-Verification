"""Reconstruct local testnet TOML files. No validators, apps or public listeners."""
import hashlib,json,sys,tempfile,tomllib,os
from pathlib import Path
D=Path(__file__).resolve().parent
P=D.parent
from verify_local import require,digest,doc
def check(root):
    tag='windows-amd64'if os.name=='nt'else 'linux-amd64'
    base=root/tag
    spec=doc(P/'release.json')
    require(doc(base/'build.json')==spec['expected'][tag],'build digests')
    for k,h in spec['expected'][tag]['files'].items():
        require(digest(base/k)==h,'binary '+k)
    for name,h in spec['components'].items():
        if name.endswith('.py'):require(digest(P/'harness'/name)==h,'controller '+name)
    record=doc(D/'config.json')
    for path,sha in record['matching_source_files'].items():
        source=(root/'tree/external/cometbft-v0.39.3'/path).read_bytes().replace(b'\r\n',b'\n')
        identifier=hashlib.sha1(b'blob '+str(len(source)).encode()+b'\0'+source).hexdigest()
        require(identifier==sha,('source',path))
    sys.path.insert(0,str(P/'harness'))
    from fleet import Fleet,config,TIMEOUTS
    from role import ip
    fleet=Fleet(base)
    require(not fleet.wan and record['timeouts']==TIMEOUTS,'loopback only')
    configs=[]
    for exe in ('native','regulator'):
        with tempfile.TemporaryDirectory(prefix='local-cfg-')as folder:
            home=Path(folder)
            fleet.run(home,exe,'--home','cli','testnet','--v','4','--n','0','--o','net','--populate-persistent-peers','--starting-ip-address',ip(0))
            for i in range(4):
                template=(home/f'net/node{i}/config/config.toml').read_bytes()
                before=tomllib.loads(template.decode())
                rendered=tomllib.loads(config(template,fleet,i,[f'{k+1:040x}'for k in range(4)]).decode())
                require(before['blocksync']==rendered['blocksync'],'block-sync override')
                configs.append(dict(template=exe,member=i,adaptive_sync=rendered['blocksync']['adaptive_sync'],
                                state_sync=rendered['statesync']['enable'],blocksync=rendered['blocksync']['version']))
    require(configs==record['templates'],'configuration samples')
    print('Checked source object identifiers and eight generated TOML files. Adaptive sync and state sync off.')
if __name__=='__main__':check(Path(sys.argv[1]).resolve())
