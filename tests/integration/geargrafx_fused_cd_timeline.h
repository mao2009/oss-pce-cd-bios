// CD time-series observation module for the Wave9 frame-aware fused probe.
//
// Owner: Agent D (Wave9 Track B, P0), branch agent/wave9-frameaware-cd.
// Agent C owns the probe core on agent/wave9-frameaware; this header is the
// SOLE file owned by Agent D and must never be written by C (and D never
// writes C's files). The probe core feeds this module through plain scalar
// arguments only, so neither side includes the other's headers.
//
// Synthetic-only, observation-only: every method records metadata (counts,
// phases, sector numbers, timeline positions). No guest bytes, no command
// payload bytes, no disassembly, no guest writes. Command payload bytes are
// never accepted as arguments.
//
// Timeline contract (follows the fused TABLE probe, #913):
//   - Attribution key is (cycle, pos). `cycle` is "cold"/"warm". `pos` is a
//     step index in the instruction-stepped domain or a frame number in the
//     frame domain; the domain is declared once in CAP ("timeline") and the
//     module never mixes domains within one instance.
//   - Event-time vs sample-time separation: TRACE_SCSI entries carry the
//     core's entry.cycle (event-time, tagged "event"); post-frame/post-step
//     state reads are tagged "sample" and must never be presented as
//     event-time state. Phase changes seen only via snapshot comparison are
//     sample-time and may miss transitions that begin and end between
//     samples; this is disclosed per event ("phase_source").
//   - Lossless-aggregate vs kept-listing split (mirrors TABLE_SUMMARY): the
//     counters aggregate EVERY fed event and are cap-independent; the kept
//     detail listing is bounded (detail_cap, default 64, same bound as the
//     fused probe's PHASE detail cap). Aggregates stay complete when detail
//     is truncated.
//   - Gap/discontinuity/dropped handling (mirrors #911 measurement
//     contract): note_core_gap() marks frames/steps whose core entries were
//     overwritten before being read; note_discontinuity() marks counter
//     resets/capacity changes that make the retained window unknown. Either
//     one demotes the SCSI maximum from MEASURED to NOT_MEASURED with a
//     separate LOWER_BOUND row counted only from entries actually read.
//     Output-ring overflow (kept-listing drops) is counted independently and
//     never touches the aggregates.
//   - Same-run input->CD-start->TABLE-arrival correspondence WITHOUT
//     causality claims: note_input() records scheduled RUN press/release
//     positions; the module latches the first CD activity position
//     (cd_start) and accepts the first TABLE arrival position from the probe
//     core (note_table_arrival). CD_SUMMARY co-locates the three positions on
//     the same run timeline with "causality":"NOT_CLAIMED". Arrival-before-
//     input ordering (#913 R1-3) is preserved by the caller feeding TABLE
//     arrivals before same-pos INPUT lines; the module only records.
//   - #911 evidence contract: phase-zero/end-state are auxiliary only. PHASE
//     detail lines and the RUN end-state snapshot carry "evidence":"AUXILIARY".
//     Primary evidence is the lossless aggregates plus the kept listing, each
//     with a status word. Missing evidence is fail-closed: ZERO_OBSERVED (a
//     complete, gap-free watch saw no CD activity) is distinct from
//     NOT_OBTAINED (gaps/discontinuity make the window unknown).
//   - HANDOFF: this module never emits HANDOFF candidates. TABLE-arrival
//     positions are correspondence markers only, never control-transfer
//     claims; no commercial PC/bank publication (positions are step/frame
//     indices, never guest addresses).
#ifndef OSS_PCE_CD_BIOS_GEARGRAFX_FUSED_CD_TIMELINE_H
#define OSS_PCE_CD_BIOS_GEARGRAFX_FUSED_CD_TIMELINE_H

#include <cstdio>
#include <cstring>

struct FusedCdTimelineConfig {
    unsigned detail_cap;  // kept-listing bound; aggregates are always complete
    int scsi_event_kinds;  // size of the per-event counter table
    bool commercial_output;  // true: redact medium-specific values at emission
};

inline FusedCdTimelineConfig FusedCdTimelineDefaultConfig() {
    FusedCdTimelineConfig config;
    config.detail_cap = 64;
    config.scsi_event_kinds = 8;
    config.commercial_output = false;
    return config;
}

// One kept detail record. Fixed storage inside FusedCdTimeline; the caller
// never sees pointers into it. Medium-specific values (lba/param,
// load_sector/load_count) are stored but redacted at emission when
// commercial_output is set; aggregates always count every fed event.
struct FusedCdDetail {
    char kind[16];       // "scsi" | "phase" | "load" | "input"
    char time_base[8];   // "event" (core entry.cycle) | "sample" (post-step/frame read)
    char cycle[8];       // "cold" | "warm"
    long pos;            // step index or frame number, per CAP timeline domain
    unsigned long long event_cycle;  // core entry.cycle for event-time, 0 for sample-time
    unsigned scsi_event;  // TRACE_SCSI event id (scsi kind only)
    unsigned command;     // SCSI command opcode (scsi kind only; payload bytes never stored)
    unsigned lba;         // LBA/param word (metadata only)
    unsigned status;
    int phase_from;  // -1 when unknown (sample-time first sighting)
    int phase_to;
    unsigned load_sector;
    unsigned load_count;
    char evidence[10];  // "PRIMARY" (scsi/load aggregates) | "AUXILIARY" (phase/input)
};

class FusedCdTimeline {
public:
    explicit FusedCdTimeline(const FusedCdTimelineConfig& config = FusedCdTimelineDefaultConfig())
        : config_(config), kept_(0), kept_dropped_(0), scsi_total_(0), phase_changes_(0),
          event_phase_changes_(0), sample_phase_changes_(0),
          load_updates_(0), input_events_(0), max_frame_scsi_(0), frame_scsi_(0),
          scsi_lower_(0), gap_spans_(0), lost_entries_(0), discontinuous_(false),
          has_snapshot_(false), has_event_phase_(false), has_sample_phase_(false),
          last_event_phase_(-1), last_sample_phase_(-1),
          last_load_sector_(0), last_load_count_(0),
          cd_started_(false), table_arrived_(false), run_pressed_(false) {
        if (config_.detail_cap > kMaxDetail) config_.detail_cap = kMaxDetail;
        if (config_.scsi_event_kinds > (int)kMaxEventKinds) config_.scsi_event_kinds = (int)kMaxEventKinds;
        if (config_.scsi_event_kinds < 0) config_.scsi_event_kinds = 0;
        for (unsigned i = 0; i < kMaxEventKinds; ++i) scsi_counts_[i] = 0;
        std::memset(cd_start_cycle_, 0, sizeof(cd_start_cycle_));
        std::memset(cd_start_time_base_, 0, sizeof(cd_start_time_base_));
        std::memset(table_cycle_, 0, sizeof(table_cycle_));
        cd_start_pos_ = -1;
        cd_start_event_cycle_ = 0;
        table_pos_ = -1;
    }

    // Scheduled RUN input on the same (cycle, pos) timeline. Arrival-before-
    // input (#913 R1-3) is the caller's emission order; this only records.
    void note_input(const char* cycle, long pos, bool press) {
        ++input_events_;
        run_pressed_ = press;
        keep_input(cycle, pos);
    }

    // One TRACE_SCSI entry read with GetEntry(): event-time. `event_cycle` is
    // the core entry.cycle. Phase transitions observed here are event-time and
    // exact; the previous event-time phase is tracked in last_event_phase_
    // only, so sample-time sightings can neither suppress nor invent an
    // event-time transition (R1-1 separation). `pos` is the CONSUMPTION
    // position (loop-top/terminal drain site), not the exact event frame;
    // the exact core clock is preserved per detail in `event_cycle` for
    // future clock-anchored attribution (R1-3).
    void note_scsi_event(const char* cycle, long pos, unsigned long long event_cycle,
                         unsigned scsi_event, unsigned command, unsigned lba,
                         unsigned status, int phase) {
        ++scsi_total_;
        if (scsi_event < (unsigned)config_.scsi_event_kinds) ++scsi_counts_[scsi_event];
        ++frame_scsi_;
        if (frame_scsi_ > scsi_lower_) scsi_lower_ = frame_scsi_;
        if (has_event_phase_ && phase != last_event_phase_) {
            ++event_phase_changes_;
            ++phase_changes_;
            keep_phase(cycle, pos, event_cycle, "event", last_event_phase_, phase);
        }
        last_event_phase_ = phase;
        has_event_phase_ = true;
        latch_cd_start(cycle, pos, "event", event_cycle);
        keep_scsi(cycle, pos, event_cycle, scsi_event, command, lba, status);
    }

    // Post-step/post-frame state read: sample-time. Load progress deltas are
    // sample-time observations; a phase delta here is AUXILIARY (it may miss
    // transitions fully inside one sampling interval). The previous
    // sample-time phase is tracked in last_sample_phase_ only, so event-time
    // entries can neither suppress nor invent a sample-time transition
    // (R1-1 separation). Latching cd_start here records time_base "sample";
    // the summary therefore distinguishes event-sourced from sample-sourced
    // first activity (R1-2).
    void note_snapshot(const char* cycle, long pos, int phase, unsigned load_sector,
                       unsigned load_count) {
        if (has_snapshot_ && (load_sector != last_load_sector_ || load_count != last_load_count_)) {
            ++load_updates_;
            latch_cd_start(cycle, pos, "sample", 0);
            if (!config_.commercial_output)
                keep_load(cycle, pos, load_sector, load_count);
        }
        if (has_snapshot_ && has_sample_phase_ && phase != last_sample_phase_) {
            ++sample_phase_changes_;
            ++phase_changes_;
            keep_phase(cycle, pos, 0, "sample", last_sample_phase_, phase);
        }
        if (!has_snapshot_ || phase >= 0) { last_sample_phase_ = phase; has_sample_phase_ = true; }
        last_load_sector_ = load_sector;
        last_load_count_ = load_count;
        has_snapshot_ = true;
    }

    // Sampling-interval boundary: closes the per-interval SCSI count used for
    // the per-interval maximum. The maximum is MEASURED only when the whole
    // run is gap-free and continuous (see summary); otherwise the largest
    // actually-read interval count is emitted separately as LOWER_BOUND.
    void note_interval_end() {
        if (frame_scsi_ > max_frame_scsi_) max_frame_scsi_ = frame_scsi_;
        frame_scsi_ = 0;
    }

    // Core entries were overwritten before being read in this span
    // (lost_count known exactly from TotalLogged deltas). SCSI entries among
    // the lost ones are unknowable: the SCSI maximum is NOT_MEASURED.
    void note_core_gap(unsigned long lost_count) {
        ++gap_spans_;
        lost_entries_ += lost_count;
    }

    // Counter discontinuity (unexpected reset/capacity change/retained-count
    // mismatch): which retained entries are new is unknown. Consumed nothing
    // more this interval; the window is NOT_OBTAINED for exact claims.
    void note_discontinuity() { discontinuous_ = true; }

    // First TABLE arrival position, fed by the probe core's own watch (C's
    // domain). Correspondence marker only, never a transfer claim.
    void note_table_arrival(const char* cycle, long pos) {
        if (table_arrived_) return;
        table_arrived_ = true;
        table_pos_ = pos;
        std::strncpy(table_cycle_, cycle, sizeof(table_cycle_) - 1);
    }

    bool continuous() const { return !discontinuous_; }
    bool gap_free() const { return gap_spans_ == 0 && !discontinuous_; }

    const char* cd_activity() const {
        if (!gap_free()) return "NOT_OBTAINED";
        return cd_started_ ? "CD_OBSERVED" : "ZERO_OBSERVED";
    }

    // Domain-tagged detail emission. `timeline_domain` is the caller's CAP
    // timeline ("cycle+step" or "cycle+frame+step"); every detail line is
    // tagged with the derived pos_domain ("step" or "frame") so consumers
    // cannot mistake a frame position for a step position (R1-2). The
    // no-argument form is retained for backward compatibility and emits no
    // pos_domain tag.
    void emit_details() const { emit_details_impl(nullptr); }
    void emit_details(const char* timeline_domain) const { emit_details_impl(timeline_domain); }
    void emit_details_impl(const char* timeline_domain) const {
        const char* pos_domain = nullptr;
        if (timeline_domain != nullptr)
            pos_domain = std::strstr(timeline_domain, "frame") != nullptr ? "frame" : "step";
        for (unsigned i = 0; i < kept_; ++i) {
            const FusedCdDetail& d = detail_[(begin_ + i) % config_.detail_cap];
            std::printf("CD_EVENT {\"kind\":\"%s\",\"time_base\":\"%s\",\"cycle\":\"%s\",\"pos\":%ld,",
                        d.kind, d.time_base, d.cycle, d.pos);
            if (pos_domain != nullptr) std::printf("\"pos_domain\":\"%s\",", pos_domain);
            if (!std::strcmp(d.kind, "scsi")) {
                // Command opcode + status metadata only; payload bytes are
                // never accepted or emitted by this module. LBA/param are
                // medium-specific and redacted in commercial_output (R1-5).
                if (config_.commercial_output)
                    std::printf("\"event_cycle\":%llu,\"scsi_event\":%u,\"command\":%u,\"status\":%u,",
                                d.event_cycle, d.scsi_event, d.command, d.status);
                else
                    std::printf("\"event_cycle\":%llu,\"scsi_event\":%u,\"command\":%u,\"lba\":%u,\"status\":%u,",
                                d.event_cycle, d.scsi_event, d.command, d.lba, d.status);
            } else if (!std::strcmp(d.kind, "phase")) {
                // Phase transitions carry the exact core clock when they were
                // observed event-time, and null when sample-time (R2-1). A
                // retained phase-only detail therefore still identifies its
                // clock basis even if the associated SCSI record was dropped.
                std::printf("\"phase_from\":%d,\"phase_to\":%d,\"phase_source\":\"%s\",",
                            d.phase_from, d.phase_to, d.time_base);
                if (!std::strcmp(d.time_base, "event"))
                    std::printf("\"event_cycle\":%llu,", d.event_cycle);
                else
                    std::printf("\"event_cycle\":null,");
            } else if (!std::strcmp(d.kind, "load")) {
                // Load details are local-only diagnostics and are not stored
                // in commercial_output (aggregates still count them). This
                // branch is unreachable in commercial mode by construction.
                std::printf("\"load_sector\":%u,\"load_count\":%u,", d.load_sector, d.load_count);
            } else {
                std::printf("\"evidence\":\"%s\"}\n", d.evidence);
                continue;
            }
            std::printf("\"evidence\":\"%s\"}\n", d.evidence);
        }
    }

    // Lossless aggregates (complete over every fed event) plus the kept-
    // listing accounting, the same-run correspondence triple, and fail-closed
    // status words. Phase-zero/end-state fields are auxiliary by contract.
    // F-integration overload (Wave10 Track C, P0): identical body, plus the
    // explicit emitting-cycle id so TABLE+CD lines share a common cycle id
    // on one run timeline. The single-argument form below is byte-identical
    // to Agent D's 79e4647 API and is left untouched; new callers use this
    // two-argument form. Delta recorded in the F-integration summary for
    // D/L review; D's ownership of the rest of this file is unchanged.
    void emit_summary(const char* timeline_domain, const char* cycle) const {
        std::printf("CD_SUMMARY {\"cycle\":\"%s\",", cycle);
        emit_summary_body(timeline_domain);
    }
    void emit_summary(const char* timeline_domain) const {
        std::printf("CD_SUMMARY {");
        emit_summary_body(timeline_domain);
    }
    void emit_summary_body(const char* timeline_domain) const {
        const bool exact = gap_free();
        const char* pos_domain =
            std::strstr(timeline_domain, "frame") != nullptr ? "frame" : "step";
        std::printf("\"timeline\":\"%s\",\"scsi_total\":%lu,\"scsi_counts\":[",
                    timeline_domain, scsi_total_);
        for (int i = 0; i < config_.scsi_event_kinds; ++i)
            std::printf("%s%lu", i ? "," : "", scsi_counts_[i]);
        // phase_changes is the MIXED sum (event + sample) retained as a plain
        // number for backward compatibility. It MUST NOT be used for onset
        // attribution (R1-1); use event_phase_changes / sample_phase_changes.
        std::printf("],\"phase_changes\":%lu,", phase_changes_);
        std::printf("\"event_phase_changes\":%lu,\"sample_phase_changes\":%lu,",
                    event_phase_changes_, sample_phase_changes_);
        std::printf("\"load_updates\":%lu,\"input_events\":%lu,",
                    load_updates_, input_events_);
        std::printf("\"max_interval_scsi\":");
        if (exact) std::printf("{\"status\":\"MEASURED\",\"value\":%lu}", max_frame_scsi_);
        else std::printf("{\"status\":\"NOT_MEASURED\"}");
        if (!exact)
            std::printf(",\"scsi_interval_lower_bound\":{\"status\":\"LOWER_BOUND\",\"value\":%lu}", scsi_lower_);
        std::printf(",\"gap_spans\":%lu,\"lost_entries\":%lu,\"discontinuous\":%s,",
                    gap_spans_, lost_entries_, discontinuous_ ? "true" : "false");
        std::printf("\"kept\":%u,\"kept_dropped\":%llu,\"detail_cap\":%u,",
                    kept_, kept_dropped_, config_.detail_cap);
        // cd_start is the FIRST CD ACTIVITY (consumption position), explicitly
        // NOT the strict #911 CD_ACCESS_STARTED onset. time_base records
        // which feed latched it ("event" = TRACE_SCSI entry, "sample" = load
        // delta); pos_domain derives from the emitting timeline. event_cycle
        // is the core clock for event-sourced latches, null for sample.
        std::printf("\"cd_activity\":\"%s\",\"cd_start\":", cd_activity());
        if (cd_started_) {
            std::printf("{\"cycle\":\"%s\",\"pos\":%ld,\"pos_domain\":\"%s\",\"time_base\":\"%s\"",
                        cd_start_cycle_, cd_start_pos_, pos_domain, cd_start_time_base_);
            if (!std::strcmp(cd_start_time_base_, "event"))
                std::printf(",\"event_cycle\":%llu}", cd_start_event_cycle_);
            else
                std::printf(",\"event_cycle\":null}");
        } else std::printf("null");
        // TABLE arrival is always step-indexed (probe core's own watch),
        // in both step and frame domains.
        std::printf(",\"table_arrival\":");
        if (table_arrived_) std::printf("{\"cycle\":\"%s\",\"pos\":%ld,\"pos_domain\":\"step\"}", table_cycle_, table_pos_);
        else std::printf("null");
        // Same-run correspondence only: co-location on one run timeline, never
        // a causal claim; never a cross-run comparison.
        std::printf(",\"correspondence\":{\"scope\":\"same_run_only\",\"causality\":\"NOT_CLAIMED\"},");
        std::printf("\"phase_zero_end_state\":\"AUXILIARY_ONLY\"}\n");
    }

private:
    static const unsigned kMaxDetail = 64;
    static const unsigned kMaxEventKinds = 16;

    // Returns false when detail_cap == 0 (aggregate accounting still
    // updated by the caller; only the listing drops the record). Callers
    // MUST check the return value before touching last_kept_ (R1-4).
    bool keep_common(const char* kind, const char* time_base, const char* cycle,
                     long pos, const char* evidence) {
        FusedCdDetail d;
        std::strncpy(d.kind, kind, sizeof(d.kind) - 1); d.kind[sizeof(d.kind) - 1] = '\0';
        std::strncpy(d.time_base, time_base, sizeof(d.time_base) - 1);
        d.time_base[sizeof(d.time_base) - 1] = '\0';
        std::strncpy(d.cycle, cycle, sizeof(d.cycle) - 1); d.cycle[sizeof(d.cycle) - 1] = '\0';
        d.pos = pos;
        d.event_cycle = 0;
        d.scsi_event = d.command = d.lba = d.status = 0;
        d.phase_from = d.phase_to = -1;
        d.load_sector = d.load_count = 0;
        std::strncpy(d.evidence, evidence, sizeof(d.evidence) - 1);
        d.evidence[sizeof(d.evidence) - 1] = '\0';
        if (config_.detail_cap == 0) { ++kept_dropped_; return false; }
        if (kept_ < config_.detail_cap) {
            detail_[(begin_ + kept_) % config_.detail_cap] = d;
            ++kept_;
            last_kept_ = &detail_[(begin_ + kept_ - 1) % config_.detail_cap];
        } else {
            detail_[begin_] = d;
            begin_ = (begin_ + 1) % config_.detail_cap;
            last_kept_ = &detail_[(begin_ + config_.detail_cap - 1) % config_.detail_cap];
            ++kept_dropped_;
        }
        return true;
    }

    void keep_scsi(const char* cycle, long pos, unsigned long long event_cycle,
                   unsigned scsi_event, unsigned command, unsigned lba, unsigned status) {
        if (!keep_common("scsi", "event", cycle, pos, "PRIMARY")) return;
        last_kept_->event_cycle = event_cycle;
        last_kept_->scsi_event = scsi_event;
        last_kept_->command = command;
        last_kept_->lba = lba;
        last_kept_->status = status;
    }

    void keep_phase(const char* cycle, long pos, unsigned long long event_cycle,
                    const char* time_base, int from, int to) {
        if (!keep_common("phase", time_base, cycle, pos, "AUXILIARY")) return;
        last_kept_->event_cycle = event_cycle;
        last_kept_->phase_from = from;
        last_kept_->phase_to = to;
    }

    void keep_load(const char* cycle, long pos, unsigned load_sector, unsigned load_count) {
        if (!keep_common("load", "sample", cycle, pos, "PRIMARY")) return;
        last_kept_->load_sector = load_sector;
        last_kept_->load_count = load_count;
    }

    void keep_input(const char* cycle, long pos) {
        keep_common("input", "sample", cycle, pos, "AUXILIARY");
    }

    // First CD ACTIVITY latch (not the strict #911 onset). time_base records
    // which feed fired first ("event" = TRACE_SCSI entry with its core
    // clock, "sample" = load-delta sighting with no core clock).
    void latch_cd_start(const char* cycle, long pos, const char* time_base,
                        unsigned long long event_cycle) {
        if (cd_started_) return;
        cd_started_ = true;
        cd_start_pos_ = pos;
        std::strncpy(cd_start_cycle_, cycle, sizeof(cd_start_cycle_) - 1);
        std::strncpy(cd_start_time_base_, time_base, sizeof(cd_start_time_base_) - 1);
        cd_start_time_base_[sizeof(cd_start_time_base_) - 1] = '\0';
        cd_start_event_cycle_ = event_cycle;
    }

    FusedCdTimelineConfig config_;
    FusedCdDetail detail_[kMaxDetail];
    unsigned begin_ = 0;
    unsigned kept_;
    unsigned long long kept_dropped_;
    FusedCdDetail* last_kept_ = nullptr;
    unsigned long scsi_counts_[kMaxEventKinds];
    unsigned long scsi_total_, phase_changes_, load_updates_, input_events_;
    unsigned long event_phase_changes_, sample_phase_changes_;
    unsigned long max_frame_scsi_, frame_scsi_, scsi_lower_;
    unsigned long gap_spans_, lost_entries_;
    bool discontinuous_;
    bool has_snapshot_;
    bool has_event_phase_, has_sample_phase_;
    int last_event_phase_, last_sample_phase_;
    unsigned last_load_sector_, last_load_count_;
    bool cd_started_;
    long cd_start_pos_;
    char cd_start_cycle_[8];
    char cd_start_time_base_[8];
    unsigned long long cd_start_event_cycle_;
    bool table_arrived_;
    long table_pos_;
    char table_cycle_[8];
    bool run_pressed_;
};

#endif
