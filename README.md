# Redeem Referral Bot

Telegram bot that gives a Rs 100 redeem code after every 10 successful referrals.

## What Counts As A Successful Referral

1. The referrer starts the bot and receives their personal referral link.
2. A new user opens that link and starts the bot.
3. The bot sends the referrer a message that the person started the bot.
4. The referral is counted once for that new Telegram user.
5. After 10 successful referrals, the referrer receives a Rs 100 redeem code.

## Run Locally

```bash
pip install -r requirements.txt
copy .env.example .env
powershell -ExecutionPolicy Bypass -File .\run-local.ps1
```

For local Telegram webhook testing, use a public tunnel such as ngrok and set:

```bash
PUBLIC_URL=https://your-ngrok-url.ngrok-free.app
BOT_TOKEN=your_bot_token
WEBHOOK_SECRET=your_secret
```

## Deploy On Render

1. Create a new GitHub repository and upload this folder.
2. Go to Render and create a new Web Service from that repository.
3. Use these settings:
   - Build command: `pip install -r requirements.txt`
   - Start command: `gunicorn app:app`
4. Add environment variables:
   - `BOT_TOKEN`: your Telegram bot token from BotFather
   - `PUBLIC_URL`: your Render service URL, for example `https://redeem-referral-bot.onrender.com`
   - `WEBHOOK_SECRET`: any long random text
   - `REFERRALS_REQUIRED`: `10`
   - `REWARD_AMOUNT`: `100`
   - `DB_PATH`: `bot.db`
5. Deploy.
6. Open `https://your-render-service.onrender.com/health`. It should show `{"ok":true,...}`.

The app sets the Telegram webhook automatically when it starts.

If you need to set the webhook manually after deployment:

```powershell
powershell -ExecutionPolicy Bypass -File .\set-webhook.ps1 -PublicUrl "https://your-render-service.onrender.com"
```

## Keep It Awake With UptimeRobot

1. Create a new HTTP monitor in UptimeRobot.
2. URL: `https://your-render-service.onrender.com/health`
3. Interval: 5 minutes.
4. Save the monitor.

## Important Notes

- Do not paste your bot token into the code.
- Render free services may restart and local SQLite data can be lost if the filesystem is replaced. For production, use Render PostgreSQL or another hosted database.
- The current app generates redeem codes automatically. If you want to use real prepaid gift card codes, add them to a database table and issue unused codes instead of generating random ones.
