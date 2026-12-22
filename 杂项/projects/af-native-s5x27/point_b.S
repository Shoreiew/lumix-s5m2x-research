// MC8223X V2.7 - N1-B: point smoothing with an inline subject-box clamp.
//
// Seam: file 0x395350 (stock "centre computed, history not yet written").
// Displaced instruction: ldr x0,[sp,#0x90].
//
// Runs before the stock history/out commit, so the clamped value reaches both
// the 6-slot history and the two out halfwords through the stock stores: the
// module writes no memory.
//
// The subject box is not on the stack at this seam, so it is recomputed with the
// same integer mapping the stock uses at 0x391770, including:
//   * the geometry byte 0x115C20988+0x64: bit7 scales Kx by 4/3, the low 7 bits
//     give Ky = 36*frame_h/f (f == 0 passes through),
//   * the 0x357DF0 display-mode offsets on cam+0xD58 bits 8..11,
//   * the submode-2 rectangle shrink (cy -= h/10, w/h scaled by eep[A12E8..A12EE]).
// All three are validated against the stock box: 88/88 cases.
//
// Preserved: x0 (literal page), x19 (out y), x20, x21, x22, x23, x24, x27,
// x28, w10, sp, x30. Scratch: w3..w9, w11..w17, x3, x16, x17.

// One axis: 3/4 of the residual when the motion continues, else 1/4.
.macro axis cand,prev,out,tmp
    sub w3, \cand, \prev
    cbz w3, 8f
    mov \tmp, w3
    cmp \tmp, #0
    b.ge 1f
    neg \tmp, \tmp
1:  mul \tmp, \tmp, w15
    add \tmp, \tmp, #2
    lsr \tmp, \tmp, #2
    cbnz \tmp, 2f
    mov \tmp, #1
2:  cmp w3, #0
    b.ge 3f
    neg \tmp, \tmp
3:  add \out, \prev, \tmp
    b 4f
8:  mov \out, \prev
4:
.endm

.macro clamp reg,lo,hi
    cmp \reg, \lo
    csel \reg, \lo, \reg, lo
    cmp \reg, \hi
    csel \reg, \hi, \reg, hi
.endm

.text
.global n1b
n1b:
    ldr x0, [sp, #0x90]             // displaced instruction
    ldr x3, [x24, #0x870]           // cam
    ldrb w15, [x3, #0xaa0]
    cmp w15, #8                     // recording state only
    b.ne b_done
    ldr w15, [x3, #0x2e74]
    cmp w15, #1                     // subject AF gate
    b.ne b_done
    ldr w15, [x3, #0x2e28]
    cmp w15, #2                     // submodes 0..2 only
    b.hi b_done
    ldr w15, [sp, #0xa0]
    sub w15, w15, #1
    cmp w15, #99                    // valid score 1..100
    b.hi b_done
    // ---- geometry byte: Kx, Ky ----
    ldr x16, [x24, #0x880]          // AF geometry descriptor
    ldrb w15, [x16, #0x64]          // bit7 = Kx*4/3, low7 = f
    and w17, w15, #0x7f
    cbz w17, b_done                 // f == 0 would divide by zero upstream
    ldrh w16, [sp, #0xa4]           // frame left
    ldrh w3, [sp, #0xa8]            // frame right
    sub w16, w3, w16                // frame width
    tst w15, #0x80
    b.eq 1f
    ubfiz w3, w16, #2, #0xe         // (4*frame_w) & 0x3FFF
    mov w15, #0xaaab
    movk w15, #0xaaaa, lsl #16
    umull x3, w3, w15
    lsr x3, x3, #0x21               // Kx = 4*frame_w/3
    b 2f
1:  mov w3, w16                     // Kx = frame width
2:  ldrh w16, [sp, #0xac]           // frame top
    ldr w15, [sp, #0xb0]            // frame bottom
    and w15, w15, #0xffff
    sub w16, w15, w16               // frame height
    mov w15, #0x24
    mul w15, w16, w15               // 36 * frame height
    udiv w5, w15, w17               // Ky = 36*frame_h/f
    mov w4, w3                      // Kx
    cbz w4, b_done
    cbz w5, b_done
    // ---- canvas box, with the submode-2 shrink ----
    ldr x3, [x24, #0x870]           // cam again (x3 was reused for Kx)
    add x16, x3, #0x2000
    ldrh w11, [x16, #0xe2c]         // canvas centre x
    ldrh w12, [x16, #0xe2e]         // canvas centre y
    ldrh w13, [x16, #0xe30]         // canvas box width
    ldrh w14, [x16, #0xe32]         // canvas box height
    ldr w15, [x3, #0x2e28]
    cmp w15, #2
    b.ne 3f
    mov w15, #0xcccd
    movk w15, #0xcccc, lsl #16
    umull x17, w14, w15
    lsr x17, x17, #0x23             // h/10
    sub w12, w12, w17
    and w12, w12, #0xffff
    ldr x16, [x24, #0x928]          // eep base
    add x16, x16, #0xa, lsl #12     // + 0xA000
    ldrh w17, [x16, #0x12e8]
    mul w17, w17, w13
    ldrh w15, [x16, #0x12ea]
    udiv w17, w17, w15
    and w13, w17, #0xffff
    ldrh w17, [x16, #0x12ec]
    mul w17, w17, w14
    ldrh w15, [x16, #0x12ee]
    udiv w17, w17, w15
    and w14, w17, #0xffff
3:
    // ---- 0x357DF0 display-mode offsets on cam+0xD58 ----
    add x16, x3, #0xd00
    ldrh w15, [x16, #0x58]
    and w15, w15, #0xf00
    cbz w15, 9f
    mov w16, wzr                    // dy
    mov w17, wzr                    // dx
    cmp w15, #0x200
    b.ne 4f
    mov w16, #0x0d
    b 8f
4:  cmp w15, #0x300
    b.ne 5f
    mov w16, #0x1e
    b 8f
5:  cmp w15, #0x400
    b.ne 6f
    mov w17, #0x28
    b 8f
6:  cmp w15, #0x600
    b.ne 7f
    mov w16, #0x24
    b 8f
7:  cmp w15, #0x900
    b.ne 10f
    mov w16, #0x3d
    b 8f
10: cmp w15, #0xa00
    b.ne 9f
    mov w16, #0x28
8:  add w12, w12, w16
    add w11, w11, w17
    and w11, w11, #0xffff
    and w12, w12, #0xffff
9:
    // ---- subject box, x axis ----
    sub w11, w11, #0xa0
    mul w11, w11, w4                // v = (cx-160)*Kx
    add w15, w11, #0xa0
    sub w16, w11, #0xa0
    cmp w11, #0
    csel w11, w15, w16, ge          // v +- 160
    mov w15, #0x6667
    movk w15, #0x6666, lsl #16
    smull x17, w11, w15
    asr x17, x17, #0x27
    sub w11, w17, w11, asr #31      // off_x
    mul w13, w4, w13
    add w13, w13, #0x13f
    mov w15, #0xcccd
    movk w15, #0xcccc, lsl #16
    umull x16, w13, w15
    lsr x16, x16, #0x28             // W
    ldrh w15, [sp, #0xa4]
    ldrh w17, [sp, #0xa8]
    add w15, w15, w17
    add w15, w15, #1
    lsr w15, w15, #1                // frame centre x
    add w11, w11, w15
    add w15, w16, #1
    lsr w15, w15, #1
    sub w11, w11, w15
    cmp w11, #0
    csel w11, w11, wzr, ge
    mov w6, w11                     // box left
    add w11, w11, w16
    cmp w16, #1
    csel w11, w11, w6, gt
    mov w7, w11                     // box right
    // ---- subject box, y axis ----
    sub w12, w12, #0x78
    mul w12, w12, w5                // v = (cy-120)*Ky
    add w15, w12, #0x78
    sub w16, w12, #0x78
    cmp w12, #0
    csel w12, w15, w16, ge
    mov w15, #0x8889
    movk w15, #0x8888, lsl #16
    smull x17, w12, w15
    lsr x17, x17, #0x20
    add w16, w12, w17
    asr w16, w16, #7
    sub w12, w16, w12, asr #31      // off_y
    mul w14, w5, w14
    add w14, w14, #0xef
    mov w15, #0x8889
    movk w15, #0x8888, lsl #16
    umull x16, w14, w15
    lsr x16, x16, #0x27             // H
    ldrh w15, [sp, #0xac]
    ldrh w17, [sp, #0xb0]
    add w15, w15, w17
    add w15, w15, #1
    lsr w15, w15, #1                // frame centre y
    add w12, w12, w15
    add w15, w16, #1
    lsr w15, w15, #1
    sub w12, w12, w15
    cmp w12, #0
    csel w12, w12, wzr, ge
    mov w8, w12                     // box top
    add w12, w12, w16
    cmp w16, #1
    csel w12, w12, w8, gt
    mov w9, w12                     // box bottom
    // ---- history ----
    ldr x16, [x0, #0x908]
    ldrh w11, [x16]                 // previous x
    ldrh w13, [x16, #2]             // previous2 x
    ldr x16, [x0, #0x920]
    ldrh w12, [x16]                 // previous y
    ldrh w14, [x16, #2]             // previous2 y
    cbz w11, b_done
    cbz w12, b_done
    cmp w11, w6                     // smooth only from inside the box
    b.lo b_done
    cmp w11, w7
    b.hi b_done
    cmp w12, w8
    b.lo b_done
    cmp w12, w9
    b.hi b_done
    // ---- motion sign ----
    sub w3, w11, w13
    sub w16, w1, w11
    mul w3, w3, w16
    sub w16, w12, w14
    sub w17, w2, w12
    madd w3, w16, w17, w3
    mov w15, #3
    mov w16, #1
    cmp w3, #0
    csel w15, w15, w16, gt          // continued motion: 3/4 of the residual
    ldr w3, [sp, #0xa0]
    sub w3, w3, #1                  // same weak-score rule as N1: score < 10
    cmp w3, #9
    csel w15, w16, w15, lo
    axis w1, w11, w1, w16
    clamp w1, w6, w7
    axis w2, w12, w2, w16
    clamp w2, w8, w9
b_done:
    b b_ret
