"""Three four-triple batches. W=Work, P=Stock, R=RR. All six orders twice."""
def layout(rep):
 if not 1<=rep<=12:raise ValueError('rep')
 batch,k=divmod(rep-1,4)
 rank=(k+2*batch)%4
 host=(rank+batch+1)%4
 # Rotate physical placement at fixed rank. Across all groups every rank
 # and physical host serves as beneficiary three times.
 seq=('WPR' if rank%2==0 else 'RPW')
 pos=(rank//2+batch)%3
 return host,rank,seq[pos:]+seq[:pos]
def jobs(label):
 from measure import trial
 batch=['fifo1','fifo2','fifo3'].index(label)
 def arm(k,a):
  return trial(n=4,arm='P' if a=='P' else 'T',mode={'P':'stock','R':'rr','W':'work'}[a],trace=False,rate=0,seconds=0,rep=k,tag=a)
 return [[arm(k,a) for a in layout(k)[2]] for k in range(1+batch*4,5+batch*4)]
