# O'rnatish

1. @BotFather: yangi bot oching, `/setprivacy` → **Disable**.
2. Botni kanalga (konkurs kerak bo'lsa, chatga ham) **admin** qiling.
3. neon.tech da bepul Postgres oching, ulanish havolasini oling (Render bepul bazasi 30 kunda o'chadi).
4. 3 ta faylni GitHubga yuklang (repo **private** bo'lsin).
5. Render → New → Web Service
   - Build: `pip install -r requirements.txt`
   - Start: `python bot.py`
6. Environment: `BOT_TOKEN`, `DATABASE_URL`, `ADMIN_ID`, `CHANNEL_ID`, `CHAT_ID` (ixtiyoriy) (ID lar uchun @getmyid_bot; kanal ID -100 bilan boshlanadi).
7. uptimerobot.com: Render havolasini har 5 daqiqada tekshirtiring, aks holda bot uxlab qoladi.

# Ishlatish
- `/plus Nomi` + keyingi qatorda ma'lumot (rasmga izoh qilib)
- PDFlarni yuboring (nomida bob raqami: `Nomi 15-bob.pdf`)
- `/tayyor` yoki `/tayyor 60`
- `/holat` — navbat
