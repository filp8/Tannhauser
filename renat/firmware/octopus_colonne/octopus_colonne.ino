/*
  octopus_colonne - BTT Octopus V1.1 (STM32F446ZE, quarzo 12 MHz)
  Sei colonne: motori su MOTOR0..MOTOR5 (driver TMC2209 in STEP/DIR, 1/8 di
  micropasso), UN SOLO finecorsa per colonna (MIN), 4 LED della scenografia e
  luce del pulsante. Comandi via USB seriale dal Raspberry Pi (righe terminate da '\n').

  Versione 3: niente finecorsa MAX e niente EXP1. Il lato MAX e' protetto dalla
  corsa di ogni colonna, che il Pi manda all'avvio con CORSA (dal suo config.yaml):
  senza corsa nota GOTO viene rifiutato e MOVE verso MAX fa al massimo 4 mm.
  La versione 2.1, con MIN e MAX, resta nella storia git.

  Colonne: numeri da 1 a 6. Dove e' scritto [col] si puo' dare:
    3        una colonna
    1,2,5    piu' colonne
    *        tutte (anche omettendo [col], dove e' indicato)

  Comandi (maiuscole o minuscole):
    PING                  -> PONG
    INFO                  -> versione, clock, numero di colonne, margine dello zero
                             (passi) e finecorsa=MIN
    STATUS                -> stato di tutte le colonne in una riga (vedi sotto)
    FC                    -> stato dei 6 finecorsa MIN: "FC 1min=0 2min=0 ... 6min=0"
                             (0 = libero, 1 = premuto o filo staccato)
    EN [col] 0|1          -> disabilita / abilita i driver (senza col: tutti)
    MOVE <c> <passi>      -> movimento relativo (+ verso MAX, - verso MIN).
                             Verso MAX: fino alla corsa se la colonna e' homed e la
                             corsa e' nota, altrimenti al massimo 1600 passi (4 mm)
    GOTO <c> <pos> [ms]   -> dopo HOME e con la corsa nota: posizione assoluta 0..corsa.
                             Con ms la velocita' e' calcolata perche' il movimento duri
                             ms millisecondi, con l'accelerazione ACC della colonna
    HOME [col]            -> ricerca dello zero sul MIN (senza col: tutte insieme):
                             avvicinamento a 4000 passi/s (10 mm/s), poi stacco e
                             riavvicinamento lento a 100 passi/s; lo zero e' 800 passi
                             (2 mm) dopo il punto di scatto. Se il MIN non arriva entro
                             la distanza attesa -> errore: colonna gia' homed pos + 8 mm,
                             altrimenti corsa + 8 mm (senza corsa nota: 258 mm)
    STOP [col]            -> ferma subito (senza col: tutte)
    VEL                   -> mostra le velocita' di MOVE e GOTO senza ms (passi/s)
    VEL <col> <v>         -> imposta la velocita' (10..10000, all'avvio 800)
    ACC                   -> mostra le accelerazioni (passi/s^2)
    ACC <col> <a>         -> imposta l'accelerazione (10..50000, all'avvio 4000),
                             usata anche da GOTO con ms
    CORSA                 -> mostra le corse utili (-1 = non nota, cosi' all'avvio)
    CORSA <c> <passi>     -> imposta la corsa utile (0..100000, -1 = non nota).
                             La manda il Pi dal config.yaml; si misura con
                             pi/misura_corsa.py
    INVERTI <col> [0|1]   -> verso del motore: senza valore lo inverte, con 0|1 lo imposta
    PROVA <c> <passi>     -> collaudo dello slot: movimento SENZA finecorsa,
                             al massimo 3200 passi e 1600 passi/s
    WD [ms]               -> watchdog del collegamento: mostra / imposta (0 = spento,
                             500..60000). All'avvio 5000.
    LED <n> <v>           -> LED n della scenografia (1..4 = FAN0..FAN3) a luminosita' v (0..1000)
    FADE <n> <v> <ms>     -> dissolvenza del LED n fino a v in ms millisecondi
    PULS <v> [ms]         -> luce del pulsante (FAN4) a v (0..1000), con dissolvenza opzionale
    PULS RESPIRO <ms>     -> la luce del pulsante "respira" (1000 -> 100 -> 1000)
    DIAG                  -> giri del loop al secondo, giro piu' lungo in us e byte
                             di uscita persi, dall'ultimo DIAG (poi azzera)
    DFU                   -> ferma tutto e riavvia nel bootloader (vedi pi/flash_octopus.sh)

  Risposte: a ogni riga ricevuta corrisponde una sola riga di risposta, nell'ordine:
    "OK ...", "PONG", "STATUS ...", "FC ...", "octopus_colonne ..." (INFO)
    "ACK <CMD> c=<colonne> ..." quando parte un movimento
    "ERR ..." se il comando non e' accettato (nessuna colonna si muove)
  Eventi: righe che arrivano quando un movimento finisce, in qualunque momento:
    EV FINE c=3 pos=1234                       MOVE, GOTO o PROVA arrivato
    EV HOME c=3 pos=0                          homing riuscito
    EV STOP c=3 pos=1234                       fermato dal comando STOP
    EV ERR c=3 pos=1234 <testo>                errore: finecorsa, homing, silenzio del Pi

  STATUS: una riga, valori per colonna separati da virgole (colonne 1..6):
    STATUS stato=FERMO,... pos=... homed=... corsa=... fcmin=... en=... dirinv=...
           vel=... acc=... led=l1,l2,l3,l4 puls=.. respiro=.. wd=..
           uptime=<s> reset=<causa dell'ultimo riavvio>

  Sicurezza:
    - All'avvio gli EN di tutti e otto gli slot (MOTOR0..MOTOR7) sono alti:
      nessun driver abilitato.
    - Lato MIN: il finecorsa ferma ogni movimento verso MIN (anche un filo
      staccato, con il cablaggio NC). Se scatta durante un movimento verso MAX
      partito con il MIN libero: errore (verso del motore invertito, o filo
      staccato se la colonna ha gia' fatto HOME).
    - Lato MAX: nessun finecorsa. GOTO e MOVE non superano la corsa; senza
      corsa nota GOTO e' rifiutato e MOVE verso MAX fa al massimo 4 mm.
      HOME si ferma con errore se non trova il MIN entro la distanza attesa.
      ATTENZIONE: con il verso del motore invertito HOME porta il carrello
      contro la battuta lato MAX. Per una colonna nuova, prima del primo HOME
      controllare il verso con un MOVE di pochi mm verso MIN (pi/misura_corsa.py
      lo fa da solo); poi il Pi lo reimposta dal config.yaml a ogni avvio.
    - Watchdog interno (IWDG, 2 s): se il firmware si blocca la scheda si
      riavvia con i motori disabilitati; STATUS mostra reset=IWDG e homed=0,
      e le corse tornano -1 (il Pi le rimanda).
    - Watchdog del collegamento (WD, 5 s): se dal Pi non arriva nessuna riga
      per quel tempo, le colonne in movimento si fermano (EV ERR ... SILENZIO)
      e la luce del pulsante si spegne. Il Pi deve quindi mandare qualcosa
      (anche PING) almeno ogni secondo o due. Per le prove a mano con miniterm:
      WD 0.
    - L'uscita seriale non blocca mai il loop dei motori (coda di 2 KB).

  Pin dei driver (STEP/DIR/EN, EN attivo basso) e finecorsa:
    colonna 1: MOTOR0    PF13/PF12/PF14   MIN STOP_0 (PG6)
    colonna 2: MOTOR1    PG0/PG1/PF15     MIN STOP_1 (PG9)
    colonna 3: MOTOR2_1  PF11/PG3/PG5     MIN STOP_2 (PG10)
    colonna 4: MOTOR3    PG4/PC1/PA0      MIN STOP_3 (PG11)
    colonna 5: MOTOR4    PF9/PF10/PG2     MIN STOP_4 (PG12)
    colonna 6: MOTOR5    PC13/PF0/PF1     MIN STOP_5 (PG13)
    MOTOR6 (EN PD4) e MOTOR7 (EN PE0): non usati, sempre disabilitati.
    STOP_6, STOP_7 ed EXP1 non si usano piu'.
  Finecorsa D2F-L cablati NC: COM -> GND, NC -> segnale (5V NON collegato).
  Non premuto = LOW. Premuto o filo staccato = HIGH (il motore si ferma).

  Uscite ventola, jumper di tensione su 12V (MAI su V_FUSED per i LED eagle eye):
    FAN0..FAN3 -> LED 1..4 della scenografia, FAN4 -> luce del pulsante, FAN5 libera.
  PWM hardware a 31 kHz, luminosita' 0..1000 con correzione gamma; LED della
  scenografia limitati all'80% del PWM per il calore.

  Impostazioni Arduino IDE (menu Strumenti):
    Scheda:            Generic STM32F4 series
    Board part number: Generic F446ZETx
    USB support:       CDC (generic 'Serial' supersede U(S)ART)
  Libreria: AccelStepper. Nella cartella: build_opt.h (-DHSE_VALUE=12000000U)
*/

#include <AccelStepper.h>
#include <IWatchdog.h>

#if HSE_VALUE != 12000000U
#error "HSE_VALUE non e' 12 MHz: metti build_opt.h nella cartella dello sketch"
#endif

#if !defined(USBCON) || !defined(USBD_USE_CDC)
#error "In Strumenti scegli: USB support -> CDC (generic 'Serial' supersede U(S)ART)"
#endif

// ---------------------------------------------------------------------------
// Configurazione
// ---------------------------------------------------------------------------
const char FW_VERSION[] = "octopus_colonne 3.1";

const uint8_t N_COLONNE = 6;
const uint8_t TUTTE     = (1 << N_COLONNE) - 1;   // maschera di tutte le colonne

struct PinColonna {
  uint32_t step, dir, en;   // driver
  uint32_t fcMin;           // finecorsa MIN (l'unico)
};
const PinColonna PIN_COL[N_COLONNE] = {
  { PF13, PF12, PF14, PG6  },   // colonna 1: MOTOR0,   MIN su STOP_0
  { PG0,  PG1,  PF15, PG9  },   // colonna 2: MOTOR1,   MIN su STOP_1
  { PF11, PG3,  PG5,  PG10 },   // colonna 3: MOTOR2_1, MIN su STOP_2
  { PG4,  PC1,  PA0,  PG11 },   // colonna 4: MOTOR3,   MIN su STOP_3
  { PF9,  PF10, PG2,  PG12 },   // colonna 5: MOTOR4,   MIN su STOP_4
  { PC13, PF0,  PF1,  PG13 },   // colonna 6: MOTOR5,   MIN su STOP_5
};
const uint32_t PIN_EN_NON_USATI[] = { PD4, PE0 };   // MOTOR6, MOTOR7
const uint32_t LED_STATUS = PA13;

// Verso di ogni colonna all'accensione (true se MOVE + va verso MIN; colonna 1
// provata: false). Il Pi lo reimposta dal suo config.yaml (voce "inverti"):
// lasciare tutto false e correggere li'.
const bool INVERTI_DIR[N_COLONNE] = { false, false, false, false, false, false };

const long  VEL_DEFAULT      = 800;     // passi/s all'accensione (comando VEL)
const long  ACC_DEFAULT      = 4000;    // passi/s^2 all'accensione (comando ACC)
const long  VEL_LIMITE       = 10000;   // massimo accettato da VEL (375 giri/min a 1/8)
const long  ACC_LIMITE       = 50000;   // massimo accettato da ACC
const float VEL_MAX_DURATA   = 5200.0;  // GOTO con ms: mai oltre (13 mm/s con vite passo 4)
const float VEL_MIN_DURATA   = 1.0;     // GOTO con ms: mai sotto
const uint32_t MS_MAX_DURATA = 600000;  // GOTO con ms: al massimo 10 minuti
const float VEL_HOME_VELOCE  = 4000.0;  // passi/s, avvicinamento veloce al MIN: 10 mm/s
const float ACC_HOME         = 8000.0;  // passi/s^2 dell'avvicinamento veloce (rampa di 0,5 s)
const float VEL_HOME_LENTA   = 100.0;   // passi/s, stacco e riavvicinamento lento
const float VEL_MARGINE      = 400.0;   // passi/s, dal punto di scatto allo zero
const long  PASSI_STACCO     = 200;     // stacco dal finecorsa durante HOME
const long  PASSI_MARGINE    = 800;     // lo zero e' a questa distanza dal punto di scatto del MIN:
                                        // 2 mm con vite passo 4, la leva non resta premuta (1.6 e 2.0: 200)
const long  CORSA_MASSIMA    = 100000;  // corsa piu' lunga accettata da CORSA (250 mm con vite passo 4)
const long  PASSI_TOLLERANZA_HOME = 2400; // HOME: MIN non trovato entro corsa + margine + 6 mm = errore
const long  PASSI_JOG_MAX    = 1600;    // MOVE verso MAX senza corsa nota (o prima di HOME): max 4 mm
const long  PASSI_GUARDIA_MIN = 100;    // MIN che scatta andando verso MAX (dopo questi passi) = verso invertito
const long  PASSI_PROVA_MAX  = 3200;    // PROVA: al massimo 2 giri
const long  VEL_PROVA_MAX    = 1600;    // PROVA: al massimo 1 giro al secondo

const uint32_t WD_DEFAULT_MS = 5000;    // watchdog del collegamento all'avvio
const uint32_t IWDG_US       = 2000000; // watchdog interno: 2 s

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

// ---------------------------------------------------------------------------
// Tipi (tutti qui sopra: l'IDE Arduino inserisce i prototipi delle funzioni
// prima della prima funzione, e i tipi che usano devono essere gia' noti)
// ---------------------------------------------------------------------------
enum Stato : uint8_t {
  FERMO, MOVIMENTO, FRENATA,
  HOME_VELOCE, HOME_STACCO, HOME_LENTO, HOME_MARGINE
};
const char *const NOMI_STATO[] = {
  "FERMO", "MOVIMENTO", "FRENATA",
  "HOME_VELOCE", "HOME_STACCO", "HOME_LENTO", "HOME_MARGINE"
};

struct Colonna {
  PinName fcMin;
  Stato stato;
  bool homed;
  bool abilitato;
  bool dirInvertita;
  bool senzaFinecorsa;   // movimento PROVA in corso
  bool minAllaPartenza;  // MIN gia' premuto quando e' partito il movimento
  long corsa;            // posizione massima per GOTO e MOVE (-1 = non nota)
  long inizioFase;       // posizione all'inizio del movimento o della fase di HOME
  long velMax;           // passi/s di MOVE e GOTO senza ms
  long accel;            // passi/s^2 di MOVE e GOTO
};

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

// Campi per colonna di STATUS e delle risposte di VEL, ACC, CORSA, EN, INVERTI
enum Campo { C_POS, C_HOMED, C_CORSA, C_FCMIN, C_EN, C_DIRINV, C_VEL, C_ACC };

// ---------------------------------------------------------------------------
// Bootloader DFU senza jumper
// Il comando DFU scrive un valore "magico" nella SRAM di backup (non si cancella
// con un reset software) e riavvia il chip. All'avvio, prima di configurare
// il clock, se il valore e' presente lo si cancella e si salta al bootloader
// DFU interno (memoria di sistema 0x1FFF0000), come con il jumper BOOT0.
// Il watchdog interno non e' ancora partito: il caricamento non viene interrotto.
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
// Uscita seriale non bloccante
// Le righe vanno in una coda di 2 KB che il loop svuota man mano che la USB
// accetta dati, cosi' una STATUS lunga non ferma mai i passi dei motori.
// Con la porta chiusa (DTR basso) i dati vengono scartati.
// ---------------------------------------------------------------------------
class CodaUscita : public Print {
 public:
  size_t write(uint8_t b) override {
    if (piena()) {
      // Caso eccezionale (il Pi non legge): si aspetta al massimo 20 ms
      uint32_t t0 = millis();
      while (piena() && millis() - t0 < 20) {
        svuota();
      }
      if (piena()) {
        persi++;
        return 0;
      }
    }
    buf[testa] = b;
    testa = (testa + 1) % DIM;
    return 1;
  }

  void svuota() {
    if (!Serial.dtr()) {   // nessuno ha aperto la porta
      coda = testa;
      return;
    }
    while (coda != testa) {
      int spazio = Serial.availableForWrite();
      if (spazio <= 0) {
        return;
      }
      size_t n = (testa > coda) ? (testa - coda) : (DIM - coda);  // tratto contiguo
      if (n > (size_t)spazio) {
        n = (size_t)spazio;
      }
      size_t scritti = Serial.write(&buf[coda], n);
      coda = (coda + scritti) % DIM;
      if (scritti < n) {
        return;
      }
    }
  }

  uint32_t persi = 0;   // byte scartati perche' la coda era piena

 private:
  static const size_t DIM = 2048;
  uint8_t buf[DIM];
  size_t testa = 0;   // dove si scrive
  size_t coda = 0;    // da dove si spedisce
  bool piena() const { return (testa + 1) % DIM == coda; }
};
CodaUscita out;

// ---------------------------------------------------------------------------
// Stato delle colonne
// ---------------------------------------------------------------------------
// AccelStepper conta ogni intervallo dal passo precedente com'e' avvenuto, cioe'
// con il ritardo del giro di loop: i ritardi si sommano e i movimenti lunghi
// finivano fino a un secondo dopo. Qui il ritardo di ogni passo si toglie
// dall'attesa del successivo, quindi non si accumula.
class Motore : public AccelStepper {
 public:
  using AccelStepper::AccelStepper;

 protected:
  void step(long passo) override {
    istante = micros();
    passoFatto = true;
    AccelStepper::step(passo);
  }

  // Chiamata da run() dopo ogni passo, e da moveTo(), stop()... senza un passo
  unsigned long computeNewSpeed() override {
    if (speed() == 0) {                 // partenza da fermo
      inMarcia = false;
      passoFatto = false;
    }
    if (passoFatto) {
      passoFatto = false;
      ritardo = inMarcia ? ritardo + (float)(istante - precedente) - intervallo : 0;
      precedente = istante;
      inMarcia = true;
    }
    AccelStepper::computeNewSpeed();
    if (_stepInterval == 0) {
      inMarcia = false;                 // arrivato
      return 0;
    }
    intervallo = 1e6f / fabsf(speed());
    if (inMarcia) {
      // Recupera un po' alla volta: mai due passi troppo vicini
      float attesa = intervallo - ritardo;
      _stepInterval = (unsigned long)(attesa > 0.75f * intervallo ? attesa : 0.75f * intervallo);
    }
    return _stepInterval;
  }

 private:
  uint32_t istante = 0;       // us, ultimo passo
  uint32_t precedente = 0;    // us, quello prima
  float intervallo = 0;       // us, attesa giusta prima del prossimo passo
  float ritardo = 0;          // us, dell'ultimo passo rispetto alla tabella di marcia
  bool passoFatto = false;
  bool inMarcia = false;
};

Motore motore[N_COLONNE] = {
  Motore(AccelStepper::DRIVER, PF13, PF12),
  Motore(AccelStepper::DRIVER, PG0,  PG1),
  Motore(AccelStepper::DRIVER, PF11, PG3),
  Motore(AccelStepper::DRIVER, PG4,  PC1),
  Motore(AccelStepper::DRIVER, PF9,  PF10),
  Motore(AccelStepper::DRIVER, PC13, PF0),
};

Colonna col[N_COLONNE];

// Watchdog del collegamento
uint32_t wdMs = WD_DEFAULT_MS;
uint32_t ultimaRiga = 0;          // millis() dell'ultima riga ricevuta
bool silenzioGestito = false;     // gia' reagito a questo silenzio

const char *causaReset = "?";

// Diagnostica del loop (comando DIAG)
uint32_t diagGiri = 0;       // giri del loop dall'ultimo DIAG
uint32_t diagMaxUs = 0;      // giro piu' lungo (us)
uint32_t diagUltimo = 0;     // micros() all'inizio del giro precedente
uint32_t diagT0 = 0;         // millis() dell'ultimo DIAG

char rxBuf[64];
size_t rxLen = 0;
bool rxOverflow = false;

// ---------------------------------------------------------------------------
// Utilita'
// ---------------------------------------------------------------------------
inline bool premuto(PinName p) { return digitalReadFast(p) == HIGH; }
inline bool inHome(Stato s) { return s >= HOME_VELOCE && s <= HOME_MARGINE; }

void abilita(uint8_t c, bool on) {
  if (on) {
    motore[c].enableOutputs();
  } else {
    motore[c].disableOutputs();
  }
  col[c].abilitato = on;
}

// Ferma subito il motore mantenendo la posizione (azzera anche la velocita')
void fermaSubito(uint8_t c) {
  motore[c].setCurrentPosition(motore[c].currentPosition());
}

// Velocita' costante per runSpeed(): la velocita' massima non deve tagliarla
void velocitaCostante(uint8_t c, float v) {
  motore[c].setMaxSpeed(fabsf(v));
  motore[c].setSpeed(v);
}

bool qualcunaInMoto() {
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (col[c].stato != FERMO) {
      return true;
    }
  }
  return false;
}

void stampaMaschera(uint8_t maschera) {
  bool prima = true;
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (maschera & (1 << c)) {
      if (!prima) {
        out.print(',');
      }
      out.print((int)(c + 1));
      prima = false;
    }
  }
}

// "EV <tipo> c=<n> pos=<p>" senza andare a capo
void inizioEvento(const char *tipo, uint8_t c) {
  out.print("EV ");
  out.print(tipo);
  out.print(" c=");
  out.print((int)(c + 1));
  out.print(" pos=");
  out.print(motore[c].currentPosition());
}

void erroreColonna(uint8_t c, const char *msg) {
  fermaSubito(c);
  if (inHome(col[c].stato)) {
    col[c].homed = false;
  }
  col[c].stato = FERMO;
  col[c].senzaFinecorsa = false;
  inizioEvento("ERR", c);
  out.print(' ');
  out.println(msg);
}

void avviaMovimento(uint8_t c, long obiettivo, float vel, float acc, bool senzaFinecorsa) {
  abilita(c, true);
  motore[c].setMaxSpeed(vel);
  motore[c].setAcceleration(acc);
  motore[c].moveTo(obiettivo);
  col[c].senzaFinecorsa = senzaFinecorsa;
  col[c].minAllaPartenza = premuto(col[c].fcMin);
  col[c].inizioFase = motore[c].currentPosition();
  col[c].stato = MOVIMENTO;
}

// Quanto puo' viaggiare HOME prima di dichiarare il MIN non trovato.
// Colonna gia' homed: il MIN deve scattare a pos + margine, con 6 mm di tolleranza.
// Altrimenti il carrello e' al massimo a fine corsa (senza corsa nota: 250 mm).
long distanzaMassimaHome(uint8_t c) {
  long distanza;
  if (col[c].homed) {
    long pos = motore[c].currentPosition();
    distanza = (pos > 0) ? pos : 0;
  } else {
    distanza = (col[c].corsa >= 0) ? col[c].corsa : CORSA_MASSIMA;
  }
  return distanza + PASSI_MARGINE + PASSI_TOLLERANZA_HOME;
}

void avviaHome(uint8_t c) {
  AccelStepper &m = motore[c];
  long limite = distanzaMassimaHome(c);   // prima di azzerare homed e posizione
  abilita(c, true);
  col[c].homed = false;
  m.setCurrentPosition(0);
  col[c].inizioFase = 0;
  if (premuto(col[c].fcMin)) {
    velocitaCostante(c, VEL_HOME_LENTA);   // gia' sul MIN: si stacca subito
    col[c].stato = HOME_STACCO;
  } else {
    // Il carrello non puo' essere oltre la corsa (+ qualche mm): se il MIN non
    // arriva entro questa distanza, il verso e' sbagliato o il finecorsa e' guasto
    m.setMaxSpeed(VEL_HOME_VELOCE);
    m.setAcceleration(ACC_HOME);
    m.moveTo(-limite);
    col[c].stato = HOME_VELOCE;
  }
}

// Tempo minimo (s) per percorrere d passi partendo e arrivando da fermi
double tempoMinimo(double d, double acc, double vmax) {
  if (acc * d >= vmax * vmax) {
    return d / vmax + vmax / acc;   // trapezio con il tratto a vmax
  }
  return 2.0 * sqrt(d / acc);       // triangolo
}

// Velocita' di crociera perche' d passi durino t secondi con accelerazione acc.
// Profilo a trapezio: t = d/v + v/acc  ->  v = (acc t - sqrt(acc^2 t^2 - 4 acc d)) / 2
bool velocitaPerDurata(long passi, uint32_t ms, double acc, float &vel, uint32_t &msMinimi) {
  double d = (double)labs(passi);
  double t = ms / 1000.0;
  msMinimi = (uint32_t)ceil(tempoMinimo(d, acc, VEL_MAX_DURATA) * 1000.0);
  if (d == 0) {
    vel = VEL_MIN_DURATA;
    return true;
  }
  double disc = acc * acc * t * t - 4.0 * acc * d;
  if (disc < 0) {
    return false;
  }
  double v = (acc * t - sqrt(disc)) / 2.0;
  if (v > VEL_MAX_DURATA) {
    return false;
  }
  if (v < VEL_MIN_DURATA) {
    v = VEL_MIN_DURATA;
  }
  vel = (float)v;
  return true;
}

// ---------------------------------------------------------------------------
// Lettura dei comandi
// ---------------------------------------------------------------------------
bool leggiNumero(const char *s, long &out_) {
  if (s == nullptr || *s == '\0') {
    return false;
  }
  char *fine;
  out_ = strtol(s, &fine, 10);
  return *fine == '\0';
}

// "3" -> colonna 3 (indice 2)
bool leggiColonna(const char *s, uint8_t &c) {
  long n;
  if (!leggiNumero(s, n) || n < 1 || n > N_COLONNE) {
    return false;
  }
  c = (uint8_t)(n - 1);
  return true;
}

// "3", "1,2,5" oppure "*" -> maschera di bit
bool leggiColonne(const char *s, uint8_t &maschera) {
  if (s == nullptr || *s == '\0') {
    return false;
  }
  if (strcmp(s, "*") == 0) {
    maschera = TUTTE;
    return true;
  }
  maschera = 0;
  const char *p = s;
  while (true) {
    char *fine;
    long n = strtol(p, &fine, 10);
    if (fine == p || n < 1 || n > N_COLONNE) {
      return false;
    }
    maschera |= (uint8_t)(1 << (n - 1));
    if (*fine == '\0') {
      return true;
    }
    if (*fine != ',') {
      return false;
    }
    p = fine + 1;
  }
}

// Divide la riga in parole separate da spazi (modifica la riga)
uint8_t dividi(char *s, char *parole[], uint8_t max) {
  uint8_t n = 0;
  while (*s) {
    while (*s == ' ') {
      *s++ = '\0';
    }
    if (*s == '\0') {
      break;
    }
    if (n == max) {
      return max + 1;   // troppe parole
    }
    parole[n++] = s;
    while (*s && *s != ' ') {
      s++;
    }
  }
  return n;
}

// Tutte le colonne della maschera sono ferme? Altrimenti risponde ERR.
bool tutteFerme(uint8_t maschera) {
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if ((maschera & (1 << c)) && col[c].stato != FERMO) {
      out.print("ERR OCCUPATO colonna ");
      out.print((int)(c + 1));
      out.print(" in ");
      out.print(NOMI_STATO[col[c].stato]);
      out.print(" (usa STOP ");
      out.print((int)(c + 1));
      out.println(")");
      return false;
    }
  }
  return true;
}

// ---------------------------------------------------------------------------
// LED: PWM hardware sulle uscite ventola, dissolvenze non bloccanti
// ---------------------------------------------------------------------------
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

void pulsanteSpento() {
  respiroPeriodo = 0;
  ledImposta(CANALE_PULS, 0, 0);
}

// ---------------------------------------------------------------------------
// STATUS e FC
// ---------------------------------------------------------------------------
long valoreCampo(uint8_t c, Campo campo) {
  switch (campo) {
    case C_POS:    return motore[c].currentPosition();
    case C_HOMED:  return col[c].homed ? 1 : 0;
    case C_CORSA:  return col[c].corsa;
    case C_FCMIN:  return premuto(col[c].fcMin) ? 1 : 0;
    case C_EN:     return col[c].abilitato ? 1 : 0;
    case C_DIRINV: return col[c].dirInvertita ? 1 : 0;
    case C_VEL:    return col[c].velMax;
    case C_ACC:    return col[c].accel;
  }
  return 0;
}

void stampaCampo(const char *nome, Campo campo) {
  out.print(' ');
  out.print(nome);
  out.print('=');
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (c > 0) {
      out.print(',');
    }
    out.print(valoreCampo(c, campo));
  }
}

void stampaStato() {
  out.print("STATUS stato=");
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (c > 0) {
      out.print(',');
    }
    out.print(NOMI_STATO[col[c].stato]);
  }
  stampaCampo("pos", C_POS);
  stampaCampo("homed", C_HOMED);
  stampaCampo("corsa", C_CORSA);
  stampaCampo("fcmin", C_FCMIN);
  stampaCampo("en", C_EN);
  stampaCampo("dirinv", C_DIRINV);
  stampaCampo("vel", C_VEL);
  stampaCampo("acc", C_ACC);
  out.print(" led=");
  for (uint8_t i = 0; i < N_LED; i++) {
    if (i > 0) {
      out.print(',');
    }
    out.print((long)(led[i].valore + 0.5f));
  }
  out.print(" puls=");
  out.print((long)(led[CANALE_PULS].valore + 0.5f));
  out.print(" respiro=");
  out.print((long)respiroPeriodo);
  out.print(" wd=");
  out.print((long)wdMs);
  out.print(" uptime=");
  out.print((long)(millis() / 1000));
  out.print(" reset=");
  out.println(causaReset);
}

void stampaFinecorsa() {
  out.print("FC");
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    out.print(' ');
    out.print((int)(c + 1));
    out.print("min=");
    out.print(premuto(col[c].fcMin) ? 1 : 0);
  }
  out.println();
}

// "OK <nome> v1,v2,...,v6"
void rispostaCampo(const char *nome, Campo campo) {
  out.print("OK ");
  out.print(nome);
  out.print(' ');
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (c > 0) {
      out.print(',');
    }
    out.print(valoreCampo(c, campo));
  }
  out.println();
}

// ---------------------------------------------------------------------------
// Comandi
// ---------------------------------------------------------------------------
void comandoLed(char *cmd, char *arg[], uint8_t n) {
  bool fade = (strcmp(cmd, "FADE") == 0);
  long v[3] = { 0, 0, 0 };
  uint8_t attesi = fade ? 3 : 2;
  bool ok = (n == attesi);
  for (uint8_t i = 0; ok && i < attesi; i++) {
    ok = leggiNumero(arg[i], v[i]);
  }
  if (!ok) {
    out.println(fade ? "ERR USO: FADE <n> <0..1000> <ms>" : "ERR USO: LED <n> <0..1000>");
    return;
  }
  if (v[0] < 1 || v[0] > N_LED || v[1] < 0 || v[1] > 1000 || v[2] < 0) {
    out.print("ERR FUORI_RANGO (n 1..");
    out.print((long)N_LED);
    out.println(", valore 0..1000, ms >= 0)");
    return;
  }
  ledImposta((uint8_t)(v[0] - 1), (float)v[1], fade ? (uint32_t)v[2] : 0);
  out.print(fade ? "OK FADE " : "OK LED ");
  out.print(v[0]);
  out.print(' ');
  out.println(v[1]);
}

void comandoPulsante(char *arg[], uint8_t n) {
  const char *uso = "ERR USO: PULS <0..1000> [ms] | PULS RESPIRO <ms>";
  if (n == 0) {
    out.println(uso);
    return;
  }
  for (char *p = arg[0]; *p; p++) {
    *p = (char)toupper((unsigned char)*p);
  }
  if (strcmp(arg[0], "RESPIRO") == 0) {
    long periodo;
    if (n != 2 || !leggiNumero(arg[1], periodo) || periodo < 500 || periodo > 20000) {
      out.println("ERR USO: PULS RESPIRO <500..20000 ms>");
      return;
    }
    led[CANALE_PULS].durata = 0;            // ferma una dissolvenza in corso
    respiroPeriodo = (uint32_t)periodo;
    respiroT0 = millis();
    out.print("OK PULS RESPIRO ");
    out.println(periodo);
    return;
  }
  long v = 0, ms = 0;
  if (n > 2 || !leggiNumero(arg[0], v) || (n == 2 && !leggiNumero(arg[1], ms))) {
    out.println(uso);
    return;
  }
  if (v < 0 || v > 1000 || ms < 0) {
    out.println("ERR FUORI_RANGO (valore 0..1000, ms >= 0)");
    return;
  }
  respiroPeriodo = 0;
  ledImposta(CANALE_PULS, (float)v, (uint32_t)ms);
  out.print("OK PULS ");
  out.println(v);
}

void comandoStop(char *arg[], uint8_t n) {
  uint8_t maschera = TUTTE;
  if (n > 1 || (n == 1 && !leggiColonne(arg[0], maschera))) {
    out.println("ERR USO: STOP [colonne]");
    return;
  }
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (!(maschera & (1 << c)) || col[c].stato == FERMO) {
      continue;
    }
    if (inHome(col[c].stato)) {
      col[c].homed = false;
    }
    fermaSubito(c);
    col[c].stato = FERMO;
    col[c].senzaFinecorsa = false;
    inizioEvento("STOP", c);
    out.println();
  }
  out.print("OK STOP ");
  stampaMaschera(maschera);
  out.println();
}

void comandoEn(char *arg[], uint8_t n) {
  uint8_t maschera = TUTTE;
  long v;
  bool ok = (n == 1 || n == 2);
  if (ok && n == 2) {
    ok = leggiColonne(arg[0], maschera);
  }
  if (!ok || !leggiNumero(arg[n - 1], v) || (v != 0 && v != 1)) {
    out.println("ERR USO: EN [colonne] 0|1");
    return;
  }
  if (!tutteFerme(maschera)) {
    return;
  }
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (maschera & (1 << c)) {
      abilita(c, v == 1);
    }
  }
  rispostaCampo("EN", C_EN);
}

// VEL e ACC: valgono dal prossimo movimento, si possono cambiare anche durante
void comandoVelAcc(bool isVel, char *arg[], uint8_t n) {
  const char *nome = isVel ? "VEL" : "ACC";
  long limite = isVel ? VEL_LIMITE : ACC_LIMITE;
  if (n == 2) {
    uint8_t maschera;
    long v;
    if (!leggiColonne(arg[0], maschera) || !leggiNumero(arg[1], v) || v < 10 || v > limite) {
      out.print("ERR USO: ");
      out.print(nome);
      out.print(" <colonne> <10..");
      out.print(limite);
      out.println(">");
      return;
    }
    for (uint8_t c = 0; c < N_COLONNE; c++) {
      if (maschera & (1 << c)) {
        if (isVel) {
          col[c].velMax = v;
        } else {
          col[c].accel = v;
        }
      }
    }
  } else if (n != 0) {
    out.print("ERR USO: ");
    out.print(nome);
    out.println(" [<colonne> <valore>]");
    return;
  }
  rispostaCampo(nome, isVel ? C_VEL : C_ACC);
}

void comandoCorsa(char *arg[], uint8_t n) {
  if (n == 2) {
    uint8_t c;
    long v;
    if (!leggiColonna(arg[0], c) || !leggiNumero(arg[1], v) || v < -1 || v > CORSA_MASSIMA) {
      out.print("ERR USO: CORSA <colonna> <0..");
      out.print(CORSA_MASSIMA);
      out.println(" passi> (-1 = non nota)");
      return;
    }
    col[c].corsa = v;
  } else if (n != 0) {
    out.println("ERR USO: CORSA [<colonna> <passi>]");
    return;
  }
  rispostaCampo("CORSA", C_CORSA);
}

void comandoInverti(char *arg[], uint8_t n) {
  uint8_t maschera;
  long v = -1;
  if (n < 1 || n > 2 || !leggiColonne(arg[0], maschera) ||
      (n == 2 && (!leggiNumero(arg[1], v) || (v != 0 && v != 1)))) {
    out.println("ERR USO: INVERTI <colonne> [0|1]");
    return;
  }
  if (!tutteFerme(maschera)) {
    return;
  }
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (!(maschera & (1 << c))) {
      continue;
    }
    bool nuovo = (v < 0) ? !col[c].dirInvertita : (v == 1);
    if (nuovo != col[c].dirInvertita) {
      col[c].dirInvertita = nuovo;
      motore[c].setPinsInverted(nuovo, false, true);
      col[c].homed = false;   // lo zero va ritrovato (la corsa resta: e' una lunghezza)
    }
  }
  rispostaCampo("INVERTI", C_DIRINV);
}

void comandoWd(char *arg[], uint8_t n) {
  if (n == 1) {
    long v;
    if (!leggiNumero(arg[0], v) || (v != 0 && (v < 500 || v > 60000))) {
      out.println("ERR USO: WD <0 | 500..60000 ms>");
      return;
    }
    wdMs = (uint32_t)v;
  } else if (n != 0) {
    out.println("ERR USO: WD [ms]");
    return;
  }
  out.print("OK WD ");
  out.println((long)wdMs);
}

// Senza finecorsa MAX: un MOVE verso MAX non deve superare la corsa. Se la
// colonna non e' homed o la corsa non e' nota, al massimo PASSI_JOG_MAX.
bool verificaVersoMax(uint8_t c, long passi) {
  if (col[c].homed && col[c].corsa >= 0) {
    long arrivo = motore[c].currentPosition() + passi;
    if (arrivo > col[c].corsa) {
      out.print("ERR FUORI_CORSA colonna ");
      out.print((int)(c + 1));
      out.print(": da qui al massimo +");
      long resto = col[c].corsa - motore[c].currentPosition();
      out.print(resto > 0 ? resto : 0L);
      out.print(" passi (corsa ");
      out.print(col[c].corsa);
      out.println(")");
      return false;
    }
    return true;
  }
  if (passi > PASSI_JOG_MAX) {
    out.print("ERR SENZA_CORSA colonna ");
    out.print((int)(c + 1));
    out.print(": verso MAX al massimo ");
    out.print(PASSI_JOG_MAX);
    out.print(" passi per comando finche' ");
    out.println(col[c].homed ? "la corsa non e' nota (CORSA)" : "la colonna non fa HOME");
    return false;
  }
  return true;
}

// MOVE <c> <passi> e PROVA <c> <passi>
void comandoMove(bool prova, char *arg[], uint8_t n) {
  uint8_t c;
  long passi;
  if (n != 2 || !leggiColonna(arg[0], c) || !leggiNumero(arg[1], passi) || passi == 0) {
    out.println(prova ? "ERR USO: PROVA <colonna> <passi>"
                      : "ERR USO: MOVE <colonna> <passi> (+ verso MAX, - verso MIN)");
    return;
  }
  if (!tutteFerme(1 << c)) {
    return;
  }
  float vel = (float)col[c].velMax;
  if (prova) {
    if (labs(passi) > PASSI_PROVA_MAX) {
      out.print("ERR PROVA: al massimo ");
      out.print(PASSI_PROVA_MAX);
      out.println(" passi");
      return;
    }
    if (vel > VEL_PROVA_MAX) {
      vel = VEL_PROVA_MAX;
    }
  } else {
    if (passi < 0 && premuto(col[c].fcMin)) {
      out.println("ERR FC_MIN premuto: non vado verso MIN");
      return;
    }
    if (passi > 0 && !verificaVersoMax(c, passi)) {
      return;
    }
  }
  avviaMovimento(c, motore[c].currentPosition() + passi, vel, (float)col[c].accel, prova);
  out.print(prova ? "ACK PROVA c=" : "ACK MOVE c=");
  out.print((int)(c + 1));
  out.print(" vel=");
  out.println((long)(vel + 0.5f));
}

void comandoGoto(char *arg[], uint8_t n) {
  uint8_t c;
  long pos, ms = 0;
  if (n < 2 || n > 3 || !leggiColonna(arg[0], c) || !leggiNumero(arg[1], pos) ||
      (n == 3 && (!leggiNumero(arg[2], ms) || ms <= 0 || ms > (long)MS_MAX_DURATA))) {
    out.println("ERR USO: GOTO <colonna> <posizione> [ms 1..600000]");
    return;
  }
  if (!tutteFerme(1 << c)) {
    return;
  }
  if (!col[c].homed) {
    out.print("ERR NON_HOMED colonna ");
    out.print((int)(c + 1));
    out.println(" (fai prima HOME)");
    return;
  }
  if (col[c].corsa < 0) {
    out.print("ERR CORSA_NON_NOTA colonna ");
    out.print((int)(c + 1));
    out.print(" (manda CORSA ");
    out.print((int)(c + 1));
    out.println(" <passi>, dal config.yaml)");
    return;
  }
  if (pos < 0 || pos > col[c].corsa) {
    out.print("ERR FUORI_CORSA colonna ");
    out.print((int)(c + 1));
    out.print(" (0..");
    out.print(col[c].corsa);
    out.println(")");
    return;
  }
  float vel = (float)col[c].velMax;
  if (n == 3) {
    uint32_t msMinimi;
    long distanza = pos - motore[c].currentPosition();
    if (!velocitaPerDurata(distanza, (uint32_t)ms, (double)col[c].accel, vel, msMinimi)) {
      out.print("ERR DURATA_IMPOSSIBILE colonna ");
      out.print((int)(c + 1));
      out.print(": ");
      out.print(labs(distanza));
      out.print(" passi richiedono almeno ");
      out.print((long)msMinimi);
      out.print(" ms con ACC ");
      out.print(col[c].accel);
      out.print(" e massimo ");
      out.print((long)VEL_MAX_DURATA);
      out.println(" passi/s");
      return;
    }
  }
  avviaMovimento(c, pos, vel, (float)col[c].accel, false);
  out.print("ACK GOTO c=");
  out.print((int)(c + 1));
  out.print(" vel=");
  out.println((long)(vel + 0.5f));
}

void comandoHome(char *arg[], uint8_t n) {
  uint8_t maschera = TUTTE;
  if (n > 1 || (n == 1 && !leggiColonne(arg[0], maschera))) {
    out.println("ERR USO: HOME [colonne]");
    return;
  }
  if (!tutteFerme(maschera)) {
    return;
  }
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    if (maschera & (1 << c)) {
      avviaHome(c);
    }
  }
  out.print("ACK HOME c=");
  stampaMaschera(maschera);
  out.println();
}

// DIAG: quanto gira veloce il loop (i passi dei motori dipendono da questo)
void comandoDiag() {
  uint32_t ms = millis() - diagT0;
  out.print("OK DIAG giri_al_s=");
  out.print((long)(ms > 0 ? (uint64_t)diagGiri * 1000 / ms : 0));
  out.print(" loop_max_us=");
  out.print((long)diagMaxUs);
  out.print(" uscita_persi=");
  out.println((long)out.persi);
  diagGiri = 0;
  diagMaxUs = 0;
  diagT0 = millis();
}

void misuraLoop() {
  uint32_t ora = micros();
  if (diagGiri > 0 && ora - diagUltimo > diagMaxUs) {
    diagMaxUs = ora - diagUltimo;
  }
  diagUltimo = ora;
  diagGiri++;
}

void comandoDfu() {
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    fermaSubito(c);
    col[c].stato = FERMO;
    abilita(c, false);
  }
  respiroPeriodo = 0;
  for (uint8_t i = 0; i < N_CANALI; i++) {
    ledImposta(i, 0, 0);
  }
  out.println("OK DFU (riavvio nel bootloader)");
  uint32_t t0 = millis();
  while (millis() - t0 < 200) {   // lascia partire la risposta
    out.svuota();
  }
  Serial.flush();
  *flagDFU() = DFU_MAGIC;
  NVIC_SystemReset();
}

void handleCommand(char *riga) {
  char *parole[5];
  uint8_t n = dividi(riga, parole, 5);
  if (n == 0) {
    return;
  }
  if (n > 5) {
    out.println("ERR TROPPI_ARGOMENTI");
    return;
  }
  char *cmd = parole[0];
  char **arg = parole + 1;
  uint8_t na = n - 1;
  for (char *p = cmd; *p; p++) {
    *p = (char)toupper((unsigned char)*p);
  }

  if (strcmp(cmd, "PING") == 0) {
    out.println("PONG");
  } else if (strcmp(cmd, "INFO") == 0) {
    out.print(FW_VERSION);
    out.print(" clock=");
    out.print((long)SystemCoreClock);
    out.print(" colonne=");
    out.print((int)N_COLONNE);
    out.print(" margine=");
    out.print(PASSI_MARGINE);
    out.println(" finecorsa=MIN");
  } else if (strcmp(cmd, "STATUS") == 0) {
    stampaStato();
  } else if (strcmp(cmd, "FC") == 0) {
    stampaFinecorsa();
  } else if (strcmp(cmd, "LED") == 0 || strcmp(cmd, "FADE") == 0) {
    comandoLed(cmd, arg, na);
  } else if (strcmp(cmd, "PULS") == 0) {
    comandoPulsante(arg, na);
  } else if (strcmp(cmd, "STOP") == 0) {
    comandoStop(arg, na);
  } else if (strcmp(cmd, "EN") == 0) {
    comandoEn(arg, na);
  } else if (strcmp(cmd, "VEL") == 0 || strcmp(cmd, "ACC") == 0) {
    comandoVelAcc(strcmp(cmd, "VEL") == 0, arg, na);
  } else if (strcmp(cmd, "CORSA") == 0) {
    comandoCorsa(arg, na);
  } else if (strcmp(cmd, "INVERTI") == 0) {
    comandoInverti(arg, na);
  } else if (strcmp(cmd, "WD") == 0) {
    comandoWd(arg, na);
  } else if (strcmp(cmd, "MOVE") == 0 || strcmp(cmd, "PROVA") == 0) {
    comandoMove(strcmp(cmd, "PROVA") == 0, arg, na);
  } else if (strcmp(cmd, "GOTO") == 0) {
    comandoGoto(arg, na);
  } else if (strcmp(cmd, "HOME") == 0) {
    comandoHome(arg, na);
  } else if (strcmp(cmd, "MISURA") == 0) {
    out.println("ERR MISURA non c'e' piu': senza finecorsa MAX la corsa si misura con pi/misura_corsa.py");
  } else if (strcmp(cmd, "DIAG") == 0) {
    comandoDiag();
  } else if (strcmp(cmd, "DFU") == 0) {
    comandoDfu();
  } else {
    out.print("ERR SCONOSCIUTO ");
    out.println(cmd);
  }
}

// ---------------------------------------------------------------------------
// Movimento di una colonna (chiamato a ogni giro di loop, non blocca)
// ---------------------------------------------------------------------------
void aggiornaColonna(uint8_t c) {
  Colonna &k = col[c];
  if (k.stato == FERMO) {
    return;
  }
  AccelStepper &m = motore[c];
  bool fcMin = premuto(k.fcMin);

  switch (k.stato) {
    case FERMO:
      break;

    case MOVIMENTO:
    case FRENATA: {
      long resto = m.distanceToGo();
      if (!k.senzaFinecorsa) {
        if (resto < 0 && fcMin) {
          erroreColonna(c, "FC_MIN raggiunto");
          break;
        }
        // Andando verso MAX il MIN non puo' scattare: prima di HOME vuol dire verso
        // del motore invertito, dopo HOME (verso gia' provato) filo staccato
        if (resto > 0 && fcMin && !k.minAllaPartenza &&
            m.currentPosition() - k.inizioFase > PASSI_GUARDIA_MIN) {
          erroreColonna(c, k.homed ? "FC_MIN premuto andando verso MAX: filo del finecorsa staccato?"
                                   : "FC_MIN premuto andando verso MAX: verso del motore invertito (INVERTI)?");
          break;
        }
      }
      m.run();
      if (m.distanceToGo() == 0) {
        bool frenata = (k.stato == FRENATA);
        k.stato = FERMO;
        k.senzaFinecorsa = false;
        if (!frenata) {            // la frenata per silenzio ha gia' dato EV ERR
          inizioEvento("FINE", c);
          out.println();
        }
      }
      break;
    }

    case HOME_VELOCE:
      if (fcMin) {
        fermaSubito(c);
        k.inizioFase = m.currentPosition();
        velocitaCostante(c, VEL_HOME_LENTA);
        k.stato = HOME_STACCO;
        break;
      }
      if (m.distanceToGo() == 0) {
        erroreColonna(c, "HOME: MIN non trovato dove doveva essere: verso invertito (INVERTI), "
                         "passi persi o finecorsa MIN guasto?");
        break;
      }
      m.run();
      break;

    case HOME_STACCO:
      if (m.currentPosition() - k.inizioFase >= PASSI_STACCO) {
        if (fcMin) {
          erroreColonna(c, "FC_MIN resta premuto: verso invertito (INVERTI), filo staccato "
                           "o finecorsa bloccato?");
          break;
        }
        fermaSubito(c);
        k.inizioFase = m.currentPosition();
        velocitaCostante(c, -VEL_HOME_LENTA);
        k.stato = HOME_LENTO;
        break;
      }
      m.runSpeed();
      break;

    case HOME_LENTO:
      if (fcMin) {
        // Punto di intervento del MIN: lo zero sara' PASSI_MARGINE piu' avanti
        m.setCurrentPosition(-PASSI_MARGINE);
        velocitaCostante(c, VEL_MARGINE);
        k.stato = HOME_MARGINE;
        break;
      }
      if (k.inizioFase - m.currentPosition() > 3 * PASSI_STACCO) {
        erroreColonna(c, "HOME: MIN non ritrovato nel riavvicinamento");
        break;
      }
      m.runSpeed();
      break;

    case HOME_MARGINE:
      if (m.currentPosition() >= 0) {
        fermaSubito(c);
        k.homed = true;
        k.stato = FERMO;
        inizioEvento("HOME", c);
        out.println();
        break;
      }
      m.runSpeed();
      break;
  }
}

// ---------------------------------------------------------------------------
// Watchdog del collegamento: il Pi tace da troppo tempo
// ---------------------------------------------------------------------------
void controllaSilenzio() {
  if (wdMs == 0 || silenzioGestito || millis() - ultimaRiga < wdMs) {
    return;
  }
  silenzioGestito = true;
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    Colonna &k = col[c];
    if (k.stato == FERMO || k.stato == FRENATA) {
      continue;
    }
    if (k.stato == MOVIMENTO && motore[c].speed() != 0) {
      motore[c].stop();          // frenata con l'accelerazione del movimento
      k.stato = FRENATA;
      inizioEvento("ERR", c);
      out.println(" SILENZIO dal Pi: frenata");
    } else {
      erroreColonna(c, "SILENZIO dal Pi: fermata");
    }
  }
  pulsanteSpento();   // nessuno deve premere un pulsante che non risponde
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
      ultimaRiga = millis();
      silenzioGestito = false;
      if (rxOverflow) {
        out.println("ERR TOO_LONG");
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

void updateLedStatus() {
  static uint32_t last = 0;
  static bool on = false;
  uint32_t periodo = qualcunaInMoto() ? 100 : 500;   // veloce durante i movimenti
  uint32_t now = millis();
  if (now - last >= periodo) {
    last = now;
    on = !on;
    digitalWrite(LED_STATUS, on ? HIGH : LOW);
  }
}

// Causa dell'ultimo riavvio, letta una volta all'avvio
const char *leggiCausaReset() {
  const char *causa = "ALTRO";
  if (__HAL_RCC_GET_FLAG(RCC_FLAG_IWDGRST)) {
    causa = "IWDG";
  } else if (__HAL_RCC_GET_FLAG(RCC_FLAG_WWDGRST)) {
    causa = "WWDG";
  } else if (__HAL_RCC_GET_FLAG(RCC_FLAG_SFTRST)) {
    causa = "SOFTWARE";
  } else if (__HAL_RCC_GET_FLAG(RCC_FLAG_LPWRRST)) {
    causa = "BASSO_CONSUMO";
  } else if (__HAL_RCC_GET_FLAG(RCC_FLAG_PORRST) || __HAL_RCC_GET_FLAG(RCC_FLAG_BORRST)) {
    causa = "ACCENSIONE";
  } else if (__HAL_RCC_GET_FLAG(RCC_FLAG_PINRST)) {
    causa = "PULSANTE_RESET";
  }
  __HAL_RCC_CLEAR_RESET_FLAGS();
  return causa;
}

// ---------------------------------------------------------------------------
void setup() {
  // Prima di tutto: tutti e otto i driver disabilitati (EN alto)
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    pinMode(PIN_COL[c].en, OUTPUT);
    digitalWrite(PIN_COL[c].en, HIGH);
  }
  for (uint32_t pin : PIN_EN_NON_USATI) {
    pinMode(pin, OUTPUT);
    digitalWrite(pin, HIGH);
  }

  causaReset = leggiCausaReset();
  pinMode(LED_STATUS, OUTPUT);

  for (uint8_t c = 0; c < N_COLONNE; c++) {
    Colonna &k = col[c];
    pinMode(PIN_COL[c].fcMin, INPUT_PULLUP);
    k.fcMin = digitalPinToPinName(PIN_COL[c].fcMin);
    k.stato = FERMO;
    k.homed = false;
    k.senzaFinecorsa = false;
    k.minAllaPartenza = false;
    k.dirInvertita = INVERTI_DIR[c];
    k.corsa = -1;
    k.inizioFase = 0;
    k.velMax = VEL_DEFAULT;
    k.accel = ACC_DEFAULT;

    AccelStepper &m = motore[c];
    // Prima setEnablePin (scrive EN alto), poi l'inversione di EN: cosi'
    // il driver non viene mai abilitato, nemmeno per un istante
    m.setEnablePin(PIN_COL[c].en);
    m.setPinsInverted(k.dirInvertita, false, true);   // EN attivo basso
    m.setMinPulseWidth(2);
    m.setMaxSpeed((float)k.velMax);
    m.setAcceleration((float)k.accel);
    abilita(c, false);
  }
  ledInit();        // LED spenti all'accensione

  Serial.begin(115200);
  ultimaRiga = millis();
  IWatchdog.begin(IWDG_US);
}

void loop() {
  misuraLoop();
  readSerial();
  for (uint8_t c = 0; c < N_COLONNE; c++) {
    aggiornaColonna(c);
  }
  controllaSilenzio();
  ledAggiorna();
  updateLedStatus();
  out.svuota();
  IWatchdog.reload();
}
