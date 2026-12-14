#!/usr/bin/env python3
"""定点补验：rec115 A/B/A 用可靠分批读 + TDL抽样 + gamma全量还原。"""
import json,base64,hashlib,subprocess
H="/home/<user>"; PORT=7020
P=json.load(open(H+"/emumax/arri_payload.json"))
B=json.load(open(H+"/emumax/arriaba_out/full_baseline.json"))
def gs(cmd,t=60):
    r=subprocess.run(["python3",H+"/emumax/gs.py",str(PORT),"-c",cmd,"--timeout",str(t)],
                     capture_output=True,text=True,timeout=t+20)
    return r.stdout+r.stderr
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
    for s in range(0,n,4):
        c="; ".join(f"/usr/pvc/bin/devmem3 0x{pa+(s+k)*8:X} w" for k in range(min(4,n-s)))
        v+=PV(gs(c))
    return b"".join(x.to_bytes(8,'little') for x in v[:n]),len(v)
Z=b'\x00'
def wr(pa,data):
    for s in range(0,len(data),64):
        ch=data[s:s+64]
        c="; ".join(f"/usr/pvc/bin/devmem3 0x{pa+i:X} w 0x{int.from_bytes(ch[i:i+8].ljust(8,Z),'little'):016X}"
                    for i in range(0,len(ch),8))
        gs(c)
def sha(b):return hashlib.sha256(b).hexdigest()[:12]

print("=== 1. rec115 定点 A/B/A ===",flush=True)
g=P["gamma"][6]; pa=g["pa"]; want=base64.b64decode(g["b64"])
a,c=rd(pa,26); print(f"  A  base  sha {sha(a)} words {c}/26",flush=True)
wr(pa,want); b,c=rd(pa,26); print(f"  B  write sha {sha(b)} words {c}/26 match={b==want}",flush=True)
wr(pa,a);   a2,c=rd(pa,26); print(f"  A' rest  sha {sha(a2)} words {c}/26 match={a2==a}",flush=True)
print(f"  rec115 RESULT: {'PASS' if (b==want and a2==a) else 'FAIL'}",flush=True)

print("=== 2. TDL 抽样（每平面首4词，确认写入生效）===",flush=True)
tb=P["tdl"]["base_pa"]; pl=P["tdl"]["plane"]
tdl=base64.b64decode(P["tdl"]["b64"]); base_tdl=base64.b64decode(B["tdl"]["b64"])
for p in range(3):
    pa=tb+p*pl; rb,c=rd(pa,4)
    w=tdl[p*pl:p*pl+32]; orig=base_tdl[:32]
    print(f"  tdl_p{p} now={rb.hex()[:20]} want={w.hex()[:20]} orig={orig.hex()[:20]} written={rb==w} changed={rb!=orig}",flush=True)

print("=== 3. gamma 9条全量还原 ===",flush=True)
for i,g in enumerate(P["gamma"]):
    pa=g["pa"]; bn=f"rec{109+i}"; orig=base64.b64decode(B[bn]["b64"])
    wr(pa,orig)
print("  restore done",flush=True)
print("=== 4. 还原后抽检 rec109/rec115 ===",flush=True)
for idx in [0,6]:
    g=P["gamma"][idx]; pa=g["pa"]; bn=f"rec{109+idx}"; orig=base64.b64decode(B[bn]["b64"])
    rb,c=rd(pa,26); print(f"  {bn} match={rb==orig} sha={sha(rb)}",flush=True)
print("VERIFY DONE",flush=True)
