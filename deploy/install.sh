#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
SINK="${PULSE_SINK:-tt_sink}"
NODE_V="v22.21.1"
POT_V="2.0.2"
POT_DIR="$HOME/.local/share/tt-pot"
cd "$APP_DIR"

say() { printf '\n==> %s\n' "$*"; }
PKGS="$(grep -vE '^[[:space:]]*(#|$)' deploy/apt-packages.txt | tr '\n' ' ')"

say "Tizim paketlari"
HAVE_ROOT=0
SUDO=""
if [ "$(id -u)" = "0" ]; then
  HAVE_ROOT=1
elif sudo -n true >/dev/null 2>&1; then
  HAVE_ROOT=1
  SUDO="sudo -n"
fi

if [ "$HAVE_ROOT" = "1" ]; then
  $SUDO apt-get update -qq
  $SUDO apt-get install -y --no-install-recommends $PKGS
  $SUDO loginctl enable-linger "$USER" || true
  echo "paketlar o'rnatildi"
else
  echo "root huquqi yo'q -- tizim paketlari o'tkazib yuborildi."
  echo
  echo "ROOT bilan bir marta bajarilishi kerak:"
  echo "  apt-get update && apt-get install -y --no-install-recommends $PKGS"
  echo "  loginctl enable-linger $USER"
fi

say "Python muhiti"
[ -d .venv ] || python3 -m venv .venv
./.venv/bin/pip install -q --upgrade pip
./.venv/bin/pip install -q -r requirements.txt
command -v 7z >/dev/null 2>&1 || ./.venv/bin/pip install -q py7zr
./.venv/bin/python tools/locales.py compile >/dev/null
echo "venv tayyor, tarjimalar kompilyatsiya qilindi"

say "TeamTalk SDK (Linux)"
if [ ! -f sdk/Library/TeamTalk_DLL/libTeamTalk5.so ]; then
  rm -rf sdk
  ./.venv/bin/python tools/download_sdk.py --platform ubuntu22_x86_64
else
  echo "Linux SDK allaqachon bor"
fi

say "Node.js ($NODE_V)"
if [ ! -x "$HOME/.local/bin/node" ]; then
  tmp="$(mktemp -d)"
  curl -fsSL "https://nodejs.org/dist/$NODE_V/node-$NODE_V-linux-x64.tar.xz" | tar xJ -C "$tmp"
  mkdir -p "$HOME/.local"
  cp -r "$tmp/node-$NODE_V-linux-x64/." "$HOME/.local/"
  rm -rf "$tmp"
fi
"$HOME/.local/bin/node" -v

say "bgutil PO token provayderi ($POT_V)"
if [ ! -f "$POT_DIR/build/main.js" ]; then
  tmp="$(mktemp -d)"
  curl -fsSL "https://github.com/Brainicism/bgutil-ytdlp-pot-provider/archive/refs/tags/$POT_V.tar.gz" \
    | tar xz -C "$tmp"
  mkdir -p "$POT_DIR"
  cp -r "$tmp/bgutil-ytdlp-pot-provider-$POT_V/server/." "$POT_DIR/"
  rm -rf "$tmp"
  (
    cd "$POT_DIR"
    export PATH="$HOME/.local/bin:$PATH"
    npm install --no-audit --no-fund
    npx --yes tsc
  )
fi
echo "provayder: $POT_DIR"

say "PulseAudio virtual kabel ($SINK)"
if systemctl --user is-enabled pipewire-pulse.service >/dev/null 2>&1; then
  echo "DIQQAT: pipewire-pulse yoniq, PulseAudio bilan to'qnashadi:"
  echo "  systemctl --user disable --now pipewire-pulse.service"
fi

pulseaudio --check >/dev/null 2>&1 || pulseaudio --start --exit-idle-time=-1 || true
sleep 1
pactl list short sinks 2>/dev/null | grep -qF "$SINK" \
  || pactl load-module module-null-sink "sink_name=$SINK" \
       "sink_properties=device.description=$SINK" >/dev/null 2>&1 || true
if pactl list short sinks 2>/dev/null | grep -qF "$SINK"; then
  echo "null-sink '$SINK' ishlayapti"
else
  echo "null-sink yaratilmadi -- PulseAudio ni tekshiring: pactl info"
fi

say ".env ni Linuxga moslash"
./.venv/bin/python deploy/linux_env.py

say "systemd user service"
mkdir -p "$HOME/.config/systemd/user"
sed "s|@APP_DIR@|$APP_DIR|g" deploy/tt-ai-agent.service \
  > "$HOME/.config/systemd/user/tt-ai-agent.service"
cp deploy/tt-pot.service "$HOME/.config/systemd/user/tt-pot.service"
systemctl --user daemon-reload
systemctl --user enable --now tt-pot.service
echo "service o'rnatildi: tt-ai-agent, tt-pot"

say "Keyingi qadamlar"
cat <<'MSG'
1) Gemini kaliti (bepul): https://aistudio.google.com/apikey
     .env ga yozing:  GEMINI_API_KEY=<kalit>

2) YouTube cookie fayli -- AYNAN SHU SERVERDA yaratilgan bo'lishi kerak
   (boshqa kompyuterdan ko'chirilgan Google sessiyasi 403 beradi):
     ~/.config/tt-ai-agent/youtube-cookies.txt   (chmod 600)
   .env:  STREAM_COOKIES_FILE=/home/<user>/.config/tt-ai-agent/youtube-cookies.txt

3) Yoqish:
     systemctl --user enable --now tt-ai-agent
     journalctl --user -u tt-ai-agent -f
MSG
