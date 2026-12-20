#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Re-check: which state can be attributed to CPU occupancy? 2026-12-20."""
import csv, re, statistics, collections
from pathlib import Path
BASE=Path('/Users/yp/Documents/lumix/work/camprof/camtop/ab-histogram-20261220')
LOGS=Path.home()/'CamTop记录'
SCANS={'ON1':'CamTop-任务-20261220-081720.csv','OFF1':'CamTop-任务-20261220-082010.csv',
       'OFF2':'CamTop-任务-20261220-082108.csv','ON2':'CamTop-任务-20261220-084252.csv',
       'NOW':'CamTop-任务-20261220-090611.csv'}
idles=('TSK1002','TSK2003','TSK4004')
sc={}
for k,fn in SCANS.items():
    rows=list(csv.DictReader(open(LOGS/fn,newline='',encoding='utf-8-sig')))
    d={r['name']:r for r in rows}
    sc[k]={'rows':rows,'d':d,'cpu':[100-float(d[n]['busy_pct']) for n in idles],
           'linux':float(rows[0]['linux_busy_pct']),'idle':[float(d[n]['busy_pct']) for n in idles]}
    act=[n for n,r in d.items() if float(r['busy_pct'] or 0)>0.005 and r['idle']!='1']
    sc[k]['active']=act
    print('SCAN %-4s cpu %.2f/%.2f/%.2f linux %.2f | active %d | sum busy(active) %.2f'%(k,sc[k]['cpu'][0],sc[k]['cpu'][1],sc[k]['cpu'][2],sc[k]['linux'],len(act),sum(float(d[n]['busy_pct']) for n in act)))

# state runs
def parse(fn,idx=0):
    blocks=[]; cur=None
    for l in (BASE/fn).read_text(errors='replace').splitlines():
        if l.startswith('STATE'): cur={'h':l,'t':{}}; blocks.append(cur)
        elif l.startswith('ST ') and cur is not None:
            f=l.split(); cur['t'][f[1]]={a:float(b) for a,b in (x.split('=',1) for x in f[2:] if '=' in x)}
    return blocks[idx]
runs=[parse('ON1-states-10000ms-20hz.txt',0),parse('ON1-states-10000ms-20hz.txt',1),parse('OFF1-states-10000ms-20hz.txt'),
      parse('OFF2-states-10000ms-20hz.txt'),parse('ON2-states-10000ms-20hz.txt')]
names=list(runs[0]['t'].keys())
agg={n:{k:statistics.mean(r['t'][n][k] for r in runs) for k in ['run','ready','wait','other','wake']} for n in names}
# avg busy across scans
busy={n:statistics.mean(float(sc[k]['d'][n]['busy_pct'] or 0) for k in SCANS) for n in names}
ticks={n:[int(sc[k]['d'][n]['a_ticks'] or 0) for k in SCANS] for n in names}
active=[n for n in names if busy[n]>0.005]
dormant=[n for n in names if busy[n]<=0.005]
print('\nstate runs:',len(runs),'x',runs[0]['h'])
print('tasks:',len(names),'active(busy>0.005):',len(active),'dormant(busy<=0.005):',len(dormant),'| dormant all a_ticks==0:',all(max(ticks[n])==0 for n in dormant),'| active all a_ticks>0:',all(max(ticks[n])>0 for n in active))
print('dormant: busy sum %.3f; ready mean %.1f; ready>=90: %d; wait>=90: %d'%(sum(busy[n] for n in dormant),statistics.mean(agg[n]['ready'] for n in dormant),sum(1 for n in dormant if agg[n]['ready']>=90),sum(1 for n in dormant if agg[n]['wait']>=90)))
print('dormant ready>=90 & a_ticks==0:',sum(1 for n in dormant if agg[n]['ready']>=90 and max(ticks[n])==0))

# per-core contradiction: active non-idle Q2 sum vs CPU idle
for cc in ('CPU0','CPU1','CPU2'):
    core=sc['ON2']['d']; ns=[n for n in active if core[n]['core']==cc]
    idle=[n for n in idles if core[n]['core']==cc][0]
    print('\n==',cc,'active(non-idle)',len(ns),'| idle task',idle)
    print('  CPU non-idle busy mean %.2f (range %.2f-%.2f); idle %.2f'%(
        statistics.mean(100-float(core[idle]['busy_pct']) for _ in [0]) if False else statistics.mean(100-float(sc[k]['d'][idle]['busy_pct']) for k in SCANS),
        min(100-float(sc[k]['d'][idle]['busy_pct']) for k in SCANS),max(100-float(sc[k]['d'][idle]['busy_pct']) for k in SCANS),float(core[idle]['busy_pct'])))
    for k in ['run','ready','wait','other']:
        print('   active sum %-5s %6.1f   idle-task %s=%.1f'%(k,sum(agg[n][k] for n in ns),k,agg[idle][k]))
    print('   active Q2 sum %.1f vs idle %% %.1f  -> %s'%(sum(agg[n]['ready'] for n in ns),float(core[idle]['busy_pct']),'IMPOSSIBLE as runnable' if sum(agg[n]['ready'] for n in ns)>float(core[idle]['busy_pct']) else 'ok'))
    print('   top CPU consumers (ON2 scan):',[(n,round(float(core[n]['busy_pct']),2)) for n in sorted(ns,key=lambda n:-float(core[n]['busy_pct']))[:8]])

print('\n== active tasks by old-ready% (top 20; old-ready is NOT proven CPU wait) ==')
top=sorted(active,key=lambda n:-agg[n]['ready'])
for n in top[:20]:
    a=agg[n]; print('%-9s core %-4s pri %3s oldQ2 %5.1f  wait %5.1f  run %4.1f  busy %5.2f  wake/s %.1f'%(n,sc['ON2']['d'][n]['core'],sc['ON2']['d'][n]['priority'],a['ready'],a['wait'],a['run'],busy[n],a['wake']/10))

print('\n== event/object-wait examples (high wait%, low busy) ==')
for n in ['IAFPTSK','IAOPTSK','SCOJTSK','TSK1042','TSK1043','ISPBM0','ISPBCMN','TSK4285']:
    a=agg[n]; print('%-9s oldQ2 %5.1f wait %5.1f run %4.1f busy %5.2f wake/s %.1f'%(n,a['ready'],a['wait'],a['run'],busy[n],a['wake']/10))
