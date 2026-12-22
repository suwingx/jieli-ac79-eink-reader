/*
 * Minimal handoff stub - the control for the "is it our code or the resource
 * shift?" experiment.
 *
 * It does nothing but take over the patched crt0 call and hand control to the
 * stock init with the exact stack pointer and return address crt0 itself would
 * have used. No GPIO setup, no flash access, no reader.
 *
 * Why this shape: 0x401A152-style inits return via "{pc, r4} = [sp++]", i.e.
 * they pop the rets they saved onto the stack, so as long as rets and sp are
 * right when they push, they return straight to crt0 with r0 intact. Nothing
 * has to survive across a call, so no caller-saved register is relied on.
 */
#include <stdint.h>
#include "pages.h"

#define S2(x) #x
#define S(x) S2(x)

__attribute__((section(".text.entry"), naked, noreturn))
void reader_entry(void)
{
    __asm__ volatile(
        "r0 = " S(CRT0_SP) "\n\t"          /* stack pointer crt0 set up   */
        "sp = r0\n\t"
        "r0 = " S(CRT0_RET_ADDR) "\n\t"    /* where crt0 continues        */
        "rets = r0\n\t"
        "r0 = " S(STOCK_INIT_ADDR) "\n\t"  /* the displaced stock init    */
        "goto r0\n\t"                      /* it returns to crt0 by itself */
        "goto -2\n\t"                      /* never reached: noreturn pad  */
    );
}