# Linux serverga joylash

Asosiy qo'llanma — loyiha ildizidagi README.md. Bu yerda Linux server haqida batafsilroq.

## Audio zanjiri

```
yt-dlp (havola) -> libmpv --pulse--> tt_sink --(.monitor)--> TeamTalk bot mikrofoni
```

Windowsdagi "Line 1" ning aynan analogi. Brauzer, Xvfb va ekran kerak emas.
Yondashuv TTMediaBot (gumerov-amir, MIT) dan olingan: yt-dlp shu jarayon
ichida ishlaydi va bitta doimiy mpv pleyeri trekni darhol almashtiradi.

## YouTube serverda nima talab qiladi

Datacenter IP sidan YouTube "Sign in to confirm you're not a bot" deydi.
Ishlashi uchun uchtasi birga kerak:

| Nima | Nega |
|---|---|
| `youtube-cookies.txt` | Google sessiyasi. **Shu serverda yaratilgan** bo'lishi shart — boshqa kompyuterdan ko'chirilgani `googlevideo` da 403 beradi (DBSC). |
| Node.js | yt-dlp YouTube JS jumboqlarini yechadi (`--js-runtimes node:...`). |
| bgutil PO token serveri (`tt-pot.service`) | YouTube oqim uchun PO token talab qiladi. |

Mijoz: `web_embedded` — `available_at` kutishisiz. Boshqa web mijozlar har
trekda ~5 s kutish qo'yadi; ular faqat zaxira (`STREAM_FALLBACK_CLIENT`).

O'lchangan tezlik: `/p` ~4.5 s (qidiruv ~1.5 s + havola ~2.3 s + start
~0.6 s), `/n` `/b` ~0.1–0.5 s (havolalar oldindan olinadi).

## Qadamlar

### 1. SSH kalitini o'rnatish

```
mkdir -p ~/.ssh && chmod 700 ~/.ssh
echo "<ochiq kalit>" >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
```

### 2. Fayllarni ko'chirish

`git clone` bilan yoki Windowsdan (Git Bash):

```
SSH_HOST=server.example.com SSH_PORT=22 bash deploy/sync.sh
```

Ko'chirilmaydi: `.venv`, `sdk/`, `.env`, `__pycache__`.

### 3. O'rnatish (serverda)

```
cd ~/tt-ai-agent && bash deploy/install.sh
```

Skript: apt paketlari (`libmpv2` va boshqalar), venv, Linux TeamTalk SDK,
Node.js, PO token provayderi, null-sink, `.env` ni Linuxga moslash,
`tt-ai-agent` va `tt-pot` systemd user service lari.

### 4. Gemini kaliti

Bepul kalit: https://aistudio.google.com/apikey — `.env` ga:

```
GEMINI_API_KEY=<kalit>
```

Model: `gemini-3.5-flash-lite`, limiti tugasa `gemini-3.1-flash-lite`
(bepul limitlar har bir model uchun alohida).

### 5. Yoqish

```
systemctl --user enable --now tt-ai-agent
systemctl --user status tt-ai-agent tt-pot
journalctl --user -u tt-ai-agent -f
```

## Tekshirish

```
pactl list short sinks | grep tt_sink          # virtual kabel bormi
curl -s http://127.0.0.1:4418/ping             # PO token serveri
.venv/bin/python run.py devices                # bot qurilmani ko'radimi
.venv/bin/python run.py play "test"            # YouTube ijrosi
.venv/bin/python run.py ask "salom"            # Gemini javobi
.venv/bin/python tools/locales.py stats        # tarjimalar
```

## Eslatmalar

- **PipeWire** o'rnatilgan bo'lsa PulseAudio bilan to'qnashadi:
  `systemctl --user disable --now pipewire-pulse.service`
- Sessiyasiz ishlashi uchun: `sudo loginctl enable-linger $USER`
  (install.sh buni o'zi qiladi).
- Cookie muddati tugasa YouTube yana "bot" deb rad etadi — faylni yangilang.
- `/q` bilan o'chirilgan bot systemd tomonidan qayta yoqilmaydi
  (`RestartPreventExitStatus=64`); qayta yoqish:
  `systemctl --user start tt-ai-agent`. `/rs` esa botni o'zi qayta ochadi.
- VK va Yandex Music tokenlari `.env` da (`VK_TOKEN`, `YANDEX_MUSIC_TOKEN`).
