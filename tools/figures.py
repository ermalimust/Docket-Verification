"""Regenerate the evaluation figures from CSV measurements, with vector text.
Requirements: Python 3.12, NumPy, Matplotlib. No installed LaTeX required.
"""
from pathlib import Path
import csv, json, math, statistics as st, argparse, os
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.ticker import FixedLocator, FixedFormatter
from matplotlib.lines import Line2D
import numpy as np
root=Path(__file__).resolve().parents[1]
out=root/'paper/fig'
mpl.rcParams.update({'font.family':'DejaVu Sans','font.size':7.45,'mathtext.fontset':'dejavusans',
 'axes.labelsize':7.6,'axes.titlesize':8.05,'axes.labelpad':3,'axes.titleweight':'bold',
 'axes.spines.right':False,'axes.spines.top':False,'axes.edgecolor':'#7c8790','axes.linewidth':.55,
 'axes.axisbelow':True,'axes.grid':False,'axes.titlelocation':'left','axes.titlepad':6,
 'xtick.direction':'out','ytick.direction':'out','xtick.major.size':2.2,'ytick.major.size':2.2,
 'xtick.major.width':.55,'ytick.major.width':.55,'xtick.major.pad':2.5,'ytick.major.pad':2.8,
 'ytick.labelsize':7.05,'xtick.labelsize':7.05,'xtick.color':'#314657','ytick.color':'#314657',
 'text.color':'#192d3e','axes.labelcolor':'#192d3e',
 'lines.linewidth':1.22,'lines.markersize':3.8,'legend.fontsize':6.95,'legend.frameon':False,
 'legend.columnspacing':1.3,'legend.handlelength':1.7,'legend.handletextpad':.55,
 'pdf.fonttype':42,'ps.fonttype':42,'pdf.compression':9,'pdf.use14corefonts':False,
 'svg.fonttype':'none','hatch.linewidth':.5})
blue='#1263a1'; green='#087769'; amber='#ae4b14'; ink='#334b60'; gray='#607489'; light='#d9e1e8'
def get(name):
    with (root/'evidence/tables'/name).open(encoding='utf-8-sig') as f:return list(csv.DictReader(f))
def done(fig,name):
    for a in fig.axes:
        a.set_axisbelow(True)
    fig.savefig(out/(name+'.pdf'),metadata={'Creator':'Docket evaluation','CreationDate':None,'ModDate':None},facecolor='white')
    plt.close(fig)
def grid(a,axis='y'):
    a.grid(axis=axis,linewidth=.48,color=light)
def perf():
    data=get('short.csv')
    fig,axes=plt.subplots(1,3,figsize=(7.12,1.89),sharey=True)
    fig.subplots_adjust(left=.128,right=.985,top=.805,bottom=.29,wspace=.16)
    for j,(a,m,condition,title) in enumerate(zip(axes,['h1','h2','h2'],['HEALTHY','HEALTHY','TOP_SILENT'],
            ['(a)  Admission, h = 1','(b)  Healthy, h = 2','(c)  Silence, h = 2'])):
        a.set_title(title)
        a.set_xlim(-5,30);a.set_ylim(-.6,3.6)
        a.set_xticks([0,10,20,30]);a.set_yticks([3,2,1,0],['Local   B0','Local   B4','Delay   B0','Delay   B4'])
        a.tick_params(axis='y',length=0,pad=5);a.spines['left'].set_visible(False)
        grid(a,'x');a.axvline(0,color=gray,lw=.82,ls='--')
        a.axhline(1.5,color=light,lw=.46)
        for k,(net,rule) in enumerate([('LAN','B0'),('LAN','B4'),('WAN_EMULATED','B0'),('WAN_EMULATED','B4')]):
            [r]=[r for r in data if r['network']==net and r['strategy'].startswith(rule) and
                  r['scenario']==condition and r['metric']==m and r['campaign']=='main']
            mid,lo,hi=[float(r[z]) for z in ('diff_median','paired_ci_low','paired_ci_high')]
            col=blue if rule=='B4' else gray;style='D' if rule=='B4' else 'o'
            a.errorbar(mid,3-k,xerr=[[mid-lo],[hi-mid]],fmt=style,color=col,lw=1.15,
                       capsize=2.65,markersize=4.65,mfc=col if rule=='B4' else 'white',mew=.95)
    fig.text(.55,.045,"Paired change in observed commit time (ms)   ·   revised minus original",ha='center',fontsize=7.5)
    done(fig,'fig_performance_recovery')
def allocation():
    entries=get('longrun.csv'); ref=get('profile.csv')
    assert [x['winner'] for x in entries[1:13]]==[x['winner'] for x in entries[13:25]]
    fig,axs=plt.subplots(1,3,figsize=(7.12,2.02),gridspec_kw={'width_ratios':[1.24,1.02,1.11]})
    fig.subplots_adjust(left=.047,right=.985,bottom=.245,top=.82,wspace=.42)
    a,b,c=axs
    a.set_title('(a)  First 25 heights')
    levels=[3,2,1,0]
    a.set_xlim(.3,25.75);a.set_xticks([1,5,10,15,20,25]);a.set_ylim(-.47,3.51)
    a.set_yticks(levels,['v1','v2','v3','v4']);a.set_xlabel('Height');a.spines['left'].set_visible(False)
    a.tick_params(axis='y',length=0);a.axvspan(.5,1.5,color='#f6ded0',zorder=-2)
    a.axvline(13.5,color='#8da1ae',lw=.65,ls='--')
    grid(a)
    for j,r in enumerate(entries[:25]):
        y=4-int(r['winner'][1])
        a.plot(j+1,y,marker='s' if j else 'D',color=(blue if y==3 else gray) if j else amber,ms=3.6)
    b.set_title('(b)  After activation')
    b.set_ylim(-.47,3.51);b.set_yticks(levels,['v1','v2','v3','v4']);b.set_xlim(0,98)
    b.set_xlabel('Proposal share (%)');b.set_xticks([0,25,50,75])
    b.tick_params(axis='y',length=0);grid(b,'x')
    for k,y in enumerate(levels):
        count=sum(e['winner']==('v'+str(k+1)) for e in entries[1:])
        pct=100*count/(len(entries)-1)
        b.barh(y,pct,height=.51,color=blue if not k else gray)
        b.text(pct+2,y,f'{count:,}',va='center',fontsize=6.75)
    c.set_title('(c)  Fixed weights')
    c.set_xlim(0,1.36);c.set_ylim(-.47,3.51);c.set_xlabel('Concentration (HHI)')
    c.set_yticks(levels,['Equal','9 : 1','17 : 1','65 : 1']);c.set_xticks([0,.5,1],['0','0.5','1'])
    c.tick_params(axis='y',length=0);grid(c,'x')
    for j,(e,y) in enumerate(zip(ref,levels)):
        x=float(e['observed_hhi'])
        c.barh(y,x,height=.51,color=(blue if j==1 else gray))
        c.text(x+.04,y,'gap '+e['maximum_gap_any_validator'],ha='left',va='center',fontsize=6.75)
    done(fig,'fig_allocation_concentration')
def inclusion():
    data=get('weights.csv');curve=[r for r in data if r['family']=='inflation'];cap=[r for r in data if r['family']=='cap']
    a1=get('delay.csv')[0]
    fig,axs=plt.subplots(1,3,figsize=(7.12,2.27),gridspec_kw={'width_ratios':[1,1.03,1.13]})
    fig.subplots_adjust(left=.074,right=.987,bottom=.225,top=.827,wspace=.42)
    a,b,c=axs
    for ax,t in zip(axs,['(a)  Credit and share','(b)  Longest run','(c)  Inclusion delay']):
        ax.set_title(t);grid(ax)
    a.set_ylabel('Share (%)');a.set_xlabel('Credit before clipping')
    a.axvspan(64,132,color='#ecf2f7')
    a.plot([int(x['credit']) for x in curve],[100*float(x['observed']) for x in curve],'-o',color=blue)
    a.axvline(64,color=gray,lw=.7,ls='--')
    a.set_xlim(-4,132);a.set_ylim(0,104);a.set_xticks([0,32,64,96,128]);a.set_yticks([0,25,50,75,100])
    a.text(96,73,'91.5%',ha='center',color=blue,fontsize=7.4)
    a.text(96,60,'at cap',ha='center',color=ink,fontsize=6.85)
    x=np.arange(len(cap))
    vals=[int(z['run']) for z in cap]
    b.set_yscale('log');b.set_xticks(x,[str(z['cap']) for z in cap],rotation=28)
    b.set_xlim(-.37,len(cap)-.63);b.set_ylim(.95,3300)
    b.set_yticks([1,10,100,1000],['1','10','100','1k']);b.minorticks_off()
    b.plot(x,vals,'-s',color=blue)
    b.set_xlabel('Cap');b.set_ylabel('Heights',labelpad=1.2)
    for idx,v in enumerate(vals):
        b.annotate(f'{v:,}',(idx,v),xytext=(-1 if idx<5 else -5,5),textcoords='offset points',ha='center',fontsize=6.85)
    cat=['p50','p95','p99','Max'];x=np.arange(4)
    def quantiles(z):
        trace=[];miss=0;delays=[]
        for t in range(1999):
            z=[i+j for i,j in zip(z,[65,1,1,1])]
            p=next(j for j in [1,2,3,0] if z[j]==max(z))
            z[p]-=68;trace.append(p)
        for p in reversed(trace):
            miss=miss+1 if p==0 else 0
            delays.append(miss)
        cap=max(delays)
        samples=sorted(delays[cap+1:])
        return [samples[math.ceil(q*len(samples))-1] for q in [.50,.95,.99,1]]
    s1=quantiles([1,-3,1,1]);s2=quantiles([0,0,0,0])
    assert s1==[int(a1[t.lower()]) for t in cat]
    c.set_xticks(x,cat);c.set_ylabel('Heights',labelpad=.8);c.set_ylim(0,48);c.set_yticks([0,10,20,30,40])
    for d,vs,cl,lab,hatch in [(-.192,s1,blue,'Committed start',None),(.192,s2,'#fff8f2','Zero start','///')]:
        bar=c.bar(x+d,vs,width=.365,color=cl,edgecolor=amber if hatch else blue,linewidth=.6,hatch=hatch,label=lab)
        for i,val in enumerate(vs):
            c.text(i+d,val+.68,str(val),fontsize=6.42,color=amber if hatch else ink,ha='center')
    c.legend(loc='upper left',bbox_to_anchor=(0,1.027),labelspacing=.28,borderpad=.1,fontsize=6.65)
    done(fig,'fig_censorship')

def saturation():
    raw=get('regional.csv'); loads=[10,25,50,100,200,400];x=np.arange(len(loads))
    groups=[[r for r in raw if int(r['target_rate'])==t] for t in loads]
    assert all(len(g)==3 for g in groups)
    def arr(name):return np.array([[float(r[name]) if r[name] else np.nan for r in g] for g in groups])
    fig,axs=plt.subplots(2,2,figsize=(7.12,4.56))
    fig.subplots_adjust(left=.085,right=.98,bottom=.12,top=.919,wspace=.25,hspace=.55)
    (a,b),(c,d)=axs
    def path(ax,values,style,cl,title,dots=True):
        if len(values.shape)>1:
            y=np.median(values,axis=1)
            if dots:
                for j in range(3):ax.scatter(x+.077*(j-1),values[:,j],color=cl,s=5,alpha=.45,linewidth=0)
        else:y=values
        ax.plot(x,y,style,color=cl,label=title,ms=3.9,lw=1.23)
    for row,(ax,title) in enumerate(zip(axs.ravel(),['(a)  Attempts and commitments','(b)  Tracer selection and completion',
            '(c)  Latency of completed tracers','(d)  Resources per validator host'])):
        ax.set_title(title)
        ax.set_xticks(x,loads);ax.set_xlim(-.24,5.24);grid(ax)
        if row>=2:ax.set_xlabel('Target (admissions/s)')
    a.set_ylabel('Admissions/s');a.set_ylim(0,425)
    path(a,arr('actual_injected_rate'),'--s',gray,'Attempts')
    path(a,arr('goodput_committed_per_s'),'-o',blue,'Committed count growth')
    b.set_ylabel('Fraction (%)');b.set_ylim(-4,108);b.set_yticks([0,25,50,75,100])
    path(b,100*arr('launched').sum(axis=1)/arr('slots').sum(axis=1),'--s',gray,'Launched / eligible')
    path(b,100*arr('completed').sum(axis=1)/arr('launched').sum(axis=1),'-o',blue,'Completed / launched')
    c.set_ylabel('Latency (s)');c.set_yscale('log');c.set_ylim(.13,98)
    c.set_yticks([.2,1,5,20,80],['0.2','1','5','20','80']);c.minorticks_off()
    path(c,arr('latency_p50_ms')/1000,'--s',gray,'p50')
    path(c,arr('latency_p99_ms')/1000,'-o',blue,'p99')
    c.axvspan(4.65,5.24,color='#edf0f2',zorder=-1)
    c.text(4.99,2.6,'0 of 99',color=ink,fontsize=7,rotation=90,va='center',ha='center')
    d.set_ylabel('Utilization (%)');d.set_ylim(0,52);d.set_yticks([0,10,20,30,40,50])
    path(d,arr('cpu_pct'),'-o',blue,'Mean CPU')
    path(d,arr('egress_pct')*(2**20/10**6),'--s',gray,'Peak egress / cap')
    for ax,loc in [(a,'upper left'),(b,'lower left'),(c,'upper left'),(d,'upper left')]:
        ax.legend(loc=loc,fontsize=6.7,borderpad=.15,handlelength=1.9,labelspacing=.35)
    done(fig,'fig_openloop_saturation')
def reference():
    profiles=get('heuristic.csv');accounts=get('watermark.csv')
    fig,axs=plt.subplots(1,2,figsize=(3.49,1.78),gridspec_kw={'width_ratios':[.95,1]})
    fig.subplots_adjust(left=.1,right=.97,bottom=.31,top=.816,wspace=.45)
    a,b=axs
    a.set_title('(a)  Share (%)',fontsize=7.3);b.set_title('(b)  Credit (%)',fontsize=7.3)
    grid(a);grid(b)
    a.bar(range(3),[float(r['v1_share'])*100 for r in profiles],color=[gray,gray,blue],width=.6)
    a.set_ylim(0,72);a.set_xticks([0,1,2],['RR','Hist.','D']);a.set_yticks([0,20,40,60]);a.set_xlabel('Policy',fontsize=7.1)
    x=range(len(accounts))
    b.plot(x,[float(r['docket_retention_percent']) for r in accounts],'-o',color=blue,ms=3)
    b.plot(x,[float(r['cumulative_retention_percent_without_reissue']) for r in accounts],'--s',color=amber,ms=3)
    b.set_xticks(list(x),[r['independent_attestations'] for r in accounts])
    b.set_ylim(0,110);b.set_yticks([0,50,100]);b.set_xlabel('Concurrent jobs',fontsize=7.1)
    b.text(3.93,83,'Docket',color=blue,fontsize=6.4,ha='right')
    b.text(4.05,45,'Watermark',color=amber,fontsize=6.15,ha='right')
    done(fig,'fig_policy_comparison')

def sustained():
    data=get('sustained.csv')
    fig,axs=plt.subplots(1,3,figsize=(7.12,2.39),gridspec_kw={'width_ratios':[1,1,1.09]})
    fig.subplots_adjust(left=.063,right=.985,top=.748,bottom=.211,wspace=.435)
    styles=[('old','Original',gray,'--','s'),('new','Revised',blue,'-','o')]
    handles=[]
    designs=[
        ('tail','LAN','blocks_per_s','n',[4,7,10,13,16],'(a)  Local block rate','Validators','Blocks/s',[0,20,40,60,80],(0,81)),
        ('tail','WAN_EMULATED','p99','n',[4,7,10,13,16],'(b)  Delayed links, p99','Validators','Time (ms)',[120,140,160,180,200],(117,207)),
        ('curve','LAN','work_admissions_per_s','batch',[1,2,4,8,16,32],'(c)  Local admission rate','Claims per block','Claims/s',[0,50,100,150,200],(0,231))]
    for i,(camp,net,metric,sorter,x,title,xlab,ylab,yticks,limits) in enumerate(designs):
        ax=axs[i]
        z=[d for d in data if d['campaign']==camp and d['metric']==metric and d['strategy']=='B4_FULL' and d['network']==net]
        z.sort(key=lambda a:int(a[sorter]))
        assert [int(d[sorter]) for d in z]==x and all(d['paired']=='3' for d in z)
        grid(ax)
        ax.set_title(title,fontsize=7.8)
        idx=np.arange(len(x))
        for arm,name,col,lin,pt in styles:
            def values(k):return np.array([float(r[arm+'_'+k]) for r in z])
            med=values('median');lo=values('min');hi=values('max')
            assert lo.min()>=limits[0] and hi.max()<=limits[1],(metric,lo,hi)
            line=ax.errorbar(idx,med,yerr=np.array([med-lo,hi-med]),ls=lin,linewidth=1.15,fmt=pt,
               capsize=2.0,capthick=.86,mew=.95,ms=3.7,elinewidth=.93,color=col,
               markerfacecolor='white' if arm=='old' else col,label=name,zorder=4)
            if i==0:handles.append(line)
        ax.set_xticks(idx,list(map(str,x)));ax.set_xlim(-.25,len(x)-.75)
        ax.set_ylim(limits);ax.set_yticks(yticks)
        ax.set_xlabel(xlab);ax.set_ylabel(ylab,labelpad=1.5)
    fig.legend(handles=handles,labels=[v[1] for v in styles],ncol=2,loc='upper center',
               bbox_to_anchor=(.30,1.007),borderpad=.2,handlelength=2.45,columnspacing=2)
    fig.text(.975,.932,'B4    /    Median and range over three runs',ha='right',va='center',color=gray,fontsize=7.15)
    done(fig,'fig_sustained_scale')

if __name__=='__main__':
    perf();allocation();inclusion();saturation();reference();sustained()
