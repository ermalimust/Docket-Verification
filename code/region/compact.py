"""Share repeated signed messages by exact JSON value, preserving every order."""
import json,gzip,sys
from pathlib import Path
def pack(src,dest):
    d=json.loads(gzip.decompress(src.read_bytes()))
    if 'dictionary' in d:raise ValueError('already packed')
    tables=d['dictionary']={'proposals':[],'votes':[]}
    idx={}
    def insert(k,x):
        blob=json.dumps(x,separators=(',',':'))
        if (k,blob) not in idx:
            idx[k,blob]=len(tables[k]);tables[k].append(x)
        return idx[k,blob]
    for a in d['roles']:
        for row in a['log'][1:]:
            row['proposal']=insert('proposals',row['proposal'])
            row['votes']=[insert('votes',v) for v in row['votes']]
    raw=gzip.compress(json.dumps(d,separators=(',',':')).encode(),compresslevel=7,mtime=0)
    for a in d['roles']:
        for row in a['log'][1:]:
            row['proposal']=tables['proposals'][row['proposal']]
            row['votes']=[tables['votes'][i] for i in row['votes']]
    d.pop('dictionary')
    if d!=json.loads(gzip.decompress(src.read_bytes())):raise ValueError('packing changed an observation')
    with dest.open('xb') as f:f.write(raw)
    print(src.stat().st_size,'->',len(raw))
if __name__=='__main__':pack(Path(sys.argv[1]),Path(sys.argv[2]))
