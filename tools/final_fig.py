"""Regenerate the four-arm figure from observed timing data only.
Python, NumPy, Matplotlib. Use --audit only in the author working tree.
"""
from pathlib import Path
import statistics as st,math,csv,json,hashlib,argparse
from figures import mpl,plt,np,Line2D,grid,ink,green,amber,blue,gray,light
from matplotlib.ticker import MaxNLocator,StrMethodFormatter
root=Path(__file__).resolve().parents[1]
data=root/'evidence/final/main/runs.csv'
def sha(f):return hashlib.sha256(f.read_bytes()).hexdigest()
styles=[('P','Stock + opaque input',ink,'s','--'),('A','Stock + claims',amber,'^',':'),
        ('D','Round-zero hook',green,'D','-.'),('T','Certified rotation',blue,'o','-')]
def plot(out,record):
    rows=list(csv.DictReader(data.open(encoding='utf8')))
    assert len({(t['rep'],t['rate'],t['arm']) for t in rows})==len(rows)
    rates=sorted(set(int(t['rate'])for t in rows if int(t['rate'])>0))
    assert rates==[8,32,64,128,256,512,1024,2048]
    x=np.log2(rates)
    fig,axes=plt.subplots(1,3,figsize=(7.12,2.21))
    fig.subplots_adjust(left=.076,right=.975,top=.764,bottom=.204,wspace=.435)
    def extract(arm,rate,field):
        lst=[t for t in rows if t['arm']==arm and int(t['rate'])==rate]
        assert len(lst)==8 and all(t['seconds']=='8' for t in lst)
        return [field(v)for v in lst]
    def observed(t):
        assert abs(float(t['observed_s'])-int(t['by'])/8)<1e-5
        return float(t['observed_s'])
    items=[('a','Observed by 8 s','Inclusions / s',observed),
           ('b','Requests dispatched','Share of target (%)',lambda t:100*int(t['sent'])/int(t['planned'])),
           ('c','Waiting at 8 s','Accepted, unseen',lambda t:int(t['ok_waiting']))]
    for ax,(letter,title,ylabel,field) in zip(axes,items):
        ax.set_title('('+letter+')  '+title,loc='left',fontsize=7.95,pad=5.5)
        ax.set_xlim(2.65,11.43)
        ax.set_xticks([3,5,7,9,11],['8','32','128','512','2,048'])
        ax.set_xticks([6,8,10],minor=True)
        ax.set_xlabel('Scheduled claims / s');ax.set_ylabel(ylabel,labelpad=1.6)
        grid(ax)
        for j,(arm,name,col,marker,ls)in enumerate(styles):
            a=np.array([extract(arm,r,field)for r in rates]);y=np.median(a,axis=1)
            dx=(j-1.5)*.116
            ax.plot(x+dx,y,color=col,marker=marker,linestyle=ls,lw=1.14 if arm=='T'else .96,
              ms=3.5 if arm=='T'else 3.1,mew=.85,mfc=col if arm=='T'else 'white',zorder=4+j)
            ax.vlines(x+dx,a.min(1),a.max(1),color=col,alpha=.84,lw=.67,zorder=2)
            if letter=='b':assert a.min()>=60 and a.max()<=100
        if letter=='b':ax.set_ylim(58.8,102.4);ax.set_yticks([60,70,80,90,100])
        else:
            ax.set_ylim(bottom=-.034*ax.get_ylim()[1])
            ax.yaxis.set_major_locator(MaxNLocator(nbins=5,steps=[1,2,2.5,4,5,10]))
            ax.yaxis.set_major_formatter(StrMethodFormatter('{x:,.0f}'))
    handles=[Line2D([],[],label=k+'  '+name,color=col,marker=marker,ls=ls,mew=.9,
      mfc=col if k=='T'else 'white',ms=3.8,lw=1.14)for k,name,col,marker,ls in styles]
    fig.legend(handles=handles,loc='upper center',ncol=4,bbox_to_anchor=(.507,1.004),columnspacing=1.75,
               handlelength=2.1,fontsize=7.3)
    out.parent.mkdir(exist_ok=True,parents=True)
    fig.savefig(out,facecolor='white',metadata={'Creator':'Docket evaluation','CreationDate':None,'ModDate':None})
    plt.close(fig)
    if record:
        (root/'audit/measured_figure.json').write_text(json.dumps(dict(sha256=sha(out),input=sha(data),rows=len(rows),rates=rates),indent=2)+'\n')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--output',type=Path,default=root/'paper/fig/fig_native_load.pdf')
    p.add_argument('--audit',action='store_true')
    a=p.parse_args();plot(a.output,a.audit)
