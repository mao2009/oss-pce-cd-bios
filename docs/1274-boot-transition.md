# 通常DEV起動: ロゴ後のCD起動遷移 (Issue #1274)

Status: **DEV ONLY / NOT compatible / NOT a BIOS ABI / release_eligible: false**.
Implemented on the normal DEV multibank image; verified on the pinned Geargrafx
core with synthetic media. No `./rom/` access, no reference BIOS, no commercial
media. ABI `UNVERIFIED`, `DEV_CALLABLE 0`, reference JSR gate `BLOCKED`.

## 1. Before / after

| | Before #1274 | After #1274 |
|---|---|---|
| `src/boot.s` | logo call, then `@loop: bra @loop` | logo call, then `jmp boot_cd_continue` (normal DEV only) |
| Normal DEV after logo | permanent stop loop | media check -> `cd_entry` or `dev_media_halt` |
| Other profiles | stop loop | unchanged stop loop (G5 never assembles `boot.s`; the experimental profile keeps it) |

The stop loop was a deliberate "never report successful boot", not a hang of
the logo routine. #1274 keeps that distinction: the logo routine returns
normally; the new continuation decides what happens next.

## 2. Reuse survey (Lane B)

| Unit | What it provides | Reusable? |
|---|---|---|
| `src/cd_media_state.s` | READ(6) LBA 0 media-presence probe, result block, bounded waits | **Yes, unchanged** except internal label names (now `ms_*` so two objects can share bank0) |
| `src/cd_load_exec_probe.s` `cd_entry` | MPR/SP init, error handling, READ(6), RAM copy, payload jump | **Yes**, with `-D BOOT_CD_CONTINUE` suppressing its VECTORS segment |
| `tests/integration/ipl_loader_rom.s` (PUBLIC / G5 loader) | multi-sector IPL, header validation, `IPLSTA`/`IPLJMP`, MPR2..6 mapping | **Not yet**: it needs a host-derived `IPL_SEL` (INDEX 01 LBA). Discovering that LBA from media/TOC is not implemented. |
| `src/dev_boot_internal.s` | the same media gate as a separate diagnostic image | Kept as-is for #501; #1274 does not replace it |
| G5 experimental wiring | `$02`/`$03`/`$33` bodies on top of the PUBLIC loader | Not applicable to the normal DEV boot; unchanged |

Verdict for the issue's A/B/C classification: **B**. Existing units are reused
with a small common link change; no new loader was written.

> **訂正（後続リビジョン）:** 下の「PUBLIC IPL ローダー: Not yet」は当時の評価。
> [#1279](1279-ipl-loader-connection.md) が INDEX 01 の実行時取得と接続を実装した。

## 3. Implemented transition

```
reset (SEI, LDX #$FF)
  -> [logo: TXS, MPR1=$F8, JSR logo_display_call]   ; #1248, unchanged
  -> jmp boot_cd_continue                          ; #1274, normal DEV only
       CLD
       MPR0 = $FF (CD hardware at $1800)
       MPR1 = $F8 (work RAM / stack)
       SP   = $FF
       jsr cd_media_state          ; READ(6) LBA 0, result at $3F40
       cmp #$01
       bne dev_media_halt          ; park, never READ the payload
       jmp cd_entry                ; READ(6) LBA 5 -> $2800 -> $3000 -> jmp
```

`dev_media_halt` is a `BRA self` park, not a success label. The media result
is observable at `MS_RES = $3F40` (state, stage, bytes, SCSI status, message,
last bus). `cd_entry` keeps its own result block at `$2300` and the payload
marker area at `$3F00`.

## 4. Owner rulings

Ruled this round (implementation follows them; no new feature was added):

1. **Logo duration / end condition:** immediate continuation for now; display
   effects are a later task (#1273 is out of scope here).
2. **Boot method:** automatic boot.
3. **No media / invalid media:** safe wait or stop (current `dev_media_halt`).
4. **PUBLIC IPL loader:** connect only after INDEX 01 LBA discovery is
   established (#145/#291).
5. **Production allowlist / stack ABI:** stay UNDECIDED (C-3 contract).

Still requiring Owner approval outside this issue: any formal ROM pin change
and the merge itself.

## 5. Safety contract

- ROM stays 256 KiB; bank0 `BOOT` grows from 15 B to about 1.4 KiB (`$F000-$F576`)
  and still ends below `OVERRIDES_HI` at `$FF7A`; the `$E800-$EFFF` overlay
  stays `$FF`; BOOT, OVERRIDES_HI and VECTORS do not overlap.
- No new bank is claimed; the normal-dev map is unchanged.
- Formal ROM pins: all 18 entries in `spec/rom_pins.json` regenerate to their
  approved values with the pinned cc65 (default-ipl-loader, G5 stub matrix,
  G5 experimental-full). They are unchanged, so no pin approval is requested.
  The normal DEV ROM itself is not one of the 18 pins: its image hash changes
  from `d87aac2a...` to `1db72473...` (candidate only, never self-approved).
- MPR0/MPR1/SP are re-established before the media probe; `cd_entry`
  re-initialises every MPR and SP itself.
- IRQs stay masked (SEI). No NMI/IRQ handler was added; vectors still park.
- `MS_RES = $3F40` does not overlap `$2300` (loader result), `$2800` (staging),
  `$3000` (payload), or `$3F00-$3F12` (marker/mailbox).
- Any media state other than `$01` refuses the payload READ.

## 6. Verification

- `tests/host/test_dev_reset_init_static.py`: boot/continuation prefix and
  media-gate order; park is a self loop.
- `tests/host/test_1248_normal_boot_logo.py`: linked bank0 bytes
  (logo call then `JMP boot_cd_continue`) and bank7 logo link.
- `tests/integration/geargrafx_1274_boot_transition.py` (pinned Geargrafx,
  synthetic CUE only, cold+warm):
  - positive: payload from LBA 5 and from LBA 15; label order
    `logo_display_call -> boot_cd_continue -> cd_media_state -> ms_done ->
    cd_entry -> cd_buffer_ready -> cd_data_done -> payload_entry ->
    payload_done -> cd_payload_return -> cd_halt_ok`; sector byte compare;
    marker; exactly two READ(6) transfers (LBA 0, then the payload LBA).
  - media identification: the LBA 0 fixture magic (`OSSPCE-CD-TEST-V1`) is the
    first gate, then the LBA 5 `PCEX` header (magic, length, entry range,
    8-bit checksum) is the second gate before any jump to `$3000`. LBA 5 is a
    diagnostic location, not an assumption about a commercial IPL position.
  - negative: unrecognised disc, one-byte-off media magic, no media, media
    READ aborted (`$84` data timeout), payload READ aborted after 52 bytes
    (`DATA_TIMEOUT`, no jump), two-sector request refused, bad `PCEX` magic,
    bad length, bad entry offset, bad checksum, tampered transfer.
  - judge mutations: dropping the logo hit, the media READ, a RAM byte, the
    media state, the marker, a wrong payload PC, or a budget stop is rejected.
- CI: the test is a step of the required `core-harness` job. The required
  `guard-core-harness` context runs with `if: always()` and checks
  `needs.core-harness.result = "success"`, so a failure, cancellation or
  unexpected skip of the harness cannot leave the Required context green
  (`tests/host/test_1274_required_propagation.py` rejects the previous
  standalone-job shape).
- Existing regressions re-run: full host suite, #501 dev-boot-internal
  real-core, #682 256 KiB IPL-loader real-core (63 cases), #1248 logo
  real-core.

No real hardware, no second emulator, no commercial media, and no System Card
compatibility was tested.

## 7. Follow-up long-run observation

A later five-minute observation of the normal DEV image (no media, synthetic
media, and locally supplied commercial discs) is recorded in
[Media gate and title-screen reach](1274-normal-dev-boot-media-gate-observation.md).
It finds the LBA 0 synthetic-magic check as the first stop for commercial
media; no title screen is reached.
