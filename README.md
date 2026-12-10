# TeamTalk AI Agent

TeamTalk 5 serveri uchun media pleyer va sun'iy intellekt (Gemini) bot.

Bot kanalga musiqa, radio va video ovozini eshittiradi, buyruqlarni bajaradi
va oddiy so'z bilan yozilgan xabarlarga Google Gemini orqali javob beradi.
"YouTube dan Ummon ni qo'y", "navbatga shuni qo'y", "yarim ton ko'tar",
"Temp FM ni yoq" kabi iltimoslarni AI o'zi tushunib, kerakli buyruqni bajaradi.

Muallif: **Asilbek Keldibekov**

## Imkoniyatlar

- **Media pleyer** — YouTube, VK, Yandex Music, radio kutubxonasi va
  to'g'ridan-to'g'ri havolalar (radio oqimlari, yt-dlp qo'llaydigan saytlar).
- **Boshqaruv** — ovoz, tezlik, ton (1 ton / yarim ton), oldinga-orqaga surish,
  rejimlar (bitta trek, takrorlash, ro'yxat, tasodifiy), navbat, sevimlilar,
  oxirgi ijro etilganlar.
- **Yuklab olish** — joriy trekni mp3 yoki YouTube videosini mp4 qilib kanal
  fayllariga joylaydi.
- **Gemini AI** — chatda javob beradi, pleyer va serverni ko'rib turadi, botning
  barcha buyruqlarini so'z bilan aytilganda bajaradi (admin buyruqlarini faqat
  adminlar uchun).
- **Server boshqaruvi** — akkaunt yaratish/o'chirish, umumiy xabar, kick, ban,
  unban (bot akkaunti serverda admin bo'lishi kerak).
- **8 til** — o'zbek, rus, ingliz, ispan, venger, indonez, portugal, turk.
- **Windows va Linux** — Linuxda systemd xizmati sifatida doimiy ishlaydi.

## Qanday ishlaydi

```
YouTube / VK / Yandex / radio
          |
       yt-dlp + libmpv  (alohida jarayon)
          |  chiqish qurilmasi   SOUND_OUTPUT_DEVICE
          v
   virtual audio kabel   Windows: Virtual Audio Cable ("Line 1")
                         Linux:   PulseAudio null-sink (tt_sink)
          |  kirish qurilmasi    SOUND_INPUT_DEVICE
          v
   TeamTalk bot "mikrofoni"  ->  kanal
```

Pleyer ovozni virtual kabelga chiqaradi, bot esa shu kabelni mikrofon qilib
kanalga uzatadi. Kompyuterning tizim ovoziga tegilmaydi.

## Talablar

| | Windows 10/11 | Linux (Ubuntu 22.04+ / Debian 12+) |
|---|---|---|
| Python | 3.11 yoki yangi | 3.11 yoki yangi |
| libmpv | `mpv-2.dll` | `libmpv2` paketi |
| Virtual audio kabel | Virtual Audio Cable yoki VB-CABLE | PulseAudio (`tt_sink`) |
| 7-Zip | SDK arxivini ochish uchun | `p7zip-full` |
| ffmpeg | ixtiyoriy (`dl` mp3/mp4 uchun) | ixtiyoriy (`dl` mp3/mp4 uchun) |
| Node.js | ixtiyoriy | YouTube uchun (o'rnatish skripti qo'yadi) |

Shuningdek kerak: TeamTalk 5 serveridagi bot akkaunti va bepul Gemini kaliti
(https://aistudio.google.com/apikey).

TeamTalk 5 SDK repozitoriyaga kiritilmagan — u `tools/download_sdk.py`
bilan BearWare saytidan yuklab olinadi.

## O'rnatish: Windows

1. Loyihani yuklab oling:

```powershell
git clone https://github.com/<foydalanuvchi>/tt-ai-agent.git
```

```powershell
cd tt-ai-agent
```

2. Python muhitini yarating va kutubxonalarni o'rnating:

```powershell
python -m venv .venv
```

```powershell
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

3. TeamTalk SDK ni yuklab oling (7-Zip o'rnatilgan bo'lishi kerak):

```powershell
.venv\Scripts\python.exe tools\download_sdk.py
```

4. libmpv: https://sourceforge.net/projects/mpv-player-windows/files/libmpv/
   dan `mpv-dev-x86_64-*.7z` arxivini yuklab, ichidagi `libmpv-2.dll` ni
   loyiha papkasiga `mpv-2.dll` nomi bilan qo'ying.

5. Virtual audio kabelni o'rnating (Virtual Audio Cable yoki VB-CABLE).
   Pleyer ovozi kabelning chiqishiga ("Line 1" render) tushadi, bot uni
   kirishidan ("Line 1" capture) oladi.

6. Sozlamalar faylini yarating va to'ldiring (pastdagi "Sozlash" bo'limi):

```powershell
copy .env.example .env
```

7. Ovoz qurilmalari raqamlarini ko'ring va `.env` dagi `SOUND_OUTPUT_DEVICE`
   hamda `SOUND_INPUT_DEVICE` ga yozing:

```powershell
.venv\Scripts\python.exe run.py devices
```

8. Botni ishga tushiring:

```powershell
.venv\Scripts\python.exe run.py
```

## O'rnatish: Linux (server)

1. Loyihani yuklab oling:

```bash
git clone https://github.com/<foydalanuvchi>/tt-ai-agent.git ~/tt-ai-agent
cd ~/tt-ai-agent
```

2. O'rnatish skriptini ishga tushiring:

```bash
bash deploy/install.sh
```

Skript quyidagilarni bajaradi: tizim paketlari (`libmpv2`, `pulseaudio`,
`p7zip-full` va boshqalar; root yoki sudo kerak — bo'lmasa kerakli buyruqni
ko'rsatadi), Python muhiti, Linux uchun TeamTalk SDK, Node.js va YouTube uchun
PO token serveri (`tt-pot` xizmati), PulseAudio virtual kabeli `tt_sink`,
`.env` fayli (`.env.example` dan) va systemd xizmatlari.

3. `.env` ni to'ldiring: `TT_HOST`, `TT_USERNAME`, `TT_PASSWORD`, `TT_CHANNEL`,
   `GEMINI_API_KEY`.

```bash
nano .env
```

4. Qurilmalarni tekshiring. Skript ularni nom bilan yozib qo'yadi
   (`pulse/tt_sink` va `Monitor of tt_sink`); xohlasangiz raqamga almashtiring:

```bash
.venv/bin/python run.py devices
```

5. Botni yoqing va jurnalni kuzating:

```bash
systemctl --user enable --now tt-ai-agent
journalctl --user -u tt-ai-agent -f
```

Linuxda YouTube uchun eslatmalar:

- Server IP sidan YouTube "Sign in to confirm you're not a bot" deyishi mumkin.
  Bunda Netscape formatidagi cookie fayli kerak (`STREAM_COOKIES_FILE`) va u
  **shu serverning o'zida** yaratilgan bo'lishi shart.
- PipeWire o'rnatilgan bo'lsa PulseAudio bilan to'qnashadi:
  `systemctl --user disable --now pipewire-pulse.service`
- Windows kompyuterdan serverga fayllarni ko'chirish uchun:
  `SSH_HOST=server.example.com SSH_PORT=22 bash deploy/sync.sh`

## Sozlash (.env)

Barcha sozlamalar `.env` faylida; har bir kalitning izohi `.env.example` da.
Admin buyruqlari bilan o'zgartirilgan qiymatlar (til, taxallus, provayder,
adminlar va hokazo) ham darhol `.env` ga yoziladi.

| Kalit | Vazifasi |
|---|---|
| `TT_HOST`, `TT_TCP_PORT`, `TT_UDP_PORT` | TeamTalk server manzili va portlari |
| `TT_USERNAME`, `TT_PASSWORD` | bot akkaunti |
| `TT_NICKNAME`, `TT_CHANNEL`, `TT_CHANNEL_PASSWORD` | taxallus va kanal |
| `GEMINI_API_KEY` | Gemini kaliti; `AI_MODEL`, `AI_FALLBACK_MODELS` — modellar |
| `SOUND_OUTPUT_DEVICE`, `SOUND_INPUT_DEVICE` | ovoz qurilmalari raqami (`run.py devices`) |
| `PLAYER_VOLUME`, `PLAYER_MAX_VOLUME` | boshlang'ich ovoz va chegara |
| `PLAYER_DEFAULT_SERVICE` | `yt`, `vk`, `yam` yoki `radio` |
| `VK_TOKEN`, `YANDEX_MUSIC_TOKEN` | VK va Yandex Music uchun tokenlar |
| `RADIO_DIR` | radio kutubxonasi papkasi (standart `data/radio`) |
| `BOT_LANGUAGE` | `uz`, `ru`, `en`, `es`, `hu`, `id`, `pt_BR`, `tr` |
| `BOT_ADMINS` | qo'shimcha bot adminlari (server adminlari doim admin) |
| `BOT_CHAT_MODE` | `true` — AI javob beradi, `false` — faqat buyruqlar |

`.env` faylini hech kimga bermang va repozitoriyaga qo'shmang — unda parol
va kalitlar saqlanadi.

## Buyruqlar

Buyruqlar oddiy (`p ummon`) yoki `/` bilan (`/p ummon`) yoziladi. Buyruq
bo'lmagan xabarlarga AI javob beradi. Yordam: `h`, bitta buyruq haqida: `h p`.

| Buyruq | Vazifasi |
|---|---|
| `p SO'ROV` | qidirib qo'yish; `p` yolg'iz — pauza/davom |
| `u HAVOLA` | havoladan ijro (radio, YouTube, boshqa saytlar) |
| `sv [yt\|vk\|yam\|radio]` | provayder tanlash |
| `n`, `b`, `c [N]` | keyingi, oldingi, natijalar ro'yxatidan tanlash |
| `s`, `pause`, `resume` | to'xtatish, pauza, davom |
| `v [0-100]` | ovoz |
| `sp [0.25-4]` | tezlik |
| `pt [TON]` | ton: `pt 1` — 1 ton yuqori, `pt 0.5` — yarim ton, `pt -1` — past, `pt 0` — asl |
| `sf`, `sb [SEKUND]` | oldinga / orqaga surish |
| `m [st\|rt\|tl\|rtl\|rnd]` | rejim |
| `qa SO'ROV`, `ql`, `qc [N]` | navbat: qo'shish, ro'yxat, tozalash |
| `f`, `f+`, `f-N`, `f N` | sevimlilar |
| `r [N]` | oxirgi ijro etilganlar |
| `rl` | radio kutubxonasi |
| `gl` | joriy trek havolasi |
| `dl`, `dl mp4` | trekni mp3 / YouTube videosini mp4 qilib kanalga yuklash |
| `np`, `status`, `a` | nima ijroda, bot holati, bot haqida |
| `reset` | AI suhbat tarixini tozalash |

**Admin buyruqlari** (TeamTalk server admini yoki `BOT_ADMINS` dagi login):

| Buyruq | Vazifasi |
|---|---|
| `cl`, `cn`, `cs`, `cg` | til, taxallus, status, jins |
| `jc [KANAL \| PAROL]`, `gcid` | kanalga o'tish, kanal ID si |
| `chat [on\|off]` | chat rejimi |
| `ac LOGIN PAROL [admin]`, `ad LOGIN`, `al` | akkauntlar: yaratish, o'chirish, ro'yxat |
| `bm MATN` | serverdagi hammaga umumiy xabar |
| `kick FOYDALANUVCHI`, `ban FOYDALANUVCHI`, `unban [IP\|LOGIN]` | serverdan chiqarish, ban, banni olish |
| `ra NOM HAVOLA`, `rd NOM\|RAQAM` | radio qo'shish / o'chirish |
| `ua ±LOGIN`, `ub ±LOGIN`, `bc ±BUYRUQ` | adminlar, bloklanganlar, bloklangan buyruqlar |
| `l`, `cm`, `cc`, `va`, `eh` | qulflash, e'lonlar, kesh, ovoz uzatish, hodisalar |
| `devices` | ovoz qurilmalari raqamlari |
| `sc`, `rs`, `q` | sozlamalarni saqlash, qayta ishga tushirish, o'chirish |

## Radio kutubxonasi

Radiolar `data/radio` papkasidagi `.m3u` / `.m3u8` fayllardan olinadi (har bir
fayl — bitta radio, nomi fayl nomidan). Yangi radio qo'shish:

- papkaga `.m3u8` fayl tashlang — bot qayta ishga tushirishsiz ko'radi;
- yoki admin buyrug'i: `ra Temp FM https://example.com/stream.mp3`

Radio havolalari foydalanuvchilarga ko'rsatilmaydi: statusda faqat radio nomi
turadi, `gl` va `dl` radio uchun ishlamaydi.

## Foydali buyruqlar

```bash
python run.py devices          # ovoz qurilmalari raqamlari
python run.py play "so'rov"    # pleyerni TeamTalk'siz sinash
python run.py ask "salom"      # Gemini javobini sinash
python tools/locales.py all    # tarjimalarni yangilash va kompilyatsiya qilish
python tools/locales.py stats  # qaysi tilda nechta tarjima bor
```

## Loyiha tuzilmasi

```
run.py                  ishga tushirish nuqtasi
config/system_prompt.txt  bot xulqi (AI uchun ko'rsatma)
src/bot.py              TeamTalk ulanishi, hodisalar, status
src/commands/           foydalanuvchi va admin buyruqlari
src/player/             pleyer: mpv, provayderlar, radio, navbat, yuklash
src/ai/                 Gemini suhbati va xabarlar navbati
src/tt/                 TeamTalk SDK va kirish qurilmalari
locale/                 til paketlari (.po)
deploy/                 Linux o'rnatish skripti va systemd xizmatlari
tools/                  SDK yuklovchi, tarjima vositalari
```

## Litsenziya va minnatdorchilik

Pleyer buyruqlarining mantig'i va tarjimalarning bir qismi
[TTMediaBot](https://github.com/gumerov-amir/TTMediaBot) (MIT) loyihasidan
olingan — batafsil `THIRD_PARTY_NOTICES.md` da. TeamTalk 5 SDK — BearWare.dk
mahsuloti va o'z litsenziyasi bilan tarqatiladi.
