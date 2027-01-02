"""One transaction. Extend only the read horizon in the published collector."""
from pathlib import Path
import tempfile,sys
from shutil import copyfile
src=Path(__file__).resolve().parent/'precision/harness'
if __name__=='__main__':
    with tempfile.TemporaryDirectory(prefix='sparse4-') as tmp:
        dst=Path(tmp)
        for f in src.glob('*.py'):copyfile(f,dst/f.name)
        py=dst/'measure.py'
        t=py.read_text(encoding='utf8')
        old="if c['case']=='quiet':stop=max(stop,40)"
        assert t.count(old)==1
        py.write_text(t.replace(old,"if c['case']=='sparse':stop=max(stop,41)"),encoding='utf8')
        sys.path.insert(0,tmp)
        import measure
        job=measure.trial(4,'sparse',mode='work',rate=1,seconds=1,period=20,budget=3,arm='T',trace=True,profile='first',tag='one')
        measure.suite(Path(sys.argv[1]),None,None,Path(sys.argv[2]),[[job]],'sparse4')
