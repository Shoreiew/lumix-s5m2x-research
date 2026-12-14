"""Compile DCTL math as C and compare to double precision under a controlled RGB pipeline."""
from pathlib import Path
import subprocess
import sys
import tempfile
import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1] / 'work/arrigap'))
import arri_core as ref

C = r'''
#include <stdio.h>
#include <math.h>
#define __DEVICE__ static
#define _powf powf
#define _log10f log10f
typedef struct { float x,y,z; } float3;
#define make_float3(a,b,c) ((float3){a,b,c})
#include "S5_VLog_to_LogC3_EI800_Float.dctl"
int main(void) {
    float3 rgb;
    while(fread(&rgb, sizeof(rgb), 1, stdin) == 1){
        float3 out = transform(1,1,0,0,rgb.x,rgb.y,rgb.z);
        if (fwrite(&out,sizeof(out),1,stdout) != 1) return 1;
    }
    return ferror(stdin);
}
'''


def evaluate(data):
    with tempfile.TemporaryDirectory() as td:
        exe = Path(td)/'test'
        subprocess.run(['cc', '-std=c11', '-I', str(HERE), '-x', 'c', '-', '-o', str(exe), '-lm'],
                       input=C.encode(), check=True)
        result = subprocess.run([str(exe)], input=data.tobytes(), capture_output=True, check=True)
    return np.frombuffer(result.stdout, dtype=np.float32).reshape(data.shape).astype(float)


if __name__ == '__main__':
    axis = np.arange(0, 1024, 16).tolist() + [1023]
    grid = np.indices((65,)*3).reshape(3, -1).T
    codes = np.asarray(axis)[grid]
    x = np.vstack(([[0.125]*3, [ref.vlog(.18)]*3, [.1]*3, [-.01, 1.01, .2]], codes/1023)).astype('f4')
    y = evaluate(x)
    expected = ref.logc3(ref.vlog_inv(x) @ ref.M_VG_TO_AWG3.T)
    err = abs(y - expected)*1023
    print('anchors', y[:4], 'max forward error (10-bit units)', err.max())
    np.testing.assert_allclose(y[:3], np.repeat([[.092809], [.39100683], [.06884625]], 3, axis=1), atol=1e-6)
    assert np.isfinite(y).all() and err.max() < .1
    for label, v in [('float', y[4:]), ('floor', np.maximum(y[4:], .092809)),
                     ('10bit', np.rint(y[4:].clip(0, 1)*1023)/1023)]:
        back = ref.vlog(ref.logc3_inv(v) @ ref.M_AWG3_TO_VG.T)
        diff = abs(np.rint(back*1023)-codes).max(1)
        print(label, 'same RGB', int((diff==0).sum()), '/', len(diff), 'max delta', diff.max())
        if label == 'float':
            assert diff.max() == 0
        else:
            assert diff.max() > 0
