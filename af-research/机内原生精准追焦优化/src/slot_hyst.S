// MC8223X V2.7 - Direct Slot Hysteresis on 0x321090 (Consumer #1).
//
// Seam: file 0x3211d4 (right after mode-0 slot decision, before strb w6,[x0,#0x8e]).
// Displaced instruction: ldr x0, [x15, #0x6c8].
//
// Properties:
//   * Early-exits in 2 instructions whenever w6 == w16 (no switch, low score,
//     or desc+0x106 == 0).
//   * When a switch is about to happen (w6 != w16), w4 is guaranteed to hold
//     out_x, w16 holds prior slot, and [x11, #0x6d8] holds the slot table base.
//   * Keeps prior slot w16 if out_x is still within +-HYST AF units of w16's
//     valid horizontal interval.
//   * 0 memory writes, 0 stack, 0 static state, 0 callee-saved clobber,
//     all branches strictly forward.

#ifndef HYST
#define HYST 8
#endif

.text
.global slot_hyst
slot_hyst:
    cmp w6, w16
    b.eq h_done
    ldr x0, [x11, #0x6d8]           // slot table base
    ldrh w8, [x0, #0xad8]           // slot 2 L
    ldrh w7, [x0, #0xada]           // slot 2 R
    add w8, w8, w7                  // s2 = L+R
    ldrh w2, [x0, #0x1270]          // slot 4 L
    ldrh w5, [x0, #0x1272]          // slot 4 R
    add w2, w2, w5                  // s4 = L+R
    ldrh w3, [x0, #0x340]           // slot 0 L
    ldrh w9, [x0, #0x342]           // slot 0 R
    add w3, w3, w9                  // s0 = L+R
    ldrh w1, [x0, #0x163c]          // slot 5 L
    ldrh w7, [x0, #0x163e]          // slot 5 R
    add w1, w1, w7                  // s5 = L+R
    // Stock 4 midpoints:
    add w5, w8, w2
    lsr w5, w5, #2                  // b0 = (s2 + s4) >> 2
    add w7, w2, w3
    lsr w7, w7, #2                  // b1 = (s4 + s0) >> 2
    add w9, w3, w1
    lsr w9, w9, #2                  // b2 = (s0 + s5) >> 2
    add w10, w1, w8
    lsr w10, w10, #2                // b3 = (s5 + s2) >> 2
    // Check prior slot w16:
    cmp w16, #2
    b.ne chk_4
    add w0, w5, #HYST
    cmp w4, w0
    b.ge h_done
    mov w6, #2
    b h_done
chk_4:
    cmp w16, #4
    b.ne chk_0
    sub w0, w5, #HYST
    cmp w4, w0
    b.lt h_done
    add w0, w7, #HYST
    cmp w4, w0
    b.ge h_done
    mov w6, #4
    b h_done
chk_0:
    cmp w16, #0
    b.ne chk_3
    sub w0, w7, #HYST
    cmp w4, w0
    b.lt h_done
    add w0, w9, #HYST
    cmp w4, w0
    b.ge h_done
    mov w6, #0
    b h_done
chk_3:
    cmp w16, #3
    b.ne chk_5
    sub w0, w9, #HYST
    cmp w4, w0
    b.lt h_done
    sub w0, w10, #HYST
    cmp w4, w0
    b.lt h_done
    mov w6, #3
    b h_done
chk_5:
    cmp w16, #5
    b.ne h_done
    sub w0, w9, #HYST
    cmp w4, w0
    b.lt h_done
    add w0, w10, #HYST
    cmp w4, w0
    b.ge h_done
    mov w6, #5
h_done:
    ldr x0, [x15, #0x6c8]           // displaced instruction
    b hyst_ret
