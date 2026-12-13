/*
  octopus_colonna - BTT Octopus V1.1 (STM32F446ZE, quarzo 12 MHz)
  Una colonna: motore su MOTOR0 + finecorsa MIN (STOP_0, PG6) e MAX (STOP_6, PG14).
  Legge gia' tutti i 12 finecorsa delle 6 colonne (comando FC), per provare i cablaggi.
  Comandi via USB seriale dal Raspberry Pi (righe terminate da '\n').

  Comandi (maiuscole o minuscole):
    PING             -> PONG
    INFO             -> versione e clock
    STATUS           -> stato, posizione, finecorsa, driver
    EN 0|1           -> disabilita / abilita il driver
    MOVE <passi>     -> movimento relativo (+ verso MAX, - verso MIN)
    HOME             -> ricerca dello zero sul finecorsa MIN
    MISURA           -> dopo HOME: va verso MAX e misura la corsa
    GOTO <pos>       -> dopo HOME: va alla posizione assoluta
    STOP             -> ferma subito qualsiasi movimento
    VEL [passi/s]    -> velocita' massima di MOVE e GOTO (senza numero: mostra)
    ACC [passi/s2]   -> accelerazione di MOVE e GOTO (senza numero: mostra)
                        VEL e ACC non sono salvati: al riavvio tornano 800 e 400
    INVERTI          -> inverte il verso del motore (prova, non salvato)
    DFU              -> riavvia nel bootloader per caricare un nuovo firmware
                        senza jumper (vedi pi/flash_octopus.sh)
    LED <n> <v>      -> LED n della scenografia (1..4 = FAN0..FAN3) a luminosita' v (0..1000)
    FADE <n> <v> <ms>-> dissolvenza del LED n fino a v in ms millisecondi
    PULS <v> [ms]    -> luce del pulsante (FAN4) a v (0..1000), con dissolvenza opzionale
    PULS RESPIRO <ms>-> la luce del pulsante "respira" (1000 -> 100 -> 1000) con questo periodo
    FC               -> stato dei 12 finecorsa: "FC 1min=0 1max=0 ... 6max=0"
                        (0 = libero, 1 = premuto o filo staccato)
    (LED, FADE, PULS e FC funzionano anche mentre il motore si muove)

  Risposte: "ACK ..." all'avvio di un movimento, "OK ..." alla fine,
            "ERR ..." in caso di errore, "CORSA ..." dopo MISURA.

  Uscite ventola, jumper di tensione su 12V (MAI su V_FUSED per i LED eagle eye:
  sarebbero 24V):
    FAN0..FAN3 -> LED 1..4 della scenografia (eagle eye 12V)
    FAN4       -> luce del pulsante (LED 12-24V)
    FAN5       -> libera
  PWM hardware a 31 kHz (niente sfarfallio nei video), luminosita' percepita
  0..1000 con correzione gamma. LED della scenografia limitati all'80% del PWM
  per il calore; la luce del pulsante arriva al 100%.
  FAN2..FAN5 usano lo stesso timer (TIM4): un solo oggetto HardwareTimer.

  Finecorsa D2F-L cablati NC: COM -> GND, NC -> segnale (5V NON collegato).
  Non premuto = LOW. Premuto o filo staccato = HIGH (il motore si ferma).
  Mappa dei 12 finecorsa: i MIN (homing, lo zero) tutti sulle porte STOP,
  i MAX di 4 colonne sul connettore EXP1 (cavo flat + morsettiera):
    colonna 1: MIN STOP_0 (PG6)   MAX STOP_6 (PG14)
    colonna 2: MIN STOP_1 (PG9)   MAX STOP_7 (PG15)
    colonna 3: MIN STOP_2 (PG10)  MAX EXP1 pin 3 (PE9)
    colonna 4: MIN STOP_3 (PG11)  MAX EXP1 pin 4 (PE10)
    colonna 5: MIN STOP_4 (PG12)  MAX EXP1 pin 5 (PE12)
    colonna 6: MIN STOP_5 (PG13)  MAX EXP1 pin 6 (PE13)
  COM dei finecorsa su EXP1 -> EXP1 pin 9 (GND). EXP1 pin 10 (5V) non si usa.

  Impostazioni Arduino IDE (menu Strumenti):
    Scheda:            Generic STM32F4 series
    Board part number: Generic F446ZETx
    USB support:       CDC (generic 'Serial' supersede U(S)ART)
  Libreria: AccelStepper. Nella cartella: build_opt.h (-DHSE_VALUE=12000000U)
*/

#include <AccelStepper.h>

#if HSE_VALUE != 12000000U
#error "HSE_VALUE non e' 12 MHz: metti build_opt.h nella cartella dello sketch"
#endif

#if !defined(USBCON) || !defined(USBD_USE_CDC)
#error "In Strumenti scegli: USB support -> CDC (generic 'Serial' supersede U(S)ART)"
#endif

// ---------------------------------------------------------------------------
// Configurazione
// ---------------------------------------------------------------------------
const uint32_t PIN_STEP   = PF13;  // MOTOR0
const uint32_t PIN_DIR    = PF12;  // MOTOR0
const uint32_t PIN_EN     = PF14;  // MOTOR0, attivo basso
const uint32_t PIN_FC_MIN = PG6;   // STOP_0: colonna 1 MIN
const uint32_t PIN_FC_MAX = PG14;  // STOP_6: colonna 1 MAX
const uint32_t LED_STATUS = PA13;

// Tutti i finecorsa: [colonna][0 = MIN, 1 = MAX]
const uint8_t  N_COLONNE = 6;
const uint32_t PIN_FC[N_COLONNE][2] = {
  { PG6,  PG14 },   // colonna 1: STOP_0, STOP_6
  { PG9,  PG15 },   // colonna 2: STOP_1, STOP_7
  { PG10, PE9  },   // colonna 3: STOP_2, EXP1 pin 3
  { PG11, PE10 },   // colonna 4: STOP_3, EXP1 pin 4
  { PG12, PE12 },   // colonna 5: STOP_4, EXP1 pin 5
  { PG13, PE13 },   // colonna 6: STOP_5, EXP1 pin 6
};

const bool  INVERTI_DIR      = false;   // metti true se MOVE + va verso MIN
const float VEL_DEFAULT      = 800.0;   // passi/s all'accensione (comando VEL)
const float ACC_DEFAULT      = 400.0;   // passi/s^2 all'accensione (comando ACC)
const long  VEL_LIMITE       = 10000;   // massimo accettato da VEL (375 giri/min a 1/8)
const long  ACC_LIMITE       = 50000;   // massimo accettato da ACC
const float VEL_HOME_VELOCE  = 400.0;   // passi/s, prima ricerca del MIN
const float VEL_HOME_LENTA   = 100.0;   // passi/s, stacco e riavvicinamento
const float VEL_MISURA       = 400.0;   // passi/s, corsa verso MAX
const long  PASSI_STACCO     = 200;     // stacco dal MIN durante HOME
const long  PASSI_MARGINE    = 200;     // lo zero e' a questa distanza dal MIN
const long  PASSI_LIMITE     = 200000;  // sicurezza: HOME/MISURA oltre = errore

// LED della scenografia (eagle eye 12V) e luce del pulsante sulle uscite ventola
const uint32_t PIN_LED[]       = { PA8, PE5, PD12, PD13 };  // LED 1..4 = FAN0..FAN3
const uint8_t  N_LED           = 4;
const uint32_t PIN_PULSANTE    = PD14;           // FAN4: luce del pulsante (LED 12-24V)
const uint8_t  CANALE_PULS     = N_LED;          // canale PWM dopo i LED
const uint8_t  N_CANALI        = N_LED + 1;
const uint32_t LED_FREQ_HZ     = 31000;          // PWM sopra la soglia delle videocamere
const float    LED_GAMMA       = 2.2;            // correzione per l'occhio umano
const float    LED_MAX_DUTY    = 0.80;           // LED della scenografia: mai oltre l'80% (calore)
const float    PULS_MAX_DUTY   = 1.00;           // luce del pulsante: piena potenza
const float    RESPIRO_MIN     = 100.0;          // nel respiro la luce del pulsante non si spegne mai
const uint32_t LED_PERIODO_MS  = 5;              // aggiornamento delle dissolvenze

const char FW_VERSION[] = "octopus_colonna 1.6";

// ---------------------------------------------------------------------------
// Bootloader DFU senza jumper
// Il comando DFU scrive un valore "magico" nella SRAM di backup (non si cancella
// con un reset software) e riavvia il chip. All'avvio, prima di configurare
// il clock, se il valore e' presente lo si cancella e si salta al bootloader
// DFU interno (memoria di sistema 0x1FFF0000), come con il jumper BOOT0.
// ---------------------------------------------------------------------------
const uint32_t DFU_MAGIC = 0xB007DF00UL;
const uint32_t INDIRIZZO_BOOTLOADER = 0x1FFF0000UL;

static volatile uint32_t *flagDFU() {
  __HAL_RCC_PWR_CLK_ENABLE();
  HAL_PWR_EnableBkUpAccess();
  __HAL_RCC_BKPSRAM_CLK_ENABLE();
  return (volatile uint32_t *)BKPSRAM_BASE;
}

// Procedura indicata da ST per saltare al bootloader di sistema
static void saltaAlBootloader() {
  void (*avvioBootloader)(void);

  __disable_irq();
  SysTick->CTRL = 0;
  SysTick->LOAD = 0;
  SysTick->VAL = 0;
  HAL_RCC_DeInit();
  for (uint32_t i = 0; i < 8; i++) {
    NVIC->ICER[i] = 0xFFFFFFFF;
    NVIC->ICPR[i] = 0xFFFFFFFF;
  }
  __enable_irq();

  avvioBootloader = (void (*)(void))(*((uint32_t *)(INDIRIZZO_BOOTLOADER + 4)));
  __set_MSP(*(uint32_t *)INDIRIZZO_BOOTLOADER);
  avvioBootloader();
  while (1) {
  }
}

static void controllaRichiestaDFU() {
  volatile uint32_t *flag = flagDFU();
  if (*flag == DFU_MAGIC) {
    *flag = 0;
    saltaAlBootloader();
  }
}

// ---------------------------------------------------------------------------
// Clock: quarzo esterno 12 MHz -> SYSCLK 168 MHz, 48 MHz esatti per la USB
// ---------------------------------------------------------------------------
extern "C" void SystemClock_Config(void) {
  controllaRichiestaDFU();   // prima di tutto: richiesta di bootloader?

  RCC_OscInitTypeDef RCC_OscInitStruct = {};
  RCC_ClkInitTypeDef RCC_ClkInitStruct = {};
  RCC_PeriphCLKInitTypeDef PeriphClkInitStruct = {};

  __HAL_RCC_PWR_CLK_ENABLE();
  __HAL_PWR_VOLTAGESCALING_CONFIG(PWR_REGULATOR_VOLTAGE_SCALE1);

  RCC_OscInitStruct.OscillatorType = RCC_OSCILLATORTYPE_HSE;
  RCC_OscInitStruct.HSEState = RCC_HSE_ON;
  RCC_OscInitStruct.PLL.PLLState = RCC_PLL_ON;
  RCC_OscInitStruct.PLL.PLLSource = RCC_PLLSOURCE_HSE;
  RCC_OscInitStruct.PLL.PLLM = 6;              // 12 MHz / 6   = 2 MHz
  RCC_OscInitStruct.PLL.PLLN = 168;            // 2 MHz * 168  = 336 MHz (VCO)
  RCC_OscInitStruct.PLL.PLLP = RCC_PLLP_DIV2;  // 336 / 2      = 168 MHz (SYSCLK)
  RCC_OscInitStruct.PLL.PLLQ = 7;              // 336 / 7      = 48 MHz (USB)
  RCC_OscInitStruct.PLL.PLLR = 2;
  if (HAL_RCC_OscConfig(&RCC_OscInitStruct) != HAL_OK) {
    Error_Handler();
  }

  RCC_ClkInitStruct.ClockType = RCC_CLOCKTYPE_HCLK | RCC_CLOCKTYPE_SYSCLK |
                                RCC_CLOCKTYPE_PCLK1 | RCC_CLOCKTYPE_PCLK2;
  RCC_ClkInitStruct.SYSCLKSource = RCC_SYSCLKSOURCE_PLLCLK;
  RCC_ClkInitStruct.AHBCLKDivider = RCC_SYSCLK_DIV1;  // HCLK 168 MHz
  RCC_ClkInitStruct.APB1CLKDivider = RCC_HCLK_DIV4;   // APB1  42 MHz
  RCC_ClkInitStruct.APB2CLKDivider = RCC_HCLK_DIV2;   // APB2  84 MHz
  if (HAL_RCC_ClockConfig(&RCC_ClkInitStruct, FLASH_LATENCY_5) != HAL_OK) {
    Error_Handler();
  }

  PeriphClkInitStruct.PeriphClockSelection = RCC_PERIPHCLK_CLK48;
  PeriphClkInitStruct.Clk48ClockSelection = RCC_CLK48CLKSOURCE_PLLQ;
  if (HAL_RCCEx_PeriphCLKConfig(&PeriphClkInitStruct) != HAL_OK) {
    Error_Handler();
  }

  SystemCoreClock = 168000000UL;
  HAL_InitTick(TICK_INT_PRIORITY);
}

// ---------------------------------------------------------------------------
// Stato
// ---------------------------------------------------------------------------
AccelStepper motor(AccelStepper::DRIVER, PIN_STEP, PIN_DIR);

enum Stato { FERMO, MOVIMENTO, HOME_VELOCE, HOME_STACCO, HOME_LENTO, HOME_MARGINE, MISURA };
const char *NOMI_STATO[] = { "FERMO", "MOVIMENTO", "HOME_VELOCE", "HOME_STACCO",
                             "HOME_LENTO", "HOME_MARGINE", "MISURA" };

Stato stato = FERMO;
bool homed = false;
bool abilitato = false;
bool dirInvertita = INVERTI_DIR;
long corsa = -1;          // posizione massima utile per GOTO (-1 = non misurata)
long inizioFase = 0;      // posizione all'inizio della fase di HOME in corso
long velMax = (long)VEL_DEFAULT;   // passi/s per MOVE e GOTO
long accel = (long)ACC_DEFAULT;    // passi/s^2 per MOVE e GOTO

char rxBuf[64];
size_t rxLen = 0;
bool rxOverflow = false;

// ---------------------------------------------------------------------------
// Utilita'
// ---------------------------------------------------------------------------
bool fcMinPremuto() { return digitalRead(PIN_FC_MIN) == HIGH; }
bool fcMaxPremuto() { return digitalRead(PIN_FC_MAX) == HIGH; }

void abilita(bool on) {
  if (on) {
    motor.enableOutputs();
  } else {
    motor.disableOutputs();
  }
  abilitato = on;
}

// Ferma subito il motore mantenendo la posizione (azzera anche la velocita')
void fermaSubito() {
  motor.setCurrentPosition(motor.currentPosition());
}

void errore(const char *msg) {
  fermaSubito();
  if (stato >= HOME_VELOCE && stato <= HOME_MARGINE) {
    homed = false;
  }
  stato = FERMO;
  Serial.print("ERR ");
  Serial.print(msg);
  Serial.print(" pos=");
  Serial.println(motor.currentPosition());
}

bool leggiNumero(const char *s, long &out) {
  if (s == nullptr || *s == '\0') {
    return false;
  }
  char *fine;
  out = strtol(s, &fine, 10);
  return *fine == '\0';
}

// Legge n numeri interi separati da spazi (es. "1 500 2000")
bool leggiNumeri(const char *s, long *out, int n) {
  if (s == nullptr) {
    return false;
  }
  const char *p = s;
  for (int i = 0; i < n; i++) {
    char *fine;
    out[i] = strtol(p, &fine, 10);
    if (fine == p) {
      return false;          // manca un numero
    }
    p = fine;
  }
  while (*p == ' ') {
    p++;
  }
  return *p == '\0';         // niente dopo l'ultimo numero
}

// ---------------------------------------------------------------------------
// LED: PWM hardware sulle uscite ventola, dissolvenze non bloccanti
// ---------------------------------------------------------------------------
// Canali 0..N_LED-1 = LED della scenografia, canale CANALE_PULS = luce del pulsante
struct CanaleLed {
  HardwareTimer *timer;
  uint32_t canale;
  float maxDuty;     // frazione massima del PWM
  float valore;      // luminosita' attuale 0..1000
  float inizio;      // valore all'inizio della dissolvenza
  float obiettivo;   // valore finale della dissolvenza
  uint32_t t0;       // millis() all'inizio della dissolvenza
  uint32_t durata;   // durata della dissolvenza in ms (0 = nessuna)
};
CanaleLed led[N_CANALI];
uint32_t respiroPeriodo = 0;   // ms; 0 = luce del pulsante senza respiro
uint32_t respiroT0 = 0;

void ledApplica(uint8_t i) {
  float v = led[i].valore / 1000.0f;
  float duty = powf(v, LED_GAMMA) * led[i].maxDuty;
  uint32_t confronto = (uint32_t)(duty * 4095.0f + 0.5f);  // scala 12 bit
  led[i].timer->setCaptureCompare(led[i].canale, confronto,
                                  RESOLUTION_12B_COMPARE_FORMAT);
}

// Un solo oggetto HardwareTimer per ogni timer: FAN2..FAN5 condividono TIM4
HardwareTimer *timerPer(TIM_TypeDef *istanza) {
  static TIM_TypeDef *istanze[N_CANALI];
  static HardwareTimer *oggetti[N_CANALI];
  static uint8_t quanti = 0;
  for (uint8_t i = 0; i < quanti; i++) {
    if (istanze[i] == istanza) {
      return oggetti[i];
    }
  }
  HardwareTimer *t = new HardwareTimer(istanza);
  istanze[quanti] = istanza;
  oggetti[quanti] = t;
  quanti++;
  return t;
}

void ledInit() {
  for (uint8_t i = 0; i < N_CANALI; i++) {
    uint32_t pin = (i < N_LED) ? PIN_LED[i] : PIN_PULSANTE;
    PinName pn = digitalPinToPinName(pin);
    TIM_TypeDef *istanza = (TIM_TypeDef *)pinmap_peripheral(pn, PinMap_PWM);
    led[i].canale = STM_PIN_CHANNEL(pinmap_function(pn, PinMap_PWM));
    led[i].timer = timerPer(istanza);
    led[i].timer->setPWM(led[i].canale, pin, LED_FREQ_HZ, 0);
    led[i].maxDuty = (i < N_LED) ? LED_MAX_DUTY : PULS_MAX_DUTY;
    led[i].valore = led[i].inizio = led[i].obiettivo = 0;
    led[i].durata = 0;
    ledApplica(i);
  }
}

void ledImposta(uint8_t i, float valore, uint32_t durataMs) {
  if (durataMs == 0) {
    led[i].valore = led[i].obiettivo = valore;
    led[i].durata = 0;
    ledApplica(i);
  } else {
    led[i].inizio = led[i].valore;
    led[i].obiettivo = valore;
    led[i].t0 = millis();
    led[i].durata = durataMs;
  }
}

void ledAggiorna() {
  static uint32_t ultimo = 0;
  uint32_t ora = millis();
  if (ora - ultimo < LED_PERIODO_MS) {
    return;
  }
  ultimo = ora;
  if (respiroPeriodo > 0) {
    // parte dal massimo, scende a RESPIRO_MIN e risale: 0.5 + 0.5 cos
    float fase = (float)((ora - respiroT0) % respiroPeriodo) / (float)respiroPeriodo;
    float f = 0.5f + 0.5f * cosf(2.0f * PI * fase);
    led[CANALE_PULS].valore = RESPIRO_MIN + (1000.0f - RESPIRO_MIN) * f;
    ledApplica(CANALE_PULS);
  }
  for (uint8_t i = 0; i < N_CANALI; i++) {
    if (led[i].durata == 0) {
      continue;
    }
    uint32_t trascorso = ora - led[i].t0;
    if (trascorso >= led[i].durata) {
      led[i].valore = led[i].obiettivo;
      led[i].durata = 0;
    } else {
      float f = (float)trascorso / (float)led[i].durata;
      led[i].valore = led[i].inizio + (led[i].obiettivo - led[i].inizio) * f;
    }
    ledApplica(i);
  }
}

void stampaStato() {
  Serial.print("STATUS stato=");
  Serial.print(NOMI_STATO[stato]);
  Serial.print(" pos=");
  Serial.print(motor.currentPosition());
  Serial.print(" homed=");
  Serial.print(homed ? 1 : 0);
  Serial.print(" corsa=");
  Serial.print(corsa);
  Serial.print(" fcmin=");
  Serial.print(fcMinPremuto() ? 1 : 0);
  Serial.print(" fcmax=");
  Serial.print(fcMaxPremuto() ? 1 : 0);
  Serial.print(" en=");
  Serial.print(abilitato ? 1 : 0);
  Serial.print(" dirinv=");
  Serial.print(dirInvertita ? 1 : 0);
  Serial.print(" vel=");
  Serial.print(velMax);
  Serial.print(" acc=");
  Serial.print(accel);
  for (uint8_t i = 0; i < N_LED; i++) {
    Serial.print(" led");
    Serial.print(i + 1);
    Serial.print("=");
    Serial.print((long)(led[i].valore + 0.5f));
  }
  Serial.print(" puls=");
  Serial.print((long)(led[CANALE_PULS].valore + 0.5f));
  Serial.print(" respiro=");
  Serial.print((long)respiroPeriodo);
  Serial.println();
}

// ---------------------------------------------------------------------------
// Comandi
// ---------------------------------------------------------------------------
void handleCommand(char *cmd) {
  char *arg = strchr(cmd, ' ');
  if (arg != nullptr) {
    *arg = '\0';
    arg++;
    while (*arg == ' ') {
      arg++;
    }
  }
  for (char *p = cmd; *p; p++) {
    *p = (char)toupper((unsigned char)*p);
  }

  if (strcmp(cmd, "PING") == 0) {
    Serial.println("PONG");
    return;
  }
  if (strcmp(cmd, "INFO") == 0) {
    Serial.print(FW_VERSION);
    Serial.print(" clock=");
    Serial.println(SystemCoreClock);
    return;
  }
  if (strcmp(cmd, "STATUS") == 0) {
    stampaStato();
    return;
  }
  if (strcmp(cmd, "STOP") == 0) {
    bool eraInHome = (stato >= HOME_VELOCE && stato <= HOME_MARGINE);
    fermaSubito();
    if (eraInHome) {
      homed = false;
    }
    stato = FERMO;
    Serial.print("OK STOP pos=");
    Serial.println(motor.currentPosition());
    return;
  }

  // LED e luce del pulsante: ammessi anche durante i movimenti
  if (strcmp(cmd, "LED") == 0 || strcmp(cmd, "FADE") == 0) {
    bool fade = (strcmp(cmd, "FADE") == 0);
    long v[3] = { 0, 0, 0 };
    if (!leggiNumeri(arg, v, fade ? 3 : 2)) {
      Serial.println(fade ? "ERR USO: FADE <n> <0..1000> <ms>" : "ERR USO: LED <n> <0..1000>");
      return;
    }
    if (v[0] < 1 || v[0] > N_LED || v[1] < 0 || v[1] > 1000 || v[2] < 0) {
      Serial.print("ERR FUORI_RANGO (n 1..");
      Serial.print((long)N_LED);
      Serial.println(", valore 0..1000, ms >= 0)");
      return;
    }
    ledImposta((uint8_t)(v[0] - 1), (float)v[1], fade ? (uint32_t)v[2] : 0);
    Serial.print(fade ? "OK FADE " : "OK LED ");
    Serial.print(v[0]);
    Serial.print(" ");
    Serial.println(v[1]);
    return;
  }

  if (strcmp(cmd, "FC") == 0) {
    Serial.print("FC");
    for (uint8_t c = 0; c < N_COLONNE; c++) {
      Serial.print(" ");
      Serial.print((long)(c + 1));
      Serial.print("min=");
      Serial.print(digitalRead(PIN_FC[c][0]) == HIGH ? 1 : 0);
      Serial.print(" ");
      Serial.print((long)(c + 1));
      Serial.print("max=");
      Serial.print(digitalRead(PIN_FC[c][1]) == HIGH ? 1 : 0);
    }
    Serial.println();
    return;
  }

  if (strcmp(cmd, "PULS") == 0) {
    if (arg == nullptr || *arg == '\0') {
      Serial.println("ERR USO: PULS <0..1000> [ms] | PULS RESPIRO <ms>");
      return;
    }
    for (char *p = arg; *p; p++) {
      *p = (char)toupper((unsigned char)*p);
    }
    if (strncmp(arg, "RESPIRO", 7) == 0) {
      const char *resto = arg + 7;
      while (*resto == ' ') {
        resto++;
      }
      long periodo;
      if (!leggiNumero(resto, periodo) || periodo < 500 || periodo > 20000) {
        Serial.println("ERR USO: PULS RESPIRO <500..20000 ms>");
        return;
      }
      led[CANALE_PULS].durata = 0;            // ferma una dissolvenza in corso
      respiroPeriodo = (uint32_t)periodo;
      respiroT0 = millis();
      Serial.print("OK PULS RESPIRO ");
      Serial.println(periodo);
      return;
    }
    long v[2] = { 0, 0 };
    bool conDurata = leggiNumeri(arg, v, 2);
    if (!conDurata && !leggiNumeri(arg, v, 1)) {
      Serial.println("ERR USO: PULS <0..1000> [ms] | PULS RESPIRO <ms>");
      return;
    }
    if (v[0] < 0 || v[0] > 1000 || v[1] < 0) {
      Serial.println("ERR FUORI_RANGO (valore 0..1000, ms >= 0)");
      return;
    }
    respiroPeriodo = 0;
    ledImposta(CANALE_PULS, (float)v[0], conDurata ? (uint32_t)v[1] : 0);
    Serial.print("OK PULS ");
    Serial.println(v[0]);
    return;
  }

  // I comandi seguenti richiedono il motore fermo
  if (stato != FERMO) {
    Serial.println("ERR OCCUPATO (usa STOP)");
    return;
  }

  if (strcmp(cmd, "VEL") == 0 || strcmp(cmd, "ACC") == 0) {
    bool isVel = (strcmp(cmd, "VEL") == 0);
    long v;
    if (arg != nullptr && *arg != '\0') {
      long limite = isVel ? VEL_LIMITE : ACC_LIMITE;
      if (!leggiNumero(arg, v) || v < 10 || v > limite) {
        Serial.print(isVel ? "ERR USO: VEL <10.." : "ERR USO: ACC <10..");
        Serial.print(limite);
        Serial.println(">");
        return;
      }
      if (isVel) {
        velMax = v;
        motor.setMaxSpeed((float)velMax);
      } else {
        accel = v;
        motor.setAcceleration((float)accel);
      }
    }
    Serial.print(isVel ? "OK VEL " : "OK ACC ");
    Serial.println(isVel ? velMax : accel);
    return;
  }

  if (strcmp(cmd, "EN") == 0) {
    long v;
    if (!leggiNumero(arg, v) || (v != 0 && v != 1)) {
      Serial.println("ERR USO: EN 0|1");
      return;
    }
    abilita(v == 1);
    Serial.println(v == 1 ? "OK EN 1" : "OK EN 0");
    return;
  }

  if (strcmp(cmd, "MOVE") == 0) {
    long passi;
    if (!leggiNumero(arg, passi) || passi == 0) {
      Serial.println("ERR USO: MOVE <passi> (+ verso MAX, - verso MIN)");
      return;
    }
    if (passi < 0 && fcMinPremuto()) {
      Serial.println("ERR FC_MIN premuto: non vado verso MIN");
      return;
    }
    if (passi > 0 && fcMaxPremuto()) {
      Serial.println("ERR FC_MAX premuto: non vado verso MAX");
      return;
    }
    abilita(true);
    motor.move(passi);
    stato = MOVIMENTO;
    Serial.println("ACK MOVE");
    return;
  }

  if (strcmp(cmd, "GOTO") == 0) {
    long pos;
    if (!leggiNumero(arg, pos)) {
      Serial.println("ERR USO: GOTO <posizione>");
      return;
    }
    if (!homed) {
      Serial.println("ERR NON_HOMED (fai prima HOME)");
      return;
    }
    if (pos < 0 || (corsa >= 0 && pos > corsa)) {
      Serial.print("ERR FUORI_CORSA (0..");
      Serial.print(corsa);
      Serial.println(")");
      return;
    }
    abilita(true);
    motor.moveTo(pos);
    stato = MOVIMENTO;
    Serial.println("ACK GOTO");
    return;
  }

  if (strcmp(cmd, "HOME") == 0) {
    abilita(true);
    homed = false;
    motor.setCurrentPosition(0);
    inizioFase = 0;
    if (fcMinPremuto()) {
      motor.setSpeed(VEL_HOME_LENTA);   // gia' sul MIN: si stacca subito
      stato = HOME_STACCO;
    } else {
      motor.setSpeed(-VEL_HOME_VELOCE);
      stato = HOME_VELOCE;
    }
    Serial.println("ACK HOME");
    return;
  }

  if (strcmp(cmd, "MISURA") == 0) {
    if (!homed) {
      Serial.println("ERR NON_HOMED (fai prima HOME)");
      return;
    }
    if (fcMaxPremuto()) {
      Serial.println("ERR FC_MAX gia' premuto");
      return;
    }
    abilita(true);
    fermaSubito();
    motor.setSpeed(VEL_MISURA);
    stato = MISURA;
    Serial.println("ACK MISURA");
    return;
  }

  if (strcmp(cmd, "DFU") == 0) {
    abilita(false);
    respiroPeriodo = 0;
    for (uint8_t i = 0; i < N_CANALI; i++) {
      ledImposta(i, 0, 0);
    }
    Serial.println("OK DFU (riavvio nel bootloader)");
    Serial.flush();
    delay(200);
    *flagDFU() = DFU_MAGIC;
    NVIC_SystemReset();
    return;
  }

  if (strcmp(cmd, "INVERTI") == 0) {
    dirInvertita = !dirInvertita;
    motor.setPinsInverted(dirInvertita, false, true);
    homed = false;
    corsa = -1;
    Serial.print("OK INVERTI dirinv=");
    Serial.println(dirInvertita ? 1 : 0);
    return;
  }

  Serial.print("ERR SCONOSCIUTO ");
  Serial.println(cmd);
}

// ---------------------------------------------------------------------------
// Movimento (chiamato a ogni giro di loop, non blocca)
// ---------------------------------------------------------------------------
void aggiornaMovimento() {
  bool fcMin = fcMinPremuto();
  bool fcMax = fcMaxPremuto();

  switch (stato) {
    case FERMO:
      break;

    case MOVIMENTO: {
      long resto = motor.distanceToGo();
      if (resto < 0 && fcMin) {
        errore("FC_MIN raggiunto");
        break;
      }
      if (resto > 0 && fcMax) {
        errore("FC_MAX raggiunto");
        break;
      }
      motor.run();
      if (motor.distanceToGo() == 0) {
        stato = FERMO;
        Serial.print("OK pos=");
        Serial.println(motor.currentPosition());
      }
      break;
    }

    case HOME_VELOCE:
      if (fcMax && labs(motor.currentPosition()) > PASSI_STACCO) {
        errore("FC_MAX durante HOME: verso invertito (usa INVERTI) o MAX scollegato?");
        break;
      }
      if (fcMin) {
        fermaSubito();
        inizioFase = motor.currentPosition();
        motor.setSpeed(VEL_HOME_LENTA);
        stato = HOME_STACCO;
        break;
      }
      if (labs(motor.currentPosition()) > PASSI_LIMITE) {
        errore("HOME: MIN non trovato");
        break;
      }
      motor.runSpeed();
      break;

    case HOME_STACCO:
      if (motor.currentPosition() - inizioFase >= PASSI_STACCO) {
        if (fcMin) {
          errore("FC_MIN resta premuto: filo staccato o finecorsa bloccato?");
          break;
        }
        fermaSubito();
        inizioFase = motor.currentPosition();
        motor.setSpeed(-VEL_HOME_LENTA);
        stato = HOME_LENTO;
        break;
      }
      motor.runSpeed();
      break;

    case HOME_LENTO:
      if (fcMin) {
        // Punto di intervento del MIN: lo zero sara' PASSI_MARGINE piu' avanti
        motor.setCurrentPosition(-PASSI_MARGINE);
        motor.setSpeed(VEL_HOME_LENTA);
        stato = HOME_MARGINE;
        break;
      }
      if (inizioFase - motor.currentPosition() > 3 * PASSI_STACCO) {
        errore("HOME: MIN non ritrovato nel riavvicinamento");
        break;
      }
      motor.runSpeed();
      break;

    case HOME_MARGINE:
      if (motor.currentPosition() >= 0) {
        fermaSubito();
        homed = true;
        stato = FERMO;
        Serial.println("OK HOME pos=0");
        break;
      }
      motor.runSpeed();
      break;

    case MISURA:
      if (fcMax) {
        long trigger = motor.currentPosition();
        fermaSubito();
        corsa = trigger - PASSI_MARGINE;   // stesso margine dello zero
        stato = FERMO;
        Serial.print("CORSA max_trigger=");
        Serial.print(trigger);
        Serial.print(" utile=");
        Serial.println(corsa);
        break;
      }
      if (fcMin) {
        errore("FC_MIN durante MISURA");
        break;
      }
      if (motor.currentPosition() > PASSI_LIMITE) {
        errore("MISURA: MAX non trovato");
        break;
      }
      motor.runSpeed();
      break;
  }
}

// ---------------------------------------------------------------------------
// Seriale (non bloccante)
// ---------------------------------------------------------------------------
void readSerial() {
  while (Serial.available() > 0) {
    char c = (char)Serial.read();
    if (c == '\r') {
      continue;
    }
    if (c == '\n') {
      rxBuf[rxLen] = '\0';
      if (rxOverflow) {
        Serial.println("ERR TOO_LONG");
      } else if (rxLen > 0) {
        handleCommand(rxBuf);
      }
      rxLen = 0;
      rxOverflow = false;
    } else if (rxLen < sizeof(rxBuf) - 1) {
      rxBuf[rxLen++] = c;
    } else {
      rxOverflow = true;
    }
  }
}

void updateLed() {
  static uint32_t last = 0;
  static bool on = false;
  uint32_t periodo = (stato == FERMO) ? 500 : 100;   // veloce durante i movimenti
  uint32_t now = millis();
  if (now - last >= periodo) {
    last = now;
    on = !on;
    digitalWrite(LED_STATUS, on ? HIGH : LOW);
  }
}

// ---------------------------------------------------------------------------
void setup() {
  pinMode(LED_STATUS, OUTPUT);
  for (uint8_t c = 0; c < N_COLONNE; c++) {      // comprende MIN e MAX della colonna 1
    pinMode(PIN_FC[c][0], INPUT_PULLUP);
    pinMode(PIN_FC[c][1], INPUT_PULLUP);
  }

  motor.setPinsInverted(dirInvertita, false, true);  // EN attivo basso
  motor.setEnablePin(PIN_EN);
  motor.setMinPulseWidth(2);
  motor.setMaxSpeed((float)velMax);
  motor.setAcceleration((float)accel);
  abilita(false);   // all'accensione il driver resta spento
  ledInit();        // LED spenti all'accensione

  Serial.begin(115200);
}

void loop() {
  readSerial();
  aggiornaMovimento();
  ledAggiorna();
  updateLed();
}
