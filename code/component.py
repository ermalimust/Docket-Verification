"""Isolate how two growing identifier lists affect the prototype.
No old archive, validator keys or installed libraries are required.
Use: python code/component.py NEW_FOLDER [--pilot]
"""
from pathlib import Path
import subprocess,tempfile,shutil,sys,hashlib,json,statistics as st,argparse
src=Path(__file__).resolve().parent
def run(a):
    a.out.mkdir(parents=True,exist_ok=False)
    for rep in range(1,2 if a.pilot else 5):
        with tempfile.TemporaryDirectory(prefix='docket_component_') as tmp:
            work=Path(tmp)
            if 'onedrive' in str(work).lower():raise RuntimeError('scratch must be local')
            job=[shutil.which('node') or 'node',str(src/'component.mjs'),str(rep)]
            if a.pilot:job+=['--pilot']
            r=subprocess.run(job,cwd=work,capture_output=True,timeout=600)
            if r.returncode:
                sys.stderr.buffer.write(r.stderr[-1800:]);raise RuntimeError('component assertions')
            rows=[json.loads(v) for v in r.stdout.splitlines()]
            if len(rows)!=5 or rows[0]['kind']!='header':raise ValueError('progress')
            (a.out/f'run{rep}.ndjson').write_bytes(r.stdout)
            for case in rows[1:]:
                times=[round(st.median(v/1e6 for i,m,v in case['data'] if m==k),4) for k in ['empty','regular','once','old_image','new_image']]
                print(rep,case['n'],case['bytes'],*times,flush=True)
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('out',type=Path)
    p.add_argument('--pilot',action='store_true')
    run(p.parse_args())
