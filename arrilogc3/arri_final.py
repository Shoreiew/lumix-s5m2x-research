#!/usr/bin/env python3
"""收尾验证：逐条可靠写，rec109/rec112/rec115 三条 + TDL 6点 做 A/B/A。"""
import json,base64,hashlib,subprocess,time
H="/home/<user>"; PORT=7020
P=json.load(open(H+"/emumax/arri_payload.json"))
def gs(c,t=30):
    for attempt in range(2):
        r=subprocess.run(["python3",H+"/emumax/gs.py",str(PORT),"-c",c,"--timeout",str(t)],capture_output=True,text=True,timeout=t+20)
        out=r.stdout+r.stderr
        if "match=True" in out or "Read at address" in out or "[OK]" in out: return out
    return out
def PV(out):
    v=[]
    for l in out.splitlines():
        if "Read at address" in l and "):" in l:
            t=l.split("):")[-1].strip()
            if t.startswith("0x"):
                try:v.append(int(t,16))
                except:pass
    return v
def rd(pa,n):
    v=[]
    for i in range(n):
        v+=PV(gs(f"/usr/pvc/bin/devmem3 0x{pa+i*8:X} w"))
    return b"".join(x.to_bytes(8,'little') for x in v[:n]),len(v)
def wr(pa,data):
    for i in range(0,len(data),8):
        w=int.from_bytes(data[i:i+8].ljust(8,b'\x00'),'little')
        gs(f"/usr/pvc/bin/devmem3 0x{pa+i:X} w 0x{w:016X}")
def sha(b):return hashlib.sha256(b).hexdigest()[:12]

# 三条记录（rec109=0, rec112=3, rec115=6）
items=[]
for idx,name in [(0,"rec109"),(3,"rec112"),(6,"rec115")]:
    items.append((name,P["gamma"][idx]["pa"],base64.b64decode(P["gamma"][idx]["b64"])))
# TDL 每平面首2+末2词
tb=P["tdl"]["base_pa"]; pl=P["tdl"]["plane"]; tdl=base64.b64decode(P["tdl"]["b64"])
for p in range(3):
    base_pa=tb+p*pl
    for off,name in [(0,f"tdl_p{p}_h"),(pl-16,f"tdl_p{p}_t")]:
        items.append((name,base_pa+off,tdl[p*pl+off:p*pl+off+16]))

print(f"=== {len(items)} items, 逐条可靠写 ===",flush=True)
print("[A] baseline",flush=True)
base={}
for name,pa,want in items:
    b,c=rd(pa,len(want)//8); base[name]=(pa,b)
    print(f"  {name} sha={sha(b)} {c}/{len(want)//8}",flush=True)
print("[B] write",flush=True)
for name,pa,want in items: wr(pa,want); print(f"  {name} written",flush=True)
print("[B'] verify",flush=True)
ok=True
for name,pa,want in items:
    b,c=rd(pa,len(want)//8); m=(b==want); ok&=m
    print(f"  {name} {'OK' if m else 'FAIL'} sha={sha(b)}",flush=True)
print(f"  VERIFY={'PASS' if ok else 'FAIL'}",flush=True)
print("[A'] restore",flush=True)
for name,(pa,orig) in base.items(): wr(pa,orig)
ok2=True
for name,(pa,orig) in base.items():
    b,c=rd(pa,len(orig)//8); m=(b==orig); ok2&=m
    print(f"  {name} {'OK' if m else 'FAIL'} sha={sha(b)}",flush=True)
print(f"  RESTORE={'PASS' if ok2 else 'FAIL'}",flush=True)
print(f"===== FINAL verify={'PASS' if ok else 'FAIL'} restore={'PASS' if ok2 else 'FAIL'} =====",flush=True)
