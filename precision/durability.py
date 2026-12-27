"""Test a tentative per-height delta and the next reset without changing the build."""
import sys,tempfile,subprocess as sp,json,shutil
from pathlib import Path
D=Path(__file__).resolve().parent
def main(tree):
 app=tree/'code/cometbft_integration'
 # Reuse the application test fixture and all of its key-generation code.
 # The temporary overlay adds a new test and never edits a measured file.
 unit=(app/'app/docket_transition_test.go').read_text(encoding='utf8')
 prefix=unit[:unit.index('var original []byte')]
 assert 'func TestPeriodCommitRestart' in prefix and 'Period: 6' in prefix
 prefix=prefix.replace('func TestPeriodCommitRestart','func TestPeriodJournalAt1190').replace('Period: 6','Period: 20')
 prefix=prefix.replace('"bytes"','"bytes"\n "reflect"')
 with tempfile.TemporaryDirectory()as d:
  out=Path(d);overlay=out/'overlay.json';source=out/'durability_test.go'
  source.write_text(prefix+(D/'durability.go.txt').read_text(encoding='utf8'),encoding='utf8')
  overlay.write_text(json.dumps(dict(Replace={str(app/'app/period_journal_test.go'):str(source)})))
  p=sp.run([shutil.which('go'),'test','-mod=readonly','-count=1','-overlay',str(overlay),'-v','./app','-run','^TestPeriodJournalAt1190$'],cwd=app,text=True,capture_output=True)
  if p.returncode:raise RuntimeError(p.stdout[-1500:]+'\n'+p.stderr[-600:])
  outcome=' '.join(x.strip() for x in p.stdout.splitlines()if x.startswith('PERSIST '))
  assert outcome=='PERSIST 1210 1210 1210 6 1 4',outcome
  print(outcome)
if __name__=='__main__':main(Path(sys.argv[1]).resolve())
