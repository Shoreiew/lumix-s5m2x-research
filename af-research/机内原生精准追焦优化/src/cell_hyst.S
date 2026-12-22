// MC8223X V2.7 - CellHyst: Centroid rounding hysteresis in 0x391E30 (13x5 selector).
//
// Seam: file 0x393bb8 (right after 0x391E30 computes the 1/100th-cell centroid:
//       w0 = col * 100, w5 = row * 100; prev_col = [sp, #0xa8], prev_row = w28).
//
// Problem in stock firmware:
//   Stock rounds w0/100 and w5/100 at exact 0.50 (remainder == 50). When a
//   subject centroid jitters by +-0.02 cells around 6.50 (6.48 <-> 6.52),
//   stock flips col 6 <-> 7 every frame, whipping the AF point by +-96 AF units
//   (or +-120 AF units vertically)!
//
// Fix:
//   Apply a symmetric +-DEADBAND (default 15 = +-0.15 cell) hysteresis around
//   the half-cell boundary using stock's own prev_col ([sp,#0xa8]) and
//   prev_row (w28):
//     * If |centroid - prev * 100| <= 50 + DEADBAND (65), keep prev cell!
//     * Otherwise round normally: (centroid + 50) / 100.
//   Stores col -> [0x393cf0], row -> [0x393cf8], and returns to 0x393c10.
//
// Properties:
//   * Writes ONLY the exact same two output bytes (col, row) as stock 0x393be0/0x393c0c.
//   * 0 extra memory writes, 0 stack, 0 static state, 0 callee-saved clobber,
//     all internal branches strictly forward.

#ifndef DEADBAND
#define DEADBAND 15
#endif

.text
.global cell_hyst
cell_hyst:
    mov w1, #100
    // ---- Column (w0 = col * 100, prev_col = [sp, #0xa8]) ----
    ldr w3, [sp, #0xa8]             // prev_col (0..12)
    mul w4, w3, w1                  // prev_col * 100
    sub w4, w0, w4                  // diff = w0 - prev_col*100
    cmp w4, #0
    b.ge 1f
    neg w4, w4                      // |diff|
1:  cmp w4, #(50 + DEADBAND)
    b.le 2f
    add w3, w0, #50
    udiv w3, w3, w1                 // normal round (w0 + 50) / 100
2:  adrp x4, stock_col_page         // page 0x393000
    ldr x4, [x4, #0xcf0]
    strb w3, [x4]                   // store col
    // ---- Row (w5 = row * 100, prev_row = w28) ----
    mov w3, w28                     // prev_row (0..4)
    mul w4, w3, w1                  // prev_row * 100
    sub w4, w5, w4                  // diff = w5 - prev_row*100
    cmp w4, #0
    b.ge 3f
    neg w4, w4                      // |diff|
3:  cmp w4, #(50 + DEADBAND)
    b.le 4f
    add w3, w5, #50
    udiv w3, w3, w1                 // normal round (w5 + 50) / 100
4:  adrp x1, stock_col_page         // page 0x393000 (x1 preserved for 0x393c1c!)
    ldr x6, [x1, #0xcf8]
    strb w3, [x6]                   // store row
    b cell_hyst_ret                 // 0x393c10
