"""Recheck the additional event guard independently of the original paired cohort.
Run on Windows from the study root, with the pinned original release for fixtures.
"""
from pathlib import Path
import argparse,json,platform,subprocess,sys
import regress as r
import crash
src=Path(__file__).resolve().parent
guard=src/'guarded/experiments'
def check_files():
    manifest={p.relative_to(guard).as_posix():r.sha(p.read_bytes()) for p in sorted(guard.rglob('*.mjs'))}
    r.must(len(manifest)==11,'guard source count')
    changed=[k for k,d in manifest.items() if r.sha((src/'experiments'/k).read_bytes())!=d]
    r.must(changed==['code/bft_prototype/replica.mjs'],'guard change scope')
    return manifest
def run(job):
    r.COPY=guard
    r.report('guarded_code',test=job,sources=check_files(),system=platform.platform(),
        node=subprocess.check_output([r.node,'-v'],text=True).strip(),archive=r.EXPECTED)
    with r.tempdir() as tmp:
        w=Path(tmp)
        def cuts(work):crash.execute(work,3)
        tasks={'smoke':r.smoke,'storage':r.storage_checks,'clean':r.check_clean,
               'faults':r.fault_cases,'cuts':cuts,'longrun':r.longrun}
        try:tasks[job](w)
        except Exception:
            r.dump(w)
            raise
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('job',choices=['smoke','storage','clean','faults','cuts','longrun'])
    run(p.parse_args().job)
