#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""CPU peaks / multi-core balance from today's realtime logs (read-only)."""
import csv, statistics, math
from pathlib import Path
LOGS=Path.home()/'CamTop记录'
rows=[]
for f in sorted(LOGS.glob('CamTop-实时-20261220-*.csv')):
    rs=[r for r in csv.DictReader(open(f,newline='',encoding='utf-8-sig')) if r.get('rtos_cpu0_pct') not in (None,'') and r.get('rtos_cpu2_pct') not in (None,'')]
    if len(rs)>=5:
        for r in rs: r['_file']=f.name
        rows+=rs
print('realtime valid rows:',len(rows),'files>=5:',len(set(r['_file'] for r in rows)))
for k in ['rtos_cpu0_pct','rtos_cpu1_pct','rtos_cpu2_pct','linux_busy_pct']:
    vs=sorted(float(r[k]) for r in rows); n=len(vs)
    print('%-16s mean %.2f median %.2f p95 %.2f p99 %.2f max %.2f | >60:%d >80:%d >90:%d'%(k,statistics.mean(vs),vs[n//2],vs[int(n*.95)],vs[int(n*.99)],vs[-1],sum(v>60 for v in vs),sum(v>80 for v in vs),sum(v>90 for v in vs)))
mx=[max(float(r['rtos_cpu0_pct']),float(r['rtos_cpu1_pct']),float(r['rtos_cpu2_pct'])) for r in rows]
mn=[min(float(r['rtos_cpu0_pct']),float(r['rtos_cpu1_pct']),float(r['rtos_cpu2_pct'])) for r in rows]
print('balance max-min: mean %.1f median %.1f max %.1f; CPU1 lowest %d/%d'%(statistics.mean(mx[i]-mn[i] for i in range(len(rows))),statistics.median(mx[i]-mn[i] for i in range(len(rows))),max(mx[i]-mn[i] for i in range(len(rows))),sum(1 for r in rows if float(r['rtos_cpu1_pct'])<=min(float(r['rtos_cpu0_pct']),float(r['rtos_cpu2_pct']))),len(rows)))
def corr(a,b):
    ma=statistics.mean(a); mb=statistics.mean(b); sa=math.sqrt(sum((x-ma)**2 for x in a)); sb=math.sqrt(sum((x-mb)**2 for x in b))
    return sum((a[i]-ma)*(b[i]-mb) for i in range(len(a)))/(sa*sb) if sa and sb else 0
c0=[float(r['rtos_cpu0_pct']) for r in rows]; c1=[float(r['rtos_cpu1_pct']) for r in rows]; c2=[float(r['rtos_cpu2_pct']) for r in rows]
print('corr cpu0-cpu1 %.2f cpu0-cpu2 %.2f cpu1-cpu2 %.2f'%(corr(c0,c1),corr(c0,c2),corr(c1,c2)))
hi=[r for r in rows if float(r['rtos_cpu2_pct'])>60]
print('CPU2>60 samples: %d; mean CPU0/1/2 = %.1f / %.1f / %.1f'%(len(hi),statistics.mean(float(r['rtos_cpu0_pct']) for r in hi),statistics.mean(float(r['rtos_cpu1_pct']) for r in hi),statistics.mean(float(r['rtos_cpu2_pct']) for r in hi)))
print('CPU2>60 rows:')
for r in hi: print('  ',r['time'],'CPU0 %.1f CPU1 %.1f CPU2 %.1f Linux %.1f'%(float(r['rtos_cpu0_pct']),float(r['rtos_cpu1_pct']),float(r['rtos_cpu2_pct']),float(r['linux_busy_pct'])))
print('CPU1 not lowest rows:')
for r in rows:
    if not (float(r['rtos_cpu1_pct'])<=min(float(r['rtos_cpu0_pct']),float(r['rtos_cpu2_pct']))): print('  ',r['time'],'CPU0 %.1f CPU1 %.1f CPU2 %.1f'%(float(r['rtos_cpu0_pct']),float(r['rtos_cpu1_pct']),float(r['rtos_cpu2_pct'])))
hf=LOGS/'CamTop-高频-20261220-081151.csv'
hr=list(csv.DictReader(open(hf,newline='',encoding='utf-8-sig')))
for k in ['rtos_cpu0_pct','rtos_cpu1_pct','rtos_cpu2_pct','linux_cpu3_pct']:
    vs=[float(r[k]) for r in hr if r.get(k) not in (None,'')]
    print('HF %-14s n=%d mean %.1f min %.1f max %.1f'%(k,len(vs),statistics.mean(vs),min(vs),max(vs)))
