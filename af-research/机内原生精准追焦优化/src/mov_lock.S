// MC8223X V2.7 - MovLock: Fix moving-narrow-subject false score drop at 0x395538.
//
// Seam: file 0x395538 (entered ONLY when stock's 3-frame-old hist[3] fell
// outside the CURRENT frame's subject box [sp+#0xf2..#0xf8]).
// Displaced instruction: adrp x0, #0x395000 (equivalent to ldr x0, [sp, #0x90]).
//
// Fix:
//   If hist[0] (current point) IS inside the current stock subject box
//   [sp+#0xf2..#0xf8] AND on X or Y the subject moved monotonically (no
//   reversal) across hist[3] -> hist[2] -> hist[1] -> hist[0] with hist[0] != hist[2]
//   (handles both smooth motion and 2-frame quantized cell steps, while
//   rejecting stationary stale-OOB points and random oscillations),
//   branch to stock's in-box reset (0x3956c0). Otherwise fall back to stock
//   penalty (0x39553c).
//
// Properties:
//   * 0 memory writes, 0 stack, 0 static state, 0 callee-saved clobber,
//     all internal branches strictly forward.

.macro check_mono ptr, p0, next_lbl
    ldrh w6, [\ptr, #2]             // p1
    ldrh w7, [\ptr, #4]             // p2
    ldrh w8, [\ptr, #6]             // p3
    cbz w6, \next_lbl
    cbz w7, \next_lbl
    cbz w8, \next_lbl
    cmp \p0, w7                     // must have moved within last 2 frames (p0 != p2)
    b.eq \next_lbl
    b.lo 1f
    // Increasing: p0 >= p1 >= p2 >= p3
    cmp \p0, w6
    b.lo \next_lbl
    cmp w6, w7
    b.lo \next_lbl
    cmp w7, w8
    b.hs ml_keep
    b \next_lbl
1:  // Decreasing: p0 <= p1 <= p2 <= p3
    cmp \p0, w6
    b.hi \next_lbl
    cmp w6, w7
    b.hi \next_lbl
    cmp w7, w8
    b.ls ml_keep
.endm

.text
.global mov_lock
mov_lock:
    ldr x0, [sp, #0x90]             // page 0x395000
    ldr x1, [x0, #0x908]            // hist_x
    ldr x3, [x22, #0x920]           // hist_y
    ldrh w4, [x1]                   // x0 = current x
    ldrh w5, [x3]                   // y0 = current y
    // Check current point (x0, y0) is inside current stock box [sp+#0xf2..#0xf8]
    ldrh w6, [sp, #0xf2]            // box_l
    cmp w4, w6
    b.lo ml_penalize
    ldrh w6, [sp, #0xf4]            // box_r
    cmp w4, w6
    b.hi ml_penalize
    ldrh w6, [sp, #0xf6]            // box_t
    cmp w5, w6
    b.lo ml_penalize
    ldrh w6, [sp, #0xf8]            // box_b
    cmp w5, w6
    b.hi ml_penalize
    // Check monotonic non-reversing motion on X, then Y
    check_mono x1, w4, ml_chk_y
ml_chk_y:
    check_mono x3, w5, ml_penalize
ml_penalize:
    ldrh w2, [sp, #0xf2]            // restore w2 = box_l
    ldr x0, [sp, #0x90]             // restore x0 = page 0x395000
    b stock_penalize_ret            // 0x39553c
ml_keep:
    b stock_inbox_ret               // 0x3956c0
