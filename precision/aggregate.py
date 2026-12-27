"""Group results after the raw-data recount. Standard library only.
Use --print to list the unrounded medians and observed ranges for each group.
"""
from pathlib import Path
from collections import defaultdict,Counter
from statistics import median
import csv,json,sys
ROOT=Path(__file__).resolve().parent
def require(test,msg):
 if not test:raise RuntimeError(msg)
def groups(rows,*labels):
 vals=defaultdict(list)
 for u in rows:vals[tuple(u[k]for k in labels)].append(u)
 return sorted(vals.items())
def roll(rows,names):
 return {k:sum(int(q[k])for q in rows) for k in names.split()}
def summary(seq):
 if not seq:return None
 return [median(seq),min(seq),max(seq)]
def field(rows,k,scale=1):
 return summary([float(z[k])/scale for z in rows if z.get(k,'')!=''])
def compile_tables(root):
 def load(name):
  with (root/(name+'.csv')).open(encoding='utf8',newline='')as f:return list(csv.DictReader(f))
 attempts=load('attempts');rejoins=load('rejoins');turns=load('turns')
 regional=[z for z in load('totals')if z['kind']=='five-host-ssh']
 active={z['suite'] for z in regional}
 require(len(active)==len(regional),'campaign names')
 result={'regional':roll(regional,'attempts runs blocks commit_signatures')}
 completed=[z for z in attempts if z['completed']=='1']
 good=[z for z in completed if z['suite']in active]
 require(len(good)==result['regional']['runs'],'regional groups')
 result['regional']['window_counts']=roll(good,'planned sent seen_in observed unseen blocks active_work_unequal')
 def section(x):
  if x['suite']in ('quiet','quiet512'):return 'omissions'
  if x['suite']=='logcheck':return 'diagnostic'
  return 'primary'
 for name in ('primary','omissions','diagnostic'):
  block=[z for z in regional if section(z)==name]
  trials=[z for z in good if section(z)==name]
  result[name]=roll(block,'attempts runs blocks commit_signatures')
  result[name]['window_counts']=roll(trials,'planned sent seen_in observed unseen blocks active_work_unequal')
  require(result[name]['runs']==len(trials),'denominator')
 for k in ('attempts','runs','blocks','commit_signatures'):
  require(result['primary'][k]+result['omissions'][k]+result['diagnostic'][k]==result['regional'][k],'partition')
 require(result['primary']['attempts']==114 and result['omissions']['attempts']in (4,8),'prespecified cohorts')
 require(result['diagnostic']['attempts']<=1,'single conditional observation')
 result['severe']={}
 for (label,win,arm),items in groups(load('omissions'),'suite','window','mode'):
  v=[z for z in items if z['complete']=='1']
  result['severe'][label+'/'+win+'/'+arm]=dict(attempts=len(items),complete=len(v),
     summaries={k:field(v,k) for k in 'block_rate p99_ms share2 failed affected seconds'.split()},
     counts=roll(v,'planned sent seen within2'))

 for z in completed:
  def num(k):return int(z[k])
  require(num('planned')==num('sent')+num('unsent')==num('rate')*num('seconds'),'planned')
  require(num('sent')==num('negative')+num('rpc')+num('transport')+num('positive'),'dispatches')
  require(num('observed')+num('unseen')==num('planned'),'unseen')
  require(num('positive')==num('ack_inside')+num('ack_follow')+num('ack_unseen'),'acknowledgments')
  require(num('observed')==num('ack_inside')+num('ack_follow')+num('transport_inside')+num('transport_follow'),'observations')
  require(num('by_2s')<=num('observed') and num('observed')>=num('seen_in'),'deadline')
 result['trials']={}
 counts='planned sent observed positive by_2s unsent negative rpc transport ack_unseen poll_errors seen_in blocks nonzero settled active_work_unequal'
 metrics='throughput lag_ms_50 lag_ms_99 scheduled_ms_99 late_dispatch_p99_ms by_2s_pct block_rate block_median_B bytes_per_observed_item final_pct'
 for (lab,arm),rows in groups(attempts,'suite','arm'):
  rows_ok=[r for r in rows if r['completed']=='1']
  entry=dict(attempts=len(rows),complete=len(rows_ok),offer=int(rows[0]['rate']),counts=roll(rows_ok,counts))
  entry['summaries']={k:field(rows_ok,k) for k in metrics.split()}
  if any(u.get('stable')for u in rows_ok):
   tests=[[int(v['condition_'+str(j)])for j in range(1,5)] for v in rows_ok]
   require([all(a)for a in tests]==[t['stable']=='True' for t in rows_ok],'stable windows')
   entry['passes']=sum(map(all,tests))
   entry['failed_by_criterion']=[x.count(0)for x in zip(*tests)]
   entry['over_time']={k:field(rows_ok,k) for k in ('rate72','slope','slope_ack','first24','last24')}
   entry['rise_ms']=summary([float(x['last24'])-float(x['first24']) for x in rows_ok if x['last24']and x['first24']])
  result['trials'][lab+'/'+arm]=entry
 result['paired']={}
 for (lab,tag,r),rows in groups(load('pairs'),'suite','label','rate'):
  ok=[v for v in rows if v['both_complete']=='1']
  stats={k:field(ok,k)for k in rows[0]if k.endswith(('_decrease_pct','_test_minus_base'))}
  result['paired'][lab+'/'+tag+'/'+r]=dict(assigned=len(rows),matched=len(ok),summaries={k:v for k,v in stats.items()if v is not None})
 primary={'loaded','medium','large'}
 stopped=[v for v in good if v['suite']in primary and v['case']in ('single','joint','conflict')]
 rest=[v for v in rejoins if v['suite']in primary]
 result['stops']=dict(networks=len(stopped),members=len(rest),counts=roll(stopped,counts),
  joint_coverage=sum(u['cut_coverage']=='True' for u in stopped),
  same_value=sum(u['cut_same']=='True'for u in stopped),later_commit_sigs=sum(bool(x['later_commit']) for x in rest))
 by_batch={}
 for (batch,),entries in groups(rest,'first_batch'):
  by_batch[batch]=dict(stopped=len(entries),repeated=sum(int(u['same_vote'])for u in entries),
    caught_up=sum(bool(u['anchor'])for u in entries))
  require(by_batch[batch]['stopped']==by_batch[batch]['repeated']+by_batch[batch]['caught_up'],'restart classification')
 result['stops']['by_batch']=by_batch
 result['restart_table']={}
 for (lab,arm),x in groups(stopped,'suite','arm'):
  voter=[v for v in rest if v['suite']==lab and v['arm']==arm]
  require(sum(int(k['cut_voters'])for k in x)==len(voter),'voter coverage')
  counts=roll(x,'cut_voters cut_anchors cut_restored')
  require(counts['cut_restored']==sum(int(r['same_vote'])for r in voter),'replay voters')
  times={k:field(x,'cut_'+k,1e6)for k in ('restart_to_q','restart_to_all','gate_to_all','replay')}
  result['restart_table'][lab+'/'+arm]=dict(counts=counts,n=int(x[0]['n']),networks=len(x),times_seconds=times,
    p99_seconds=field(x,'lag_ms_99',1000))
 result['split_rounds']={}
 for (kind,r),ev in groups([u for u in turns if u['suite']=='loaded'and u['arm']in ('conflict','split')],'arm','round'):
  stats={k:field(ev,k)for k in 'prior_votes pv pv_other pv_nil pc pc_other pc_nil proof_round'.split()}
  result['split_rounds'][kind+'/'+r]=dict(runs=len(ev),votes=stats)
 return result
if __name__=='__main__':
 report=compile_tables(ROOT/'tables')
 if sys.argv[1:]==['--print']:
  print(json.dumps(report,indent=2,ensure_ascii=False,allow_nan=False))
 else:
  require(report==json.loads((ROOT/'aggregates.json').read_bytes()),'group summaries')
  print('Group and paired summaries reproduced. Regional network trials:',report['regional']['attempts'])

