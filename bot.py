import os, re, hmac, hashlib, json, time, urllib.request, html, random, threading, logging
from urllib.parse import parse_qsl
from flask import request, jsonify, Response
from datetime import datetime, timedelta, timezone
import psycopg, telebot
from flask import Flask

logging.basicConfig(level=logging.INFO)
E = os.environ
ADMIN = int(E["ADMIN_ID"])
CHANNEL = int(E["CHANNEL_ID"])      # ochiq kanal
CHAT = int(E.get("CHAT_ID") or 0)   # ixtiyoriy: o'yin va konkurs chati
CONTACT = "@ForkMnw"
TZ = timezone(timedelta(hours=5))   # Toshkent
GAP, MIN_DAY, MAX_DAY = 3, 10, 23
ASK = (
    "🔥 Bob yoqdimi? Reaksiya qoldiring!",
    "❤️ Fikringiz muhim: reaksiya bosing!",
    "😱 Bu bob sizga qanday tuyuldi? Reaksiya bering!",
    "👍 Yoqqan bo'lsa, reaksiya qoldirib keting!",
    "🤯 Oxiri kutilmaganmidi? 🤯 bosing, bilib qo'yaylik!",
    "😭 Yig'latdimi yoki kuldirdimi? Reaksiya bilan ayting!",
    "🔥 — zo'r bo'ldi, 😴 — sust ekan. Qaysi birini bosasiz?",
    "⚔️ Bosh qahramon bu safar yoqdimi? Reaksiya bosing!",
    "👀 Keyingi boblarni kutyapsizmi? 🔥 bosing, tezroq joylaymiz!",
    "💬 Eng yaxshi lahza qaysi edi? Izohda yozing, reaksiya ham qoldiring!",
    "🏆 Eng ko'p reaksiya olgan manhwa tez-tez qaytadi. Ovozingizni bering!",
    "😍 Rasmlar va hikoya yoqdimi? Reaksiya bosish 1 soniya!",
    "❓ Keyingi bobda nima bo'ladi deb o'ylaysiz? Izohda taxmin qiling!",
)
bot = telebot.TeleBot(E["BOT_TOKEN"], threaded=False, parse_mode="HTML")
app = Flask(__name__)
current = {}                        # admin hozir yuklayotgan manhwa

def q(sql, *a):
    with psycopg.connect(E["DATABASE_URL"], autocommit=True) as c:
        cur = c.execute(sql, a)
        return cur.fetchall() if cur.description else []

def init():
    q("alter table manhwa add column if not exists paused bool default false")
    for s in (
        "create table if not exists manhwa(id serial primary key, name text unique, info text, photo text, ready bool default false, last_day date)",
        "create table if not exists ch(id serial primary key, mid int, num real, file text, free bool default false, posted date, unique(mid,num))",
        "create table if not exists done(k text primary key)",
        "create table if not exists talk(uid bigint primary key, name text)",
        "create table if not exists plan(day date primary key, total int, t1 int, t2 int, t3 int, b1 int, b2 int, b3 int)",
    ):
        q(s)

def once(key):
    return bool(q("insert into done values(%s) on conflict do nothing returning k", key))

def send(fn, *a, **kw):
    for _ in range(5):
        try:
            r = fn(*a, **kw)
            time.sleep(3.5)
            return r
        except telebot.apihelper.ApiTelegramException as e:
            if e.error_code != 429:
                raise
            time.sleep(e.result_json["parameters"]["retry_after"] + 1)
    raise RuntimeError("Telegram limiti")

def chapter_no(filename):
    s = os.path.splitext(filename)[0].lower()
    m = re.search(r"(\d+(?:\.\d+)?)\s*[-_ ]?\s*(?:bob|qism)", s) or \
        re.search(r"(?:bob|qism|chapter|ch)\s*[-_ .#]?\s*(\d+(?:\.\d+)?)", s)
    nums = re.findall(r"\d+(?:\.\d+)?", s)
    return float(m.group(1) if m else nums[-1]) if (m or nums) else None

def admin(m):
    return m.from_user.id == ADMIN and m.chat.type == "private"

# ---------- ADMIN ----------
@bot.message_handler(content_types=["text", "photo"], func=lambda m: admin(m) and (m.text or m.caption or "").startswith("/plus"))
def plus(m):
    body = (m.text or m.caption)[5:].strip()
    if not body:
        return bot.reply_to(m, "Yozing: /plus Nomi (keyingi qatordan ma'lumot)")
    name, _, info = body.partition("\n")
    photo = m.photo[-1].file_id if m.photo else None
    mid = q("insert into manhwa(name,info,photo) values(%s,%s,%s) on conflict(name) do update set "
            "info=coalesce(nullif(excluded.info,''),manhwa.info), photo=coalesce(excluded.photo,manhwa.photo), ready=false returning id",
            name.strip(), info.strip(), photo)[0][0]
    current[ADMIN] = mid
    bot.reply_to(m, "✅ Endi PDFlarni yuboring. Tugagach /tayyor yoki /tayyor 60 (60-bobgacha ochiq, qolgani kanalga chiqmaydi).")

@bot.message_handler(content_types=["document"], func=admin)
def pdf(m):
    mid, d = current.get(ADMIN), m.document
    if not mid:
        return bot.reply_to(m, "Avval /plus Nomi yozing.")
    n = chapter_no(d.file_name or "")
    if n is None or not d.file_name.lower().endswith(".pdf"):
        return bot.reply_to(m, f"❌ PDF emas yoki nomida bob raqami yo'q: {html.escape(d.file_name or '')}")
    q("insert into ch(mid,num,file) values(%s,%s,%s) on conflict(mid,num) do update set file=excluded.file", mid, n, d.file_id)

@bot.message_handler(commands=["tayyor"], func=admin)
def ready(m):
    mid = current.pop(ADMIN, None)
    if not mid:
        return bot.reply_to(m, "Avval /plus Nomi yozing.")
    arg = m.text.split()[1:]
    limit = float(arg[0]) if arg else 1e9
    q("update ch set free = num <= %s where mid=%s", limit, mid)
    q("update manhwa set ready=true where id=%s", mid)
    total, free = q("select count(*), count(*) filter (where free) from ch where mid=%s", mid)[0]
    bot.reply_to(m, f"✅ Saqlandi: {total} bob, ochiq kanalga {free} ta. Avtopilot o'zi joylaydi.")

@bot.message_handler(commands=["hozir"], func=admin)
def now_cmd(m):
    bot.reply_to(m, "⏳ Joylanmoqda...")
    try:
        bot.send_message(ADMIN, str(post_batch(datetime.now(TZ).date())))
    except Exception as e:
        bot.send_message(ADMIN, f"⚠️ Xato: {html.escape(str(e))[:500]}")

@bot.message_handler(commands=["holat"], func=admin)
def status(m):
    rows = q("select name, count(c.id) filter (where free and posted is null) from manhwa m left join ch c on c.mid=m.id group by m.id order by name")
    bot.reply_to(m, "\n".join(f"{html.escape(n)}: {k} bob navbatda" for n, k in rows)[:4000] or "Bo'sh")

# ---------- FOYDALANUVCHI ----------
@bot.message_handler(commands=["start"], func=lambda m: m.chat.type == "private")
def start(m):
    bot.reply_to(m, f"💎 VIP: boblarni kutmasdan o'qing!\nChek bilan {CONTACT} ga yozing.")

@bot.message_handler(func=lambda m: m.chat.id == CHAT and not m.from_user.is_bot and m.from_user.id not in (ADMIN, 777000),
                     content_types=["text", "photo", "sticker", "voice"])
def talk(m):
    q("insert into talk values(%s,%s) on conflict(uid) do update set name=excluded.name", m.from_user.id, m.from_user.first_name)

# ---------- AVTOPILOT ----------
def fmt(m):
    return f"{m // 60:02d}:{m % 60:02d}"

def get_plan(day):
    """Kunlik tasodifiy reja: umumiy bob (10-23), 3 ta vaqt, har partiya 3-8 bob."""
    r = q("select total,t1,t2,t3,b1,b2,b3 from plan where day=%s", day)
    if not r:
        total = random.randint(MIN_DAY, MAX_DAY)
        parts, left = [3, 3, 3], total - 9
        while left > 0:
            i = random.randrange(3)
            if parts[i] < 8:
                parts[i] += 1
                left -= 1
        t = (random.randint(8 * 60, 10 * 60), random.randint(12 * 60, 15 * 60), random.randint(20 * 60, 23 * 60))
        q("insert into plan values(%s,%s,%s,%s,%s,%s,%s,%s) on conflict do nothing", day, total, *t, *parts)
        r = q("select total,t1,t2,t3,b1,b2,b3 from plan where day=%s", day)
    return r[0]

def outro(mid, name):
    n = html.escape(name)
    rest = q("select count(*) from ch where mid=%s and posted is null", mid)[0][0]
    text = random.choice(ASK)
    if rest:
        text += "\n\n" + random.choice((
            f"🔒 <b>{n}</b> davomi ochiq kanalga keyingi kunlarda chiqadi, VIPda esa {rest} bob hoziroq tayyor!",
            f"⚡ Kutgingiz kelmayaptimi? <b>{n}</b>: yana {rest} bob VIPda o'qishga tayyor.",
            f"💎 Eng qiziq joyi oldinda! <b>{n}</b> — VIPda +{rest} bob.",
            f"🚀 Keyingi bobni kutib o'tirmang: <b>{n}</b> VIPda {rest} bob oldinda.",
        )) + f"\n👉 VIP uchun: {CONTACT}"
    return text

def post_batch(today, size=None):
    used = q("select count(*) from ch where posted=%s", today)[0][0]
    size = min(size or random.randint(3, 8), MAX_DAY - used)
    if size <= 0:
        return f"Bugungi {MAX_DAY} bob limiti to'ldi"
    row = q("select id,name,info,photo from manhwa m where ready and not paused and (last_day is null or last_day <= %s) "
            "and exists(select 1 from ch where mid=m.id and free and posted is null) "
            "order by last_day nulls first, random() limit 1", today - timedelta(days=GAP))
    if not row:
        return "Joylashga tayyor manhwa yo'q (hammasi 3 kun ichida joylangan, bobi tugagan yoki /tayyor yozilmagan)"
    mid, name, info, photo = row[0]
    announce(CHANNEL, name, info, photo)
    for cid, num, file in q("select id,num,file from ch where mid=%s and free and posted is null order by num limit %s", mid, size):
        send(bot.send_document, CHANNEL, file, caption=f"📖 {html.escape(name)} — {num:g}-bob")
        q("update ch set posted=%s where id=%s", today, cid)
    q("update manhwa set last_day=%s where id=%s", today, mid)
    send(bot.send_message, CHANNEL, outro(mid, name))
    return f"Joylandi: {name}"

def announce(chat, name, info, photo):
    text = f"📚 <b>{html.escape(name)}</b>\n\n{html.escape(info or '')}"
    if photo:
        send(bot.send_photo, chat, photo, caption=text[:1020])
    else:
        send(bot.send_message, chat, text[:4000])

def advert():
    row = q("select name, count(*) from manhwa m join ch c on c.mid=m.id where ready and posted is null group by name order by random() limit 1")
    if not row:
        return
    total = q("select count(*) from ch c join manhwa m on m.id=c.mid where m.ready and c.posted is null")[0][0]
    name, n = html.escape(row[0][0]), row[0][1]
    price = f"\n💰 Narxi: {html.escape(E['VIP_PRICE'])}" if E.get("VIP_PRICE") else ""
    how = f"\n\n<b>Qanday olinadi?</b>\n1️⃣ {CONTACT} ga yozing\n2️⃣ To'lov chekini yuboring\n3️⃣ VIP kanalga qo'shilasiz{price}"
    gift = "\n\n🎁 Har 18 kunda chatdagi faollardan biriga 1 oy VIP bepul!" if CHAT else ""
    text = random.choice((
        f"😤 <b>Eng qiziq joyida to'xtab qoldingizmi?</b>\n\n<b>{name}</b> hali {n} bob davom etadi. VIPda ular hoziroq o'qishga tayyor: kutish ham, \"keyingi bob qachon?\" deb so'rash ham yo'q.",
        f"💎 <b>VIP nima beradi?</b>\n\n✅ Kanalga hali chiqmagan boblar oldindan\n✅ Tugagan va davom etayotgan manhwalar to'liq\n✅ Hozir VIPda jami {total} bob kutib turibdi\n✅ Kutish yo'q: xohlagan manhwani darrov o'qiysiz",
        f"⏳ Ochiq kanalda kuniga {MIN_DAY}–{MAX_DAY} bob chiqadi, navbat bilan. VIPda esa <b>{name}</b> kabi manhwalarni <b>boshidan oxirigacha</b> bir o'tirishda o'qib chiqishingiz mumkin.",
        f"🔥 Manhwani bir o'tirishda tugatishni xohlaysizmi?\n\n<b>{name}</b>: VIPda yana {n} bob tayyor. Birinchi bo'lib o'qing, muhokamada hammadan oldin fikr bildiring!",
        f"🤔 Haftalab davomini kutgandan ko'ra...\n\nVIP orqali <b>{name}</b> ning {n} bobi bugunoq sizniki. Kutishga vaqtingiz arziydimi?",
    ))
    send(bot.send_message, CHANNEL, text + gift + how)

def game():
    names = [r[0][:100] for r in q("select name from manhwa where ready order by random() limit 4")]
    if len(names) >= 2 and random.random() < 0.6:
        send(bot.send_poll, CHANNEL, "🎮 Qaysi manhwaning davomini ko'proq kutyapsiz?", names)
    else:
        send(bot.send_message, CHAT or CHANNEL, random.choice((
            "🎮 Sevimli qahramoningizni 3 ta emoji bilan yozing, boshqalar topsin!",
            "💬 Bir kun manhwa dunyosiga tushsangiz, qaysi biriga borardingiz?",
            "⚔️ Eng kuchli bosh qahramon kim? Fikringizni asoslang!")))

def giveaway():
    if not CHAT:
        return
    q("insert into done values('gw_start:' || now()::date) on conflict do nothing") if not q("select 1 from done where k like 'gw_start:%%'") else None
    last = q("select max(split_part(k,':',2)::date) from done where k like 'gw_start:%%'")[0][0]
    today = datetime.now(TZ).date()
    if (today - last).days < 18:
        return
    people = q("select uid,name from talk")
    if not people:
        return
    uid, name = random.choice(people)
    once(f"gw_start:{today}")
    q("delete from talk")
    send(bot.send_message, CHAT, f"🎉 G'olib: <a href='tg://user?id={uid}'>{html.escape(name)}</a>!\n"
         f"1 oylik bepul VIP. Olish uchun {CONTACT} ga yozing.")

def due(now, hour, tag):
    return hour <= now.hour < 23 and once(f"{tag}:{now.date()}:{hour}")

def run_post(now, k, size):
    try:
        post_batch(now.date(), size)
    except Exception:
        q("delete from done where k=%s", f"post:{now.date()}:{k}")   # keyingi daqiqada qayta uriniladi
        raise

def keep_awake():
    url = E.get("RENDER_EXTERNAL_URL")
    while url:
        time.sleep(540)
        try:
            urllib.request.urlopen(url, timeout=20)
        except Exception:
            pass

def scheduler():
    while True:
        now = datetime.now(TZ)
        off = autopilot_off()
        jobs = [giveaway]
        plan, mins = get_plan(now.date()), now.hour * 60 + now.minute
        for k in range(3):
            if not off and mins >= plan[1 + k] and once(f"post:{now.date()}:{k}"):
                jobs.insert(0, lambda k=k: run_post(now, k, plan[4 + k]))
        if not off and due(now, 17, "game"):
            jobs.append(game)
        for h in (13, 21):
            if not off and due(now, h, "ad"):
                jobs.append(advert)
        for job in jobs:
            try:
                job()
            except Exception as e:
                logging.exception("job xatosi")
                try:
                    bot.send_message(ADMIN, f"⚠️ {getattr(job, '__name__', 'joylash')} xatosi: {html.escape(str(e))[:500]}")
                except Exception:
                    pass
        time.sleep(60)

COVERS = {}

def autopilot_off():
    return bool(q("select 1 from done where k='autopilot_off'"))

def check(init):
    try:
        d = dict(parse_qsl(init, keep_blank_values=True))
        h = d.pop("hash", "")
        data = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        key = hmac.new(b"WebAppData", E["BOT_TOKEN"].encode(), hashlib.sha256).digest()
        good = hmac.compare_digest(hmac.new(key, data.encode(), hashlib.sha256).hexdigest(), h)
        return good and json.loads(d["user"])["id"] == ADMIN and time.time() - int(d["auth_date"]) < 86400
    except Exception:
        return False

@app.get("/app")
def panel():
    return open(os.path.join(os.path.dirname(__file__), "panel.html"), encoding="utf-8").read()

@app.post("/api/<act>")
def api(act):
    if not check(request.headers.get("X-Init", "")):
        return "", 403
    b = request.get_json(silent=True) or {}
    today = datetime.now(TZ).date()
    if act == "state":
        rows = q("select m.id,name,ready,paused,last_day,count(c.id),count(c.id) filter (where free),"
                 "count(c.id) filter (where free and posted is not null),(photo is not null) "
                 "from manhwa m left join ch c on c.mid=m.id group by m.id order by name")
        used = q("select count(*) from ch where posted=%s", today)[0][0]
        pl = get_plan(today)
        return jsonify(plan=pl[0], times=[fmt(x) for x in pl[1:4]], today=used, auto=not autopilot_off(),
                       cfg=dict(slots=["08:00–10:00", "12:00–15:00", "20:00–23:00"], per="3–8 bob", range=f"{MIN_DAY}–{MAX_DAY} bob", gap=GAP, giveaway=bool(CHAT)),
                       items=[dict(id=i, name=n, ready=r, paused=p, total=t, free=f, done=d, cover=c,
                                   next=str(l + timedelta(days=GAP)) if l and l + timedelta(days=GAP) > today else None)
                              for i, n, r, p, l, t, f, d, c in rows])
    if act == "cover":
        mid = int(b["id"])
        if mid not in COVERS:
            fid = q("select photo from manhwa where id=%s", mid)
            if not fid or not fid[0][0]:
                return "", 404
            COVERS[mid] = bot.download_file(bot.get_file(fid[0][0]).file_path)
        return Response(COVERS[mid], mimetype="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})
    if act == "autopilot":
        if autopilot_off():
            q("delete from done where k='autopilot_off'")
        else:
            q("insert into done values('autopilot_off')")
        return jsonify(ok=True)
    if act == "toggle":
        q("update manhwa set paused = not paused where id=%s", int(b["id"]))
    elif act == "delete":
        q("delete from ch where mid=%s", int(b["id"]))
        q("delete from manhwa where id=%s", int(b["id"]))
    elif act == "post":
        def run():
            try:
                bot.send_message(ADMIN, str(post_batch(today)))
            except Exception as e:
                bot.send_message(ADMIN, f"⚠️ Xato: {html.escape(str(e))[:500]}")
        threading.Thread(target=run, daemon=True).start()
    return jsonify(ok=True)

@bot.message_handler(commands=["panel"], func=admin)
def panel_cmd(m):
    url = E.get("RENDER_EXTERNAL_URL", "") + "/app"
    kb = telebot.types.InlineKeyboardMarkup()
    kb.add(telebot.types.InlineKeyboardButton("📚 Panelni ochish", web_app=telebot.types.WebAppInfo(url)))
    bot.send_message(m.chat.id, "Boshqaruv paneli:", reply_markup=kb)

@app.get("/")
def home():
    return "OK"

if __name__ == "__main__":
    init()
    threading.Thread(target=lambda: app.run(host="0.0.0.0", port=int(E.get("PORT", 10000))), daemon=True).start()
    threading.Thread(target=scheduler, daemon=True).start()
    threading.Thread(target=keep_awake, daemon=True).start()
    try:
        if E.get("RENDER_EXTERNAL_URL"):
            bot.set_chat_menu_button(ADMIN, telebot.types.MenuButtonWebApp("web_app", "Panel", telebot.types.WebAppInfo(E["RENDER_EXTERNAL_URL"] + "/app")))
    except Exception:
        logging.exception("menu tugmasi")
    bot.remove_webhook()
    bot.infinity_polling()
