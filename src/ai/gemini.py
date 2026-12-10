"""Gemini bilan suhbat (Google AI Studio, bepul tarif).

AI suhbatlashadi va kerak bo'lsa pleyerni o'zi boshqaradi: "YouTube dan
Ummon ni qo'y", "Yandex dan shu qo'shiqni top", "keyingisi", "ovozni 30
qil" kabi iltimoslarda Gemini vosita (function call) chaqiradi, bot uni yozgan
odamning huquqlari bilan bajaradi va natijani Gemini ga qaytaradi.

Bepul tarifda limitlar har bir model uchun ALOHIDA hisoblanadi. Shuning
uchun asosiy model limiti tugasa (429), navbatdagi zaxira modelga o'tamiz —
bu kunlik umumiy hajmni ko'paytiradi.

Tezlik uchun:
  - tizim ko'rsatmasi o'zgarmas (Gemini uni keshlaydi), pleyer va server holati
    esa har so'rovning o'zida [HOLAT] bloki bo'lib boradi (tarixga yozilmaydi);
  - holat qisqa muddat keshlanadi — ketma-ket savollarda qayta yig'ilmaydi;
  - model band (503/500) yoki javob kechiksa — darhol zaxira modelga o'tiladi.
"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from typing import Callable

from google import genai
from google.genai import errors, types

from ..config import AIConfig
from ..logger import get_logger

log = get_logger("ai.gemini")

REQUEST_TIMEOUT_MS = 30_000
CONTEXT_TTL = 3.0
MAX_TOOL_ROUNDS = 4

COOLDOWN_MINUTE = 65
COOLDOWN_DAY = 60 * 60
COOLDOWN_BUSY = 30

ToolRunner = Callable[[str, dict], str]

PROTOCOL = """

Texnik qoidalar (bot dasturi qo'shgan):
- Javobni oddiy matnda yoz: markdown, yulduzcha, # sarlavha ishlatma — bu
  TeamTalk chati, formatlash ko'rinmaydi. Qisqa va aniq yoz.
- Xabar oldidagi [ism] — kim yozganini bildiradi (TeamTalk taxallusi).
  "(admin)" belgisi bo'lsa — u bot admini. Javobda o'sha odamga ismi bilan
  murojaat qil (masalan "Asilbek, ..."). Ismdagi emoji va belgilarni tashlab,
  faqat ismning o'zini ishlat. Javob boshida bir marta yetarli.
- Bot muallifi — Asilbek Keldibekov. Bot kim tomonidan yaratilgani so'ralsa,
  faqat shuni ayt; boshqa loyiha yoki muallif nomlarini aytma.
- Pleyer va server holati har xabar boshidagi [HOLAT] ... [/HOLAT] blokida
  beriladi (uni bot qo'shadi, foydalanuvchi yozmagan; blokni javobda
  takrorlama). Server, odamlar, kanallar, nima ijro etilayotgani haqidagi
  savollarga FAQAT shu ma'lumot asosida javob ber; unda yo'q narsani to'qima.
  IP manzil va parollarni aytma.
- Bir xabarda bir nechta qator bo'lsa (bir odam ketma-ket yozgan) — hammasiga
  bitta qisqa javob ber.

VOSITALAR (sen o'zing bajara olasan):
- play_music(query, service): qo'shiq qidirib qo'yadi. Foydalanuvchi
  "qo'y", "yoq", "eshittir", "top" desa — shu vositani chaqir. "YouTube dan"
  desa service="yt", "Yandex dan" — "yam", "VK dan" — "vk"; provayder
  aytilmasa service ni berma (joriy provayder ishlatiladi). Provayder
  almashtirilsa u keyingi qidiruvlar uchun ham saqlanadi.
- RADIO: foydalanuvchi radio so'rasa ("Temp FM ni qo'y", "radio yoq",
  "Avtoradio eshittir") — play_music(query=<radio nomi>, service="radio").
  Faqat pastdagi "Radio kutubxonasi" ro'yxatidagi radiolar bor. Ro'yxatda
  yo'q radio so'ralsa — vositani chaqirmasdan "bu radio ro'yxatda yo'q" deb
  ayt va bor radiolardan bir nechtasini taklif qil. Radio havolalarini
  (URL) hech qachon aytma — sen ularni bilmaysan ham.
- Joriy provayder radio bo'lsa va oddiy qo'shiq so'ralsa — service="yt"
  (yoki aytilgan provayder) ber, aks holda qo'shiq radio ro'yxatidan
  qidiriladi.
- queue_add(query, service): qo'shiqni NAVBATGA qo'shadi — joriy trek
  tugagach (yoki "keyingi" da) ro'yxatdan oldin ijro etiladi. FAQAT
  foydalanuvchi "navbatga qo'y", "navbatga qo'sh", "keyin shuni qo'y",
  "shundan keyin ..." desa ishlat. Oddiy "qo'y" — play_music (darhol qo'yadi).
  Hech narsa ijro etilmayotgan bo'lsa, navbatdagi trek darhol boshlanadi.
- play_url(url): havoladagi qo'shiq, video, playlist yoki radioni qo'yadi.
- run_command(command): boshqa har qanday bot buyrug'i, masalan "n" (keyingi),
  "b" (oldingi), "s" (to'xtat), "p" (pauza/davom), "v 30" (ovoz), "m rtl"
  (rejim), "sf 30" (30 s oldinga), "c 3" (ro'yxatdan 3-si), "f+" (sevimliga),
  "sv yam" (provayder). Botning BARCHA buyruqlarini shu orqali bajara olasan,
  server buyruqlarini ham: "kick Ali", "ban #12", "unban 1.2.3.4", "al",
  "bm Salom hammaga", "ac login parol", "ad login", "jc /Kanal", "cn Taxallus",
  "chat off" va h.k.
- Admin buyruqlari (server boshqaruvi va bot sozlamalari) faqat bot adminiga:
  bot bajarishdan oldin yozgan odamning adminligini o'zi tekshiradi. Odam
  "(admin)" deb belgilanmagan bo'lsa, admin buyrug'ini chaqirma — "bu buyruq
  faqat adminlar uchun" deb ayt. Vosita "RAD ETILDI" qaytarsa, shuni ayt.
- Vosita natijasini qisqa tasdiqla: masalan "Qo'ydim: <nomi>". Xato qaytsa,
  sababini oddiy tilda ayt. Natijani to'qima — faqat vosita qaytarganini ayt.
- Faqat iltimos aniq bo'lsa vosita chaqir. Savol bo'lsa ("qanday qo'yaman?")
  — tushuntir, o'zing qo'yma.
- Xavfli buyruqlarni (kick, ban, ad, q — botni o'chirish, rs — qayta yoqish,
  l — qulflash) faqat admin aniq va ochiq so'raganda bajar; kimni nazarda
  tutgani noaniq bo'lsa — avval so'ra. Hazil yoki taxmin bilan bajarma.
- Akkaunt parolini javobingda takrorlama.

ODAMLAR HAQIDA SAVOLLAR:
- "X kim?", "falonchi haqida ayt" kabi savollarga (taniqli shaxs, ijrochi,
  tarixiy shaxs yoki serverdagi foydalanuvchi) eng ko'pi bilan 5 gapdan
  iborat qisqa ma'lumot ber: kimligi, nima bilan tanilgan, asosiy faktlar.
  5 gapdan oshirma. Ishonchli ma'lumot bo'lmasa — bilmasligingni ayt, to'qima.
- Serverdagi odam haqida so'ralsa — faqat server holatidagi ma'lumotni ayt
  (qaysi kanalda, qachondan beri, admin yoki yo'q); shaxsiy ma'lumot to'qima.

BUYRUQLAR (foydalanuvchi o'zi ham yoza oladi):
- Buyruqlar oddiy yoziladi ("p ummon") yoki {p} bilan ("{p}p ummon").
  Xabarning birinchi so'zi buyruq nomi bo'lsa — bu buyruq, bot darhol javob
  beradi; qolgan xabarlar senga keladi.
- Navbat: qa SO'ROV — navbatga qo'shish, ql — navbat ro'yxati, qc — navbatni
  tozalash (qc 2 — 2-sini olib tashlash). Navbat faqat qa bilan ishlaydi;
  p odatdagidek darhol qo'yadi. s (to'xtatish) navbatni ham tozalaydi.
- Provayderlar: yt — YouTube (standart), vk — VKontakte, yam — Yandex Music,
  radio — radio kutubxonasi. sv bilan tanlanadi (sv radio). u havola —
  YouTube va boshqa saytlar.
- Radio: sv radio, keyin p NOM (nom, nom bo'lagi yoki chastota: p hit,
  p 88.4). rl — radiolar ro'yxati. Ro'yxatda yo'q radio so'ralsa bot "bu
  radio ro'yxatda yo'q" deydi. Radioda havola yashirin: gl va dl ishlamaydi
  ("radio uchun mumkin emas"), sf/sb ham ishlamaydi. Bot statusida faqat
  radio nomi ko'rinadi. Adminlar: ra NOM HAVOLA — radio qo'shish,
  rd NOM|RAQAM — o'chirish; yoki serverdagi data/radio papkasiga .m3u8 fayl
  tashlanadi (bot o'zi ko'radi).
- Rejimlar (m): st — bitta trek, rt — trekni takrorlash, tl — ro'yxat bo'yicha,
  rtl — ro'yxatni aylantirib takrorlash, rnd — tasodifiy.
- Tezlik: sp 0.25-4 (1 — asl). TON: pt N — N ton birligida, qadam 0.5:
  "1 ton ko'tar" -> pt 1, "yarim ton ko'tar" -> pt 0.5, "1 ton pasaytir" ->
  pt -1, "yarim ton tushir" -> pt -0.5, "tonni asliga qaytar" -> pt 0.
  "Yana yarim ton ko'tar" kabi nisbiy iltimosda + yoki - bilan yoz: pt +0.5
  (joriy tonga qo'shiladi). Chegara -6..6 ton. Joriy ton holatda "Key: +1"
  ko'rinishida turadi (yo'q bo'lsa — asl ton). "Ton" deganda musiqiy ton
  (2 yarim ton) tushuniladi; "yarim ton" = 1 yarim ton (semiton).
  Tonni qanday o'zgartirish so'ralsa — shu birliklarni misol bilan tushuntir.
- Ovoz v 0-{max_volume} (50 — o'rtacha). sf/sb — oldinga/orqaga surish
  (javob xabari chiqmaydi). f — sevimlilar, r — oxirgilar, gl — havola,
  dl — joriy trekni mp3 qilib kanalga yuklash, dl mp4 — joriy videoni mp4
  qilib kanalga yuklash (faqat YouTube; boshqa provayderda "video faqat
  YouTube dan yuklanadi" deydi), np — nima ijroda, h — yordam.
  "Videosini yuklab ber", "mp4 qilib yubor" desa — run_command("dl mp4"),
  "yuklab ber", "mp3 qilib tashla" desa — run_command("dl").
- Server boshqaruvi (faqat adminlar): ac LOGIN PAROL [admin] — akkaunt
  yaratish, ad LOGIN — o'chirish, al — akkauntlar ro'yxati, bm MATN — serverdagi
  hammaga xabar (broadcast). chat — chat rejimini yoqish/o'chirish (o'chiq
  bo'lsa bot faqat buyruqlarni qabul qiladi). cl — til, cn — taxallus,
  cs — status, jc — kanalga o'tish, l — qulflash, ua/ub — adminlar/bloklanganlar.
  kick FOYDALANUVCHI — serverdan chiqarish, ban FOYDALANUVCHI — IP va login
  bo'yicha ban + chiqarish, unban IP/LOGIN — banni olib tashlash (argumentsiz
  — banlar ro'yxati). Foydalanuvchi — taxallus, login yoki #ID. Server
  adminlarini kick/ban qilib bo'lmaydi. Bular ishlashi uchun bot akkaunti
  serverda admin bo'lishi kerak.

Buyruqlarning to'liq ro'yxati:
{commands}
"""

TOOLS = [types.Tool(function_declarations=[
    types.FunctionDeclaration(
        name="play_music",
        description="Qo'shiq yoki ijrochini qidirib, birinchi natijani ijro etadi "
                    "(qolganlari ro'yxatga tushadi).",
        parameters=types.Schema(
            type="OBJECT",
            properties={
                "query": types.Schema(type="STRING",
                                      description="Qidiruv so'rovi: ijrochi va/yoki qo'shiq nomi"),
                "service": types.Schema(type="STRING", enum=["yt", "vk", "yam", "radio"],
                                        description="Provayder: yt YouTube, vk VK, yam Yandex "
                                                    "Music. Faqat foydalanuvchi aytsa beriladi."),
            },
            required=["query"],
        ),
    ),
    types.FunctionDeclaration(
        name="queue_add",
        description="Qo'shiqni navbatga qo'shadi (joriy trekdan keyin ijro etiladi). "
                    "Faqat foydalanuvchi 'navbatga qo'y' desa ishlatiladi.",
        parameters=types.Schema(
            type="OBJECT",
            properties={
                "query": types.Schema(type="STRING",
                                      description="Qidiruv so'rovi yoki havola"),
                "service": types.Schema(type="STRING", enum=["yt", "vk", "yam", "radio"],
                                        description="Provayder, faqat foydalanuvchi aytsa"),
            },
            required=["query"],
        ),
    ),
    types.FunctionDeclaration(
        name="play_url",
        description="Havoladan ijro: YouTube/Yandex/VK sahifasi, playlist yoki radio oqimi.",
        parameters=types.Schema(
            type="OBJECT",
            properties={"url": types.Schema(type="STRING", description="To'liq havola")},
            required=["url"],
        ),
    ),
    types.FunctionDeclaration(
        name="run_command",
        description="Botning istalgan buyrug'ini bajaradi (prefikssiz), masalan: 'n', "
                    "'b', 's', 'v 30', 'm rtl', 'sf 30', 'c 3', 'f+', 'sv yam', 'np', "
                    "'ql', 'qc'; admin buyruqlari ham: 'kick NIK', 'ban NIK', "
                    "'unban IP', 'al', 'bm MATN', 'jc /Kanal', 'chat off'. Admin "
                    "buyrug'ini bot faqat yozgan odam admin bo'lsa bajaradi.",
        parameters=types.Schema(
            type="OBJECT",
            properties={"command": types.Schema(type="STRING",
                                                description="Buyruq va argumenti")},
            required=["command"],
        ),
    ),
])]


class GeminiChat:
    def __init__(
        self,
        cfg: AIConfig,
        state_provider: Callable[[], str] | None = None,
        prefix: str = "/",
        server_provider: Callable[[], str] | None = None,
        commands_provider: Callable[[], str] | None = None,
        max_volume: int = 100,
    ):
        self.cfg = cfg
        self.state_provider = state_provider
        self.server_provider = server_provider
        self.commands_provider = commands_provider
        self.max_volume = max_volume
        self._commands_cache = ""
        self._system_cache = ""
        self._context_cache = ("", 0.0)
        self.prefix = prefix
        self._lock = threading.Lock()
        self._history: dict[str, deque] = defaultdict(
            lambda: deque(maxlen=max(2, cfg.history_turns * 2))
        )
        self._cooldown: dict[str, float] = {}
        self._no_thinking: set[str] = set()
        self._no_search: set[str] = set()

        self.models = [cfg.model, *[m for m in cfg.fallback_models if m != cfg.model]]
        self.available = bool(cfg.api_key)
        self.client = None
        if self.available:
            self.client = genai.Client(
                api_key=cfg.api_key,
                http_options=types.HttpOptions(timeout=REQUEST_TIMEOUT_MS),
            )
            log.info("Gemini: %s (zaxira: %s)", self.models[0],
                     ", ".join(self.models[1:]) or "yo'q")
        else:
            log.warning("GEMINI_API_KEY bo'sh — AI suhbat o'chiq, buyruqlar ishlayveradi")


    def reset(self, key: str) -> None:
        with self._lock:
            self._history.pop(key, None)

    def reset_all(self) -> None:
        with self._lock:
            self._history.clear()

    def ask(self, key: str, user_text: str, speaker: str = "",
            tool_runner: ToolRunner | None = None) -> str:
        if not self.available:
            p = self.prefix
            return ("AI suhbat sozlanmagan (GEMINI_API_KEY yo'q). Buyruqlar "
                    f"ishlaydi: {p}h — yordam, {p}p <nom> — musiqa")

        text = (f"[{speaker}] " if speaker else "") + user_text.strip()
        user_msg = types.Content(role="user", parts=[types.Part(text=text)])
        request_msg = types.Content(role="user", parts=[
            types.Part(text=self._context()), types.Part(text=text)])

        with self._lock:
            contents = [*self._history[key], request_msg]

        t0 = time.monotonic()
        try:
            reply = self._generate(contents, tool_runner)
            log.info("Gemini javobi: %.1f s", time.monotonic() - t0)
        except errors.APIError as exc:
            return self._friendly_error(exc)
        except Exception as exc:
            log.exception("Gemini: kutilmagan xato")
            return f"Xatolik: {exc}"

        with self._lock:
            hist = self._history[key]
            hist.append(user_msg)
            hist.append(types.Content(role="model", parts=[types.Part(text=reply)]))
        return reply


    def _system_prompt(self) -> str:
        """O'zgarmas tizim ko'rsatmasi (bir marta tuziladi — Gemini keshlaydi)."""
        if self._system_cache:
            return self._system_cache
        if not self._commands_cache and self.commands_provider is not None:
            try:
                self._commands_cache = self.commands_provider()
            except Exception:
                log.exception("buyruqlar ro'yxatini olib bo'lmadi")
        system = self.cfg.system_prompt + PROTOCOL.format(
            p=self.prefix, max_volume=self.max_volume,
            commands=self._commands_cache or f"{self.prefix}h — yordam")
        if self._commands_cache:
            self._system_cache = system
        return system

    def _context(self) -> str:
        """Pleyer va server holati — qisqa muddat keshlanadi."""
        text, at = self._context_cache
        if text and time.monotonic() - at < CONTEXT_TTL:
            return text
        text = ("[HOLAT]\nPleyer holati: " + _safe(self.state_provider) +
                "\nTeamTalk server holati:\n" + _safe(self.server_provider) + "\n[/HOLAT]")
        self._context_cache = (text, time.monotonic())
        return text

    def invalidate_context(self) -> None:
        """Pleyer holati o'zgarganda (trek almashdi) — keshni tashlaymiz."""
        self._context_cache = ("", 0.0)

    def _config(self, model: str, system: str, tools: bool) -> types.GenerateContentConfig:
        kwargs: dict = {
            "system_instruction": system,
            "max_output_tokens": self.cfg.max_tokens,
        }
        if self.cfg.temperature is not None:
            kwargs["temperature"] = self.cfg.temperature
        if self.cfg.thinking and model not in self._no_thinking:
            kwargs["thinking_config"] = types.ThinkingConfig(
                thinking_level=self.cfg.thinking.upper()
            )
        tool_list = list(TOOLS) if tools else []
        if self.cfg.google_search and model not in self._no_search:
            tool_list.append(types.Tool(google_search=types.GoogleSearch()))
        if tool_list:
            kwargs["tools"] = tool_list
        if tools:
            kwargs["automatic_function_calling"] = types.AutomaticFunctionCallingConfig(
                disable=True)
        return types.GenerateContentConfig(**kwargs)

    def _generate(self, contents: list, tool_runner: ToolRunner | None) -> str:
        last_error: Exception | None = None
        now = time.monotonic()
        candidates = [m for m in self.models if self._cooldown.get(m, 0) <= now]
        if not candidates:
            candidates = self.models[:1]

        system = self._system_prompt()
        for attempt in range(2):
            for model in candidates:
                try:
                    return self._run(model, list(contents), system, tool_runner)
                except errors.APIError as exc:
                    last_error = exc
                    if exc.code == 429:
                        self._mark_exhausted(model, exc)
                        continue
                    if exc.code == 404:
                        log.warning("Gemini: '%s' modeli topilmadi, keyingisiga o'tildi",
                                    model)
                        self._cooldown[model] = time.monotonic() + COOLDOWN_DAY
                        continue
                    if exc.code and exc.code >= 500:
                        self._mark_busy(model, f"{exc.code} {exc.message}")
                        continue
                    raise
                except Exception as exc:
                    last_error = exc
                    self._mark_busy(model, f"{type(exc).__name__}: {exc}")
                    continue
            if not isinstance(last_error, errors.APIError) or (last_error.code or 0) >= 500:
                time.sleep(1.5)
                candidates = self.models[:]
                continue
            break
        assert last_error is not None
        raise last_error

    def _mark_busy(self, model: str, reason: str) -> None:
        if len(self.models) > 1:
            self._cooldown[model] = time.monotonic() + COOLDOWN_BUSY
        log.warning("Gemini: %s javob bermadi (%s) — zaxiraga o'tildi", model, reason[:120])

    def _run(self, model: str, contents: list, system: str,
             tool_runner: ToolRunner | None) -> str:
        """Model javobi; vosita chaqirilsa bajarib, natijasini qaytarib beramiz."""
        tools = tool_runner is not None
        for _round in range(MAX_TOOL_ROUNDS + 1):
            resp = self._call(model, contents, system, tools)
            calls = resp.function_calls or []
            if not calls or not tools:
                return self._text(resp, model)
            contents.append(resp.candidates[0].content)
            parts = []
            for call in calls:
                args = dict(call.args or {})
                try:
                    result = tool_runner(call.name, args)
                except Exception as exc:
                    log.exception("AI vositasi xatosi: %s", call.name)
                    result = f"xato: {exc}"
                parts.append(types.Part.from_function_response(
                    name=call.name, response={"result": str(result)[:2000]}))
            contents.append(types.Content(role="user", parts=parts))
            if _round == MAX_TOOL_ROUNDS - 1:
                tools = False
        return self._text(resp, model)

    def _call(self, model: str, contents: list, system: str, tools: bool):
        try:
            return self.client.models.generate_content(
                model=model, contents=contents, config=self._config(model, system, tools)
            )
        except errors.ClientError as exc:
            msg = str(exc.message or "").lower()
            if (exc.code == 400 and self.cfg.thinking and model not in self._no_thinking
                    and "think" in msg):
                log.warning("Gemini: %s thinking_level ni qabul qilmadi, o'chirildi", model)
                self._no_thinking.add(model)
            elif (exc.code == 400 and self.cfg.google_search and model not in self._no_search
                  and ("tool" in msg or "search" in msg)):
                log.warning("Gemini: %s google_search ni vositalar bilan qabul qilmadi", model)
                self._no_search.add(model)
            else:
                raise
            return self.client.models.generate_content(
                model=model, contents=contents, config=self._config(model, system, tools)
            )

    @staticmethod
    def _text(resp, model: str) -> str:
        text = ""
        try:
            text = (resp.text or "").strip()
        except Exception:
            text = ""
        if text:
            return text

        reason = ""
        if resp.candidates:
            reason = str(resp.candidates[0].finish_reason or "")
        elif resp.prompt_feedback is not None:
            reason = str(resp.prompt_feedback.block_reason or "")
        log.warning("Gemini (%s): bo'sh javob (%s)", model, reason or "?")
        if "SAFETY" in reason or "BLOCK" in reason or "PROHIBITED" in reason:
            return "Bu savolga javob bera olmayman."
        if "MAX_TOKENS" in reason:
            return "(javob juda uzun bo'lib ketdi, qisqaroq so'rang)"
        return "Bajarildi."

    def _mark_exhausted(self, model: str, exc: errors.APIError) -> None:
        msg = str(exc.message or "") + str(getattr(exc, "details", "") or "")
        per_day = "PerDay" in msg or "per day" in msg.lower()
        wait = COOLDOWN_DAY if per_day else COOLDOWN_MINUTE
        self._cooldown[model] = time.monotonic() + wait
        log.warning("Gemini: %s limiti tugadi (%s), %d daqiqa chetlab o'tiladi",
                    model, "kunlik" if per_day else "daqiqalik", wait // 60 or 1)

    @staticmethod
    def _friendly_error(exc: errors.APIError) -> str:
        log.error("Gemini xatosi (%s): %s", exc.code, exc.message)
        if exc.code == 429:
            return "Bepul limit hozircha tugadi, birozdan keyin yozing."
        if exc.code in (401, 403):
            return "Gemini kaliti yaroqsiz yoki ruxsat yo'q (GEMINI_API_KEY ni tekshiring)."
        if exc.code == 400 and "location" in str(exc.message or "").lower():
            return "Gemini bu hududdan ishlamayapti (server joylashuvi qo'llanmaydi)."
        if exc.code and exc.code >= 500:
            return "Gemini tomonida vaqtinchalik muammo, qaytadan urinib ko'ring."
        return f"So'rov qabul qilinmadi: {exc.message}"


def _safe(provider: Callable[[], str] | None) -> str:
    if provider is None:
        return "noma'lum"
    try:
        return provider() or "noma'lum"
    except Exception:
        return "noma'lum"
