"""Replay the exact UTF-8 source transmitted by the calibration driver.

The local file was read via Path.read_text(encoding='utf8') before dispatch.
Check the untouched file and its LF source independently, then run the latter.
"""
import hashlib, json, pathlib, subprocess, sys, tempfile
R = pathlib.Path(__file__).resolve().parent
p = R / 'echo_rtt.py'
frozen = json.loads((R / 'release.json').read_bytes())['analysis']['files'][p.name]
program = json.loads((R / 'rtt.json').read_bytes())['program']
if hashlib.sha256(p.read_bytes()).hexdigest() != frozen:
    raise ValueError('frozen local source')
payload = p.read_text(encoding='utf8').encode('utf8')
if hashlib.sha256(payload).hexdigest() != program:
    raise ValueError('transmitted source')
with tempfile.TemporaryDirectory() as folder:
    d = pathlib.Path(folder)
    (d / p.name).write_bytes(payload)
    (d / 'rtt.json').write_bytes((R / 'rtt.json').read_bytes())
    print('Checking echo_rtt.py with verified file and wire digests', flush=True)
    subprocess.run([sys.executable, '-B', '-X', 'utf8', p.name], cwd=d, check=True)

