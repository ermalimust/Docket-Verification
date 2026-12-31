def jobs(label):
 from measure import trial
 # One group per invocation. Same seven keys, slot placement, genesis,
 # fixture, signed request stream and ingress within each triple.
 # T: Work. P: stock. C: Algorithm 2. No consensus parameters vary. Two process pairs stop after height 20.
 if label not in ['local','low1','low2','low3','high1','high2','high3']:raise ValueError(label)
 high=label.startswith('high')
 rep=1 if label=='local' else int(label[-1])
 order=(['CTP','TPC','PCT'] if high else ['PTC','TCP','CPT'])[rep-1]
 armname={'T':'work','P':'stock','C':'carousel'}
 return [[trial(7,'crash',arm=s,mode='work' if s=='T' else armname[s],seconds=144,
                rate=512 if high else 128,trace=True,tag=armname[s],
                profile='first',rep=rep)for s in order]]
