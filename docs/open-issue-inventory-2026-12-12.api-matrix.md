# API matrix at 48e55cbc (historical snapshot): 81 main slots + 9 PSG subfunctions

DEV implementation is the project's own contract body, not genuine System Card ABI. Genuine ABI VERIFIED 0/81, Owner-approved DEV_CALLABLE 0, reference JSR permitted 0/81.

| Slot | API | DEV impl | Issue | Class | Blocker |
|---|---|---|---|---|---|
| $00 | CD_BOOT | stub | #9 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $01 | CD_RESET | stub | #10 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $02 | CD_BASE | stub | #11 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $03 | CD_READ | stub | #12 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $04 | CD_SEEK | stub | #13 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $05 | CD_EXEC | stub | #14 | IN_PROGRESS | - |
| $06 | CD_PLAY | stub | #15 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $07 | CD_SEARCH | stub | #16 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $08 | CD_PAUSE | stub | #17 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $09 | CD_STAT | stub | #18 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $0A | CD_SUBQ | stub | #19 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $0B | CD_DINFO | stub | #20 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $0C | CD_CONTNTS | stub | #21 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $0D | CD_SUBRQ / CD_SUBRD | stub | #22 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $0E | CD_PCMRD | stub | #23 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $0F | CD_FADE | stub | #24 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $10 | AD_RESET | stub | #25 | FOLLOW_UP | - |
| $11 | AD_TRANS | stub | #26 | FOLLOW_UP | - |
| $12 | AD_READ | stub | #28 | NEEDS_RESEARCH | - |
| $13 | AD_WRITE | stub | #29 | NEEDS_RESEARCH | - |
| $14 | AD_PLAY | stub | #30 | NEEDS_RESEARCH | - |
| $15 | AD_CPLAY | stub | #31 | NEEDS_RESEARCH | - |
| $16 | AD_STOP | stub | #32 | NEEDS_RESEARCH | - |
| $17 | AD_STAT | stub | #33 | NEEDS_RESEARCH | - |
| $18 | BM_FORMAT | stub | #34 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $19 | BM_FREE | stub | #35 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $1A | BM_READ | stub | #36 | NEEDS_RESEARCH | - |
| $1B | BM_WRITE | stub | #37 | NEEDS_RESEARCH | - |
| $1C | BM_DELETE | stub | #38 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $1D | BM_FILES | stub | #39 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| $1E | EX_GETVER | yes | #40 | FOLLOW_UP | - |
| $1F | EX_SETVEC | stub | #41 | NEEDS_RESEARCH | - |
| $20 | EX_GETFNT | stub | #42 | FOLLOW_UP | - |
| $21 | EX_JOYSNS | yes | #43 | FOLLOW_UP | - |
| $22 | EX_JOYREP | yes | #44 | FOLLOW_UP | - |
| $23 | EX_SCRSIZ | yes | #45 | FOLLOW_UP | - |
| $24 | EX_DOTMOD | stub | #46 | FOLLOW_UP | - |
| $25 | EX_SCRMOD | stub | #47 | IN_PROGRESS | - |
| $26 | EX_IMODE | stub | #48 | NEEDS_RESEARCH | - |
| $27 | EX_VMODE | stub | #49 | NEEDS_RESEARCH | - |
| $28 | EX_HMODE | stub | #50 | NEEDS_RESEARCH | - |
| $29 | EX_VSYNC | stub | #51 | READY | - |
| $2A | EX_RCRON | stub | #52 | NEEDS_RESEARCH | - |
| $2B | EX_RCROFF | stub | #53 | FOLLOW_UP | - |
| $2C | EX_IRQON | stub | #54 | FOLLOW_UP | - |
| $2D | EX_IRQOFF | yes | #55 | FOLLOW_UP | - |
| $2E | EX_BGON | yes | #56 | FOLLOW_UP | - |
| $2F | EX_BGOFF | yes | #57 | FOLLOW_UP | - |
| $30 | EX_SPRON | yes | #58 | IN_PROGRESS | - |
| $31 | EX_SPROFF | yes | #59 | IN_PROGRESS | - |
| $32 | EX_DSPON | yes | #60 | FOLLOW_UP | - |
| $33 | EX_DSPOFF | stub | #61 | IN_PROGRESS | - |
| $34 | EX_DMAMOD | stub | #62 | IN_PROGRESS | - |
| $35 | EX_SPRDMA | stub | #63 | FOLLOW_UP | - |
| $36 | EX_SATCLR | stub | #64 | FOLLOW_UP | - |
| $37 | EX_SPRPUT | stub | #65 | NEEDS_RESEARCH | - |
| $38 | EX_SETRCR | yes | #66 | FOLLOW_UP | - |
| $39 | EX_SETRED | yes | #67 | FOLLOW_UP | - |
| $3A | EX_SETWRT | yes | #68 | FOLLOW_UP | - |
| $3B | EX_SETDMA | yes | #69 | FOLLOW_UP | - |
| $3C | EX_BINBCD | yes | #70 | FOLLOW_UP | - |
| $3D | EX_BCDBIN | yes | #71 | FOLLOW_UP | - |
| $3E | EX_RND | yes | #72 | FOLLOW_UP | - |
| $3F | MA_MUL8U | yes | #73 | FOLLOW_UP | - |
| $40 | MA_MUL8S | yes | #74 | FOLLOW_UP | - |
| $41 | MA_MUL16U | yes | #75 | FOLLOW_UP | - |
| $42 | MA_DIV16S | yes | #76 | FOLLOW_UP | - |
| $43 | MA_DIV16U | yes | #77 | FOLLOW_UP | - |
| $44 | MA_SQRT | yes | #78 | FOLLOW_UP | - |
| $45 | MA_SIN | yes | #79 | FOLLOW_UP | - |
| $46 | MA_COS | yes | #80 | FOLLOW_UP | - |
| $47 | MA_ATNI | stub | #81 | BLOCKED | BLOCKED_CAPACITY |
| $48 | PSG_BIOS | stub | #82 | NEEDS_RESEARCH | - |
| $49 | GRP_BIOS | stub | #83 | NEEDS_RESEARCH | - |
| $4A | KEY_BIOS / EX_MEMOPEN | stub | #84 | IN_PROGRESS | - |
| $4B | PSG_DRIVE / PSG_DRIVER | stub | #85 | NEEDS_RESEARCH | - |
| $4C | EX_COLORC / EX_COLORCMD | stub | #86 | NEEDS_RESEARCH | - |
| $4D | AD_STREAM_START | stub | #87 | NEEDS_RESEARCH | - |
| $4E | AD_STREAM_POLL | stub | #88 | NEEDS_RESEARCH | - |
| $4F | MA_MUL16S | yes | #89 | FOLLOW_UP | - |
| $50 | MA_DIV8U / MA_CBASIS | stub | #90 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| 48/00 | PSG sub | n/a | #91 | BLOCKED | BLOCKED_DEPENDENCY |
| 48/01 | PSG sub | n/a | #92 | BLOCKED | BLOCKED_DEPENDENCY |
| 48/02 | PSG sub | n/a | #93 | BLOCKED | BLOCKED_DEPENDENCY |
| 48/03 | PSG sub | n/a | #94 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| 48/04 | PSG sub | n/a | #95 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| 48/0B | PSG_PLAY | n/a | #96 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| 48/0C | PSG_MSTAT | n/a | #97 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| 48/10 | PSG_ASTOP | n/a | #98 | BLOCKED | BLOCKED_ABI_EVIDENCE |
| 48/13 | PSG_FDOUT | n/a | #99 | BLOCKED | BLOCKED_ABI_EVIDENCE |
