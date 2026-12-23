#pragma once
#include <cstdint>
class IWatchdogClass {
 public:
  void begin(uint32_t us);
  void reload();
};
extern IWatchdogClass IWatchdog;
