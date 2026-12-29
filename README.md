# Discord Mod + Ticket Bot

A complete Discord bot in Python (discord.py). Moderation, tickets, auto-mod, leveling and giveaways — in one file.

## What it does
- Welcome message + auto-role when someone joins
- Moderation: `/warn` (3 warnings = 10-min timeout), `/kick`, `/ban`, `/timeout`, `/clear`
- Auto-mod: bad-word filter + spam detection (5 messages in 5s = timeout)
- Tickets: `/setup-tickets` posts an "Open Ticket" button — creates a private ticket channel, `/close` closes it
- Levelling: +10 XP per message, `/rank` shows level
- Giveaway: `/giveaway <minutes> <prize>`
- `/help` lists everything

## Setup
1. Create a bot at https://discord.com/developers/applications
2. Turn on **Server Members Intent** and **Message Content Intent**
3. `pip install -r requirements.txt`
4. Copy `.env.example` to `.env` and paste your token — never share it
5. `python bot.py`

## Files
- `bot.py` — the whole bot
- `requirements.txt` — dependencies
- `.env.example` — config template

## License
MIT
