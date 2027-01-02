def jobs(label):
 from measure import trial
 if label=='local1':return [[trial(4,k,seconds=24,period=20,rep=2) for k in ['single','conflict','joint','split','held','clean']]]
 if label=='local2':return [[trial(7,'single',rate=128,seconds=20,period=20,rep=3)]]
 if label=='local3':return [[trial(4,'clean',mode=m,arm=a,trace=False,seconds=6,rate=64,tag=k,verbose=v) for k,m,a,v in [('P','work','P',False),('A','work','A',False),('H','history','T',False),('R','recent','T',False),('RR','rr','T',False),('verbose','work','T',True)]]]
 if label=='local4':return [[trial(4,k,seconds=24,rep=3) for k in ('joint','single','conflict')]]
 if label=='local5':return [[trial(16,'single',seconds=36,rate=128,rep=2)]]
 # Decisions on additional strata are conditional on successful pilot
 # operation, remaining time and metered traffic, never on effect size.
 def cross(items,seq):return [[items[i] for i in row] for row in seq]
 def balanced(items,reps):
  n=len(items)
  order=[0]+[j if d%2 else n-j for d in range(1,n) for j in [(d+1)//2]]
  return cross(items,[[(j+i)%n for j in order]for i in range(reps)])
 if label=='precisioncheck':
  return [[trial(4,'clean',rate=96,seconds=10,period=10,trace=False,rep=1,arm='A',tag='validate'),
           trial(4,'clean',rate=96,seconds=10,period=10,trace=False,rep=1,tag='work'),
           trial(4,'clean',rate=96,seconds=10,period=10,trace=False,mode='recent',rep=1,tag='recent'),
           trial(4,'single',rate=128,seconds=16,period=10,rep=1)]]
 if label in ('quiet','quiet512','localquiet','localdrop'):
  # One shared fixture within each pair. The first address earns
  # every work unit. The first two addresses keep voting but do
  # not propose in the entire second period.
  rate=512 if label in ('quiet512','localdrop') else 128
  high=rate==512
  sequences=[['work','flat'],['flat','work']]
  if high:sequences=sequences[::-1]
  if label.startswith('local'):sequences=sequences[:1]
  return [[trial(7,'quiet',mode=mode,seconds=144,trace=True,
                 tag=mode,profile='first',rep=i+(2 if high else 0),rate=rate)
           for mode in seq] for i,seq in enumerate(sequences,1)]
 if label=='pilot':
  return [[trial(case=k,seconds=32,rep=2) for k in ('single','conflict','joint')]]
 if label in ('loaded','medium','large','extra','wide','repeat'):
  if label=='loaded':
   n,sec,arms,r=4,32,['clean','single','conflict','split','held','joint'],6
  elif label=='medium':
   n,sec,arms,r=7,36,['clean','single','joint','skip'],3
  elif label in ('large','extra'):
   n,sec,arms,r=16,48,['single','clean','joint'],1
   if label=='extra':return [[trial(n,a,seconds=sec,rep=i) for a in cells] for i,cells in enumerate(balanced(arms,3)[1:],2)]
  elif label=='wide':
   n,sec,arms,r=16,48,['single','clean','joint'],2
   return [[trial(n,a,seconds=sec,rep=i,rate=128) for a in cells] for i,cells in enumerate(balanced(arms,r),1)]
  elif label=='repeat':
   n,sec,arms,r=4,40,['single','joint','conflict'],3
  return [[trial(n,a,seconds=sec,rep=i) for a in cells] for i,cells in enumerate(balanced(arms,r),1)]
 if label=='compare':
  # reverse pairs balance linear drift within each calendar pair
  tags=['stock','app','work','history','recent','rr','full']
  order=[tags,tags[::-1],tags[3:]+tags[:3],(tags[3:]+tags[:3])[::-1]]
  return [[trial(arm={'stock':'P','app':'A'}.get(t,'T'),mode=t if t in ['rr','history','recent'] else 'work',seconds=32,
                 trace=False,tag=t,verbose=t=='full',rep=i) for t in row] for i,row in enumerate(order,1)]
 if label=='steady':
  return [[trial(rate=r,seconds=96,trace=False,tag='load'+str(r),rep=i) for r in row]
          for i,row in enumerate(balanced([128,256,512],3),1)]
 if label=='skew':
  return [[trial(seconds=96,period=80,budget=64,trace=False,tag='share',rep=i)] for i in range(1,4)]
 if label=='overload':
  return [[trial(rate=r,seconds=96,trace=False,tag='load'+str(r),rep=i) for r in row]
          for i,row in enumerate(balanced([768,1024],2),1)]
 if label=='absence':
  return [[trial(case='skip',mode=m,seconds=32,tag=m,rep=i) for m in cells]
          for i,cells in enumerate(balanced(['work','rr','history','recent'],3),1)]
 raise ValueError('unknown campaign')
