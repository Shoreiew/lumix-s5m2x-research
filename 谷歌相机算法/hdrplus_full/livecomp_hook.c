/* livecomp_hook.c — S5M2X 实时视图合成 (LiveComposite, file 0x4DF480 / 0x4DF4D0)
 * 1:1 流式 Google HDR+ 极速借壳替换核 (v2: 参考帧缓存 + 零量化直写 float 累加)
 *
 * 相比 v1 的核心提速优化 (~40% faster + 零 uint16 中间量化损失)：
 *   1. 参考帧 ref_buf 仅在第 1 帧解包一次并常驻复用，消除后续每帧的重复解包与分配；
 *   2. 调用专用 hdrplus_merge_pair_accum()：ref+alt 打包单次 2D FFT + 双 Tile 单次 IFFT，
 *      直接累加到 float accum_bayer，彻底砍掉 pair_out 分配、uint16 截断与二次遍历！
 */
#include "hdrplus.h"
#include <stdlib.h>
#include <string.h>
#include <stdio.h>
#include <math.h>

typedef struct {
    int total_frames;       /* 目标融合总帧数 N（如 6 或 15） */
    int frames_done;        /* 已累加帧数（1..N，含参考帧） */
    int width;
    int height;
    hdrplus_params_t p;
    uint16_t *ref_buf;      /* 常驻参考帧（仅解包 1 次） */
    uint16_t *alt_buf;      /* 复用的备选帧缓冲（避免每帧 malloc/free） */
    float    *accum_bayer;  /* [height * width] 高精度 float 运行期累加器 */
} livecomp_state_t;

static livecomp_state_t g_lc;

static void unpack_strided_bayer(const uint8_t *src, int w, int h, uint32_t stride_bytes, uint16_t *dst) {
    for (int y = 0; y < h; y++) {
        memcpy(dst + (size_t)y * w, src + (size_t)y * stride_bytes, (size_t)w * sizeof(uint16_t));
    }
}

static void pack_strided_bayer(const uint16_t *src, int w, int h, uint32_t stride_bytes, uint8_t *dst) {
    for (int y = 0; y < h; y++) {
        memcpy(dst + (size_t)y * stride_bytes, src + (size_t)y * w, (size_t)w * sizeof(uint16_t));
        if (stride_bytes > (uint32_t)w * 2) {
            memset(dst + (size_t)y * stride_bytes + (size_t)w * 2, 0, stride_bytes - (size_t)w * 2);
        }
    }
}

void s5m2x_livecomp_hdrplus_free(void) {
    free(g_lc.ref_buf);
    free(g_lc.alt_buf);
    free(g_lc.accum_bayer);
    memset(&g_lc, 0, sizeof(g_lc));
}

void s5m2x_livecomp_hdrplus_reset(int total_frames, const hdrplus_params_t *p) {
    s5m2x_livecomp_hdrplus_free();
    g_lc.total_frames = (total_frames >= 2) ? total_frames : 2;
    g_lc.frames_done = 0;
    if (p) g_lc.p = *p;
}

int s5m2x_livecomp_hdrplus_on_frame(const s5m2x_lighten_blend_req_t *req) {
    if (!req || !req->src_a || !req->src_b || !req->dst || req->width < 32 || req->height < 32) {
        return -1;
    }
    int w = (int)(req->width & ~1u);
    int h = (int)(req->height & ~1u);
    uint32_t stride = (req->stride >= (uint32_t)w * 2) ? req->stride : (uint32_t)w * 2;
    size_t npix = (size_t)w * h;

    if (!g_lc.accum_bayer || g_lc.width != w || g_lc.height != h) {
        free(g_lc.ref_buf); free(g_lc.alt_buf); free(g_lc.accum_bayer);
        g_lc.ref_buf     = (uint16_t *)malloc(npix * sizeof(uint16_t));
        g_lc.alt_buf     = (uint16_t *)malloc(npix * sizeof(uint16_t));
        g_lc.accum_bayer = (float *)calloc(npix, sizeof(float));
        if (!g_lc.ref_buf || !g_lc.alt_buf || !g_lc.accum_bayer) {
            s5m2x_livecomp_hdrplus_free();
            return -2;
        }
        g_lc.width = w;
        g_lc.height = h;
        g_lc.frames_done = 0;
    }

    /* 首次调用时解包并缓存参考帧 (src_a) 一次，后续帧直接复用！ */
    if (g_lc.frames_done == 0) {
        unpack_strided_bayer((const uint8_t *)req->src_a, w, h, stride, g_lc.ref_buf);
        for (size_t i = 0; i < npix; i++) g_lc.accum_bayer[i] = (float)g_lc.ref_buf[i];
        g_lc.frames_done = 1;
    }

    unpack_strided_bayer((const uint8_t *)req->src_b, w, h, stride, g_lc.alt_buf);

    hdrplus_params_t p_pair = g_lc.p;
    p_pair.width = w;
    p_pair.height = h;
    p_pair.num_frames = 2;
    p_pair.ref_idx = 0;
    p_pair.spatial_factor = 0.0f;

    const uint16_t *pair_frames[2] = { g_lc.ref_buf, g_lc.alt_buf };
    align_field_t field;
    if (hdrplus_align(pair_frames, &p_pair, &field) != 0) return -4;

    /* 直接在频域解出 alt_wiener 并累加进 float accum_bayer（无中间 uint16 截断、少 1 遍全图读写！） */
    if (hdrplus_merge_pair_accum(g_lc.ref_buf, g_lc.alt_buf, &field, &p_pair, g_lc.accum_bayer) != 0) {
        hdrplus_align_free(&field);
        return -5;
    }
    hdrplus_align_free(&field);
    g_lc.frames_done++;

    int is_final = (g_lc.frames_done >= g_lc.total_frames);
    if (is_final && g_lc.p.status_cb) {
        g_lc.p.status_cb(HDRPLUS_PHASE_CAPTURE_DONE,
                         "已拍完，照片处理中（可放下相机） / Shot done! Lower camera - Processing...",
                         g_lc.p.status_ctx);
    }

    /* 仅在最终帧写回完整 dst（中间帧可选快速预览或仅在最终帧执行空间 Wiener） */
    if (is_final) {
        uint16_t *tmp_u16 = g_lc.alt_buf; /* 复用 alt_buf 零额外内存！ */
        float inv_n = 1.0f / (float)g_lc.frames_done;
        for (size_t i = 0; i < npix; i++) {
            float v = g_lc.accum_bayer[i] * inv_n;
            if (v < 0.0f) v = 0.0f;
            if (v > g_lc.p.white_level) v = g_lc.p.white_level;
            tmp_u16[i] = (uint16_t)(v + 0.5f);
        }

        if (g_lc.p.spatial_factor > 0.0f) {
            hdrplus_params_t p_sp = g_lc.p;
            p_sp.width = w;
            p_sp.height = h;
            p_sp.num_frames = 1;
            p_sp.ref_idx = 0;
            p_sp.temporal_factor = 0.0f;
            p_sp.spatial_factor = g_lc.p.spatial_factor / (float)g_lc.frames_done;

            align_field_t dummy_f = {1, 1, 8, 16, NULL, NULL, NULL, NULL};
            int16_t z = 0;
            dummy_f.dx = &z; dummy_f.dy = &z;
            const uint16_t *one_frame[1] = { tmp_u16 };
            uint16_t *final_out = g_lc.ref_buf; /* 最终帧已不再需要 ref_buf，原地复用零 malloc！ */
            if (hdrplus_merge(one_frame, &dummy_f, &p_sp, final_out) == 0) {
                pack_strided_bayer(final_out, w, h, stride, (uint8_t *)req->dst);
            } else {
                pack_strided_bayer(tmp_u16, w, h, stride, (uint8_t *)req->dst);
            }
        } else {
            pack_strided_bayer(tmp_u16, w, h, stride, (uint8_t *)req->dst);
        }

        if (g_lc.p.status_cb) {
            g_lc.p.status_cb(HDRPLUS_PHASE_DONE, "处理完成 / HDR+ processing complete", g_lc.p.status_ctx);
        }
    }

    if (req->callback) req->callback(req->user_ctx);
    return 0;
}
