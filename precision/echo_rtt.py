"""Offline calibration with four dedicated, mutually allowlisted workers.
Call one(settings) per worker with a common future UTC start in seconds,
the four distinct private interface addresses in v1..v4 order and the
worker's zero-based index. No consensus processes may be running."""
import ipaddress,json,os,socket,threading,time,statistics,hashlib
N=32
PORT=26656
SLOT=3
PAIRS=[(i,j) for i in range(4)for j in range(4)if i!=j]
def require(x):
 if not x:raise ValueError('calibration invariant')
def rec(s,k):
 b=b''
 while len(b)<k:
  v=s.recv(k-len(b));require(v);b+=v
 return b
def one(cfg):
 me,ips,start=cfg['idx'],cfg['ips'],cfg['start']
 require(len(set(ips))==len(ips)==4 and me in range(4) and os.geteuid()!=0 and 0<start-time.time()<95)
 require(all(ipaddress.IPv4Address(x).is_private and not ipaddress.IPv4Address(x).is_loopback for x in ips))
 stop=start+SLOT*len(PAIRS)+8
 samples=[hashlib.sha256(('period-echo-%02d'%i).encode()).digest() for i in range(1+N)]
 rows=[];done=[];failed=[]
 def listen():
  try:
   with socket.socket() as serv:
    serv.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
    serv.bind((ips[me],PORT));serv.listen(3)
    rest=set(range(4))-{me}
    while rest:
     serv.settimeout(max(.1,stop-time.time()))
     s,addr=serv.accept()
     with s:
      i=ips.index(addr[0]);require(i in rest);s.settimeout(4)
      s.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
      for b in samples:
       require(rec(s,len(b))==b);s.sendall(b)
      done.append(i);rest.remove(i)
  except Exception as e:failed.append(type(e).__name__)
 t=threading.Thread(target=listen,daemon=True);t.start()
 for k,(src,dst) in enumerate(PAIRS):
  if me!=src:continue
  time.sleep(max(0,start+k*SLOT-time.time()))
  z=dict(src=src,dst=dst,slot=k,began=time.time())
  with socket.socket() as sock:
   sock.setsockopt(socket.IPPROTO_TCP,socket.TCP_NODELAY,1)
   sock.settimeout(4);sock.bind((ips[me],0))
   tic=time.perf_counter_ns();sock.connect((ips[dst],PORT))
   z['connect_us']=round((time.perf_counter_ns()-tic)/1000)
   seq=[]
   for b in samples:
    tic=time.perf_counter_ns();sock.sendall(b);require(rec(sock,len(b))==b)
    seq.append(round((time.perf_counter_ns()-tic)/1000))
   z.update(first_us=seq[0],echo_us=seq[1:],ended=time.time())
   rows.append(z)
 t.join(max(.1,stop-time.time()+1))
 require(not failed and len(done)==len(rows)==3)
 return dict(src=me,received=sorted(done),outgoing=rows,start=start)
def summarize(doc):
 data=doc['results'];start=doc['epoch'];require(sorted(data)==['v1','v2','v3','v4'])
 links=[];last=0;cities=['Beijing','Beijing','Shanghai','Shenzhen']
 for i in range(4):
  v=data['v'+str(i+1)]
  require(v['start']==start and v['src']==i and v['received']==sorted(set(range(4))-{i})and len(v['outgoing'])==3)
  for r in v['outgoing']:
   k=len(links);j=r['dst'];a=r['echo_us']
   require(r['src']==i and k==r['slot']and (i,j)==PAIRS[k]and len(a)==N and min(a)>0)
   require(last<r['began']<r['ended'] and abs(r['began']-start-k*SLOT)<.6)
   last=r['ended']
   links.append(dict(source=i+1,destination=j+1,region1=cities[i],region2=cities[j],
           n=len(a),min_ms=min(a)/1000,median_ms=statistics.median(a)/1000,max_ms=max(a)/1000))
 return links
if __name__=='__main__':
 if 'SETTINGS'in globals():print(json.dumps(one(SETTINGS),separators=(',',':')))
 else:
  import sys,pathlib
  p=pathlib.Path(__file__);a=json.loads((p.parent/'rtt.json').read_bytes())
  require(a['program']==hashlib.sha256(p.read_bytes()).hexdigest())
  print(json.dumps(summarize(a),indent=2))

