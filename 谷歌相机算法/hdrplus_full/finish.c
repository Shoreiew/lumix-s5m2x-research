/* finish.c — Stage 3: 完整 Google HDR+ Finishing 管线（零外部依赖纯 C99）
 *
 * 严格对应 Hasinoff 2016 §5 + IPOL 2021 §5（finishing.py）：
 *   1. 黑电平扣除 + 白平衡增益 + 归一化 [0,1]
 *   2. Malvar-He-Cutler (2004) 5x5 高质量全分辨率 Bayer Demosaic（支持 RGGB/GRBG/GBRG/BGGR）
 *   3. 3x3 色彩校正矩阵 (Camera RGB -> Linear sRGB)
 *   4. Chroma 去噪（YCbCr 域 3x3 两遍保边滤波，抑制彩噪且保留亮度细节）
 *   5. Local Tone Mapping (LTM)：自动搜索合成长曝光增益 + Mertens 双曝光拉普拉斯金字塔融合
 *   6. Global Tone Mapping (GTM)：S 曲线对比度增强 x - c*sin(2*pi*x)
 *   7. 精确分段 sRGB Gamma 压缩
 *   8. 3 层多尺度高斯 Unsharp Mask 锐化 (sigma=[1,2,4], amount=[1,0.5,0.5], thresh=[0.02,0.04,0.06])
 */
#include "hdrplus.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>

#ifndef M_PI
#define M_PI 3.14159265358979323846
#endif

static inline float clampf(float x, float lo, float hi) {
    return x < lo ? lo : (x > hi ? hi : x);
}

static inline float srgb_compress(float x) {
    x = clampf(x, 0.0f, 1.0f);
    if (x <= 0.0031308f) return 12.92f * x;
    return 1.055f * powf(x, 1.0f / 2.4f) - 0.055f;
}

static inline float srgb_decompress(float x) {
    x = clampf(x, 0.0f, 1.0f);
    if (x <= 0.04045f) return x / 12.92f;
    return powf((x + 0.055f) / 1.055f, 2.4f);
}

/* 返回像素 (x,y) 的 CFA 颜色：0=R, 1=G(R行), 2=G(B行), 3=B */
static inline int cfa_color(int x, int y, cfa_pattern_t cfa) {
    int p = ((y & 1) << 1) | (x & 1);
    static const int lut[4][4] = {
        {0, 1, 2, 3}, /* RGGB */
        {1, 0, 3, 2}, /* GRBG */
        {2, 3, 0, 1}, /* GBRG */
        {3, 2, 1, 0}  /* BGGR */
    };
    return lut[cfa][p];
}

/* 1+2) 黑电平 + 白平衡 + Malvar-He-Cutler 5x5 Demosaic -> linear RGB float[w*h*3] */
static void demosaic_malvar(const uint16_t *bayer, const hdrplus_params_t *p, float *rgb) {
    int w = p->width, h = p->height;
    float *norm = (float *)malloc((size_t)w * h * sizeof(float));
    float inv_range[4];
    for (int k = 0; k < 4; k++) {
        float d = p->white_level - p->black_level[k];
        inv_range[k] = (d > 1.0f) ? (1.0f / d) : (1.0f / 1023.0f);
    }

    for (int y = 0; y < h; y++) {
        const uint16_t *row = bayer + (size_t)y * w;
        float *dst = norm + (size_t)y * w;
        for (int x = 0; x < w; x++) {
            int sub = ((y & 1) << 1) | (x & 1);
            int c = cfa_color(x, y, p->cfa);
            float wb = (c == 0) ? p->wb_gains[0] : ((c == 3) ? p->wb_gains[2] : p->wb_gains[1]);
            float v = ((float)row[x] - p->black_level[sub]) * inv_range[sub] * wb;
            dst[x] = clampf(v, 0.0f, 1.0f);
        }
    }

    #define AT(yy, xx) norm[(size_t)(yy) * w + (xx)]
    for (int y = 0; y < h; y++) {
        int ym2 = y >= 2 ? y - 2 : 0;
        int ym1 = y >= 1 ? y - 1 : 0;
        int yp1 = y + 1 < h ? y + 1 : h - 1;
        int yp2 = y + 2 < h ? y + 2 : h - 1;

        for (int x = 0; x < w; x++) {
            int xm2 = x >= 2 ? x - 2 : 0;
            int xm1 = x >= 1 ? x - 1 : 0;
            int xp1 = x + 1 < w ? x + 1 : w - 1;
            int xp2 = x + 2 < w ? x + 2 : w - 1;

            int c = cfa_color(x, y, p->cfa);
            float c00 = AT(y, x);
            float r = 0, g = 0, b = 0;

            if (c == 0 || c == 3) {
                /* R or B pixel */
                float g_est = (4.0f * c00
                             + 2.0f * (AT(ym1, x) + AT(yp1, x) + AT(y, xm1) + AT(y, xp1))
                             - (AT(ym2, x) + AT(yp2, x) + AT(y, xm2) + AT(y, xp2))) * 0.125f;
                float opp = (6.0f * c00
                           + 2.0f * (AT(ym1, xm1) + AT(ym1, xp1) + AT(yp1, xm1) + AT(yp1, xp1))
                           - 1.5f * (AT(ym2, x) + AT(yp2, x) + AT(y, xm2) + AT(y, xp2))) * 0.125f;
                if (c == 0) { r = c00; g = g_est; b = opp; }
                else        { b = c00; g = g_est; r = opp; }
            } else {
                /* G pixel: c==1 (R in same row, B in same col), c==2 (B in same row, R in same col) */
                float h_est = (5.0f * c00
                             + 4.0f * (AT(y, xm1) + AT(y, xp1))
                             - (AT(y, xm2) + AT(y, xp2) + AT(ym1, xm1) + AT(ym1, xp1) + AT(yp1, xm1) + AT(yp1, xp1))
                             + 0.5f * (AT(ym2, x) + AT(yp2, x))) * 0.125f;
                float v_est = (5.0f * c00
                             + 4.0f * (AT(ym1, x) + AT(yp1, x))
                             - (AT(ym2, x) + AT(yp2, x) + AT(ym1, xm1) + AT(ym1, xp1) + AT(yp1, xm1) + AT(yp1, xp1))
                             + 0.5f * (AT(y, xm2) + AT(y, xp2))) * 0.125f;
                g = c00;
                if (c == 1) { r = h_est; b = v_est; }
                else        { b = h_est; r = v_est; }
            }

            /* 3) 3x3 色彩校正矩阵 */
            r = clampf(r, 0.0f, 1.0f);
            g = clampf(g, 0.0f, 1.0f);
            b = clampf(b, 0.0f, 1.0f);
            const float *m = p->ccm;
            float cr = clampf(m[0]*r + m[1]*g + m[2]*b, 0.0f, 1.0f);
            float cg = clampf(m[3]*r + m[4]*g + m[5]*b, 0.0f, 1.0f);
            float cb = clampf(m[6]*r + m[7]*g + m[8]*b, 0.0f, 1.0f);

            float *out = rgb + ((size_t)y * w + x) * 3;
            out[0] = cr; out[1] = cg; out[2] = cb;
        }
    }
    #undef AT
    free(norm);
}

/* 4) YCbCr 3x3 两遍保边色度去噪（保留 Y 亮度细节，平滑 Cb/Cr 彩噪） */
static void chroma_denoise(float *rgb, int w, int h, int passes) {
    if (passes <= 0) return;
    size_t npix = (size_t)w * h;
    float *Y  = (float *)malloc(npix * sizeof(float));
    float *Cb = (float *)malloc(npix * sizeof(float));
    float *Cr = (float *)malloc(npix * sizeof(float));
    float *tmp_cb = (float *)malloc(npix * sizeof(float));
    float *tmp_cr = (float *)malloc(npix * sizeof(float));
    if (!Y || !Cb || !Cr || !tmp_cb || !tmp_cr) {
        free(Y); free(Cb); free(Cr); free(tmp_cb); free(tmp_cr);
        return;
    }

    for (size_t i = 0; i < npix; i++) {
        float r = rgb[i*3+0], g = rgb[i*3+1], b = rgb[i*3+2];
        Y[i]  =  0.299f * r + 0.587f * g + 0.114f * b;
        Cb[i] = -0.168736f * r - 0.331264f * g + 0.5f * b;
        Cr[i] =  0.5f * r - 0.418688f * g - 0.081312f * b;
    }

    const float inv_2sigma2 = 1.0f / (2.0f * 0.04f * 0.04f);
    for (int pass = 0; pass < passes; pass++) {
        for (int y = 0; y < h; y++) {
            for (int x = 0; x < w; x++) {
                float yc = Y[(size_t)y * w + x];
                float scb = 0.0f, scr = 0.0f, sw = 0.0f;
                for (int dy = -1; dy <= 1; dy++) {
                    int yy = y + dy; if (yy < 0) yy = 0; if (yy >= h) yy = h - 1;
                    for (int dx = -1; dx <= 1; dx++) {
                        int xx = x + dx; if (xx < 0) xx = 0; if (xx >= w) xx = w - 1;
                        size_t idx = (size_t)yy * w + xx;
                        float dyv = Y[idx] - yc;
                        float wt = expf(-(dyv * dyv) * inv_2sigma2);
                        scb += Cb[idx] * wt;
                        scr += Cr[idx] * wt;
                        sw  += wt;
                    }
                }
                tmp_cb[(size_t)y * w + x] = scb / sw;
                tmp_cr[(size_t)y * w + x] = scr / sw;
            }
        }
        memcpy(Cb, tmp_cb, npix * sizeof(float));
        memcpy(Cr, tmp_cr, npix * sizeof(float));
    }

    for (size_t i = 0; i < npix; i++) {
        float yv = Y[i], cb = Cb[i], cr = Cr[i];
        rgb[i*3+0] = clampf(yv + 1.402f * cr, 0.0f, 1.0f);
        rgb[i*3+1] = clampf(yv - 0.344136f * cb - 0.714136f * cr, 0.0f, 1.0f);
        rgb[i*3+2] = clampf(yv + 1.772f * cb, 0.0f, 1.0f);
    }

    free(Y); free(Cb); free(Cr); free(tmp_cb); free(tmp_cr);
}

/* --- Burt-Adelson 5-tap 高斯/拉普拉斯金字塔辅助（用于 Mertens LTM） --- */
static void pyr_down(const float *src, int sw, int sh, float *dst, int dw, int dh) {
    static const float k[5] = {0.0625f, 0.25f, 0.375f, 0.25f, 0.0625f};
    float *tmp = (float *)malloc((size_t)sw * sh * sizeof(float));
    /* 水平 5-tap */
    for (int y = 0; y < sh; y++) {
        const float *r = src + (size_t)y * sw;
        float *t = tmp + (size_t)y * sw;
        for (int x = 0; x < sw; x++) {
            float s = 0.0f;
            for (int d = -2; d <= 2; d++) {
                int xx = x + d;
                if (xx < 0) xx = -xx;
                if (xx >= sw) xx = 2 * sw - 1 - xx;
                if (xx < 0) xx = 0; if (xx >= sw) xx = sw - 1;
                s += r[xx] * k[d + 2];
            }
            t[x] = s;
        }
    }
    /* 垂直 5-tap + 2x 下采样 */
    for (int y = 0; y < dh; y++) {
        int sy = y * 2;
        float *drow = dst + (size_t)y * dw;
        for (int x = 0; x < dw; x++) {
            int sx = x * 2;
            if (sx >= sw) sx = sw - 1;
            float s = 0.0f;
            for (int d = -2; d <= 2; d++) {
                int yy = sy + d;
                if (yy < 0) yy = -yy;
                if (yy >= sh) yy = 2 * sh - 1 - yy;
                if (yy < 0) yy = 0; if (yy >= sh) yy = sh - 1;
                s += tmp[(size_t)yy * sw + sx] * k[d + 2];
            }
            drow[x] = s;
        }
    }
    free(tmp);
}

static void pyr_up(const float *src, int sw, int sh, float *dst, int dw, int dh) {
    /* 双线性上采样 + 轻平滑，保证与任意奇偶尺寸精确对齐 */
    for (int y = 0; y < dh; y++) {
        float fy = (y + 0.5f) * ((float)sh / (float)dh) - 0.5f;
        int y0 = (int)floorf(fy);
        float wy = fy - y0;
        int y1 = y0 + 1;
        if (y0 < 0) y0 = 0; if (y0 >= sh) y0 = sh - 1;
        if (y1 < 0) y1 = 0; if (y1 >= sh) y1 = sh - 1;
        const float *r0 = src + (size_t)y0 * sw;
        const float *r1 = src + (size_t)y1 * sw;
        float *drow = dst + (size_t)y * dw;
        for (int x = 0; x < dw; x++) {
            float fx = (x + 0.5f) * ((float)sw / (float)dw) - 0.5f;
            int x0 = (int)floorf(fx);
            float wx = fx - x0;
            int x1 = x0 + 1;
            if (x0 < 0) x0 = 0; if (x0 >= sw) x0 = sw - 1;
            if (x1 < 0) x1 = 0; if (x1 >= sw) x1 = sw - 1;
            float v0 = r0[x0] * (1.0f - wx) + r0[x1] * wx;
            float v1 = r1[x0] * (1.0f - wx) + r1[x1] * wx;
            drow[x] = v0 * (1.0f - wy) + v1 * wy;
        }
    }
}

/* 5) Local Tone Mapping（自动增益 + Mertens 双曝光拉普拉斯金字塔融合） */
static void local_tone_map(float *rgb, int w, int h, float ltm_gain_cfg, float *out_gain) {
    size_t npix = (size_t)w * h;
    float *short_gray = (float *)malloc(npix * sizeof(float));
    float *short_g    = (float *)malloc(npix * sizeof(float));
    float *long_g     = (float *)malloc(npix * sizeof(float));
    float *w_short    = (float *)malloc(npix * sizeof(float));
    float *w_long     = (float *)malloc(npix * sizeof(float));

    for (size_t i = 0; i < npix; i++) {
        short_gray[i] = (rgb[i*3+0] + rgb[i*3+1] + rgb[i*3+2]) * (1.0f / 3.0f);
    }

    /* 自动搜索合成长曝光 gain（完全对齐 IPOL finishing.py L186-200） */
    float gain = ltm_gain_cfg;
    if (gain <= 0.0f) {
        int step = 16;
        double ss_sum = 0.0;
        long cnt = 0;
        for (int y = 0; y < h; y += step) {
            for (int x = 0; x < w; x += step) {
                ss_sum += srgb_compress(short_gray[(size_t)y * w + x]);
                cnt++;
            }
        }
        double ss_mean = (cnt > 0) ? (ss_sum / cnt) : 0.2;
        if (ss_mean < 1e-4) ss_mean = 1e-4;

        gain = 0.0f;
        double compression = 1.0, saturated = 0.0;
        int best_gain = 0;
        while ((compression < 1.9 && saturated < 0.95) ||
               (!best_gain && compression < 6.0 && gain < 30.0f && saturated < 0.33)) {
            gain += 2.0f;
            double ls_sum = 0.0;
            long sat_cnt = 0;
            for (int y = 0; y < h; y += step) {
                for (int x = 0; x < w; x += step) {
                    float lg = srgb_compress(clampf(gain * short_gray[(size_t)y * w + x], 0.0f, 1.0f));
                    ls_sum += lg;
                    if (lg > 0.95f) sat_cnt++;
                }
            }
            double ls_mean = ls_sum / cnt;
            compression = ls_mean / ss_mean;
            best_gain = (ls_mean > (1.0 - ss_mean) * 0.5);
            saturated = (double)sat_cnt / cnt;
        }
        if (gain < 1.0f) gain = 1.0f;
    }
    if (out_gain) *out_gain = gain;

    /* 生成 short_g, long_g 和 Mertens 曝光权重 exp(-(I-0.5)^2 / (2*0.2^2)) */
    const float inv_2s2 = 1.0f / (2.0f * 0.2f * 0.2f);
    for (size_t i = 0; i < npix; i++) {
        float sg = srgb_compress(short_gray[i]);
        float r = clampf(rgb[i*3+0] * gain, 0.0f, 1.0f);
        float g = clampf(rgb[i*3+1] * gain, 0.0f, 1.0f);
        float b = clampf(rgb[i*3+2] * gain, 0.0f, 1.0f);
        float lg = srgb_compress((r + g + b) * (1.0f / 3.0f));

        short_g[i] = sg;
        long_g[i]  = lg;

        float ds = sg - 0.5f, dl = lg - 0.5f;
        float ws = expf(-(ds * ds) * inv_2s2) + 1e-6f;
        float wl = expf(-(dl * dl) * inv_2s2) + 1e-6f;
        float inv_w = 1.0f / (ws + wl);
        w_short[i] = ws * inv_w;
        w_long[i]  = wl * inv_w;
    }

    /* 计算金字塔层数（最小边 >= 16，最多 7 层） */
    int nlev = 1;
    int mw = w, mh = h;
    while (nlev < 7 && mw >= 32 && mh >= 32) {
        mw = (mw + 1) / 2;
        mh = (mh + 1) / 2;
        nlev++;
    }

    int pw[7], ph[7];
    float *gs[7], *gl[7], *gws[7], *gwl[7], *fused[7];
    pw[0] = w; ph[0] = h;
    gs[0] = short_g; gl[0] = long_g; gws[0] = w_short; gwl[0] = w_long;
    for (int l = 1; l < nlev; l++) {
        pw[l] = (pw[l-1] + 1) / 2;
        ph[l] = (ph[l-1] + 1) / 2;
        size_t sz = (size_t)pw[l] * ph[l] * sizeof(float);
        gs[l]  = (float *)malloc(sz);
        gl[l]  = (float *)malloc(sz);
        gws[l] = (float *)malloc(sz);
        gwl[l] = (float *)malloc(sz);
        pyr_down(gs[l-1],  pw[l-1], ph[l-1], gs[l],  pw[l], ph[l]);
        pyr_down(gl[l-1],  pw[l-1], ph[l-1], gl[l],  pw[l], ph[l]);
        pyr_down(gws[l-1], pw[l-1], ph[l-1], gws[l], pw[l], ph[l]);
        pyr_down(gwl[l-1], pw[l-1], ph[l-1], gwl[l], pw[l], ph[l]);
    }

    /* 最粗层直接加权混合 */
    {
        int L = nlev - 1;
        size_t n = (size_t)pw[L] * ph[L];
        fused[L] = (float *)malloc(n * sizeof(float));
        for (size_t i = 0; i < n; i++) {
            fused[L][i] = gws[L][i] * gs[L][i] + gwl[L][i] * gl[L][i];
        }
    }

    /* 自顶向下融合拉普拉斯层并重建 */
    for (int l = nlev - 2; l >= 0; l--) {
        size_t n = (size_t)pw[l] * ph[l];
        float *up_s = (float *)malloc(n * sizeof(float));
        float *up_l = (float *)malloc(n * sizeof(float));
        float *up_f = (float *)malloc(n * sizeof(float));
        pyr_up(gs[l+1],    pw[l+1], ph[l+1], up_s, pw[l], ph[l]);
        pyr_up(gl[l+1],    pw[l+1], ph[l+1], up_l, pw[l], ph[l]);
        pyr_up(fused[l+1], pw[l+1], ph[l+1], up_f, pw[l], ph[l]);

        fused[l] = (float *)malloc(n * sizeof(float));
        for (size_t i = 0; i < n; i++) {
            float lap_s = gs[l][i] - up_s[i];
            float lap_l = gl[l][i] - up_l[i];
            fused[l][i] = up_f[i] + gws[l][i] * lap_s + gwl[l][i] * lap_l;
        }
        free(up_s); free(up_l); free(up_f);
        free(fused[l+1]);
    }

    /* 反 sRGB gamma 并缩放线性 RGB 通道 */
    float *fused_g = fused[0];
    for (size_t i = 0; i < npix; i++) {
        float fg_lin = srgb_decompress(fused_g[i]);
        float sg_lin = short_gray[i];
        float s = (sg_lin > 1e-6f) ? (fg_lin / sg_lin) : 1.0f;
        rgb[i*3+0] = clampf(rgb[i*3+0] * s, 0.0f, 1.0f);
        rgb[i*3+1] = clampf(rgb[i*3+1] * s, 0.0f, 1.0f);
        rgb[i*3+2] = clampf(rgb[i*3+2] * s, 0.0f, 1.0f);
    }

    free(fused_g);
    for (int l = 1; l < nlev; l++) {
        free(gs[l]); free(gl[l]); free(gws[l]); free(gwl[l]);
    }
    free(short_gray); free(short_g); free(long_g); free(w_short); free(w_long);
}

/* 可分离 1D 高斯卷积（RGB 三通道） */
static void gaussian_blur_rgb(const float *src, float *dst, int w, int h, float sigma) {
    int radius = (int)ceilf(3.0f * sigma);
    if (radius < 1) radius = 1;
    if (radius > 16) radius = 16;
    int klen = 2 * radius + 1;
    float kern[33];
    float ksum = 0.0f;
    float inv_2s2 = 1.0f / (2.0f * sigma * sigma);
    for (int i = -radius; i <= radius; i++) {
        kern[i + radius] = expf(-(float)(i * i) * inv_2s2);
        ksum += kern[i + radius];
    }
    for (int i = 0; i < klen; i++) kern[i] /= ksum;

    float *tmp = (float *)malloc((size_t)w * h * 3 * sizeof(float));
    /* 水平 */
    for (int y = 0; y < h; y++) {
        const float *srow = src + (size_t)y * w * 3;
        float *trow = tmp + (size_t)y * w * 3;
        for (int x = 0; x < w; x++) {
            float r = 0, g = 0, b = 0;
            for (int d = -radius; d <= radius; d++) {
                int xx = x + d;
                if (xx < 0) xx = 0;
                if (xx >= w) xx = w - 1;
                float wt = kern[d + radius];
                r += srow[xx*3+0] * wt;
                g += srow[xx*3+1] * wt;
                b += srow[xx*3+2] * wt;
            }
            trow[x*3+0] = r; trow[x*3+1] = g; trow[x*3+2] = b;
        }
    }
    /* 垂直 */
    for (int y = 0; y < h; y++) {
        float *drow = dst + (size_t)y * w * 3;
        for (int x = 0; x < w; x++) {
            float r = 0, g = 0, b = 0;
            for (int d = -radius; d <= radius; d++) {
                int yy = y + d;
                if (yy < 0) yy = 0;
                if (yy >= h) yy = h - 1;
                const float *tp = tmp + ((size_t)yy * w + x) * 3;
                float wt = kern[d + radius];
                r += tp[0] * wt;
                g += tp[1] * wt;
                b += tp[2] * wt;
            }
            drow[x*3+0] = r; drow[x*3+1] = g; drow[x*3+2] = b;
        }
    }
    free(tmp);
}

/* 8) 3 层多尺度高斯 Unsharp Mask 锐化（纯亮度 Y 通道锐化，Cb/Cr 100% 不动：彻底消除暗部彩噪放大与彩色亮边！） */
static void sharpen_triple(float *rgb, int w, int h, const hdrplus_params_t *p) {
    (void)gaussian_blur_rgb;
    size_t npix = (size_t)w * h;
    float *Y  = (float *)malloc(npix * sizeof(float));
    float *Cb = (float *)malloc(npix * sizeof(float));
    float *Cr = (float *)malloc(npix * sizeof(float));
    float *b0 = (float *)malloc(npix * sizeof(float));
    float *b1 = (float *)malloc(npix * sizeof(float));
    float *b2 = (float *)malloc(npix * sizeof(float));
    float *tmp = (float *)malloc(npix * sizeof(float));
    if (!Y || !Cb || !Cr || !b0 || !b1 || !b2 || !tmp) {
        free(Y); free(Cb); free(Cr); free(b0); free(b1); free(b2); free(tmp);
        return;
    }

    for (size_t i = 0; i < npix; i++) {
        float r = rgb[i*3+0], g = rgb[i*3+1], b = rgb[i*3+2];
        Y[i]  =  0.299f * r + 0.587f * g + 0.114f * b;
        Cb[i] = -0.168736f * r - 0.331264f * g + 0.5f * b;
        Cr[i] =  0.5f * r - 0.418688f * g - 0.081312f * b;
    }

    float sigmas[3] = { p->sharpen_sigma[0], p->sharpen_sigma[1], p->sharpen_sigma[2] };
    float *outs[3]  = { b0, b1, b2 };
    for (int s = 0; s < 3; s++) {
        float sigma = sigmas[s];
        int radius = (int)ceilf(3.0f * sigma);
        if (radius < 1) radius = 1;
        if (radius > 16) radius = 16;
        float kern[33];
        float ksum = 0.0f, inv_2s2 = 1.0f / (2.0f * sigma * sigma);
        for (int i = -radius; i <= radius; i++) {
            kern[i + radius] = expf(-(float)(i * i) * inv_2s2);
            ksum += kern[i + radius];
        }
        for (int i = 0; i <= 2 * radius; i++) kern[i] /= ksum;
        for (int y = 0; y < h; y++) {
            const float *sr = Y + (size_t)y * w;
            float *dr = tmp + (size_t)y * w;
            for (int x = 0; x < w; x++) {
                float acc = 0.0f;
                for (int k = -radius; k <= radius; k++) {
                    int xx = x + k; if (xx < 0) xx = 0; if (xx >= w) xx = w - 1;
                    acc += sr[xx] * kern[k + radius];
                }
                dr[x] = acc;
            }
        }
        float *dst = outs[s];
        for (int y = 0; y < h; y++) {
            float *dr = dst + (size_t)y * w;
            for (int x = 0; x < w; x++) {
                float acc = 0.0f;
                for (int k = -radius; k <= radius; k++) {
                    int yy = y + k; if (yy < 0) yy = 0; if (yy >= h) yy = h - 1;
                    acc += tmp[(size_t)yy * w + x] * kern[k + radius];
                }
                dr[x] = acc;
            }
        }
    }

    float k0 = p->sharpen_amount[0], th0 = p->sharpen_thresh[0];
    float k1 = p->sharpen_amount[1], th1 = p->sharpen_thresh[1];
    float k2 = p->sharpen_amount[2], th2 = p->sharpen_thresh[2];

    for (size_t i = 0; i < npix; i++) {
        float x = Y[i];
        float d0 = x - b0[i], d1 = x - b1[i], d2 = x - b2[i];
        float r0 = (fabsf(d0) < th0) ? x : (x + k0 * d0);
        float r1 = (fabsf(d1) < th1) ? x : (x + k1 * d1);
        float r2 = (fabsf(d2) < th2) ? x : (x + k2 * d2);
        float ny = clampf((r0 + r1 + r2) * (1.0f / 3.0f), 0.0f, 1.0f);
        float cb = Cb[i], cr = Cr[i];
        rgb[i*3+0] = clampf(ny + 1.402f * cr, 0.0f, 1.0f);
        rgb[i*3+1] = clampf(ny - 0.344136f * cb - 0.714136f * cr, 0.0f, 1.0f);
        rgb[i*3+2] = clampf(ny + 1.772f * cb, 0.0f, 1.0f);
    }

    free(Y); free(Cb); free(Cr); free(b0); free(b1); free(b2); free(tmp);
}

int hdrplus_finish_linear_rgb(float *rgb, int w, int h,
                              const hdrplus_params_t *p,
                              uint8_t *out_rgb8,
                              float *out_ltm_gain_used) {
    size_t n = (size_t)w * h * 3;

    /* 4) Chroma 保边去噪 */
    chroma_denoise(rgb, w, h, p->chroma_denoise_passes);

    /* 5) Local Tone Mapping (Mertens 拉普拉斯金字塔) */
    local_tone_map(rgb, w, h, p->ltm_gain, out_ltm_gain_used);

    /* 6) Global Tone Mapping (S 曲线对比度增强) */
    if (p->gtm_contrast > 0.0f) {
        float gc = p->gtm_contrast;
        for (size_t i = 0; i < n; i++) {
            float x = rgb[i];
            rgb[i] = clampf(x - gc * sinf((float)(2.0 * M_PI * x)), 0.0f, 1.0f);
        }
    }

    /* 7) 精确分段 sRGB Gamma 压缩 */
    for (size_t i = 0; i < n; i++) {
        rgb[i] = srgb_compress(rgb[i]);
    }

    /* 8) 3 层多尺度高斯 Unsharp Mask 锐化 */
    sharpen_triple(rgb, w, h, p);

    /* 量化到 8-bit */
    for (size_t i = 0; i < n; i++) {
        int v = (int)(rgb[i] * 255.0f + 0.5f);
        out_rgb8[i] = (uint8_t)(v < 0 ? 0 : (v > 255 ? 255 : v));
    }
    return 0;
}

int hdrplus_finish(const uint16_t *bayer,
                   const hdrplus_params_t *p,
                   uint8_t *out_rgb8,
                   float *out_ltm_gain_used) {
    int w = p->width, h = p->height;
    size_t n = (size_t)w * h * 3;
    float *rgb = (float *)malloc(n * sizeof(float));
    if (!rgb) return -1;

    /* 1-3) 黑电平 + 白平衡 + Malvar Demosaic + 色彩矩阵 */
    demosaic_malvar(bayer, p, rgb);
    hdrplus_finish_linear_rgb(rgb, w, h, p, out_rgb8, out_ltm_gain_used);
    free(rgb);
    return 0;
}
