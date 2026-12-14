#!/usr/bin/env python3
"""验证竞争假说：写 rec109 后立即快速多次读，看值是否回弹。"""
import json,base64,hashlib,subprocess,time
H="/home/<user>"; PORT=7020
P=json.load(open(H+"/emumax/arri_payload.json"))
def gs(c,t=20):
    r=subprocess.run(["python3",H+"/emumax/gs.py",str(PORT),"-c",c,"--timeout",str(t)],capture_output=True,text=True,timeout=t+20)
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
def rd1(pa):
    return PV(gs(f"/usr/pvc/bin/devmem3 0x{pa:X} w"))
def sha_words(pa,n=26):
    v=[]
    for i in range(n): v+=rd1(pa+i*8)
    return hashlib.sha256(b"".join(x.to_bytes(8,'little') for x in v[:n])).hexdigest()[:12]

g=P["gamma"][0]; pa=g["pa"]; want=base64.b64decode(g["b64"])
print("target after write should be:",hashlib.sha256(want).hexdigest()[:12])
print("native baseline:",sha_words(pa))
# 写整条
for i in range(0,len(want),8):
    w=int.from_bytes(want[i:i+8].ljust(8,b'\x00'),'little')
    gs(f"/usr/pvc/bin/devmem3 0x{pa+i:X} w 0x{w:016X}")
print("=== 写入后立即连续测 word0（期望 0xa0e31）===")
for k in range(6):
    v=rd1(pa)
    print(f"  t{k}: word0={hex(v[0]) if v else 'MISS'} fullsha={sha_words(pa)}")
    time.sleep(0.3)
