# Phase 11 — AArch64 architectural semantics

Status: active; no closure or production-ready claim.

## Exit checklist

- [x] Inventory exact private title instruction forms and required architectural state, distinguishing decoded coverage from runtime semantic support. Repeated exact inventory: 4,832,742 aligned text slots, 149 opcode classes, 78 explicit hosted undefined events and zero unclassified slots; dynamic states/reachability remain distinct from static inventory.
- [x] Validate scalar integer and control/flag behavior against independent references, including edge cases and aliases. Scoped scalar data/control gate: independent reference comparisons of title encodings and native conditional sites, plus existing synthetic edge/alias tests. Memory/backend faults and FP/NEON remain separate gates.
- [x] Validate NEON lane semantics and FPSR sticky flags, reserved encodings and destination aliasing. Scoped independent native comparisons across the title's arithmetic, lane, narrowing/widening, saturating, crypto and move forms, plus synthetic reserved/alias regressions; not an exhaustive proof of all dynamic states.
- [x] Complete required FP32/FP64 rounding, NaN, subnormal, FPCR/FPSR and exception behavior. Scoped Cortex-A57 profile: all sixteen rounding/FZ/DN combinations, AHP and defined register masking, cumulative exceptions; A57 does not implement trapped FP exceptions. Unsupported generic-profile states continue to fail closed.
- [ ] Validate exclusive/atomic ordering, faults and monitor invalidation with the actual production backend; no non-atomic fallback.
- [ ] Rebuild and verify all four private modules with exact source, zero unsupported reachable instruction forms and independent differential evidence, then run exact applicable CI. Do not infer reachability from a static scan or certify game boot here.

## Initial audit

Phase 10 established native entry coverage and scoped SE1 host acceptance. The current translator still has explicit restricted floating-point modes, experimental LSE contract and host-dependent FMA capability. Review current code rather than historical claims in REFERENCE.md. No JIT, interpreter, unsupported-op success or change to guest simulation timing. Keep raw private title inputs and reports local.

## FP conversion and rounding — first increment

Removed the scalar unscaled-subnormal rejection in FPToFixed and FRINT. All four FPCR.RMode values are accepted for instruction-encoded FCVT rounding; FRINTI/X continue to use the current mode. Both operate on integer bit representations without changing the host FP environment. FZ, DN and exception trap enables still reject explicitly. Expanded exact rational and native generated-code regression cases for FP32/FP64 subnormals, rounding modes, signed/unsigned limits, sticky flags and register preservation; CI acceptance pending. References: Arm A64 FCVTZS, FRINTX and FPCR architectural descriptions. This is not complete FP semantic certification.

## Integer to FP — second increment

Scalar GPR and SIMD integer-to-FP conversions and vector SCVTF now implement all four FPCR.RMode values using the existing integer magnitude and significand path. Directed rounding increments only for nonzero discarded bits and the appropriate sign; IXC remains sticky. No host FP state change or ISA increase. Exact rational neighbor reference covers generated scalar/vector code, sign, aliasing and upper-half clearing. FZ, DN and trap enables remain explicitly rejected. Exact CI acceptance pending.

## FP comparisons and sign — third increment

FCMP/FCMPE and FCCMP/FCCMPE now compare unflushed FP32/64 subnormals exactly and support FZ (signed zero, sticky IDC) as well as rounding/default-NaN/AHP controls that do not change comparisons. Existing NEON FP32 comparisons use SSE2 integer masks for FZ and record IDC only in active lanes. Vector FABS/FNEG accept defined Cortex-A57 FPCR controls without arithmetic or quieting signaling NaNs, consistent with scalar bitwise lowering. Unimplemented trap handling for arithmetic comparisons remains explicitly rejected. Expanded native tests include conditional paths, NaN/denormal interaction, inactive lanes and status preservation. Architectural reference: Arm A64 FPCompare, FPCompareEQ/GE, FPUnpack, FPAbs and FPNeg. CI pending.

## Exact private title inventory and FP arithmetic — fourth increment

Local source artifact for `f0633b7` (run 48460007552) verified against its SHA-256. All 15 focused conversion, comparison, sign and rounding tests passed on GCC/Clang (25.615 s). Recovered four original private NSOs; Cortex-A57 + SE1 full aligned-text decode: RTLD 1,528, MAIN 2,971,324, SUBSDK0 796,682, SDK 1,063,208; 4,832,742 total, 149 opcode classes, 78 explicit hosted undefined words, zero unclassified/unsupported aligned slots. This is inventory, not semantic or runtime acceptance. No LSE, pair-exclusive or scalar FP_FUSED forms found in this full aligned-word scan; 3,211 VFP_FUSED forms, 2,211 VFMUL_ELEMENT, 101,803 scalar FP_BINARY, 607 LDXR, 1,720 LDAXR, 618 STXR, 1,705 STLXR, 8,774 LDAR, 779 STLR, 1,536 CLREX. Architectural states remain dynamic and cannot be proven by this scan.

Scalar FP32/64 arithmetic and per-lane vector paths implement four rounding modes, DN, FZ/IDC, exact subnormal results and pre-rounding tininess. SSE2 remains baseline; MXCSR is restored. An extra toward-zero computation is restricted to the rare inexact min-normal boundary; no host denormal flag is mistaken for guest IDC. Packed normal path retains fallback for exceptional lanes and now permits rounding controls. Independent Fraction-based oracle tests generated ADD/SUB/MUL/DIV/SQRT with all 16 combinations of RMode/FZ/DN, including NaN, infinity, signed zero, extremes and host MXCSR preservation. Focused oracle and updated scalar/conditional comparison tests passed locally. Exact integrated CI pending; trap delivery, other FP families, portable FMA and production exclusive semantics remain open.

## Portable fused FP — fifth increment

The title inventory contains 3,211 vector fused forms. Preserve FMA3 on supported x86-64 hosts, but use a native portable integer 128-bit exact single-rounding implementation on other hosts and exceptional inputs. It handles finite cancellation, subnormals, overflow, NaN precedence, zero-times-infinity, all four rounding modes, FZ, DN and cumulative flags without an interpreter, JIT, libm or separate multiply/add rounding. `KART_AOT_PORTABLE_FMA` forces the portable route in tests. Six focused native FMA, packed arithmetic and title vector tests passed locally (14.922 s, GCC/Clang); exact CI pending. Arm FPMulAdd/FPRoundBase pseudocode used as reference. Arm Cortex-A57 TRM DDI0488G §§14.1.2, 14.4.1 confirms this specific guest model does not support FP exception trapping and defines FPCR bits 26:22 only; actual MRS/MSR masking and remaining FP helper contracts still need verification. No production semantic closure claimed.

### Conversion and min/max controls

Defined Cortex-A57 FP controls now apply to FMIN/FMAX and NM variants, integer/fixed-point and precision conversion, and FRINT, including FZ/IDC, DN and directed rounding. Local focused GCC/Clang generated-code suite: 13 tests passed (19.645 s). Source blob identities must match the tested files; exact-revision CI still required. Reserved FPCR register write semantics, reciprocal instructions and production exclusive/atomic verification remain open.

### Reciprocal operations and A57 register fields

FRECPE/FRSQRTE and FRECPS/FRSQRTS honor defined controls (FZ/IDC, DN and directed rounding where applicable); default step retains integer fast path. Added exact rational comparisons and boundary vectors. Cortex-A57-specific MRS/MSR masks for FPCR (0x07c00000) and FPSR (0xf800009f) follow ARM DDI0488G §14.4, figures 14-1/14-2; AArch32-compatible FPSR flags remain separate from AArch64 PSTATE. A57 has no trapped FP exceptions (§14.1.2). Generic experimental profile behavior unchanged. Local focused GCC/Clang tests: 3 passed in 7.395 s. Exact source verification and CI pending; exclusive/atomic host proof and full title rebuild remain open.

### Full-suite correction

Run 48461953497 at 7270d40 executed 329 tests; one legacy test still expected a deliberate FZ rejection in vector FCVTZ. The revised test checks output and sticky IDC for FZ, cycles all RMode/FZ/DN combinations, and continues to assert fail-closed state for unsupported injected trap controls. The prior FMA and arithmetic runs (48461269371, 48460746544) passed. Exact current suite remains pending.

### Production exclusive monitor hardening

Removed ordinary load/store fallback from scalar and pair native exclusive callbacks. Missing monitor, invalid size/alignment or invalid mapping stops without committing a destination; NativeGame checks its authoritative permission snapshot. Standalone monitor records reservation width, consumes mismatched store attempts, and conservatively clears matching virtual 64-byte granules. This is a targeted hardening increment, not proof of physical-alias invalidation, all ordinary/device writers, mapping race exclusion or precise architectural data-abort delivery. Engine build and real synthetic exclusive tests still required.

### Exclusive tests

Added a strict synthetic guest boot scenario whose success UDF can be reached only after checking LDAXR/STLXR, LDAR/STLR, CLREX, mismatched STXR consumption and CAS failure on changed memory. Every incorrect result selects a different terminal PC. Added a separate exact patched monitor C++20 fixture with two host threads, 1,000 contested reservations and a bounded atomic-memory test double. Both are wired into Linux engine CI. Neither fixture alone proves external ordinary/device-writer invalidation or precise data abort behavior.

The initial 0059 patch failed at apply because historical patch 0002 already inserts a default-on value-only fast-exclusive path. Rebased 0059 against the actual post-0002 context and removed that path from the native callbacks as well: it bypassed reservation invalidation and mapping permission checks. This correctness-first change may cost performance; do not claim a speedup before measurement. The retained legacy state field is cleared by the existing context-switch code. Exact engine validation remains pending.

### Same-value and alias invalidation

Memory CAS now returns false when no backing pointer exists. Standalone monitor tracks physical backing pointer identity and invalidates corresponding 64-byte granules, including aliases. Ordinary AOT scalar stores share the reservation critical section and invalidate same-value writes; skip backing lookup when no reservation is active. Added alias, same-value and independent-granule test cases. Synchronization overhead remains unmeasured. Other writers (GPU, raw pointers, services), mapping lifetime, precise fault delivery and private rebuild remain open. Exact CI pending.

### Exclusive mapping lifetime and host fault transport

The authoritative AddressSpace now validates the exact aligned exclusive access and holds its mapping mutex through the monitor operation, eliminating the prior check-then-remap window during each access. Mapped normal-memory access is separated from translation, permission, alignment and host rejection. Aligned guest faults that reach the native exclusive callbacks are queued with exact guest PC, instruction word and address through the existing terminal mailbox; SE1 module operations 1–7 remain unchanged. Added mapping and mailbox tests and a real-engine unmapped LDXR fixture. Generated misalignment checks still stop before the host callback; ordinary LDAR/STLR and external raw-pointer/device writers are not yet fully certified. Exact CI pending.

### Reservation lifetime across mapping ABA

Every authoritative mapping metadata mutation increments a saturating epoch under the same AddressSpace mutex. The exclusive callback captures it on load and consumes it on store; a changed or saturated epoch clears the local monitor before the CAS. This conservatively allows spurious failure after unrelated mapping changes, but does not accept a stale reservation after permission or mapping ABA. Added permission ABA regression. The epoch is not a substitute for ordinary/device write invalidation. Exact CI pending.

### Shared CPU reservation journal

The journal records writes by common host backing identity, including same-value writes and ABA, while coordinating reservation checks and CAS. Core::Memory scalar writes, block writes/zero (copy routes through block writes), successful CAS, and SyncArbiter raw atomic stores/CAS now participate. The hot StoreOrdinary wrapper no longer takes a second monitor lock or scans all reservations. Fixed 4,096 buckets, 32 KiB of version counters; hash collisions and large ranges conservatively cause spurious failures. Standalone journal locally passed 10,000 concurrent same-value invalidations with GCC and Clang. Exact patched-monitor integration CI pending. This is a tracked CPU-writer contract, not a complete GPU/device/raw-pointer or data-race proof; direct DMA, cached-page callbacks, LDAR/STLR and generated misalignment delivery still require verification. No production semantic closure claimed.

Run 48465474191 at b2dc7fc completed: 26 preflight cases, monitor fixture (1,000 races), candidate-exclusive-status (47 native blocks), candidate-exclusive-unmapped (8 blocks), and both SE1 cases passed with zero fallback transitions. Independent run 48465474167 and all other applicable workflows at b2dc7fc passed. Initial journal CI found a fixture include path mismatch; corrected to the existing runtime tests' relative include convention. New integration remains pending.

### Actual memory transactions and GPU write APIs

Moved reservation capture and conditional CAS into Core::Memory's actual data transaction. A journal mutex is not held through rasterizer download/invalidation callbacks; the stamp is checked again after those callbacks and immediately before the real CAS. The standalone monitor no longer scans or resolves other reservations on each write. DeviceMemoryManager and GPU virtual MemoryManager scalar/block write APIs now record the same physical host backing ranges; native single-page libc copy/fill also participates. Tests use the same reserve/read and conditional-write contracts. Writable raw spans, other device-memory writers and exact GPU coherence still require audit; do not claim full memory acceptance or performance gains until exact engine tests finish.

### Scoped writable spans

GuestMemory writable direct spans now carry an RAII reservation-journal lease. Overlapping reservation stamps cannot authorize a store while a span can mutate backing bytes without a callback; entry and exit invalidate prior stamps. Sixty-four fixed ranges; overflow conservatively rejects all reservation stamps until the excess lease is retired. Read-only spans add no storage or locking. The direct span path remains zero-copy. GCC and Clang local lease tests passed (overlap, same-granule, unrelated granule, moves, 65 simultaneous leases and release). Exact engine integration pending. This covers the standard GuestMemory span lifetime, not arbitrary unscoped external raw pointers or GPU hardware DMA; ordered access and full fault delivery also remain unclosed.

### Ordered-access torn-read regression

An actual generated GCC -O0 LDAR H test failed before this change: a writer alternating 0x55aa and 0xaa55 produced observed 0x5555. A runtime-sized memcpy is not single-copy atomic. LDAR now uses typed acquire atomics for valid aligned FM1/standalone pointers, and a host callback plus acquire fence on misses; STLR uses a release fence before the host callback or a typed standalone release store. Pinned Memory scalar callbacks use aligned lock-free host atomic_ref load/store, and scalar reserved reads do likewise. The local fixed generated fast path passed GCC and Clang at O0/O2 on 8/16/32/64-bit widths: 400,000 publication handshakes and more than 1.8 million untorn reads. Added equivalent fast/slow CI regression. The exact final compiler has changed: the in-progress b2dc7fc private build is pre-fix evidence only and must not certify this revision. Precise ordered-access/misalignment fault routing and full device coherence remain open; full Phase 11 gate stays open.

### Private full-text compilation and certificate (pre-ordered-access fix)

Exact compiler revision `b2dc7fc`: all four private original modules compiled and linked locally with Clang 17, x86-64 O0, full-text candidates, embedded and relocation roots, Cortex-A57, ABI6/SE1, relative entries and split compilation. `certify_candidate.py` exited successfully: RTLD 1,528; MAIN 2,971,324; SUBSDK0 796,682; SDK 1,063,208; total 4,832,742 entries, 417,763 direct sites, 2,178,735 indirect cases, 207,399 relocation writes, 32 cross-module cases, 24 invalid targets, 78 explicit undefined events and 20 other SE1 events. `production_ready=false`. Scope: native ABI6 full-text coverage, control transfers and SE1 event transport; not Horizon delivery or gameplay. No private inputs, compiled output or addresses published. This certificate predates the ordered-access fix; exact revised compiler must be rebuilt and recertified.

### Exact revised ordered-access regression

Revision `22415d7`: downloaded exact Actions source archive, verified checksum and source identity. Generated-code ordered-access regression passed locally with GCC and Clang at O0 and O2, four access widths, direct and callback paths (32 configurations, 800,000 message-publication handshakes, no torn values observed). Test uses an atomic-memory test double, not final engine fallback. Full revised engine CI and private recertification remain outstanding. Precise generated misalignment and ordered-memory fault delivery, unscoped raw writers and actual device-coherence validation remain open. Phase 11 is not closed.

### Exact private atomic form differential (22415d7)

An independent bit-mask inventory selected 609 distinct scalar exclusive/ordered/clear/barrier encodings from the four local NSOs. `python recompiler/certify_atomic_forms.py --exefs PRIVATE_EXEFS` compiled every distinct form into guarded ABI6 native code. GCC and Clang each passed 1,982 cases (3,964 total), comparing the entire guest context, callback arguments, and memory against independent expected state. Covered successful loads/stores, lost reservations, injected callback faults and pre-callback misalignment rejection. This validates actual title encodings, not actual engine fault delivery or device coherence. No title bytes or private addresses were published. Rebuild of the corrected full modules remains a separate gate.

### Slow scalar memory callback faults

Legacy HostLoad/HostStore logged invalid accesses but could retire a zero read or dropped store. The strict NativeGame callbacks now preflight the full scalar span under the authoritative mapping lock, check read/write permission and the backing range, and queue terminal data translation/permission faults with the first failing address, original PC and instruction word. The guard-v2 size-zero read is unchanged. This covers LDAR/STLR callback misses and ordinary scalar accesses, including unaligned spans across pages. Native FM1 direct reads are unchanged; generated atomic misalignment still fails closed before a callback. The existing 39-bit untagged guest-address policy is used for strict callbacks; TBI/device paths require a separate proof. Added runtime and actual-engine regression scenarios. New synchronization cost and full CI remain unmeasured/pending.

### Independent carry oracle and ordinary-memory tearing

At `80d658d`, all twelve push workflows completed successfully, including Linux engine run 48473526806 and independent recompiler run 48473526753. The latter's source archive and its internal SHA-256 were verified locally. Recovered the four original NSOs from the private user archive; no original bytes or private addresses were uploaded.

Commit `18a588c` adds an independent arbitrary-precision signed/unsigned reference for ADC/ADCS/SBC/SBCS: 64 register/width/operation forms, 192 edge/random input and carry combinations per form, both GCC and Clang (24,576 total comparisons of the complete guest context). Local run passed and the checked source blob matched GitHub; independent CI run 48540484692 passed.

An actual generated ordinary LDRH at GCC O0 through FM1 reproduced a torn value of 0xaaaa while a concurrent writer alternated 0x55aa and 0xaa55. Ordinary aligned scalar accesses also require single-copy atomicity (Armv8-A architecture, DDI0487, B2.2.1). Commit `6c7e488` replaces runtime-sized guest-memory memcpy with relaxed typed native atomic loads/stores for naturally aligned 8/16/32/64-bit ordinary scalar accesses, and byte atomics for unaligned normal-memory access. FM1 pair and interleaved fast reads use the same helper per element; host store callbacks are retained. No stronger acquire/release ordering is imposed on ordinary instructions. The implementation relies on the pinned FM1 backing contract; device/raw-pointer coherence is not established. Unaligned and hot-path cost is unmeasured.

Exact published header and fixture blobs were checked against locally tested files. GCC/Clang O0/O2 regression: 32 ordered configurations, 800,000 publication handshakes and 2,262,820 untorn reads; 32 ordinary configurations, 2,782,750 untorn reads. FM1 eligibility, pair forms/faults, LD2/ST4 shapes, callback boundaries and fast-memory mapping tests also passed locally. The private scalar atomic form oracle was rerun with the corrected header: 609 distinct encodings, 1,982 cases per compiler, 3,964 total, all passed with synthetic callbacks. Independent CI run 48542195443 was in progress at recording.

A private full-text rebuild of the previous compiler `80d658d` was started and RTLD built; MAIN was partially compiled. It was stopped after discovering the ordinary-memory bug because the changed header invalidates that revision as a final certificate. No full-module completion or performance claim is made. The exact fixed revision needs a fresh four-module build and independent certificate. Generated atomic alignment fault transport, production/device/raw-writer coherence, complete integer/NEON semantic evidence and exact applicable CI remain required. Phase 11 remains open.


### Generated alignment faults and exact private atomic differential

Commit `e293748` transports generated scalar ordered/exclusive and pair-exclusive alignment failures to the SE1 terminal fault mailbox, before any memory access or destination commit. The receiving host independently validates encoding, direction, width and alignment. Existing SE1 operations 1–7 are unchanged; new operations 8–11 require the updated host for precise delivery. An older host rejecting those operations stops execution rather than retiring the faulting instruction; this is not a claim of full backward compatibility. Non-SE1 lowering retains the prior fail-closed behavior. Local GCC/Clang focused tests passed, including 1,232 generated alignment/host-response cases and existing mailbox and pair tests. Exact independent CI 48544947762 passed.

Commit `8087baf` reruns the 609 distinct private scalar atomic encodings using the SE1-enabled oracle: 1,982 cases per compiler, 3,964 total passed, including exact fault metadata and unchanged architectural context. Six synthetic real-engine scenarios exercise mapped misaligned LDAR/STLR/LDXR/STXR/LDXP/STXP. Independent CI 48545291251, Linux runtime 48545291266 and Windows launcher 48545291383 passed; engine run 48545291276 was cancelled by the newer queued revision, so those six real-engine cases are not yet certified.

### Private integer NEON differential

Commit `8dda1d3` adds `recompiler/test_neon_integer_oracle.py`. The exact private NSO inventory selected 67 distinct encodings of integer comparison, saturation, variable shift and min/max operations covered by this oracle. Independent mathematical lane results, alias behavior, FPSR.QC and full architectural-context preservation passed 64 cases per encoding on GCC/Clang with both SSE2 and scalar paths (17,152 comparisons). The synthetic fixture and exact independent CI 48546301707 passed. This is scoped evidence, not all NEON instruction families or all reserved encodings.

### GPU query report raw writers

The pinned upstream source at `5949cab3ba93233ddd1c319bfc6f010f6cfa910a` was inspected: CPU page mappings and GPU device mappings derive host addresses from the same physical memory backing. The query cache previously wrote reports and timestamps directly via raw pointers, bypassing the shared reservation journal. Commit `9378fc0` adds patch 0068 to track all seven report/timestamp write sites in CounterReport (immediate and deferred) and SemiFlushQueryDirty. Guard::StoreScalar holds the journal during the actual relaxed typed atomic store (byte atomic fallback for unaligned access), then records the affected granules, including same-value writes. Rasterizer callbacks and GetTicks remain outside the journal. Existing captured pointer lifetime assumptions are unchanged. The local GCC/Clang test `test_gpu_report_journal.cpp` passed 10,000 concurrent same-value invalidations per compiler, crossing-granule checks and unrelated reservation preservation. Other unscoped writers, mapping/lifetime proof and actual production GPU coherence remain open; performance impact is unmeasured. Exact engine CI 48546980750 was queued at recording.

### Revised private compilation progress

The local exact compiler revision `e293748` was rebuilt from verified source blobs with Clang, ABI6/SE1, Cortex-A57, full-text candidates, embedded/relocation roots, relative entry maps, split compilation and four workers. RTLD and MAIN were compiled and linked (MAIN: 466 C compilation units). The local build was stopped before SUBSDK0/SDK and before running the full certificate. No private binaries, words or addresses were uploaded. Do not use this partial build or the older complete certificate as a current full-title certificate. The exit checklist is unchanged; Phase 11 remains open.


### Exact revised full private compilation and extended native certificate

Recovered the previously linked RTLD and MAIN candidates from the local partial build of compiler revision `e293748`. Both context headers match the verified translator header. A private resume wrapper retained those two artifacts and recomputed their input/source/context/native/metadata hashes, then used the unchanged builder's generation/compilation path for SUBSDK0 and SDK (Clang 17, portable x86-64, O0 certification, 4 MiB split units, 4 workers, relative entries, lld). It emitted the ordinary candidate manifests without a production acceptance stamp. Twenty-one key local generator, loader/certificate and ABI source blobs matched GitHub `a8370f0` before the certificate-only update. No original bytes, raw addresses or native libraries published. The independent certificate from `45dcb70` (exact verified certificate source/test blobs) passed on all four linked libraries:

| Module | Aligned native entries | Direct sites | Indirect cases | Alignment faults |
|---|---:|---:|---:|---:|
| RTLD | 1,528 | 130 | 540 | 0 |
| MAIN | 2,971,324 | 249,586 | 1,263,900 | 4,715 |
| SUBSDK0 | 796,682 | 76,839 | 308,280 | 37 |
| SDK | 1,063,208 | 91,208 | 606,015 | 1,844 |
| Total | 4,832,742 | 417,763 | 2,178,735 | 6,596 |

207,399 relocation writes, 32 cross-module cases, 24 invalid targets, 78 explicit undefined events, 20 other SE1 events; required features 227, `production_ready=false`. The new independent raw-mask alignment scan exercises every eligible occurrence in the actual compiled private modules with a mapped, misaligned address and compares the complete architectural context plus exact fault metadata. The certificate is scoped to full-text native coverage, control transfers and SE1 transport (not complete runtime semantics, Horizon delivery or private game boot). This supersedes the prior partial build and pre-fix full-text certificate for the unchanged compiler source.

### Expanded scalar integer differential

Commit `a8370f0` adds a bounded independently computed reference for UDIV/SDIV, LSL/LSR/ASR/ROR, EXTR, bit/byte reversal, CLZ/CLS and conditional selection/increment/invert/negate. The synthetic test passed with GCC/Clang and exact published blob identity. On the actual four original NSOs, both compilers passed 32 full-context comparisons per unique word: 887 division, 424 extraction, 243 unary, 2,567 shift and 10,686 selection encodings (14,807 total, 947,648 comparisons). Includes divide by zero, signed minimum divided by minus one, all NZCV combinations, zero register and destination aliasing, width truncation and edge/random operands. Other scalar families and complete NEON reserved/edge-state coverage remain separate; this is not a claim that every architectural state was tested.

### Real engine acceptance at 9378fc0 and native shared-memory correction

All eleven applicable push workflows at `9378fc0` passed. Real engine run 48546980750 passed the pinned monitor (1,000 two-core races), ABI6 exporter/preflight, exclusive-status/unmapped, LDAR/STLR translation/permission fault cases, and all six mapped misaligned ordered/exclusive scalar/pair fixtures (each eight native blocks, precise terminal SE1 event, zero fallback transitions). It also built the query-cache write patch 0068. This is exact synthetic production-backend evidence for that revision, not actual-title GPU coherence.

An attempted patch 0069 targeted the upstream legacy KPageTableBase copy functions. CI at `a8370f0` correctly failed patch application: historical patch 0002 deletes that file for the runtime-kernel-only build. The obsolete patch was removed, not bypassed. The generic concurrent copy-lease fixture remains valid (10,000 cross-granule concurrent copies per GCC/Clang, early-exit invalidation), but those seven legacy sites are not part of the production motor and must not be counted as fixed production writers. Inspection of the native service path instead found an actual permission escalation: AddSharedMemory granted read/write for every service backing object and GameKernel::MapShared ignored its permission ceiling. Commit `2a12c0d` adds the actual KSharedMemory user-permission getter, passes the ceiling to the runtime, and rejects mappings exceeding granted rights. The runtime keeps its existing read/read-write subset and treats DontCare as that subset. The actual GameKernel SVC test passed locally with GCC/Clang: RW request on RO backing denied before mapping, RO exclusive load allowed and exclusive store permission-faulted, explicitly RW backing remains writable. Exact updated source blobs match GitHub. This protects read-only service-owned backing; it is not a proof of all raw writers, full service permission parity, or real GPU/device coherence. Engine run 48552939181 and the exact latest applicable workflows are pending.

Phase 11 remains active. Do not mark production memory/coherence or the combined final CI gate closed until the remaining writer/semantic audit and exact current engine acceptance are available. No timing or performance improvements asserted.


### Additional direct native semantic certificates

The four private linked candidates from the verified `e293748` translator remain unchanged; these certificate-only scripts verify the existing candidate identities with `open_candidate`, bind the actual four native libraries via the independent ABI6 host, and compare all bytes of GuestContext before and after each single native instruction. No private code, addresses or native libraries are uploaded.

- `fd824c7`, `recompiler/certify_neon_data.py`, exact tested blob `5a597e707cea0cd3658e4e1a55efcf3728baab51`: 17,982 actual instruction locations, 2,150 distinct words, 143,856 state comparisons passed. Independent byte/lane references cover logic (16,302 locations), integer add/sub/mul (318), ZIP/UZP/TRN (341), EXT (299), reversal (51), TBL/TBX (658), unary (13), with edge patterns, register aliasing, table wrapping and clearing of inactive upper bits.
- `ee5ee64`, `recompiler/certify_conditional.py`, exact tested blob `f56bffe12b3f8eb9eb99335f00c512dcc52f1c02`: 379,168 actual conditional sites, 1,497,120 full-state comparisons passed. B.cond: 171,598 sites / 343,392 cases; CBZ: 121,426 / 728,556; CBNZ: 40,298 / 241,788; TBZ: 21,585 / 86,340; TBNZ: 24,261 / 97,044. Exhausted all sixteen NZCV combinations at a representative site of each of the fourteen conditions present, exercised taken/not-taken at other sites, and zero register, W/X high-bit and tested-bit edge values.
- `50e6b9c`, `recompiler/certify_scalar_data.py`, exact tested blob `3120c62192e7aa766d4cf190efbd9769f62d3440`: 1,914,674 scalar-data locations inventoried; 199,014 distinct words tested at representative native entries, eight edge/random scenarios per word, 1,592,112 full-state comparisons passed. Immediate, shifted and extended ADD/SUB, carry, conditional compare, logical register/immediate masks, bitfield extract/insert/sign extension, MOVN/Z/K, ADR/ADRP, multiply, widening multiply and high-half multiply. The independent expected-value arithmetic is integer mathematical operations, not the translator's helpers.

Total new native comparisons: 3,233,088, all passed. Together with the previous exact title division/shift/extraction/selection/unary oracle and existing synthetic scalar tests, this satisfies the scalar integer/control reference objective within its stated test scope. These certificates are not exhaustive dynamic-state proofs and do not certify all NEON, memory/device semantics or private game boot. Local report outputs contain aggregate counts only.

### Patch anchoring and device scalar atomicity

The engine CI at `2a12c0d` failed during patch application: 0069 incorrectly anchored the AddSharedMemory hunk at line 1 without sufficient surrounding context. Commit `bb0a998` corrects the hunk to match the post-0002 native_game.cpp source; actual engine run 48553828380 successfully applied all patches and reached the engine compilation stage. This supersedes the failed patch, without altering the previously tested runtime permission logic.

Commit `eb124e3` adds patch 0070 and a shared typed relaxed scalar read helper to ReservationJournal. Existing DeviceMemoryManager and GPU virtual MemoryManager scalar reads/writes used memcpy even though generated aligned CPU scalar observers use atomic loads. For unsigned 8/16/32/64-bit scalars the device paths now use matching naturally aligned single-copy atomic loads/stores; unaligned normal-memory paths use byte atomics. Device writes still invalidate reservations inside the same journal transaction; non-scalar template paths retain the existing behavior. No additional acquire/release fences or read-side mutex are introduced. Existing pointer/mapping lifetime and range validation obligations are unchanged. Bulk copies and external device writers are not certified by this change.

Exact published header and fixture blobs matched local files (`6e57baa2ff1619dd183a3f7737a801c4c4b77131`, `d5e5fdf1574efae2d45e0ef827922efc34096b99`). The new standalone test passed GCC and Clang at O0/O2 across four widths: 1,600,000 concurrent alternating-value writes, 84,634,473 observed untorn reads; same-value invalidation and unaligned round-trip verified. This is a concurrent host fixture, not a live Vulkan/GPU coherence certificate or performance benchmark. At recording, nine of eleven workflows at `eb124e3` had passed, including Linux low-spec tests and ThreadSanitizer; independent recompiler and engine (48554823314) remained outstanding. Subsequent certificate-only commits do not change the candidate translator or engine inputs.

Remaining gates: exact current engine and applicable CI acceptance; remaining NEON/FP and production memory/device/coherence evidence, including unscoped writers and full fault semantics. Phase 11 remains active; no production-ready or game-playability claim.


### Linked private FP and NEON semantic certification

The same four previously certified native modules were exercised directly. No compiler, generated image, engine input, or title bytes were changed for these comparisons. The exact certificate source blobs were checked against the published repository:

- `e513fef` / `334997d299cab81396ee2ddbe45735da5d3107bc`: FP arithmetic, fused multiply-add, compare/select, sign, vector and min/max references; 137,649 sites, 18,623 distinct encodings, 297,968 full-context comparisons across sixteen FPCR combinations.
- `0817a83` / `ff6c4dc5e63d60927baace96a659c913c9c0e886`: NEON lane operations, QC and aliasing; 6,562 sites, 2,393 encodings, 38,288 full-context comparisons. The oracle's SMLAL element reference was initially wrong (ordinary rather than widening accumulation); corrected independently and rerun successfully. Operand selection uses the translator decoder.
- `c9abad9` / `b653e792d4493e6f419e9e889b90d29c101dd97e`: FP conversion, reciprocal and vector comparison; 9,380 sites, 1,446 encodings, 23,136 full-context comparisons, sixteen FPCR combinations. Operand selection uses the decoder.
- `183dc35` / `a657e9b1363e6330978f07578dd0314cbbf726c8`: AES/SHA/PMULL/CRC and immediate/register moves; 21,888 sites, 2,095 encodings, 16,760 full-context comparisons. Independent algorithmic references, decoder-selected operands.

Total new comparisons: 376,152 (321,104 FP, 55,048 other SIMD/crypto/moves). All passed. Separately, 14 focused synthetic tests covering FP register controls, NEON width/copy/saturation/shifts/MAC/reduction, reciprocal estimates/steps and crypto passed (89.382 seconds). Independent CI at `e513fef`, `0817a83` and `c9abad9` passed. This closes the scoped Cortex-A57 FP and NEON reference objectives, not exhaustive reachable-state, memory, GPU or game-playability certification.

### Actual strict engine reservation writers

The exact `bb0a998` Linux engine workflow 48553828380 passed. Its downloaded artifact's SHA256SUMS and SOURCE_COMMIT were verified locally. New reproducible synthetic fixture `99d2a63` / `1247d00041abbc713fbe40fe39fd3a2c4e02f2e5` (`recompiler/certify_engine_reservations.py`) ran against that actual engine version `3b51d5fbf5-abi6`. All 20 scenarios passed: at each 8/16/32/64-bit width, ordinary same-value write, ABA write, unrelated granule, same-value release store, and CLREX. The fixture verifies the resulting memory and exclusive status via guest comparisons; any failed comparison branches to a distinct terminal UDF. The engine reported the expected terminal event, 171 native blocks, zero lookup misses, zero unimplemented instructions, zero JIT transitions and zero unresolved import traps. This run uses GPU-disabled synthetic code, not a title boot or proof of GPU/device coherence. The additional 0070 device scalar patch is not part of that engine artifact.

At recording, ten of eleven exact `eb124e3` workflows passed including low-spec, ThreadSanitizer and independent recompiler; engine run 48554823314 has applied all patches and passed the pinned monitor test but remains in compilation. The last two certificate-only independent CI runs are still in progress. Production external/bulk device writers and GPU coherence remain unproven. Phase 11 stays active and the final combined gate remains open; no claim of unsupported reachable instruction absence based solely on static scans.

## 2026-12-12 — split device accesses and engine checks

Patch 0071 resolves both backing fragments before a device or GPU scalar crosses
a page. Missing fragments preserve the device API's zero-read/no-write behavior.
A split store invalidates reservations on both backing pages under one journal
guard. Unaligned accesses have byte granularity. Both font shared-memory
publication sites now hold write leases. Neither change guarantees mapping
lifetime during remaps or coherence with asynchronous GPU writers.

Local GCC tests passed against the patched monitor with its isolated memory
double (1,000 races), the journal (10,000 same-value invalidations), 33 split
mapping cases, scalar contention, leases and 10,000 concurrent copies. The
four original inputs yielded 609 unique forms and 1,982 successful GCC
comparisons with synthetic callback memory in certify_atomic_forms.py.
The independent suite here lacked Clang and LLD. CI retains both requirements.

Linux engine CI now requires the strict reservation guest, including retry
and address mismatch (32 scenarios), plus four separate alignment fault boots
for halfword exclusives and word acquire/release. Parser tests check that wrong
faults, duplicate evidence and fallback cannot pass. Engine execution and
the final linked certificate require separate evidence. Phase 11 stays open.

### Direct atomic probes in the linked candidate certificate

The native certificate now visits each recognized scalar exclusive, ordered,
CLREX and DMB site in the actual libraries. A one-instruction probe verifies
the complete register state, callback count, address, width, data and status.
Memory instructions also exercise SE1 permission faults. Exclusive stores
add a lost-reservation case. The separate alignment checks remain in place.
The probe uses a synthetic cell, so it cannot measure concurrent ordering,
device visibility or the performance of the production backend.

Local two-module regression passed with 12 sites and 25 comparisons per
module, including SP, WZR, aliases, halfword, byte, word and doubleword forms.
Only the verification host and tools changed in this increment.

## 2026-12-12 — full rebuild and final CI at 7b9b26c

All 12 push workflows succeeded on [7b9b26c](https://github.com/kbdfh98uv/mk8dx-lite/commit/7b9b26ce70ddadb89962d819ff24fdf13eafc22c),
including [engine](https://github.com/kbdfh98uv/mk8dx-lite/actions/runs/48947372249),
[recompiler](https://github.com/kbdfh98uv/mk8dx-lite/actions/runs/48947372269),
[TSan](https://github.com/kbdfh98uv/mk8dx-lite/actions/runs/48947372366)
and [Windows launcher](https://github.com/kbdfh98uv/mk8dx-lite/actions/runs/48947372252).
The engine ran 32 reservation scenarios at 8/16/32/64 bits (291 native
blocks) and four separate alignment-fault boots (8 blocks each), zero
fallback. These were synthetic guests with the GPU disabled.

Patch 0072 compares the device backing at deferred report publication with
the original backing, handles reports split between pages, bounds device
pointer lookups and routes two Vulkan query reads through typed device
loads. The 96 report mapping/invalidation cases passed in engine CI and
locally with ASan/UBSan (leak detection disabled under ptrace). These
tests assume stable mappings during a call. They cannot distinguish reuse
of an identical host address after an unmap, or validate GPU completion.

### Private title certificate

Rebuilt all four original modules from scratch twice with GCC 14.2 and GNU
ld 2.44, Linux x86-64 baseline, 4.0.1, Cortex-A57, ABI6 SE1, full-text,
embedded and all relocation roots, ABI switch roots, relative entries,
4 MiB split units, six workers and O0 certification mode. First engine
preview 963c30af40-abi6, final 86a4db6a5e-abi6. Per-module manifest records
including generated-source and native binary hashes matched across builds.
All eight aggregate certificate reports were byte-identical.

| Module | Native entries | Scalar atomic, ordered and barrier sites | Probe comparisons |
|---|---:|---:|---:|
| rtld | 1,528 | 0 | 0 |
| main | 2,971,324 | 12,749 | 25,971 |
| subsdk0 | 796,682 | 49 | 102 |
| sdk | 1,063,208 | 3,060 | 6,311 |
| Total | 4,832,742 | 15,858 | 32,384 |

certify_candidate.py also passed 207,399 relocation writes, 417,763 direct
sites, 2,178,735 indirect cases, 6,596 alignment events, 32 cross-module
cases and 24 invalid targets. The 78 explicit undefined events remain
accounted for. The seven additional linked checks passed 3,609,240
comparisons per build (scalar data 1,592,112, conditional 1,497,120, FP
conversion 23,136, FP data 297,968, NEON data 143,856, lanes 38,288,
miscellaneous 16,760). Raw inputs, native binaries and audits remain private.

The rebuild and applicable CI portions of the exit checklist passed.
Phase 11 remains open. Probe memory is synthetic, GPU/device concurrency
and external writer coverage remain unverified, and complete native entry
coverage cannot prove that no unsupported dynamic path is reachable.
No retail title boot, race, FPS or low-memory hardware acceptance is claimed.
