# Issue 300: synthetic negative-call recovery diagnostic

The existing four-call diagnostic resets the bus on entry to every transfer.
Its successful call C therefore cannot distinguish recovery by the preceding
failed call B from C's own entry reset. `tests/integration/geargrafx_ad_trans_recovery.py`
isolates that question with temporary, project-owned guest variants; the
production routine and its interface are unchanged.

Both variants skip the entry reset only for call C. The control retains B's
recovery pulse; the negative variant suppresses that pulse. Both retain the
bounded waits, DMA disarm and other reset operations. The control must pass the
existing full result and ADPCM RAM judge, including its observation forgeries.
The negative variant must report B's unsuccessful recovery, C's bus-not-free
error, and only A's synthetic sector in ADPCM RAM. The transformations refuse
to run if their source anchors are missing or ambiguous.

On main base `e82da57b41670ce98cfb742bd96a35bcc46c6e44`, with the diagnostic
in this change, `python3 tests/integration/geargrafx_ad_trans_recovery.py`
exited 0: control reached the expected halt after 7,750,506 instructions;
the no-recovery-pulse variant reached it after 24,474,953 instructions with
the expected negative results. Geargrafx revision
`b49ae82a012eade566d72e9d61c9d95a5caa4da3` and the existing probe's fixed
random seed were used. The ordinary unmodified four-call diagnostic also
exited 0 and rejected its 12 observation forgeries.

This is a device-layer observation of one negative case on one emulator seed,
using a generated synthetic disc. It does not establish other timeout paths,
timing across seeds, physical hardware behavior, a callable System Card API,
reference ABI, original disc boot, or commercial compatibility. The variants
are test instruments, not proposed caller contracts; `release_eligible=false`
and the existing API gates remain unchanged.
