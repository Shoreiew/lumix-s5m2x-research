.global _start
_start:
    mov x9, sp
    ldr x0, [x9]
    add x1, x9, #8
    bl main
    mov x8, #93
    svc #0
