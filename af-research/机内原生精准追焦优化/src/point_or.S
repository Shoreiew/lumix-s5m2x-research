// MC8223X V2.7 - N1-OR: Output-isolated reversal-gated 1:2:1 FIR smoothing.
//
// Seam: file 0x395350 (with OUT_STORES at 0x39538C/0x395394 sourcing w16/w17).
// Displaced instruction: ldr x0, [sp, #0x90].
//
// Properties:
//   * w1/w2 are never modified -> stock 6-slot history, counts, weights, and
//     final scores are 100% identical to stock (0 delay-clear regressions).
//   * Only activates when all 3 points [x, prev, older] span <= 6 AF units on
//     both axes AND the axis reverses direction: (x - prev) * (prev - older) < 0.
//   * 1:2:1 FIR is a convex combination -> guaranteed inside [min, max] of the
//     stock 3-point history (no 968 B box-mapping code needed), clamped to +-2.
//   * 0 memory writes, 0 stack, 0 static state, all branches strictly forward.
//
// Preserved: x0, w1, w2, w10, x19..x28, sp, x30.
// Outputs: w16 (out_x), w17 (out_y). Scratch: w3..w9, w11..w15.

.macro span_check a, b, c, lo, hi, tmp
    cmp \a, \b
    csel \lo, \a, \b, lo
    csel \hi, \a, \b, hi
    cmp \c, \lo
    csel \lo, \c, \lo, lo
    cmp \c, \hi
    csel \hi, \c, \hi, hi
    sub \tmp, \hi, \lo
    cmp \tmp, #6
    b.hi done
.endm

.macro fir_axis cur, prev, older, out, t1, t2, t3, skip
    sub \t1, \cur, \prev
    sub \t2, \prev, \older
    mul \t3, \t1, \t2
    cmp \t3, #0
    b.ge \skip
    add \t3, \cur, \older
    add \t3, \t3, \prev, lsl #1
    add \t3, \t3, #2
    lsr \t3, \t3, #2
    sub \t1, \cur, #2
    cmp \t3, \t1
    csel \t3, \t1, \t3, lt
    add \t2, \cur, #2
    cmp \t3, \t2
    csel \t3, \t2, \t3, gt
    mov \out, \t3
\skip:
.endm

.text
.global n1or
n1or:
    ldr x0, [sp, #0x90]             // displaced instruction
    mov w16, w1                     // default out_x = stock x
    mov w17, w2                     // default out_y = stock y
    ldr x8, [x24, #0x870]           // cam
    ldrb w9, [x8, #0xaa0]
    cmp w9, #8                      // recording state only
    b.ne done
    ldr w9, [x8, #0x2e74]
    cmp w9, #1                      // subject AF gate
    b.ne done
    ldr w9, [x8, #0x2e28]
    cmp w9, #2                      // submodes 0..2 only
    b.hi done
    ldr w9, [sp, #0xa0]
    sub w9, w9, #1
    cmp w9, #99                     // valid score 1..100
    b.hi done
    // Load previous 2 stock points (hist[0]=prev, hist[1]=older)
    ldr x11, [x0, #0x908]           // hist_x
    ldr x12, [x0, #0x920]           // hist_y
    ldrh w3, [x11]                  // prev_x
    ldrh w5, [x11, #2]              // older_x
    cbz w3, done
    cbz w5, done
    ldrh w4, [x12]                  // prev_y
    ldrh w6, [x12, #2]              // older_y
    cbz w4, done
    cbz w6, done
    // Joint range gate: both axes must span <= 6 AF units across 3 points
    span_check w1, w3, w5, w7, w8, w9
    span_check w2, w4, w6, w7, w8, w9
    // Per-axis reversal-gated 1:2:1 FIR, clamped to +-2
    fir_axis w1, w3, w5, w16, w7, w8, w9, skip_x
    fir_axis w2, w4, w6, w17, w7, w8, w9, skip_y
done:
    b stock_commit
