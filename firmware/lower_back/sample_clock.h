#pragma once
#include <stdint.h>

// Fractional microsecond scheduling: 60 slots per second, without drift.
// One acquisition per poll; missed slots are visible in sequence numbers.
class SampleClock {
 public:
  explicit SampleClock(uint32_t rate) : rate_(rate) {}
  void start(uint64_t now) { epoch_ = now; last_slot_ = 0; }
  uint64_t due(uint64_t now) {
    const uint64_t slot = ((now - epoch_) * rate_) / 1000000ULL;
    if (slot <= last_slot_) return 0;
    const uint64_t elapsed = slot - last_slot_;
    last_slot_ = slot;
    return elapsed;
  }
 private:
  uint32_t rate_;
  uint64_t epoch_ = 0;
  uint64_t last_slot_ = 0;
};
