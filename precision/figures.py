"""Regenerate the empirical plots from the public study tables.
python -B precision/figures.py NEW_DIRECTORY [--tables precision/tables]
Requires Matplotlib with a TrueType sans-serif font. No cloud access.
"""
from pathlib import Path
import argparse, csv, math, statistics as st
import matplotlib as mpl
mpl.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.lines import Line2D
from matplotlib.font_manager import fontManager
import numpy as np

colors=['#2E485C','#047570','#AD451B','#6B4F90','#886427']
ink='#192E3C';axis='#5E6B72';gray='#CFD8DC'
style=dict(fontsize=8.0,color=ink)
mpl.rcParams.update({'font.family':'sans-serif','font.sans-serif':['Arial','Liberation Sans','DejaVu Sans'],
 'svg.fonttype':'none','pdf.fonttype':42,'svg.hashsalt':'docket-resolution-16','font.size':8,
 'axes.spines.right':False,'axes.spines.top':False,'axes.linewidth':.7,
 'axes.edgecolor':axis,'axes.labelcolor':ink,'text.color':ink,'legend.frameon':False,
 'xtick.color':ink,'ytick.color':ink,'xtick.major.size':2.3,'ytick.major.size':2.3,
 'xtick.major.width':.6,'ytick.major.width':.6,'xtick.major.pad':2.5,'ytick.major.pad':2.5,
 'xtick.labelsize':7.6,'ytick.labelsize':7.6,'lines.linewidth':1.05,
 'mathtext.fontset':'dejavusans','axes.axisbelow':True})
def read(d,file):
 with (d/(file+'.csv')).open(encoding='utf8',newline='') as f:return list(csv.DictReader(f))
def save(fig,path):
 fig.canvas.draw()
 draw=fig.canvas.get_renderer()
 for t in fig.findobj(mpl.text.Text):
  if not t.get_visible() or not t.get_text() or t.get_alpha()==0:continue
  box=t.get_window_extent(renderer=draw)
  if box.width<=1 or box.height<=1:continue
  if box.x0<0 or box.y0<0 or box.x1>fig.bbox.width or box.y1>fig.bbox.height:
   raise ValueError(('label outside canvas',t.get_text(),box.bounds,fig.bbox.bounds))
 for ext in ('pdf','svg','png','tiff'):
  kw={}
  if ext=='pdf':kw['metadata']={'Creator':'Matplotlib','CreationDate':None,'ModDate':None}
  if ext=='svg':kw['metadata']={'Date':None}
  if ext=='tiff':kw.update(pil_kwargs={'compression':'tiff_lzw'})
  fig.savefig(path.with_suffix('.'+ext),facecolor='white',dpi=600 if ext=='tiff'else 218,**kw)
 print(path.name,fig.get_size_inches(),len(fig.axes),'panels')
 plt.close(fig)
def recovery(data,out):
 labels=[('clean','No hold'),('single','Single'),('held','Quorum hold'),('joint','Quorum stop'),
         ('split','Split hold'),('conflict','Split stop')]
 x=[r for r in data if r['suite']=='loaded'and int(r['completed'])]
 if len(x)!=36:raise ValueError('expected 36 trials')
 fig=plt.figure(figsize=(3.48,2.28),dpi=200)
 axes=[fig.add_axes([.26,.165,.303,.711]),fig.add_axes([.66,.165,.303,.711])]
 for i,(a,title,var,lim,ticks) in enumerate(zip(axes,['p99 delay (s)','Within 2 s (%)'],['lag_ms_99','by_2s_pct'],
           [(-.55,20.2),(36,102.5)],[(0,5,10,15,20),(40,60,80,100)])):
  a.set_ylim(-.54,5.54);a.set_xlim(lim);a.set_xticks(ticks);a.set_yticks([])
  a.spines['left'].set_visible(False);a.grid(axis='x',lw=.47,color=gray)
  a.text(.5,1.053,title,ha='center',va='bottom',fontweight='bold',transform=a.transAxes,**style)
  a.text(-.085,1.053,chr(97+i),va='bottom',ha='right',fontsize=9,fontweight='bold',transform=a.transAxes)
  for index,(name,label) in enumerate(labels):
   y=5-index
   if i==0:a.text(-.066,y,label,ha='right',va='center',transform=a.get_yaxis_transform(),fontsize=7.9)
   if index in (1,3):a.axhline(y-.5,color=gray,lw=.5)
   rows=sorted([r for r in x if r['arm']==name],key=lambda r:int(r['group']))
   vals=[float(z[var])/(1 if i else 1000)for z in rows]
   if len(vals)!=6 or min(vals)<lim[0]or max(vals)>lim[1]:raise ValueError('trial bounds')
   killed=index%2;col=colors[2]if killed else colors[0]
   # Consistent vertical offset for each fixture within a row.
   a.scatter(vals,y+np.array([.398,.285,.172,-.172,-.285,-.398]),s=3.4,marker='o',linewidths=.4,
             facecolor=col if killed else 'white',edgecolor=col,clip_on=False,zorder=3)
   a.plot(st.median(vals),y,marker='D',ms=3.6,color=col,mec='white',mew=.52,zorder=4)
 save(fig,out/'recovery')

def title_axes(a,letter,title,x=-.22):
 a.text(x,1.053,letter,va='bottom',ha='right',fontweight='bold',fontsize=9,transform=a.transAxes)
 a.text(.50,1.053,title,va='bottom',ha='center',fontweight='bold',transform=a.transAxes,**style)
 a.grid(axis='y',lw=.42,color=gray)
def row_legend(fig,handles,y,cols):
 fig.legend(handles=handles,loc='center',bbox_to_anchor=(.514,y),ncol=cols,fontsize=7.6,
  borderaxespad=0,borderpad=.0,handletextpad=.4,columnspacing=1.02,handlelength=1.75)
def nice_ticks(a,top,bottom=0,count=4,include_zero=True):
 from matplotlib.ticker import MaxNLocator,StrMethodFormatter
 tickloc=MaxNLocator(nbins=count,steps=[1,1.5,2,2.5,3,4,5,6,8,10])
 pad=(top-bottom)*.04
 if pad<=1e-6:pad=max(top*.02,.1)
 ticks=tickloc.tick_values(0 if include_zero else bottom,top)
 low=0 if include_zero else min(bottom-pad,ticks[0])
 a.set_ylim(low,max(top+pad,ticks[-1])+.35*pad)
 a.set_yticks([v for v in ticks if low<=v<=a.get_ylim()[1]])
 a.yaxis.set_major_formatter(StrMethodFormatter('{x:g}'))
def load(data,wins,out):
 # Each marker represents a trial median across independent networks in
 # the same time bin. Vertical whiskers span all complete trials.
 rows=[w for w in wins if w['suite']in ('steady','overload') and int(w['completed'])]
 rates=sorted(set(int(w['rate'])for w in rows))
 if rates not in ([128,256,512],[128,256,512,768,1024]):raise ValueError('long trials')
 fig=plt.figure(figsize=(3.48,2.23),dpi=200)
 axes=[fig.add_axes(x) for x in [[.118,.281,.345,.56],[.623,.281,.345,.56]]]
 handles=[]
 for col,(a,title,field) in enumerate(zip(axes,['Unseen (s of input)','p50 delay (s)'],['pending_mean','p50'])):
  title_axes(a,chr(97+col),title,-.20 if not col else -.235)
  a.set_xlim(-.5,97.5);a.set_xticks([0,24,48,72,96]);a.set_xlabel('Time (s)',labelpad=1.7)
  a.axvline(24,lw=.65,color=axis,linestyle=(0,(1.5,2.1)))
  vals=[]
  for j,r in enumerate(rates):
   color=colors[j]
   sym=['o','s','^','D','v'][j]
   dash=['-','--','-.',(0,(1.5,1.5)),(0,(5,1.5,1.5,1.5))][j]
   bucket=[w for w in rows if int(w['rate'])==r]
   samples=[]
   for t in range(0,96,12):
    v=[float(w[field])/(r if col==0 else 1000)for w in bucket if float(w['start'])==t]
    if len(v)!=(3 if r<=512 else 2):raise ValueError(('replicates',t,r))
    samples.append([min(v),st.median(v),max(v)])
   lo,y,hi=np.asarray(samples).T;vals.extend(lo);vals.extend(hi)
   x=np.arange(6,96,12)
   a.errorbar(x,y,yerr=[y-lo,hi-y],lw=.91,fmt=sym,color=color,linestyle=dash,mec=color,ms=2.7,
          mfc='white'if j%2==0 else color,mew=.63,capsize=1.5,elinewidth=.65,capthick=.6)
   if col==0:handles.append(Line2D([],[],marker=sym,ls=dash,lw=.95,color=color,ms=3.1,
         mfc='white'if j%2==0 else color,label=f'{r}/s'))
  nice_ticks(a,max(vals),min(vals),4,False)
 row_legend(fig,handles,.053,len(handles))
 save(fig,out/'load')
def capacity(data,out):
 # Match within each network group. The two-second fractions are
 # nearly tied, so the caption accounts for every miss and this plot
 # shows the rate differences and the underlying conditional p99.
 pairs={}
 for w in data:
  if w['suite']in('curve','curveplus','compare')and w['arm']in('stock','work','stock'+w['rate'],'work'+w['rate']):
   p=pairs.setdefault((int(w['rate']),w['suite'],int(w['group'])),{})
   if w['variant'] in p:raise ValueError('duplicate arm in rate comparison')
   p[w['variant']]=w
 obs=[(k[0],p['P'],p['T'])for k,p in sorted(pairs.items()) if len(p)==2 and all(int(v['completed']) for v in p.values())]
 if len(obs)!=len(pairs):raise ValueError('incomplete rate comparisons')
 rates=sorted(set(o[0]for o in obs))
 if rates!=[128,256,512,768,1024]:raise ValueError('offer grid')
 fig=plt.figure(figsize=(3.48,2.08),dpi=200)
 axes=[fig.add_axes(x)for x in [[.139,.261,.355,.596],[.610,.261,.348,.596]]]
 for col,(a,title)in enumerate(zip(axes,['Rate decrease (%)','p99 delay (s)'])):
  a.set_ylim(-.54,4.54);a.set_yticks([])
  a.spines['left'].set_visible(False)
  a.grid(axis='x',lw=.43,color=gray)
  a.text(-.083,1.08,chr(97+col),va='bottom',ha='right',fontweight='bold',fontsize=9,transform=a.transAxes)
  a.text(.524,1.08,title,va='bottom',ha='center',fontweight='bold',transform=a.transAxes,**style)
  if not col:
   a.axvline(0,lw=.7,color=axis,dashes=(2,1.5))
   a.set_xlim(-1.16,2.78);a.set_xticks([-1,0,1,2])
  else:
   a.set_xlim(.425,1.78);a.set_xticks([.5,.8,1.1,1.4,1.7])
  for i,r in enumerate(rates):
   y=4-i
   if not col:a.text(-.064,y,f'{r}/s',ha='right',va='center',transform=a.get_yaxis_transform(),fontsize=7.9)
   if i:a.axhline(y+.5,color=gray,lw=.45)
   rows=[q for q in obs if q[0]==r]
   offsets={2:[.134,-.134],4:[.336,.112,-.112,-.336]}[len(rows)]
   for (_,u,v),dy in zip(rows,offsets):
    yy=y+dy
    if not col:
     delta=100*(1-int(v['seen_in'])/int(u['seen_in']))
     if delta<a.get_xlim()[0] or delta>a.get_xlim()[1]:raise ValueError(('decrease outside range',delta))
     a.plot(delta,yy,marker='D',ms=3.4,mfc=colors[1],mew=.3,mec=colors[1])
    else:
     mu,mv=[float(t['lag_ms_99'])/1000 for t in [u,v]]
     if min(mu,mv)<a.get_xlim()[0]or max(mu,mv)>a.get_xlim()[1]:raise ValueError('p99 outside range')
     a.plot([mu,mv],[yy,yy],color='#89949A',lw=.71)
     a.plot(mu,yy,marker='o',mec=colors[0],ms=3,mfc='white',mew=.83)
     a.plot(mv,yy,marker='^',mec=colors[2],mfc=colors[2],ms=3.3,mew=.45)
 handles=[Line2D([],[],ls='none',marker=sym,ms=3.6,mew=.8,mfc=face,mec=edge,label=name)for sym,face,edge,name in
          [('D',colors[1],colors[1],'Paired decrease'),('o','white',colors[0],'Stock'),('^',colors[2],colors[2],'Work')]]
 row_legend(fig,handles,.065,3)
 save(fig,out/'capacity')


def main():
 p=argparse.ArgumentParser()
 p.add_argument('output',type=Path)
 p.add_argument('--tables',type=Path,default=Path(__file__).resolve().parent/'tables')
 p.add_argument('--plot',choices=('all','recovery','load','capacity'),default='all')
 args=p.parse_args()
 args.output.mkdir(parents=True,exist_ok=False)
 data=read(args.tables,'attempts')
 if args.plot in ('all','recovery'):recovery(data,args.output)
 if args.plot in ('all','load'):load(data,read(args.tables,'windows'),args.output)
 if args.plot in ('all','capacity'):capacity(data,args.output)
if __name__=='__main__':main()

