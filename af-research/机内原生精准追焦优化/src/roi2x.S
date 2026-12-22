// MC8223X V2.7 - Dynamic ROI 2x (Route 2): 2x effective AI resolution with 0 model retrain!
//
// Two cooperating ARM64 seams:
//   1. roi2x_crop @ file 0x75983C (inside 0x759750, sole CE AI resize submitter):
//      Replaces the 4 Q16.16 crop stores [sp+#0xcf0..#0xcfc] (0x75983C..0x759868).
//      When subject AF is ON, score >= 60, subject box is small (bw < ai_w/3 && bh < ai_h/3),
//      and (frame_cnt % 5) != 0, crops a 2x window (src_w/2, src_h/2, even-aligned) centered
//      on the subject in CE hardware, and stores {active=1, roi_x_canvas, roi_y_canvas}
//      in ROI_STATE (16 B at 0x1_1E025000). Otherwise passes full frame (active=0).
//
//   2. roi2x_backproj @ file 0x6FFCDC (inside 0x6FFC50, 0x204 publisher box loop):
//      When ROI_STATE.active == 1, maps each detected box (x, y, w, h) back to full-frame
//      canvas coordinates: full_x = roi_x + (x>>1), full_y = roi_y + (y>>1),
//      full_w = max(1, w>>1), full_h = max(1, h>>1).
//      When active == 0, passes through 100% identically to stock.
//
// ROI_STATE layout (16 B at 0x1_1E025000):
//   +0x00 u32 active       (0 = full frame, 1 = 2x ROI)
//   +0x04 u32 frame_cnt    (incremented per CE resize; full-frame sweep every 5th frame)
//   +0x08 u16 roi_x_canvas (canvas left of 2x ROI window, 0..ai_w/2)
//   +0x0A u16 roi_y_canvas (canvas top  of 2x ROI window, 0..ai_h/2)

.text
.global roi2x_crop
roi2x_crop:
    // Save scratch regs? At 0x75983C..0x759868, w0 is scratch; x21 holds crop_rect ptr.
    // Preserve x1..x28, sp, x30! Use x0, x10..x17 (caller-saved, dead across bl #0x10a4 at 0x759870).
    // Load stock full rect from [x21]: w10=cx, w11=cy, w12=cw, w13=ch
    ldrsh w10, [x21, #0]
    ldrsh w11, [x21, #2]
    ldrh  w12, [x21, #4]
    ldrh  w13, [x21, #6]

    // Load ROI_STATE = 0x1_1E025000
    movz x14, #0x5000
    movk x14, #0x1E02, lsl #16
    movk x14, #0x1, lsl #32
    str  wzr, [x14, #0]             // default active = 0

    // Only activate on stock full-frame requests (crop_x==0 && crop_y==0 && cw>=64 && ch>=64)
    orr  w0, w10, w11
    cbnz w0, rc_commit
    cmp  w12, #64
    b.lo rc_commit
    cmp  w13, #64
    b.lo rc_commit

    // Periodic full-frame sweep: increment frame_cnt; if (cnt % 5) == 0 -> full frame!
    ldr  w15, [x14, #4]
    add  w15, w15, #1
    cmp  w15, #5
    csel w15, wzr, w15, hs
    str  w15, [x14, #4]
    cbz  w15, rc_commit

    // Gate: cam = 0x1_172BC3E0 -> subject AF ON (cam+0x2E74 == 1)
    movz x15, #0xC3E0
    movk x15, #0x172B, lsl #16
    movk x15, #0x1, lsl #32
    movz w0, #0x2E00
    add  x15, x15, x0
    ldr  w0, [x15, #0x74]
    cmp  w0, #1
    b.ne rc_commit

    // Gate: AF score >= 60 (0x1_15C8A049)
    movz x16, #0xA049
    movk x16, #0x15C8, lsl #16
    movk x16, #0x1, lsl #32
    ldrb w0, [x16]
    cmp  w0, #60
    b.lo rc_commit

    // Read ai_w/ai_h (cam+0x2E02/04) and subject box (cx,cy,bw,bh at cam+0x2E2C..32)
    ldrh w16, [x15, #0x02]          // ai_w
    ldrh w17, [x15, #0x04]          // ai_h
    cbz  w16, rc_commit
    cbz  w17, rc_commit
    ldrh w0,  [x15, #0x30]          // bw
    cbz  w0,  rc_commit
    add  w0,  w0, w0, lsl #1        // 3 * bw
    cmp  w0,  w16                   // require 3*bw < ai_w (small/distant subject only!)
    b.hs rc_commit
    ldrh w0,  [x15, #0x32]          // bh
    cbz  w0,  rc_commit
    add  w0,  w0, w0, lsl #1        // 3 * bh
    cmp  w0,  w17                   // require 3*bh < ai_h
    b.hs rc_commit

    // Compute canvas ROI origin: roi_x = clamp(cx - ai_w/4, 0, ai_w/2)
    ldrh w0,  [x15, #0x2C]          // cx
    lsr  w10, w16, #2               // ai_w / 4
    subs w0,  w0, w10
    csel w0,  wzr, w0, lt           // max(0, cx - ai_w/4)
    lsr  w10, w16, #1               // ai_w / 2
    cmp  w0,  w10
    csel w0,  w10, w0, hi           // min(ai_w/2, ...)
    strh w0,  [x14, #8]             // save roi_x_canvas
    // Convert to source pixels: crop_x = (roi_x_canvas * src_w / ai_w) & ~1
    mul  w10, w0, w12
    udiv w10, w10, w16
    and  w10, w10, #0xfffe

    // Compute canvas ROI y: roi_y = clamp(cy - ai_h/4, 0, ai_h/2)
    ldrh w0,  [x15, #0x2E]          // cy
    lsr  w11, w17, #2               // ai_h / 4
    subs w0,  w0, w11
    csel w0,  wzr, w0, lt
    lsr  w11, w17, #1               // ai_h / 2
    cmp  w0,  w11
    csel w0,  w11, w0, hi
    strh w0,  [x14, #0x0A]          // save roi_y_canvas
    mul  w11, w0, w13
    udiv w11, w11, w17
    and  w11, w11, #0xfffe

    // 2x crop size (even-aligned for NV12): crop_w = (src_w>>1)&~1, crop_h = (src_h>>1)&~1
    lsr  w12, w12, #1
    and  w12, w12, #0xfffe
    lsr  w13, w13, #1
    and  w13, w13, #0xfffe

    mov  w0, #1
    str  w0, [x14, #0]              // active = 1

rc_commit:
    lsl  w10, w10, #16
    str  w10, [sp, #0xcf0]
    lsl  w11, w11, #16
    str  w11, [sp, #0xcf4]
    lsl  w12, w12, #16
    str  w12, [sp, #0xcf8]
    lsl  w13, w13, #16
    str  w13, [sp, #0xcfc]
    b    roi_crop_ret               // 0x75986C

.global roi2x_backproj
roi2x_backproj:
    // Seam at 0x6FFCDC..0x6FFD14: x4 = [x0,#0x10]+x2 (16 B det entry), x1 = dst 12 B entry
    // Stock stores: [x1,#2]=x, [x1,#4]=y, [x1,#6]=w, [x1,#8]=h
    // Preserves x0, x1, x2, x3, x5, x19..x22, sp, x30. Uses w4, w6, w7, x8.
    ldrh w6, [x4, #8]               // det x
    ldrh w7, [x4, #10]              // det y
    movz x8, #0x5000
    movk x8, #0x1E02, lsl #16
    movk x8, #0x1, lsl #32
    ldr  w4, [x8, #0]               // active?
    cbz  w4, bp_stock
    // Active 2x ROI: map x, y, w, h back to full-frame canvas!
    ldrh w4, [x8, #8]               // roi_x_canvas
    add  w6, w4, w6, lsr #1         // full_x = roi_x + (x >> 1)
    strh w6, [x1, #2]
    ldrh w4, [x8, #10]              // roi_y_canvas
    add  w7, w4, w7, lsr #1         // full_y = roi_y + (y >> 1)
    strh w7, [x1, #4]
    ldr  x4, [x0, #0x10]
    add  x4, x4, x2
    ldrh w6, [x4, #12]              // det w
    lsr  w6, w6, #1
    cmp  w6, #1
    mov  w7, #1
    csel w6, w7, w6, lo             // max(1, w >> 1)
    strh w6, [x1, #6]
    ldrh w6, [x4, #14]              // det h
    lsr  w6, w6, #1
    cmp  w6, #1
    csel w6, w7, w6, lo             // max(1, h >> 1)
    strh w6, [x1, #8]
    b    roi_bp_ret                 // 0x6FFD14
bp_stock:
    strh w6, [x1, #2]
    strh w7, [x1, #4]
    ldr  x4, [x0, #0x10]
    add  x4, x4, x2
    ldrh w6, [x4, #12]
    strh w6, [x1, #6]
    ldrh w6, [x4, #14]
    strh w6, [x1, #8]
    b    roi_bp_ret                 // 0x6FFD14
