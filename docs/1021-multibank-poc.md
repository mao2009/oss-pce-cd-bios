# Issue #1021 Wave2 multibank PoC (slot $3F MA_MUL8U)

Experimental profile only. Bank0 common dispatcher (MPR7 fixed, MPR6 temporary) + Bank1 body.
Default DEV ROM unchanged. release_eligible=false. API entry $E0BD unchanged.

## Stack precondition

Dispatcher entry requires `S >= $08`: the slot body needs `S >= $05` and the
dispatcher adds 3 bytes (`php` + `jsr $C000` return). Entries with `S = $05..$07`
wrap the stack page and are unsupported. `S = $05` at entry is rejected/unsafe.

## $20FE preservation

The dispatcher saves/restores MPR6 in `Y` (bank1 body preserves `Y`); it never
writes `$20FE`, so the CD-read input cell (`IN_DL`/`IN_BASE_HI`/`CBLK_LO`)
is unchanged across the call.
