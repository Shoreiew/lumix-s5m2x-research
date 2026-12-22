// MC8223X V2.7 - TailZero: Eliminate stale ghost boxes in 0x6FFC50 (0x204 publisher).
//
// Seam: file 0x6FFD2C (right after 0x6FFC50's copy loop finishes copying w5 boxes,
//       right before memcpy(0x204) publishes the block to cam_kao).
// Displaced instruction: adrp x0, #0x6ff000.
//
// Problem in stock firmware:
//   0x6FFC50 copies only w5 (0..40) 12-byte detection records into static buffer
//   buf+0x0C..buf+0x0C+w5*12, and NEVER clears slots w5..39. When detection count
//   drops (e.g. 5 -> 1), 4 ghost boxes from previous frames remain in the 0x204
//   published block!
//
// Fix:
//   Zero slots [w5 .. 39] (12 bytes each: stp wzr,wzr + str wzr) in buf+0x0C..0x1EC
//   before memcpy(0x204) runs.
//
// Register state at 0x6FFD2C:
//   x19 = page 0x6ff000; [x19, #0xda8] = static publish buf
//   w5  = count (0..40; clamped to 40 for safety)
//   x0, x1, w2, w3, x4 = scratch (all overwritten in 0x6FFD2C..0x6FFD44)
//   Preserves x19..x22, sp, x30.

.text
.global tail_zero
tail_zero:
    ldr  x4, [x19, #0xda8]          // static publish buffer
    cmp  w5, #40
    b.hs tz_done                    // if count >= 40, nothing to clear
    mov  w2, #12
    umull x3, w5, w2                // offset = count * 12
    add  x4, x4, #12                // buf + 0x0C (slot 0)
    add  x4, x4, x3                 // buf + 0x0C + count * 12
    mov  w3, w5
tz_loop:
    stp  wzr, wzr, [x4]             // clear 8 bytes
    str  wzr, [x4, #8]              // clear 4 bytes (12 B total)
    add  x4, x4, #12
    add  w3, w3, #1
    cmp  w3, #40
    b.lo tz_loop
tz_done:
    adrp x0, tz_ret_page            // displaced: adrp x0, #0x6ff000
    b    tz_ret                     // 0x6FFD30
