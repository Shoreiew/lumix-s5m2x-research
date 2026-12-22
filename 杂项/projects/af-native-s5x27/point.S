// MC8223X V2.7. Entry after the original 13x5 cell -> AF point conversion.
// w1,w2 are the new center. The stock code owns all stores and the final score.
// No calls, stack allocation, static state, SIMD, or writes to shared objects.
.text
.global n1
n1:
    ldr x0, [sp, #0x90]             // displaced instruction
#ifdef OUTPUT_ONLY
    // Keep w1/w2 intact for stock history. No calls until both out stores.
    mov w16, w1
    mov w17, w2
#endif
    ldr x8, [x24, #0x870]
    ldrb w9, [x8, #0xaa0]
    cmp w9, #8                       // restrict to recording state
    b.ne done
    ldr w9, [x8, #0x2e74]
    cmp w9, #1
    b.ne done
    ldr w9, [x8, #0x2e28]
    cmp w9, #2                       // exclude 3 and unknown modes
    b.hi done
    add x8, x8, #2, lsl #12
    ldrh w9, [x8, #0xe30]
    cbz w9, done
    ldrh w9, [x8, #0xe32]
    cbz w9, done
    ldr w9, [sp, #0xa0]
    sub w9, w9, #1
    cmp w9, #99                      // invalid score or initialization
    b.hi done
    ldr x10, [x0, #0x918]
    ldrb w11, [x10]
    cmp w11, #12
    b.hi done
    ldr x10, [x0, #0x910]
    ldrb w11, [x10]
    cmp w11, #4
    b.hi done
    ldr x10, [x0, #0x908]
    ldr x11, [x0, #0x920]
    ldrh w3, [x10]
    ldrh w4, [x11]
    cbz w3, done
    cbz w4, done
    ldrh w5, [x10, #2]
    ldrh w6, [x11, #2]
    cbz w5, done
    cbz w6, done
    // Only smooth if the prior point is still in the selected cell.
    // No unbounded hold and no interpolation across large target changes.
    ldrh w10, [sp, #0xd8]
    cmp w3, w10
    b.lo done
    ldrh w10, [sp, #0xda]
    cmp w3, w10
    b.hi done
    ldrh w10, [sp, #0xdc]
    cmp w4, w10
    b.lo done
    ldrh w10, [sp, #0xde]
    cmp w4, w10
    b.hi done
    cmp w20, #4
    b.lo done
    cmp w21, #4
    b.lo done
    sub w7, w1, w3
    sub w8, w2, w4
    sub w5, w3, w5
    sub w6, w4, w6
    // Positive projected displacement means continued motion. Use 3/4
    // of the residual there, 1/4 on reversals or weak scores.
    mul w10, w5, w7
    madd w10, w6, w8, w10
    cmp w10, #0
    mov w11, #3
    mov w12, #1
    csel w11, w11, w12, gt
    cmp w9, #9                       // weak score never increases the step
    mov w12, #1
    csel w11, w12, w11, lo
    // Round the magnitude symmetrically. Progress at least one AF unit
// when a nonzero residual would otherwise stall indefinitely.
.macro axis out,prev,delta
    mov w13, \delta
    cbz w13, 5f
    cmp w13, #0
    b.ge 2f
    neg w13, w13
2:  mul w13, w13, w11
    add w13, w13, #2
    lsr w13, w13, #2
    cbnz w13, 3f
    mov w13, #1
3:  cmp \delta, #0
    b.ge 4f
    neg w13, w13
4:  add \out, \prev, w13
    b 6f
5:  mov \out, \prev
6:
.endm
#ifdef OUTPUT_ONLY
    axis w16,w3,w7
    axis w17,w4,w8
#else
    axis w1,w3,w7
    axis w2,w4,w8
#endif
done:
    b stock_commit
