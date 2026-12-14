#include <cassert>
#include <initializer_list>
#include "../firmware/left_leg/sample_clock.h"

int main() {
  for (unsigned rate : {1U, 50U, 60U}) {
    SampleClock clock(rate);
    clock.start(12345);
    uint64_t count = 0;
    for (uint64_t us = 0; us <= 10000000; ++us) {
      uint64_t n = clock.due(12345 + us);
      assert(n <= 1);
      count += n;
      if (us % 1000000 == 0) assert(count == us / 1000000 * rate);
    }
  }
  SampleClock late(60);
  late.start(0);
  assert(late.due(16666) == 0);
  assert(late.due(16667) == 1);
  assert(late.due(16667) == 0);
  assert(late.due(100000) == 5);
  assert(late.due(100000) == 0);
}
