// ============================================================
//  T-Display-S3 "Notifier" -- Lord of the Mysteries theme
//  Home: crimson-moon clock (time synced from PC over serial)
//  Prayer lights: one colored orb per stored notification
//
//  Serial protocol (one record per line, newline-terminated):
//    ~SYNC <epoch_seconds_local>          -> set the clock
//    ~ALARM <colorRRGGBB>\x1f<title>\x1f<message>
//         -> raise a full-screen "danger premonition" (clears only when BOTH
//            buttons are held ~1.5 s); message newlines encoded as \x1e
//    <title>\x1f<colorRRGGBB>\x1f<message> -> store a notification
//         (message newlines encoded as \x1e ; color may be empty)
//    <title>|<message>                    -> legacy form (no color)
// ============================================================
#include <TFT_eSPI.h>   // the FreeSerif GFXFF fonts are bundled via gfxfont.h
#include <time.h>
#include <sys/time.h>
#include <stdlib.h>
#include <math.h>

TFT_eSPI tft = TFT_eSPI();

// ---------- config ----------
#define PIN_POWER_ON 15    // LCD power rail enable (must be HIGH)
#define PIN_LCD_BL   38    // backlight
#define BTN_TOP_PIN    14  // KEY  -> toggles Home <-> Notifications page
#define BTN_BOTTOM_PIN 0   // BOOT -> cycles through stored notifications
static const int MAXN = 12;   // notification history depth (== max lights)

static const char FSEP = '\x1f';   // field separator in a record
static const char NLENC = '\x1e';  // encoded newline inside a message

// ---------- geometry ----------
static const int SCR_W = 320, SCR_H = 170;
static const int MOON_X = 160, MOON_Y = 82, MOON_R = 54;   // crimson moon

// static starfield for the idle (no-notification) sky (incl. lower flanks of the moon)
static const int NSTARS = 18;
static const int STARX[NSTARS] = { 22, 40, 20, 46, 90, 298, 280, 304, 276, 230, 72, 248, 14, 56, 104, 306, 264, 216 };
static const int STARY[NSTARS] = { 40, 70,100,122, 45,  40,  70, 100, 122,  45, 24,  24, 130, 96, 120, 130,  96, 120 };

// ---------- palette (filled in setup) ----------
uint16_t C_GOLD, C_GOLD_DK, C_PARCH, C_DIM,
         C_CRIMSON, C_CRIMSON_HI, C_CRIMSON_DK, C_STAR, C_PANEL, C_LIGHT_DEF,
         C_CRATER, C_CRATER_LIT, C_CRATER_SH;

// ---------- Portuguese weekday names (tm_wday: 0=Sun .. 6=Sat) ----------
// GFXFF serif fonts are ASCII-only, so accents are omitted (Terca, Sabado).
const char* WD_PT[] = { "Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sab" };

// ---------- notification history + per-notification prayer light ----------
// Each stored notification owns exactly one light; clearing it removes that light.
struct Notif {
  String   title, body;
  time_t   when;  bool timed;
  uint16_t color;                 // prayer-light color for this notification
  uint32_t id;                    // stable id (survives shifting/regrouping)
  bool     group;                 // true -> render as a shimmer star, not a circle
  int      lx, ly;                // light position
  bool     asleep;                // true = resting (dark) between appearances
  uint32_t bornAt, life, wake;    // bornAt/life = current glow; wake = when to reappear
};
Notif    history[MAXN];           // history[0] == newest (chronological storage)
int      notifCount = 0;
uint32_t nextId = 1;

// grouped browse order: history indices, all of one sender together (senders by
// first-appearance, messages oldest->newest within a sender).
int      order[MAXN], orderN = 0;

// ---------- state ----------
String   rxBuffer;
bool     timeSynced = false;
uint32_t lastTickMs = 0, orbTick = 0;
String   lastHHMM   = "";

enum Page { PAGE_HOME, PAGE_NOTIF };
Page     page = PAGE_HOME;
int      cursor = 0;              // which stored notification is shown (0 = newest)

// button state (short tap = navigate, long hold = clear the visible notif)
enum BtnEvent { BTN_NONE, BTN_SHORT, BTN_LONG };
bool     topPrev = false, botPrev = false, topLongFired = false, botLongFired = false;
uint32_t topDownAt = 0, botDownAt = 0;

// ---------- danger premonition (fog around the moon) ----------
// A reminder that has come due: dense, static fog banks around the moon (some of
// it across the face) on the Home screen. It clears only when BOTH buttons are
// held for ALARM_DISMISS_MS -- holding thins the fog away.
bool     alarmActive = false;               // a premonition is on the Home screen
String   alarmTitle, alarmBody;
uint16_t alarmColor = 0;
uint32_t alarmBornAt = 0, alarmFrameAt = 0;
uint32_t bothDownSince = 0;                 // 0 = both buttons not currently down
bool     fogDirty = false;                  // needs a (re)render (static otherwise)
static const uint32_t ALARM_DISMISS_MS = 1500;   // hold both this long to dispel

// fog is drawn into one off-screen sprite over a cached moon bitmap, then pushed
// once (no flicker). Its bottom edge stops above the date band (FOG_Y+FOG_H<146).
static const int FOG_X = 72, FOG_Y = 22, FOG_W = 176, FOG_H = 122;
static const int MOON_D = 2 * MOON_R + 1;                 // moon bitmap side (109)
uint16_t moonBuf[MOON_D * MOON_D];          // cached shaded moon (0 == transparent)
bool     moonBufReady = false;
TFT_eSprite fogSpr = TFT_eSprite(&tft);
bool     fogSprReady = false;
// the fog is a smooth static density field (0..255 per pixel) computed once, so
// it reads as a continuous bank -- no visible blobs.
uint8_t  fogA[FOG_W * FOG_H];
bool     fogFieldReady = false;

// ---- notification body panel + slow auto-scroll ----
static const int BODY_X = 12, BODY_Y = 60, BODY_W = 296, BODY_H = 106;
static const int BODY_PAD = 6, BODY_LH = 19, MAXLINES = 48;
TFT_eSprite bodySpr = TFT_eSprite(&tft);   // off-screen buffer for smooth scroll
String   scrollLines[MAXLINES];
int      scrollN = 0, scrollY = 0, scrollMax = 0;
bool     scrollActive = false;
int      scrollPhase = 0;                  // 0 hold-top, 1 scrolling, 2 hold-bottom
uint32_t scrollPhaseUntil = 0, scrollStepAt = 0;

// ---------- background gradient (deep indigo -> ink) ----------
uint16_t bgAt(int y) {
  float t = (float)y / (float)(SCR_H - 1);
  if (t < 0) t = 0; else if (t > 1) t = 1;
  uint8_t r = (uint8_t)(10 + (2  - 10) * t);
  uint8_t g = (uint8_t)(12 + (2  - 12) * t);
  uint8_t b = (uint8_t)(30 + (6  - 30) * t);
  return tft.color565(r, g, b);
}
void paintBg(int x, int y, int w, int h) {
  for (int row = y; row < y + h; row++) tft.drawFastHLine(x, row, w, bgAt(row));
}

// ---------- color helpers ----------
uint16_t lerpC(uint16_t a, uint16_t b, float t) {           // blend two RGB565 colors
  int ar = (a >> 11) & 0x1F, ag = (a >> 5) & 0x3F, ab = a & 0x1F;
  int br = (b >> 11) & 0x1F, bg = (b >> 5) & 0x3F, bb = b & 0x1F;
  int r = ar + (int)((br - ar) * t + 0.5f);
  int g = ag + (int)((bg - ag) * t + 0.5f);
  int c = ab + (int)((bb - ab) * t + 0.5f);
  return (uint16_t)((r << 11) | (g << 5) | c);
}
uint16_t scaleC(uint16_t c, float f) {                      // dim a color toward black
  int r = (int)(((c >> 11) & 0x1F) * f + 0.5f);
  int g = (int)(((c >> 5) & 0x3F) * f + 0.5f);
  int b = (int)((c & 0x1F) * f + 0.5f);
  if (r > 31) r = 31; if (g > 63) g = 63; if (b > 31) b = 31;
  return (uint16_t)((r << 11) | (g << 5) | b);
}
uint16_t hexColor(const String& h, uint16_t fallback) {     // "RRGGBB" -> RGB565
  if (h.length() < 6) return fallback;
  char buf[7]; for (int i = 0; i < 6; i++) buf[i] = h[i]; buf[6] = 0;
  char* end; long v = strtol(buf, &end, 16);
  if (end == buf) return fallback;
  return tft.color565((v >> 16) & 0xFF, (v >> 8) & 0xFF, v & 0xFF);
}

// ---------- small gold sparkle ----------
void drawSpark(int x, int y, int s, uint16_t c) {
  tft.drawLine(x - s, y, x + s, y, c);
  tft.drawLine(x, y - s, x, y + s, c);
  int d = (int)(s * 0.55);
  tft.drawLine(x - d, y - d, x + d, y + d, c);
  tft.drawLine(x - d, y + d, x + d, y - d, c);
}
void drawTopSparks()    { drawSpark(16, 16, 6, C_GOLD_DK); drawSpark(SCR_W - 16, 16, 6, C_GOLD_DK); }
void drawBottomSparks() { drawSpark(16, SCR_H - 16, 5, C_GOLD_DK); drawSpark(SCR_W - 16, SCR_H - 16, 5, C_GOLD_DK); }

// ---------- crimson moon ----------
// craters as offsets from moon center (top & bottom caps, clear of the time digits)
struct Crater { int dx, dy, r; };
static const Crater CRATERS[] = {
  {-20, -36, 7}, { 16, -42, 5}, {  2, -26, 3},
  {-10,  34, 8}, { 24,  28, 5}, {-32,  26, 4}
};
static const int N_CRATERS = sizeof(CRATERS) / sizeof(CRATERS[0]);

void drawMoon() {
  // Lit sphere with craters bump-mapped INTO the surface, so one light shades everything:
  // craters on the lit side come out lighter, craters on the dark side darker.
  const float Lx = -0.5f, Ly = -0.5f, Lz = 0.70711f;
  const uint16_t cShadow = tft.color565( 58,  7, 13);   // terminator / far side
  const uint16_t cBase   = tft.color565(150, 24, 34);   // mid crimson
  const uint16_t cHi     = tft.color565(242, 92, 86);   // lit hotspot
  const float invR = 1.0f / (float)MOON_R;

  tft.startWrite();
  for (int y = -MOON_R; y <= MOON_R; y++) {
    for (int x = -MOON_R; x <= MOON_R; x++) {
      float nx = x * invR, ny = y * invR;
      float r2 = nx * nx + ny * ny;
      if (r2 > 1.0f) continue;
      float Nx = nx, Ny = ny, Nz = sqrtf(1.0f - r2);    // sphere normal
      float albedo = 1.0f;

      // carve a crater dent if this pixel is inside one
      for (int i = 0; i < N_CRATERS; i++) {
        float cdx = x - CRATERS[i].dx, cdy = y - CRATERS[i].dy, cr = (float)CRATERS[i].r;
        float cd2 = cdx * cdx + cdy * cdy;
        if (cd2 >= cr * cr) continue;
        float cd = sqrtf(cd2), u = cd / cr;             // 0 center .. 1 rim
        float rxp = (cd > 0.001f) ? cdx / cd : 0.0f;
        float ryp = (cd > 0.001f) ? cdy / cd : 0.0f;
        float prof = (u < 0.35f) ? 0.0f : sinf(3.14159f * (u - 0.35f) / 0.65f);   // wall slope
        if (prof < 0) prof = 0;
        Nx -= rxp * prof * 0.85f;                        // tilt inner wall toward center -> pit
        Ny -= ryp * prof * 0.85f;
        if (u < 0.45f) albedo *= 0.82f;                 // floor a touch darker
        break;                                          // craters don't overlap
      }

      float len = sqrtf(Nx * Nx + Ny * Ny + Nz * Nz);
      float d = (Nx * Lx + Ny * Ly + Nz * Lz) / len;
      if (d < 0) d = 0;
      float s = d * d; s *= s; s *= d;                  // ~d^5 soft hotspot
      float I = (0.15f + 0.72f * d + 0.55f * s) * albedo;
      if (I > 1.0f) I = 1.0f;
      uint16_t col = (I < 0.5f) ? lerpC(cShadow, cBase, I * 2.0f)
                                : lerpC(cBase, cHi, (I - 0.5f) * 2.0f);
      tft.drawPixel(MOON_X + x, MOON_Y + y, col);
    }
  }
  tft.endWrite();

  tft.drawCircle(MOON_X, MOON_Y, MOON_R, C_CRIMSON_DK);
  tft.drawCircle(MOON_X, MOON_Y, MOON_R - 1, C_CRIMSON_DK);
}
void drawTimeOnMoon(const String& hhmm) {
  tft.setFreeFont(&FreeSerifBold24pt7b);
  if (tft.textWidth(hhmm) > 2 * MOON_R - 12) tft.setFreeFont(&FreeSerifBold18pt7b);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(C_CRIMSON_DK);
  tft.drawString(hhmm, MOON_X + 2, MOON_Y + 3);
  tft.setTextColor(C_GOLD);
  tft.drawString(hhmm, MOON_X, MOON_Y);
}

// ---------- idle updaters ----------
void updateTime(bool force, struct tm* t) {
  String hhmm;
  if (timeSynced) { char b[8]; strftime(b, sizeof(b), "%H:%M", t); hhmm = String(b); }
  else            hhmm = "--:--";
  if (force || hhmm != lastHHMM) { lastHHMM = hhmm; drawMoon(); drawTimeOnMoon(hhmm); }
}
void updateBottom(struct tm* t) {
  paintBg(0, 146, SCR_W, SCR_H - 146);
  drawBottomSparks();
  char line[48];
  if (timeSynced)
    snprintf(line, sizeof(line), "%s   %02d/%02d/%04d",
             WD_PT[t->tm_wday], t->tm_mday, t->tm_mon + 1, t->tm_year + 1900);
  else { strncpy(line, "a hora esta velada na neblina", sizeof(line)); line[sizeof(line) - 1] = 0; }
  tft.setFreeFont(&FreeSerif9pt7b);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(C_DIM);
  tft.drawString(line, SCR_W / 2, 157);
}
void drawTopFlourish() {
  int cx = SCR_W / 2, y = 13;
  tft.drawFastHLine(cx - 58, y, 46, C_GOLD_DK);
  tft.drawFastHLine(cx + 12, y, 46, C_GOLD_DK);
  tft.fillTriangle(cx - 6, y, cx, y - 5, cx + 6, y, C_GOLD);
  tft.fillTriangle(cx - 6, y, cx, y + 5, cx + 6, y, C_GOLD);
}

// ---------- prayer lights (one per notification) ----------
// is (x,y) clear of every static element (moon, flourish, date, corner sparks, stars)?
bool orbSafe(int x, int y) {
  int dx = x - MOON_X, dy = y - MOON_Y;
  if (dx * dx + dy * dy < (MOON_R + 16) * (MOON_R + 16)) return false;
  if (y < 26 && x > 92 && x < 228) return false;   // top flourish
  if (y > 138) return false;                       // date band
  if (abs(x - 16) < 15 && abs(y - 16) < 15) return false;
  if (abs(x - 304) < 15 && abs(y - 16) < 15) return false;
  for (int k = 0; k < NSTARS; k++)
    if (abs(x - STARX[k]) < 13 && abs(y - STARY[k]) < 13) return false;
  return true;
}
static const int LIGHT_SEP = 30;   // min distance between two lights (px)
// far enough from the moon/scenery AND from every other currently-visible light?
bool lightSpotFree(const Notif& self, int x, int y) {
  if (!orbSafe(x, y)) return false;
  for (int i = 0; i < notifCount; i++) {
    const Notif& o = history[i];
    if (&o == &self || o.asleep) continue;      // skip self and resting (off-screen) lights
    int dx = x - o.lx, dy = y - o.ly;
    if (dx * dx + dy * dy < LIGHT_SEP * LIGHT_SEP) return false;
  }
  return true;
}
void placeLight(Notif& n) {
  for (int tries = 0; tries < 140; tries++) {
    int x = random(12, 308), y = random(12, 138);
    if (lightSpotFree(n, x, y)) { n.lx = x; n.ly = y; return; }
  }
  for (int tries = 0; tries < 80; tries++) {    // fallback: at least clear of the scenery
    int x = random(12, 308), y = random(12, 138);
    if (orbSafe(x, y)) { n.lx = x; n.ly = y; return; }
  }
  n.lx = 12; n.ly = 80;
}
static const uint32_t LIGHT_FADE = 800;             // fade in / fade out duration (ms)

// ---- transient "save preview" lights (one per contact, triggered by the config UI) ----
static const int MAXPV = 12;
static const uint32_t PREVIEW_MS = 4500;
struct PLight { int x, y; uint16_t color; };
PLight   pv[MAXPV];
int      pvN = 0;
bool     pvActive = false;
uint32_t pvBorn = 0, pvUntil = 0;

void wakeLight(Notif& n) {                          // fresh spot, begin a long glow
  placeLight(n);
  n.bornAt = millis();
  n.life = 6000 + random(5000);                     // steady-hold time: 6..11 s
  n.asleep = false;
}
void initLight(Notif& n) {                          // freshly-arrived: appear shortly
  n.asleep = true;
  n.wake = millis() + random(200, 1500);
  n.lx = -100; n.ly = -100;
}
// a 4-point shimmer star (group-chat lights use this instead of a circle)
void drawStar4(int cx, int cy, int R, uint16_t color) {
  int w = R * 3 / 10; if (w < 1) w = 1;
  tft.fillTriangle(cx, cy - R, cx - w, cy, cx + w, cy, color);   // up point
  tft.fillTriangle(cx, cy + R, cx - w, cy, cx + w, cy, color);   // down point
  tft.fillTriangle(cx - R, cy, cx, cy - w, cx, cy + w, color);   // left point
  tft.fillTriangle(cx + R, cy, cx, cy - w, cx, cy + w, color);   // right point
}
void renderLights() {
  uint32_t ms = millis();
  for (int i = 0; i < notifCount; i++) {
    Notif& n = history[i];
    if (n.asleep) { if (ms >= n.wake) wakeLight(n); continue; }

    uint32_t e = ms - n.bornAt;
    float env;                                       // trapezoid: fade in, hold, fade out
    if (e < LIGHT_FADE)                    env = (float)e / LIGHT_FADE;
    else if (e < LIGHT_FADE + n.life)      env = 1.0f;
    else if (e < 2 * LIGHT_FADE + n.life)  env = 1.0f - (float)(e - LIGHT_FADE - n.life) / LIGHT_FADE;
    else {                                           // glow finished -> rest, then relocate
      int hw = 10; paintBg(n.lx - hw, n.ly - hw, 2 * hw, 2 * hw);
      n.asleep = true; n.wake = ms + 400 + random(1200);   // short rest before reappearing
      continue;
    }
    float shimmer = 0.82f + 0.18f * (0.5f + 0.5f * sinf((float)(ms % 1500) / 1500.0f * 6.2831853f + i));
    float t = env * shimmer;                          // gentle breathing on top of the hold

    int hw = 10;
    paintBg(n.lx - hw, n.ly - hw, 2 * hw, 2 * hw);
    if (t < 0.04f) continue;
    int r = 2 + (int)(4 * t + 0.5f);
    uint16_t glow = lerpC(scaleC(n.color, 0.05f), scaleC(n.color, 0.45f), t);
    uint16_t core = lerpC(scaleC(n.color, 0.12f), n.color, t);
    if (n.group) { drawStar4(n.lx, n.ly, r + 2, glow); drawStar4(n.lx, n.ly, r, core); }
    else         { tft.fillCircle(n.lx, n.ly, r + 2, glow); tft.fillCircle(n.lx, n.ly, r, core); }
  }
}

// ---- transient save-preview lights (plain circles, one per saved contact color) ----
void placePreview(int i) {
  for (int tries = 0; tries < 140; tries++) {
    int x = random(12, 308), y = random(12, 138);
    if (!orbSafe(x, y)) continue;
    bool clash = false;
    for (int j = 0; j < i; j++) {
      int dx = x - pv[j].x, dy = y - pv[j].y;
      if (dx * dx + dy * dy < LIGHT_SEP * LIGHT_SEP) { clash = true; break; }
    }
    if (!clash) { pv[i].x = x; pv[i].y = y; return; }
  }
  pv[i].x = 12; pv[i].y = 80;
}
void renderPreview() {
  uint32_t ms = millis();
  uint32_t e = ms - pvBorn;
  float env;
  if (e < LIGHT_FADE)                    env = (float)e / LIGHT_FADE;
  else if (e < PREVIEW_MS - LIGHT_FADE)  env = 1.0f;
  else                                   env = (float)(PREVIEW_MS - e) / LIGHT_FADE;
  if (env < 0) env = 0; else if (env > 1) env = 1;
  float shimmer = 0.82f + 0.18f * (0.5f + 0.5f * sinf((float)(ms % 1500) / 1500.0f * 6.2831853f));
  float t = env * shimmer;
  for (int i = 0; i < pvN; i++) {
    int hw = 10; paintBg(pv[i].x - hw, pv[i].y - hw, 2 * hw, 2 * hw);
    if (t < 0.04f) continue;
    int r = 2 + (int)(4 * t + 0.5f);
    tft.fillCircle(pv[i].x, pv[i].y, r + 2, lerpC(scaleC(pv[i].color, 0.05f), scaleC(pv[i].color, 0.45f), t));
    tft.fillCircle(pv[i].x, pv[i].y, r,     lerpC(scaleC(pv[i].color, 0.12f), pv[i].color, t));
  }
}

void drawScene() {
  scrollActive = false;
  paintBg(0, 0, SCR_W, SCR_H);
  for (int k = 0; k < NSTARS; k++)
    tft.fillCircle(STARX[k], STARY[k], (k % 5 == 0) ? 2 : 1, C_STAR);
  drawTopSparks(); drawBottomSparks();
  drawTopFlourish();
  time_t now = time(nullptr); struct tm t; gmtime_r(&now, &t);
  lastHHMM = ""; updateTime(true, &t);
  updateBottom(&t);
}

// ---------- notification body: word-wrap, hard-break long tokens, honor newlines ----------
int wrapText(const String& text, int maxW, String out[], int maxLines, const GFXfont* font) {
  tft.setFreeFont(font);
  int n = 0, i = 0, L = text.length();
  String line = "";
  while (i < L && n < maxLines) {
    if (text[i] == '\n') { out[n++] = line; line = ""; i++; continue; }   // hard break
    if (text[i] == ' ')  { i++; continue; }
    int j = i;
    while (j < L && text[j] != ' ' && text[j] != '\n') j++;
    String word = text.substring(i, j);
    i = j;
    while ((int)tft.textWidth(word) > maxW && n < maxLines) {              // break long token
      if (line.length()) { out[n++] = line; line = ""; if (n >= maxLines) break; }
      int cut = 1;
      while (cut < (int)word.length() && (int)tft.textWidth(word.substring(0, cut + 1)) <= maxW) cut++;
      out[n++] = word.substring(0, cut);
      word = word.substring(cut);
    }
    if (n >= maxLines) break;
    String trial = line.length() ? line + " " + word : word;
    if ((int)tft.textWidth(trial) > maxW && line.length()) { out[n++] = line; line = word; }
    else line = trial;
  }
  if (n < maxLines && line.length()) out[n++] = line;
  return n;
}
void renderBodyFrame() {
  bodySpr.fillSprite(C_PANEL);
  bodySpr.setFreeFont(&FreeSerif9pt7b);
  bodySpr.setTextDatum(TL_DATUM);
  bodySpr.setTextColor(C_PARCH);
  for (int i = 0; i < scrollN; i++) {
    int ly = BODY_PAD + i * BODY_LH - scrollY;
    if (ly + BODY_LH < 0 || ly > BODY_H) continue;
    bodySpr.drawString(scrollLines[i], BODY_PAD, ly);
  }
  bodySpr.pushSprite(BODY_X, BODY_Y);
}
void drawNotification(const String& title, const String& message,
                      const char* header, const String& badge, uint16_t accent) {
  scrollActive = false;
  paintBg(0, 0, SCR_W, BODY_Y);
  tft.fillCircle(24, 24, 9, accent);               // accent tinted with the contact color
  tft.drawCircle(24, 24, 9, C_CRIMSON_DK);

  tft.setFreeFont(&FreeSerifItalic9pt7b);
  tft.setTextDatum(TC_DATUM);
  tft.setTextColor(C_CRIMSON_HI);
  tft.drawString(header, SCR_W / 2, 5);

  if (badge.length()) {
    tft.setFreeFont(&FreeSerif9pt7b);
    tft.setTextDatum(TR_DATUM);
    tft.setTextColor(C_GOLD_DK);
    tft.drawString(badge, SCR_W - 8, 6);
  }

  tft.setFreeFont(&FreeSerifBold12pt7b);
  tft.setTextDatum(TC_DATUM);
  tft.setTextColor(C_GOLD);
  tft.drawString(title, SCR_W / 2, 26);

  int dy = 54;
  tft.drawFastHLine(48, dy, SCR_W - 96, C_GOLD_DK);
  tft.fillTriangle(SCR_W / 2 - 6, dy, SCR_W / 2, dy - 5, SCR_W / 2 + 6, dy, C_GOLD);
  tft.fillTriangle(SCR_W / 2 - 6, dy, SCR_W / 2, dy + 5, SCR_W / 2 + 6, dy, C_GOLD);

  tft.drawRect(BODY_X - 1, BODY_Y - 1, BODY_W + 2, BODY_H + 2, C_GOLD_DK);

  scrollN = wrapText(message, BODY_W - 2 * BODY_PAD, scrollLines, MAXLINES, &FreeSerif9pt7b);
  int contentH = scrollN * BODY_LH, viewH = BODY_H - 2 * BODY_PAD;
  scrollMax = (contentH > viewH) ? (contentH - viewH) : 0;
  scrollY = 0;
  renderBodyFrame();
  if (scrollMax > 0) { scrollActive = true; scrollPhase = 0; scrollPhaseUntil = millis() + 1800; }
}

// ---------- notification history ----------
void pushNotif(const String& t, const String& b, uint16_t color, bool group) {
  for (int i = (notifCount < MAXN ? notifCount : MAXN - 1); i > 0; i--) history[i] = history[i - 1];
  history[0].title = t;
  history[0].body  = b;
  history[0].when  = time(nullptr);
  history[0].timed = timeSynced;
  history[0].color = color;
  history[0].group = group;
  history[0].id    = nextId++;
  initLight(history[0]);
  if (notifCount < MAXN) notifCount++;
}
void removeAt(int i) {
  if (i < 0 || i >= notifCount) return;
  for (int k = i; k < notifCount - 1; k++) history[k] = history[k + 1];
  notifCount--;
}

// build the grouped browse order (see 'order' declaration above)
void rebuildOrder() {
  orderN = 0;
  bool used[MAXN];
  for (int i = 0; i < notifCount; i++) used[i] = false;
  for (int a = notifCount - 1; a >= 0; a--) {         // scan oldest -> newest
    if (used[a]) continue;
    String sender = history[a].title;                 // start this sender's group
    for (int b = notifCount - 1; b >= 0; b--)         // gather them oldest -> newest
      if (!used[b] && history[b].title == sender) { order[orderN++] = b; used[b] = true; }
  }
}
int orderPosOfId(uint32_t id) {
  for (int k = 0; k < orderN; k++) if (history[order[k]].id == id) return k;
  return -1;
}

void drawNotifPage() {
  scrollActive = false;
  rebuildOrder();                                    // keep grouped order in sync
  if (orderN == 0) {
    paintBg(0, 0, SCR_W, SCR_H);
    drawTopFlourish();
    tft.setFreeFont(&FreeSerifItalic9pt7b);
    tft.setTextDatum(MC_DATUM);
    tft.setTextColor(C_DIM);
    tft.drawString("no revelations yet", SCR_W / 2, SCR_H / 2);
    return;
  }
  if (cursor >= orderN) cursor = orderN - 1;
  if (cursor < 0) cursor = 0;
  Notif& n = history[order[cursor]];
  String badge = String(cursor + 1) + "/" + String(orderN);   // grouped position
  String header = "a stored revelation";
  if (n.timed) {
    struct tm t; gmtime_r(&n.when, &t);
    char b[24]; strftime(b, sizeof(b), "%H:%M  %d/%m", &t);
    header = String("received ") + b;
  }
  drawNotification(n.title, n.body, header.c_str(), badge, n.color);
}

void redrawCurrentPage() {
  if (page == PAGE_HOME) drawScene();
  else                   drawNotifPage();
}

// ---------- button actions ----------
// browse the grouped order: order[0] = first sender's oldest, stepping forward to the newest
void doTopAction() {                       // Home <-> Notifications
  page = (page == PAGE_HOME) ? PAGE_NOTIF : PAGE_HOME;
  if (page == PAGE_NOTIF) { rebuildOrder(); cursor = 0; }
  redrawCurrentPage();
}
void doBottomAction() {                    // step forward through the grouped order
  if (page == PAGE_HOME) { page = PAGE_NOTIF; rebuildOrder(); cursor = 0; }
  else if (orderN > 0) cursor = (cursor + 1) % orderN;
  redrawCurrentPage();
}
void clearCurrentNotif() {                 // long-press: drop the visible notification + its light
  if (page == PAGE_NOTIF && orderN > 0) {
    uint32_t nextShow = 0;                 // land on the neighbor in grouped order after removal
    if (cursor + 1 < orderN)  nextShow = history[order[cursor + 1]].id;
    else if (cursor - 1 >= 0) nextShow = history[order[cursor - 1]].id;
    removeAt(order[cursor]);
    rebuildOrder();
    if (orderN == 0) page = PAGE_HOME;
    else {
      int p = (nextShow != 0) ? orderPosOfId(nextShow) : -1;
      cursor = (p >= 0) ? p : (cursor >= orderN ? orderN - 1 : cursor);
    }
    redrawCurrentPage();
    Serial.println("CLEARED 1");
  }
}
void clearAllNotifs() {                    // long-press on Home: wipe everything
  notifCount = 0; orderN = 0; cursor = 0;
  page = PAGE_HOME;
  drawScene();
  Serial.println("CLEARED ALL");
}

// ---------- buttons (active-low; short tap navigates; long-press: clear-ALL on Home,
//            clear-the-viewed-one on the Notifications page) ----------
static const uint32_t LONG_MS = 650;
static const uint32_t DEBOUNCE_MS = 30;
BtnEvent pollButton(uint8_t pin, bool& prevDown, uint32_t& downAt, bool& longFired) {
  bool down = (digitalRead(pin) == LOW);
  uint32_t ms = millis();
  BtnEvent ev = BTN_NONE;
  if (down && !prevDown) { downAt = ms; longFired = false; }
  else if (down && prevDown) { if (!longFired && (ms - downAt) >= LONG_MS) { longFired = true; ev = BTN_LONG; } }
  else if (!down && prevDown) {
    uint32_t held = ms - downAt;
    if (!longFired && held >= DEBOUNCE_MS && held < LONG_MS) ev = BTN_SHORT;
  }
  prevDown = down;
  return ev;
}
void longPressClear() {                    // Home -> clear all; Notifications -> clear the viewed one
  if (page == PAGE_HOME) { if (notifCount > 0) clearAllNotifs(); }
  else                   clearCurrentNotif();
}
void handleButtons() {
  BtnEvent t = pollButton(BTN_TOP_PIN, topPrev, topDownAt, topLongFired);
  if (t == BTN_SHORT) doTopAction(); else if (t == BTN_LONG) longPressClear();
  BtnEvent b = pollButton(BTN_BOTTOM_PIN, botPrev, botDownAt, botLongFired);
  if (b == BTN_SHORT) doBottomAction(); else if (b == BTN_LONG) longPressClear();
}

// ---- config-UI save preview: one transient light per saved contact color ----
void handlePreview(String rest) {
  rest.trim();
  pvN = 0;
  int i = 0;
  while (i < (int)rest.length() && pvN < MAXPV) {
    int sp = rest.indexOf(' ', i);
    String tok = (sp < 0) ? rest.substring(i) : rest.substring(i, sp);
    i = (sp < 0) ? rest.length() : sp + 1;
    tok.trim();
    if (tok.length() >= 6) { pv[pvN].color = hexColor(tok, C_LIGHT_DEF); placePreview(pvN); pvN++; }
  }
  if (pvN == 0) return;
  pvActive = true; pvBorn = millis(); pvUntil = pvBorn + PREVIEW_MS;
  page = PAGE_HOME;
  drawScene();
  Serial.print("PREVIEW "); Serial.println(pvN);
}

// ---------- danger premonition (fog around the moon) ----------
// Cache the shaded crimson moon once so the fog frame can rebuild the scene
// under it cheaply (same lighting model as drawMoon; 0 marks off-disk pixels).
void computeMoonBuf() {
  const float Lx = -0.5f, Ly = -0.5f, Lz = 0.70711f;
  const uint16_t cShadow = tft.color565( 58,  7, 13);
  const uint16_t cBase   = tft.color565(150, 24, 34);
  const uint16_t cHi     = tft.color565(242, 92, 86);
  const float invR = 1.0f / (float)MOON_R;
  for (int y = -MOON_R; y <= MOON_R; y++) {
    for (int x = -MOON_R; x <= MOON_R; x++) {
      int idx = (y + MOON_R) * MOON_D + (x + MOON_R);
      float nx = x * invR, ny = y * invR, r2 = nx * nx + ny * ny;
      if (r2 > 1.0f) { moonBuf[idx] = 0; continue; }
      float Nx = nx, Ny = ny, Nz = sqrtf(1.0f - r2), albedo = 1.0f;
      for (int i = 0; i < N_CRATERS; i++) {
        float cdx = x - CRATERS[i].dx, cdy = y - CRATERS[i].dy, cr = (float)CRATERS[i].r;
        float cd2 = cdx * cdx + cdy * cdy;
        if (cd2 >= cr * cr) continue;
        float cd = sqrtf(cd2), u = cd / cr;
        float rxp = (cd > 0.001f) ? cdx / cd : 0.0f, ryp = (cd > 0.001f) ? cdy / cd : 0.0f;
        float prof = (u < 0.35f) ? 0.0f : sinf(3.14159f * (u - 0.35f) / 0.65f);
        if (prof < 0) prof = 0;
        Nx -= rxp * prof * 0.85f; Ny -= ryp * prof * 0.85f;
        if (u < 0.45f) albedo *= 0.82f;
        break;
      }
      float len = sqrtf(Nx * Nx + Ny * Ny + Nz * Nz);
      float d = (Nx * Lx + Ny * Ly + Nz * Lz) / len;
      if (d < 0) d = 0;
      float s = d * d; s *= s; s *= d;
      float I = (0.15f + 0.72f * d + 0.55f * s) * albedo;
      if (I > 1.0f) I = 1.0f;
      uint16_t col = (I < 0.5f) ? lerpC(cShadow, cBase, I * 2.0f)
                                : lerpC(cBase, cHi, (I - 0.5f) * 2.0f);
      if (col == 0) col = 1;                        // keep 0 reserved for "off-disk"
      moonBuf[idx] = col;
    }
  }
  moonBufReady = true;
}

static inline float sstep(float a, float b, float x) {
  if (x < a) return 0.0f;
  if (x > b) return 1.0f;
  float t = (x - a) / (b - a);
  return t * t * (3.0f - 2.0f * t);
}

// Precompute the fog density: a smooth bank hugging the LOWER rim of the moon
// and rising up both flanks, with the top left clear and a faint channel down
// the bottom-centre. Computed once (static), in fog-sprite pixel coordinates.
void computeFogField() {
  for (int sy = 0; sy < FOG_H; sy++) {
    for (int sx = 0; sx < FOG_W; sx++) {
      float dx = (float)((sx + FOG_X) - MOON_X);
      float dy = (float)((sy + FOG_Y) - MOON_Y);
      float r  = sqrtf(dx * dx + dy * dy);
      float ny = dy / (r > 1.0f ? r : 1.0f);          // -1 top .. +1 bottom
      float gate = sstep(-0.72f, -0.05f, ny);          // clear top, fog lower ~250 deg
      float e1 = (r - MOON_R) / 15.0f;
      float rim = expf(-e1 * e1);                       // hug the rim (flanks/outline)
      float inside = (MOON_R - r) / MOON_R; if (inside < 0) inside = 0;
      float fill = (ny > 0 ? ny : 0) * (0.25f + 0.75f * inside);   // fill lower interior
      float d = gate * (rim * 1.2f + fill * 1.05f);
      if (r > MOON_R) { float e2 = (r - MOON_R) / 13.0f; d *= expf(-e2 * e2); }  // contain spread
      float n = 0.74f + 0.26f * sinf(dx * 0.055f) * cosf(dy * 0.05f + 0.6f);      // smooth wisp
      d *= n;
      float ec = dx / 12.0f;
      d *= 1.0f - 0.4f * expf(-ec * ec) * (ny > 0 ? ny : 0);        // faint red channel
      // fade the outer edges of the region to 0 so the fog never ends on a hard line
      const int m = 12;
      float fade = 1.0f;
      if (sx < m)            fade *= sx / (float)m;
      if (sx > FOG_W - 1 - m) fade *= (FOG_W - 1 - sx) / (float)m;
      if (sy < m)            fade *= sy / (float)m;
      if (sy > FOG_H - 1 - m) fade *= (FOG_H - 1 - sy) / (float)m;
      if (fade < 0) fade = 0;
      d *= fade;
      float a = d * 1.7f;
      if (a < 0) a = 0; else if (a > 0.98f) a = 0.98f;
      fogA[sy * FOG_W + sx] = (uint8_t)(a * 255.0f);
    }
  }
  fogFieldReady = true;
}

void enterAlarm(const String& title, const String& body, uint16_t color) {
  bool wasActive = alarmActive;
  alarmActive  = true;
  alarmTitle   = title;
  alarmBody    = body;
  alarmColor   = color;
  alarmBornAt  = millis();
  alarmFrameAt = 0;                 // force an immediate first frame
  bothDownSince = 0;
  fogDirty     = true;             // render the static fog once

  if (!moonBufReady)   computeMoonBuf();
  if (!fogFieldReady)  computeFogField();

  if (!wasActive) {
    scrollActive = false;
    page = PAGE_HOME;
    // free the notification sprite to make room for the fog sprite
    bodySpr.deleteSprite();
    if (!fogSprReady) { fogSpr.setColorDepth(16); fogSpr.createSprite(FOG_W, FOG_H); fogSprReady = true; }
    drawScene();                    // clean Home under the fog
  }
  // the premonition's text lives in the date band while the fog holds
  paintBg(0, 146, SCR_W, SCR_H - 146);
  drawBottomSparks();
  tft.setFreeFont(&FreeSerifItalic9pt7b);
  tft.setTextDatum(MC_DATUM);
  tft.setTextColor(C_CRIMSON_HI);
  String band = String("a premonition:  ") + alarmTitle;
  tft.drawString(band, SCR_W / 2, 157);
}

void dismissAlarm() {
  // A premonition is only the fog -- it leaves no prayer light and is not stored
  // as a revelation (prayer lights are for WhatsApp notifications only).
  alarmActive = false;
  if (fogSprReady) { fogSpr.deleteSprite(); fogSprReady = false; }
  bodySpr.createSprite(BODY_W, BODY_H);              // restore the notification sprite
  // swallow the release of the two held buttons so it can't trigger a normal action
  topPrev = (digitalRead(BTN_TOP_PIN) == LOW);
  botPrev = (digitalRead(BTN_BOTTOM_PIN) == LOW);
  topLongFired = botLongFired = true;
  page = PAGE_HOME;
  drawScene();
  Serial.println("ALARM DISMISSED");
}

// rebuild the moon + halo region into the sprite, lay the static fog over it,
// then push once (so nothing flickers). Holding both buttons thins the fog out.
void renderAlarmFrame() {
  uint32_t ms = millis();
  const int mcx = MOON_X - FOG_X, mcy = MOON_Y - FOG_Y;   // moon center in-sprite

  // 1) background gradient
  for (int ry = 0; ry < FOG_H; ry++) fogSpr.drawFastHLine(0, ry, FOG_W, bgAt(FOG_Y + ry));
  // 2) any stars that fall inside the region
  for (int k = 0; k < NSTARS; k++) {
    int sx = STARX[k] - FOG_X, sy = STARY[k] - FOG_Y;
    if (sx >= 0 && sx < FOG_W && sy >= 0 && sy < FOG_H)
      fogSpr.fillCircle(sx, sy, (k % 5 == 0) ? 2 : 1, C_STAR);
  }
  // 3) the cached moon
  for (int dy = -MOON_R; dy <= MOON_R; dy++)
    for (int dx = -MOON_R; dx <= MOON_R; dx++) {
      uint16_t c = moonBuf[(dy + MOON_R) * MOON_D + (dx + MOON_R)];
      if (c) fogSpr.drawPixel(mcx + dx, mcy + dy, c);
    }
  fogSpr.drawCircle(mcx, mcy, MOON_R, C_CRIMSON_DK);
  fogSpr.drawCircle(mcx, mcy, MOON_R - 1, C_CRIMSON_DK);

  // 4) the static fog bank, blended from the precomputed density field
  float hold = (bothDownSince != 0) ? (float)(ms - bothDownSince) / (float)ALARM_DISMISS_MS : 0.0f;
  if (hold > 1.0f) hold = 1.0f;
  float opacity = 1.0f - hold;                 // holding both keys thins the fog away
  const uint16_t fogc = tft.color565(104, 108, 122);   // dark cool mist
  for (int sy = 0; sy < FOG_H; sy++) {
    for (int sx = 0; sx < FOG_W; sx++) {
      uint8_t av = fogA[sy * FOG_W + sx];
      if (av == 0) continue;
      float a = av * (1.0f / 255.0f) * opacity;
      if (a <= 0.03f) continue;
      uint16_t under = fogSpr.readPixel(sx, sy);
      fogSpr.drawPixel(sx, sy, lerpC(under, fogc, a));
    }
  }

  // 5) the clock, drawn on top so the time stays readable through the fog
  String hhmm;
  if (timeSynced) { time_t now = time(nullptr); struct tm t; gmtime_r(&now, &t);
                    char b[8]; strftime(b, sizeof(b), "%H:%M", &t); hhmm = String(b); }
  else            hhmm = "--:--";
  fogSpr.setFreeFont(&FreeSerifBold24pt7b);
  if (fogSpr.textWidth(hhmm) > 2 * MOON_R - 12) fogSpr.setFreeFont(&FreeSerifBold18pt7b);
  fogSpr.setTextDatum(MC_DATUM);
  fogSpr.setTextColor(C_CRIMSON_DK); fogSpr.drawString(hhmm, mcx + 2, mcy + 3);
  fogSpr.setTextColor(C_GOLD);       fogSpr.drawString(hhmm, mcx, mcy);

  fogSpr.pushSprite(FOG_X, FOG_Y);
}

// dismiss only when BOTH buttons are held continuously for ALARM_DISMISS_MS
void handleAlarmButtons() {
  bool bothDown = (digitalRead(BTN_TOP_PIN) == LOW) && (digitalRead(BTN_BOTTOM_PIN) == LOW);
  uint32_t ms = millis();
  if (bothDown) {
    if (bothDownSince == 0) bothDownSince = ms;
    if (ms - bothDownSince >= ALARM_DISMISS_MS) dismissAlarm();
  } else {
    if (bothDownSince != 0) fogDirty = true;   // released early -> restore full fog once
    bothDownSince = 0;
  }
}

// parse "~ALARM " payload: "<color>\x1f<title>\x1f<body>"
void handleAlarm(String rest) {
  String color, title, body;
  int s1 = rest.indexOf(FSEP);
  if (s1 >= 0) {
    color = rest.substring(0, s1);
    int s2 = rest.indexOf(FSEP, s1 + 1);
    if (s2 >= 0) { title = rest.substring(s1 + 1, s2); body = rest.substring(s2 + 1); }
    else         { title = rest.substring(s1 + 1); }
  } else {
    body = rest;
  }
  title.trim();
  if (title.length() == 0) title = "Reminder";
  body.replace(NLENC, '\n');
  uint16_t col = hexColor(color, C_CRIMSON_HI);        // ominous crimson by default
  enterAlarm(title, body, col);
  Serial.print("ALARM: "); Serial.println(title);
}

// ---------- serial line handling ----------
void handleLine(String line) {
  // trim only outer whitespace; control separators (\x1f \x1e) are not whitespace
  line.trim();
  if (line.length() == 0) return;

  if (line.startsWith("~SYNC ")) {
    uint64_t epoch = strtoull(line.substring(6).c_str(), nullptr, 10);
    struct timeval tv; tv.tv_sec = (time_t)epoch; tv.tv_usec = 0;
    bool wasSynced = timeSynced;
    settimeofday(&tv, nullptr);
    timeSynced = true;
    Serial.print("SYNCED "); Serial.println((unsigned long)epoch);
    if (!wasSynced && !alarmActive) redrawCurrentPage();  // first sync draws the clock;
    // (during a premonition the fog frame shows the live clock, and a redraw would
    //  wipe the premonition's band text -- so leave the screen to renderAlarmFrame)
    return;
  }

  if (line.startsWith("~PREVIEW")) { handlePreview(line.substring(8)); return; }

  if (line.startsWith("~ALARM ")) { handleAlarm(line.substring(7)); return; }

  String title, colorStr, kind, message;
  int s1 = line.indexOf(FSEP);
  if (s1 >= 0) {                              // title \x1f color [\x1f kind] \x1f message
    title = line.substring(0, s1);
    int s2 = line.indexOf(FSEP, s1 + 1);
    if (s2 >= 0) {
      colorStr = line.substring(s1 + 1, s2);
      int s3 = line.indexOf(FSEP, s2 + 1);
      if (s3 >= 0) { kind = line.substring(s2 + 1, s3); message = line.substring(s3 + 1); }
      else         { message = line.substring(s2 + 1); }     // 3-field (no kind)
    } else { message = line.substring(s1 + 1); }
  } else {                                    // legacy: title|message
    int p = line.indexOf('|');
    if (p >= 0) { title = line.substring(0, p); message = line.substring(p + 1); }
    else        { title = "Revelation";        message = line; }
  }
  title.trim();
  if (title.length() == 0) title = "Revelation";
  message.replace(NLENC, '\n');               // decode internal newlines

  uint16_t col = hexColor(colorStr, C_LIGHT_DEF);
  bool group = (kind == "g");
  uint32_t viewedId = 0;                    // remember our spot so regrouping doesn't move us
  if (page == PAGE_NOTIF && orderN > 0 && cursor < orderN) viewedId = history[order[cursor]].id;
  pushNotif(title, message, col, group);
  rebuildOrder();
  if (page == PAGE_NOTIF) {
    int p = (viewedId != 0) ? orderPosOfId(viewedId) : -1;
    if (p >= 0) cursor = p; else if (cursor >= orderN) cursor = orderN - 1;
  }
  Serial.print("STORED: "); Serial.println(title);
}

void setup() {
  Serial.begin(115200);
  delay(300);
  Serial.println("BOOT: notifier(LotM) ready");

  pinMode(PIN_POWER_ON, OUTPUT); digitalWrite(PIN_POWER_ON, HIGH);
  pinMode(PIN_LCD_BL, OUTPUT);   digitalWrite(PIN_LCD_BL, HIGH);
  pinMode(BTN_TOP_PIN, INPUT_PULLUP);
  pinMode(BTN_BOTTOM_PIN, INPUT_PULLUP);

  tft.init();
  tft.setRotation(3);

  C_GOLD       = tft.color565(232, 196, 110);
  C_GOLD_DK    = tft.color565(122,  96,  42);
  C_PARCH      = tft.color565(220, 206, 168);
  C_DIM        = tft.color565(118, 120, 140);
  C_CRIMSON    = tft.color565(150,  24,  34);
  C_CRIMSON_HI = tft.color565(196,  72,  66);
  C_CRIMSON_DK = tft.color565( 78,  10,  16);
  C_STAR       = tft.color565( 90,  95, 120);
  C_PANEL      = tft.color565(  8,   9,  18);
  C_LIGHT_DEF  = tft.color565(150, 160, 210);   // default light when no color sent
  C_CRATER     = tft.color565( 96,  14,  22);   // recessed crater shadow
  C_CRATER_LIT = tft.color565(190,  66,  60);   // crater lit rim
  C_CRATER_SH  = tft.color565( 58,   8,  12);   // crater drop shadow

  bodySpr.setColorDepth(16);
  bodySpr.createSprite(BODY_W, BODY_H);

  randomSeed(esp_random());
  drawScene();
}

void loop() {
  while (Serial.available()) {
    char c = Serial.read();
    if (c == '\n' || c == '\r') {
      if (rxBuffer.length()) { handleLine(rxBuffer); rxBuffer = ""; }
    } else {
      rxBuffer += c;
      if (rxBuffer.length() > 600) rxBuffer = rxBuffer.substring(rxBuffer.length() - 600);
    }
  }

  // a danger premonition takes over everything until both keys dispel it
  if (alarmActive) {
    handleAlarmButtons();
    if (alarmActive) {                       // still up (not just dismissed)
      uint32_t ms = millis();
      // fog is static: render once when dirty, and continuously while holding
      // both keys (so it visibly thins as it's dispelled)
      bool holding = (bothDownSince != 0);
      if ((fogDirty || holding) && ms - alarmFrameAt >= 45) {
        alarmFrameAt = ms; renderAlarmFrame(); fogDirty = false;
      }
    }
    return;
  }

  handleButtons();

  // slow auto-scroll of a long notification body
  if (scrollActive) {
    uint32_t ms = millis();
    if (scrollPhase == 1) {
      if (ms - scrollStepAt >= 45) {
        scrollStepAt = ms; scrollY++;
        if (scrollY >= scrollMax) { scrollY = scrollMax; scrollPhase = 2; scrollPhaseUntil = ms + 1800; }
        renderBodyFrame();
      }
    } else if (ms >= scrollPhaseUntil) {
      if (scrollPhase == 0) { scrollPhase = 1; scrollStepAt = ms; }
      else { scrollY = 0; scrollPhase = 0; scrollPhaseUntil = ms + 1800; renderBodyFrame(); }
    }
  }

  // clock ticks on Home
  if (page == PAGE_HOME) {
    uint32_t nowMs = millis();
    if (nowMs - lastTickMs >= 500) {
      lastTickMs = nowMs;
      time_t now = time(nullptr); struct tm t; gmtime_r(&now, &t);
      static int lastMin = -1;
      if (t.tm_min != lastMin) { lastMin = t.tm_min; updateTime(false, &t); updateBottom(&t); }
    }
    // a save-preview burst takes over the light layer while active
    if (pvActive) {
      if (nowMs >= pvUntil) { pvActive = false; drawScene(); }
      else if (nowMs - orbTick >= 60) { orbTick = nowMs; renderPreview(); }
    } else if (notifCount > 0 && nowMs - orbTick >= 60) {
      orbTick = nowMs; renderLights();               // one prayer light per stored notification
    }
  }
}
