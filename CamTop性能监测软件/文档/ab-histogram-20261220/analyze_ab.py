#!/usr/bin/env python3
# -*- coding: utf-8 -*-
import csv, re, statistics
from pathlib import Path
BASE=Path('/Users/yp/Documents/lumix/work/camprof/camtop/ab-histogram-20261220')
LOGS=Path.home()/'CamTop记录'

def category(n, e):
    if n in ('TSK1002','TSK2003','TSK4004','IDLE0','IDLE1'): return None
    if n.startswith('GPU'): return 'gpu'
    if n in ('IAOPTSK','SCOJTSK'): return 'npu'
    if n=='IAFPTSK' or n.startswith('ISPFAM') or n.startswith('ISPFAS'): return 'af'
    if any(n.startswith(x) for x in ['B2B','B2R','R2Y','CNOFL','CNOTF','IPU','RSZ','HDR','LTM','TDNR','IMTOP','ISP']): return 'isp'
    if 0x11F416000<=e<0x11FBF6000: return 'pb3'
    if 0x11EDB6000<=e<0x11F3F6000: return 'pb1'
    if 0x11FC16000<=e<0x11FE00000: return 'pb5'
    if n.startswith('SEN_') or n.startswith('SRO'): return 'sensor'
    if n.startswith('AUD_'): return 'audio'
    return None
kinds=['gpu','npu','af','isp','pb3','pb1','pb5','sensor','audio']

scan_files={'ON1':'CamTop-任务-20261220-081720.csv','OFF1':'CamTop-任务-20261220-082010.csv',
            'OFF2':'CamTop-任务-20261220-082108.csv','ON2':'CamTop-任务-20261220-084252.csv'}
scans={}
for k,fn in scan_files.items():
    rows=list(csv.DictReader(open(LOGS/fn,newline='',encoding='utf-8-sig')))
    assert len(rows)==508, (fn,len(rows))
    d={}; cats={x:0.0 for x in kinds}; cnts={x:0 for x in kinds}
    for r in rows:
        n=r['name']; b=float(r['busy_pct'] or 0); e=int(r['entry'] or '0',0)
        d[n]=(b, int(r['idle']), int(r['stale']), e, r['core'])
        if r['idle']=='1' or r['stale']=='1': continue
        c=category(n,e)
        if c: cats[c]+=b; cnts[c]+=1
    idle={n:d[n][0] for n in ('TSK1002','TSK2003','TSK4004')}
    scans[k]=dict(file=fn, rows=rows, busy=d, cats=cats, cnts=cnts,
                  cpu={i:100-idle[n] for i,n in enumerate(('TSK1002','TSK2003','TSK4004'))},
                  linux=float(rows[0]['linux_busy_pct']), mem=float(rows[0]['linux_mem_pct']))
    print('SCAN',k,fn,'cpu',[round(scans[k]['cpu'][i],2) for i in range(3)],'linux',scans[k]['linux'],
          'cats',{c:round(cats[c],2) for c in kinds})

state_files={'ON1a':('ON1-states-10000ms-20hz.txt',0),'ON1b':('ON1-states-10000ms-20hz.txt',1),
             'OFF1':('OFF1-states-10000ms-20hz.txt',0),'OFF2':('OFF2-states-10000ms-20hz.txt',0),
             'ON2':('ON2-states-10000ms-20hz.txt',0)}
def parse_states(path):
    blocks=[]; cur=None
    for l in path.read_text(errors='replace').splitlines():
        if l.startswith('STATE '):
            cur={'header':l,'tasks':{}, 'samples':0}; blocks.append(cur)
            m=re.search(r'samples=(\d+)',l); cur['samples']=int(m.group(1)) if m else 0
        elif l.startswith('ST ') and cur is not None:
            f=l.split(); name=f[1]; vals={}
            for t in f[2:]:
                if '=' in t:
                    a,b=t.split('=',1); vals[a]=float(b)
            cur['tasks'][name]=vals
    return blocks
states={}
for k,(fn,idx) in state_files.items():
    blocks=parse_states(BASE/fn); assert len(blocks)>idx,(k,len(blocks))
    b=blocks[idx]; assert len(b['tasks'])==508,(k,len(b['tasks']))
    states[k]=b

ent={n:scans['ON1']['busy'][n][3] for n in scans['ON1']['busy']}
def gmean(k,c,metric):
    vals=[v[metric] for n,v in states[k]['tasks'].items() if category(n,ent.get(n,0))==c]
    return sum(vals)/len(vals) if vals else 0.0
def gwake(k,c):
    return sum(v['wake']/10.0 for n,v in states[k]['tasks'].items() if category(n,ent.get(n,0))==c)

print('\n=== AGGREGATE STATE (avg tasks per sample, from STATE line) ===')
for k in ['ON1a','ON1b','OFF1','OFF2','ON2']:
    print(k, states[k]['header'])

key_order=['ON1a','ON2','OFF1','OFF2']
scan_order=['ON1','ON2','OFF1','OFF2']
print('\n=== KEY TASK STATE (wait/ready/run/wake-per-s) ===')
print('task      | ON1            | ON2            | OFF1           | OFF2')
keys=['IAFPTSK','IAOPTSK','SCOJTSK','ISPFAM0','ISPFAS0','TSK1042','TSK1043','TSK4285','ISPBM0','ISPFS1','ISPBCMN','VIFPVL0','GPUS000','GPUU000']
for n in keys:
    parts=[]
    for k in key_order:
        t=states[k]['tasks'][n]
        parts.append(f"{t['wait']:.1f}/{t['ready']:.1f}/{t['run']:.1f}/{t['wake']/10:.1f}")
    print(f'{n:9s} | '+' | '.join(parts))

print('\n=== GROUP STATES: ON mean (ON1,ON2) vs OFF mean (OFF1,OFF2) ===')
for c in kinds:
    on_wait=statistics.mean(gmean(k,c,'wait') for k in ['ON1a','ON1b','ON2']); off_wait=statistics.mean(gmean(k,c,'wait') for k in ['OFF1','OFF2'])
    on_ready=statistics.mean(gmean(k,c,'ready') for k in ['ON1a','ON1b','ON2']); off_ready=statistics.mean(gmean(k,c,'ready') for k in ['OFF1','OFF2'])
    on_run=statistics.mean(gmean(k,c,'run') for k in ['ON1a','ON1b','ON2']); off_run=statistics.mean(gmean(k,c,'run') for k in ['OFF1','OFF2'])
    on_wake=statistics.mean(gwake(k,c) for k in ['ON1a','ON1b','ON2']); off_wake=statistics.mean(gwake(k,c) for k in ['OFF1','OFF2'])
    print(f'{c:7s} wait ON {on_wait:.2f} OFF {off_wait:.2f} d {on_wait-off_wait:+.2f} | ready ON {on_ready:.2f} OFF {off_ready:.2f} d {on_ready-off_ready:+.2f} | run ON {on_run:.2f} OFF {off_run:.2f} | wake/s ON {on_wake:.2f} OFF {off_wake:.2f}')

print('\n=== SCAN KEY BUSY + ACCELERATORS ===')
print('task/group | ON1 | OFF1 | OFF2 | ON2 | ONmean | OFFmean')
for n in keys:
    vals=[scans[k]['busy'][n][0] for k in scan_order]
    print(f'{n:9s}', ' | '.join(f'{v:.2f}' for v in vals), f'| ON {statistics.mean([vals[0],vals[3]]):.2f} OFF {statistics.mean([vals[1],vals[2]]):.2f}')
for c in kinds:
    vals=[scans[k]['cats'][c] for k in scan_order]
    print(f'{c:9s}', ' | '.join(f'{v:.2f}' for v in vals), f'| ON {statistics.mean([vals[0],vals[3]]):.2f} OFF {statistics.mean([vals[1],vals[2]]):.2f}')
print('\nCPU busy / Linux:')
for k in scan_order:
    print(k, 'cpu0 %.2f cpu1 %.2f cpu2 %.2f linux %.2f'%(scans[k]['cpu'][0],scans[k]['cpu'][1],scans[k]['cpu'][2],scans[k]['linux']))
