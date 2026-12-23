// Arduino.h minimo per far girare lo sketch sul PC (simulatore della Octopus)
#pragma once
#include <cstdint>
#include <cstddef>
#include <cstdlib>
#include <cstring>
#include <cctype>
#include <cmath>
#include <algorithm>
#include <cstdio>

#ifndef ARDUINO
#define ARDUINO 10607
#endif
#define HSE_VALUE 12000000U
#define USBCON 1
#define USBD_USE_CDC 1

typedef bool boolean;
typedef uint8_t byte;
typedef int PinName;
#define HIGH 1
#define LOW 0
#define OUTPUT 1
#define INPUT 0
#define INPUT_PULLUP 2
#ifndef PI
#define PI 3.14159265358979f
#endif

#ifndef max
#define max(a, b) ((a) > (b) ? (a) : (b))
#endif
#ifndef min
#define min(a, b) ((a) < (b) ? (a) : (b))
#endif
#define constrain(amt, low, high) ((amt) < (low) ? (low) : ((amt) > (high) ? (high) : (amt)))

// Pin: numeri qualsiasi, purche' diversi
enum {
  PA0 = 1, PA8, PA13, PC1, PC13, PD4, PD12, PD13, PD14, PE0, PE5, PE9, PE10, PE12, PE13,
  PF0, PF1, PF9, PF10, PF11, PF12, PF13, PF14, PF15,
  PG0, PG1, PG2, PG3, PG4, PG5, PG6, PG9, PG10, PG11, PG12, PG13, PG14, PG15,
  N_PIN_SIM
};
#define digitalPinToPinName(p) ((PinName)(p))

void pinMode(uint32_t pin, uint32_t mode);
void digitalWrite(uint32_t pin, uint32_t val);
int digitalRead(uint32_t pin);
inline int digitalReadFast(PinName p) { return digitalRead((uint32_t)p); }
uint32_t millis();
uint32_t micros();
void delay(uint32_t ms);
void delayMicroseconds(uint32_t us);
inline void yield() {}

class Print {
 public:
  virtual ~Print() {}
  virtual size_t write(uint8_t) = 0;
  virtual size_t write(const uint8_t *b, size_t n) {
    size_t k = 0;
    while (n--) k += write(*b++);
    return k;
  }
  size_t print(const char *s) { return write((const uint8_t *)s, strlen(s)); }
  size_t print(char c) { return write((uint8_t)c); }
  size_t print(long v) { char b[24]; snprintf(b, sizeof b, "%ld", v); return print(b); }
  size_t print(unsigned long v) { char b[24]; snprintf(b, sizeof b, "%lu", v); return print(b); }
  size_t print(int v) { return print((long)v); }
  size_t print(unsigned int v) { return print((unsigned long)v); }
  size_t print(double v) { char b[32]; snprintf(b, sizeof b, "%.2f", v); return print(b); }
  size_t println() { return print("\r\n"); }
  template <typename T> size_t println(T v) { size_t n = print(v); return n + println(); }
};

class SimSerial {
 public:
  void begin(unsigned long) {}
  int available();
  int read();
  size_t write(const uint8_t *b, size_t n);
  int availableForWrite();
  bool dtr();
  void flush() {}
};
extern SimSerial Serial;

// Timer e PWM dei LED
struct TIM_TypeDef { int n; };
struct PinMap { int x; };
extern const PinMap PinMap_PWM[];
void *pinmap_peripheral(PinName pn, const PinMap *map);
uint32_t pinmap_function(PinName pn, const PinMap *map);
#define STM_PIN_CHANNEL(f) (f)
#define RESOLUTION_12B_COMPARE_FORMAT 12
class HardwareTimer {
 public:
  explicit HardwareTimer(TIM_TypeDef *t) : tim(t) {}
  void setPWM(uint32_t canale, uint32_t pin, uint32_t freq, uint32_t duty);
  void setCaptureCompare(uint32_t canale, uint32_t valore, int formato);
  TIM_TypeDef *tim;
};

// Registri e reset
extern uint32_t SystemCoreClock;
extern uint32_t sim_flag_reset;
#define RCC_FLAG_IWDGRST 1
#define RCC_FLAG_WWDGRST 2
#define RCC_FLAG_SFTRST 4
#define RCC_FLAG_LPWRRST 8
#define RCC_FLAG_PORRST 16
#define RCC_FLAG_BORRST 32
#define RCC_FLAG_PINRST 64
#define __HAL_RCC_GET_FLAG(f) ((sim_flag_reset & (f)) != 0)
#define __HAL_RCC_CLEAR_RESET_FLAGS() (sim_flag_reset = 0)
void NVIC_SystemReset();
