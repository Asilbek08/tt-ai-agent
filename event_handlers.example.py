"""Hodisa ishlovchilari namunasi (TTMediaBot dagi event_handlers.py kabi).

Ishlatish: faylni `event_handlers.py` nomi bilan nusxalang, `.env` da
BOT_EVENT_HANDLERS=true qiling yoki admin sifatida `/eh` yuboring.

Har bir funksiya birinchi argument sifatida `bot` ni oladi (src.bot.TTBot).
Mavjud hodisalar:
  on_connected(bot)                       serverga ulandi va kirdi
  on_connection_lost(bot)
  on_user_logged_in(bot, user)            user — TeamTalk User strukturasi
  on_user_logged_out(bot, user)
  on_user_joined_channel(bot, user)
  on_user_left_channel(bot, user)
  on_user_text_message(bot, message)      TextMessage strukturasi
  on_track_changed(bot, track)            pleyer holati/treki o'zgardi

Foydali metodlar:
  bot.send_to_user(user_id, text), bot.announce(text)
  bot.run_command(text)                   masalan bot.run_command("/v 5")
  bot.tt_text(value)                      TeamTalk satrini str ga aylantirish
"""


def on_user_joined_channel(bot, user):
    if user.nChannelID == bot.current_channel_id() and user.nUserID != bot.my_user_id():
        bot.send_to_user(user.nUserID, f"Xush kelibsiz, {bot.tt_text(user.szNickname)}!")
