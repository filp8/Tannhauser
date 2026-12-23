// Simulatore della Octopus: fa girare lo sketch vero sul PC, con sei carrelli
// simulati (passi, finecorsa MIN con isteresi, battute) e la seriale
// su una pseudo-tty. Il tempo puo' scorrere piu' veloce (--scala).
//
// Uso: octosim --link /tmp/octopus --scala 1 [--giro us] [--col c:L:p0[:nm][:inv]] ...
//   c  colonna 1..6, L distanza dal punto di intervento del MIN alla battuta
//   in alto (passi), p0 posizione iniziale del carrello (passi dal MIN),
//   nm finecorsa MIN non collegato (legge sempre premuto, come un NC con il
//   filo staccato), inv motore cablato al contrario.
// Oltre le battute (MIN - 400, L) il carrello non si muove e conta un "urto".
//   giro  durata minima di un giro di loop(): il PC e' molto piu' veloce della
//   scheda, e senza questa attesa i passi non sono mai in ritardo.
// Righe "#SIM ..." sulla seriale sono comandi al simulatore, non al firmware.
#include <fcntl.h>
#include <pty.h>
#include <termios.h>
#include <unistd.h>

#include <chrono>
#include <cstdio>
#include <random>
#include <string>
#include <vector>

#include "Arduino.h"
#include "IWatchdog.h"
#undef min
#undef max

void setup();
void loop();

SimSerial Serial;
IWatchdogClass IWatchdog;
uint32_t SystemCoreClock = 168000000;
uint32_t sim_flag_reset = RCC_FLAG_PORRST | RCC_FLAG_PINRST;
const PinMap PinMap_PWM[1] = {{0}};

static double scala = 1.0;
static double giro = 0;               // s
static std::chrono::steady_clock::time_point t0;
static int fd_master = -1;
static std::mt19937 rng(12345);

static double tempo_s() {
  std::chrono::duration<double> d = std::chrono::steady_clock::now() - t0;
  return d.count() * scala;
}
uint32_t micros() { return (uint32_t)(uint64_t)(tempo_s() * 1e6); }
uint32_t millis() { return (uint32_t)(uint64_t)(tempo_s() * 1e3); }
void delayMicroseconds(uint32_t us) {
  double fine = tempo_s() + us / 1e6;
  while (tempo_s() < fine) {
  }
}
void delay(uint32_t ms) { delayMicroseconds(ms * 1000); }

// ---- meccanica -------------------------------------------------------------
struct Carrello {
  int step, dir, en, fmin;
  long L = 60000;     // battuta in alto (il punto di intervento del MIN e' a 0)
  long p = 20000;     // posizione fisica in passi
  bool ncMin = false, motoreInv = false;
  int forzaMin = -1;
  bool premMin = false;
  long sogliaMin = 0;
  long passi = 0, urti = 0;
  double ultimoPasso = -1, minIntervallo = 1e9;
};
static Carrello car[6];
static int livello[N_PIN_SIM];
static const long ISTERESI = 30;      // corsa differenziale del microswitch
static const long OLTRECORSA = 400;   // sotto il punto di intervento del MIN, poi il carrello sbatte

static void aggiornaFinecorsa(Carrello &k) {
  std::uniform_int_distribution<int> rumore(-2, 2);
  if (!k.premMin && k.p <= k.sogliaMin) { k.premMin = true; }
  else if (k.premMin && k.p >= k.sogliaMin + ISTERESI) { k.premMin = false; k.sogliaMin = rumore(rng); }
}

void pinMode(uint32_t, uint32_t) {}
void digitalWrite(uint32_t pin, uint32_t val) {
  int prima = livello[pin];
  livello[pin] = val ? 1 : 0;
  if (!(prima == 0 && val)) return;
  for (auto &k : car) {
    if ((int)pin != k.step) continue;
    if (livello[k.en] != 0) return;   // driver disabilitato: nessun passo
    double t = tempo_s();
    if (k.ultimoPasso >= 0) k.minIntervallo = std::min(k.minIntervallo, t - k.ultimoPasso);
    k.ultimoPasso = t;
    k.passi++;
    bool su = (livello[k.dir] != 0) != k.motoreInv;
    long nuovo = k.p + (su ? 1 : -1);
    if (nuovo < -OLTRECORSA || nuovo > k.L) { k.urti++; return; }
    k.p = nuovo;
    aggiornaFinecorsa(k);
  }
}
int digitalRead(uint32_t pin) {
  for (auto &k : car) {
    if ((int)pin == k.fmin) return k.forzaMin >= 0 ? k.forzaMin : (k.ncMin || k.premMin);
  }
  return livello[pin];
}

// ---- LED -------------------------------------------------------------------
static TIM_TypeDef timers[N_PIN_SIM];
static uint32_t duty[N_PIN_SIM];
void *pinmap_peripheral(PinName pn, const PinMap *) { return &timers[pn]; }
uint32_t pinmap_function(PinName pn, const PinMap *) { return (uint32_t)pn; }
void HardwareTimer::setPWM(uint32_t, uint32_t, uint32_t, uint32_t) {}
void HardwareTimer::setCaptureCompare(uint32_t canale, uint32_t valore, int) { duty[canale] = valore; }

// ---- watchdog e reset ------------------------------------------------------
static double ultimoReload = 0;
static bool iwdgAttivo = false;
void IWatchdogClass::begin(uint32_t) { iwdgAttivo = true; ultimoReload = tempo_s(); }
void IWatchdogClass::reload() {
  double t = tempo_s();
  if (iwdgAttivo && t - ultimoReload > 2.0) {
    fprintf(stderr, "t=%.6f SIM IWDG: loop fermo per %.3f s\n", t, t - ultimoReload);
  }
  ultimoReload = t;
}
void NVIC_SystemReset() {
  fprintf(stderr, "t=%.6f SIM RESET (DFU)\n", tempo_s());
  exit(3);
}

// ---- seriale ---------------------------------------------------------------
static std::string rx, riga_in, riga_out;
static void rispostaSim(const std::string &s) {
  std::string r = "#SIM " + s + "\r\n";
  if (write(fd_master, r.data(), r.size()) < 0) {}
}
static void comandoSim(const std::string &cmd) {
  char a[32] = "";
  int c = 0, v = 0;
  if (cmd == "fis") {
    std::string s = "fis";
    for (auto &k : car) s += " " + std::to_string(k.p);
    s += " urti=";
    for (auto &k : car) s += std::to_string(k.urti) + ",";
    rispostaSim(s);
  } else if (cmd == "vmax") {
    std::string s = "vmax";
    for (auto &k : car) s += " " + std::to_string(k.minIntervallo < 1e8 ? (long)(1.0 / k.minIntervallo) : 0);
    rispostaSim(s);
  } else if (cmd == "led") {
    char s[96];
    snprintf(s, sizeof s, "led %u,%u,%u,%u puls=%u", duty[PA8], duty[PE5], duty[PD12], duty[PD13], duty[PD14]);
    rispostaSim(s);
  } else if (sscanf(cmd.c_str(), "forza %d %31s %d", &c, a, &v) == 3 && c >= 1 && c <= 6 &&
             strcmp(a, "min") == 0) {
    car[c - 1].forzaMin = v;
    rispostaSim("ok");
  } else if (sscanf(cmd.c_str(), "sposta %d %d", &c, &v) == 2 && c >= 1 && c <= 6) {
    car[c - 1].p += v;   // qualcuno spinge il carrello a motore spento
    aggiornaFinecorsa(car[c - 1]);
    rispostaSim("ok");
  } else if (cmd == "tempo") {
    rispostaSim("tempo " + std::to_string(tempo_s()));
  } else {
    rispostaSim("? " + cmd);
  }
}
static void leggiPty() {
  char buf[256];
  ssize_t n = ::read(fd_master, buf, sizeof buf);
  for (ssize_t i = 0; i < n; i++) {
    char ch = buf[i];
    riga_in += ch;
    if (ch == '\n') {
      std::string r = riga_in.substr(0, riga_in.size() - 1);
      if (!r.empty() && r.back() == '\r') r.pop_back();
      riga_in.clear();
      fprintf(stderr, "t=%.6f < %s\n", tempo_s(), r.c_str());
      if (r.rfind("#SIM ", 0) == 0) comandoSim(r.substr(5));
      else rx += r + "\n";
    }
  }
}
int SimSerial::available() {
  if (rx.empty()) leggiPty();
  return (int)rx.size();
}
int SimSerial::read() {
  if (rx.empty()) return -1;
  int c = (unsigned char)rx[0];
  rx.erase(0, 1);
  return c;
}
size_t SimSerial::write(const uint8_t *b, size_t n) {
  for (size_t i = 0; i < n; i++) {
    riga_out += (char)b[i];
    if (b[i] == '\n') {
      std::string r = riga_out;
      while (!r.empty() && (r.back() == '\n' || r.back() == '\r')) r.pop_back();
      int c = 0;
      const char *pc = strstr(r.c_str(), " c=");
      if (r.rfind("EV ", 0) == 0 && pc && sscanf(pc, " c=%d", &c) == 1 && c >= 1 && c <= 6)
        fprintf(stderr, "t=%.6f > %s  [fis=%ld]\n", tempo_s(), r.c_str(), car[c - 1].p);
      else
        fprintf(stderr, "t=%.6f > %s\n", tempo_s(), r.c_str());
      riga_out.clear();
    }
  }
  ssize_t k = ::write(fd_master, b, n);
  return k < 0 ? 0 : (size_t)k;
}
int SimSerial::availableForWrite() { return 64; }   // come un pacchetto USB alla volta
bool SimSerial::dtr() { return true; }

// ---- avvio -----------------------------------------------------------------
int main(int argc, char **argv) {
  const char *link = "/tmp/octopus";
  const int pin[6][4] = {
      {PF13, PF12, PF14, PG6}, {PG0, PG1, PF15, PG9}, {PF11, PG3, PG5, PG10},
      {PG4, PC1, PA0, PG11},   {PF9, PF10, PG2, PG12}, {PC13, PF0, PF1, PG13}};
  for (int c = 0; c < 6; c++) {
    car[c].step = pin[c][0]; car[c].dir = pin[c][1]; car[c].en = pin[c][2];
    car[c].fmin = pin[c][3];
    car[c].L = c < 4 ? 61000 : 81000;     // le due colonne lunghe sono la 5 e la 6
    car[c].p = 5000 + 7000 * c;
  }
  for (int i = 1; i < argc; i++) {
    std::string a = argv[i];
    if (a == "--link" && i + 1 < argc) link = argv[++i];
    else if (a == "--scala" && i + 1 < argc) scala = atof(argv[++i]);
    else if (a == "--giro" && i + 1 < argc) giro = atof(argv[++i]) / 1e6;
    else if (a == "--col" && i + 1 < argc) {
      int c; long L, p0; char resto[32] = "";
      if (sscanf(argv[++i], "%d:%ld:%ld%31s", &c, &L, &p0, resto) >= 3 && c >= 1 && c <= 6) {
        car[c - 1].L = L; car[c - 1].p = p0;
        car[c - 1].ncMin = strstr(resto, ":nm") != nullptr;
        car[c - 1].motoreInv = strstr(resto, ":inv") != nullptr;
      }
    }
  }
  for (auto &k : car) { livello[k.en] = 1; aggiornaFinecorsa(k); }
  int fd_slave;
  char nome[128];
  struct termios tio;
  cfmakeraw(&tio);
  if (openpty(&fd_master, &fd_slave, nome, &tio, nullptr) < 0) { perror("openpty"); return 1; }
  fcntl(fd_master, F_SETFL, O_NONBLOCK);
  unlink(link);
  if (symlink(nome, link) < 0) { perror("symlink"); return 1; }
  fprintf(stderr, "SIM pronto su %s (%s), scala %.1f\n", link, nome, scala);
  t0 = std::chrono::steady_clock::now();
  setup();
  for (;;) {
    double fine = tempo_s() + giro;
    loop();
    while (tempo_s() < fine) {
    }
  }
}
