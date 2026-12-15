; EX_DMAMOD bank2 body (slot $34) for multibank experimental profile (Issue #62, Refs #1011).
; Dispatcher-entry precondition: S >= $0A at the Bank0 dispatcher entry.
; The dispatcher performs 4 stack saves + JSR (6 bytes) before this body runs,
; and this body requires S >= $04 at its own entry (4 pushes: PHP,PHY,PHA,PHA-MPR0);
; hence S >= $0A overall. A direct single-bank body entry would require caller SP >= $06
; before JSR (body entry S >= $04). MPR6 is managed by the trampoline (MPR6=target bank on entry here,
; restored after); MPR7 stays bank0.
; Y is preserved by this body, which the dispatcher relies on only for the
; caller-Y contract (MPR6 itself travels on the stack, not in Y).
; The algorithm is shared with the prepared direct normal-DEV body through
; src/ex_dmamod_body.inc (one source, no divergent copy); only the segment and
; the caller path differ.
; DEV ONLY / PROJECT_SPEC_ONLY / UNVERIFIED. Genuine ABI remains UNKNOWN/HYPOTHESIS.
.setcpu "huc6280"
.segment "CODE"
.export api_slot_34
.include "../ex_dmamod_body.inc"
