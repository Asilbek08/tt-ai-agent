#!/usr/bin/env bash
set -euo pipefail

SINK="${PULSE_SINK:-tt_sink}"

if ! command -v pactl >/dev/null 2>&1; then
  echo "pactl topilmadi. O'rnatish: sudo apt install pulseaudio-utils" >&2
  exit 1
fi

if pactl list short sinks | awk -F'\t' '{print $2}' | grep -qx "$SINK"; then
  echo "null-sink '$SINK' allaqachon mavjud"
else
  pactl load-module module-null-sink \
    sink_name="$SINK" \
    sink_properties=device.description="$SINK"
  echo "null-sink '$SINK' yaratildi"
fi

echo
echo "Pleyer ovozi   -> $SINK"
echo "Bot mikrofoni  -> $SINK.monitor"
echo
echo ".env da quyidagilarni yozing:"
echo "  SOUND_OUTPUT_DEVICE=pulse/$SINK      (raqami: python run.py devices)"
echo "  SOUND_INPUT_DEVICE=Monitor of $SINK"
echo
echo "Doimiy qilish uchun /etc/pulse/default.pa ga qo'shing:"
echo "  load-module module-null-sink sink_name=$SINK sink_properties=device.description=$SINK"
