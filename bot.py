"""
Steal-a-Vault style sample bot? No — this is a clean, original
moderation + ticket bot for Discord servers.
Built with discord.py (Python). One file, slash commands only.

SETUP (short version — full steps are in README.md):
1. Create a bot at https://discord.com/developers/applications
2. Copy its token into a file called .env (see .env.example)
3. pip install -r requirements.txt
4. python bot.py
5. Invite the bot with the link the Developer Portal gives you.
"""
import asyncio
import json
import os
import random
import re
import time
from datetime import timedelta

import discord
from discord import app_commands
from discord.ext import commands

# ---------- load settings ----------
# Try to load a .env file if python-dotenv is installed.
# If it is not installed, the bot still works — it just reads
# real environment variables instead.
try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

TOKEN = os.getenv("DISCORD_TOKEN", "PASTE_YOUR_BOT_TOKEN_HERE")
# Fill these in .env after you create the bot (see .env.example).
# They are optional — the bot works without them, it just skips
# the features that need them.
WELCOME_CHANNEL_ID = int(os.getenv("WELCOME_CHANNEL_ID", "0") or 0)
AUTO_ROLE_ID = int(os.getenv("AUTO_ROLE_ID", "0") or 0)
STAFF_ROLE_ID = int(os.getenv("STAFF_ROLE_ID", "0") or 0)
TICKET_CHANNEL_ID = int(os.getenv("TICKET_CHANNEL_ID", "0") or 0)
LOG_CHANNEL_ID = int(os.getenv("LOG_CHANNEL_ID", "0") or 0)

BAD_WORDS = ["idiot", "stupid", "dumb", "hate you", "shut up"]
SPAM_LIMIT = 5          # messages
SPAM_WINDOW = 5         # seconds
SPAM_TIMEOUT_MINUTES = 10

XP_FILE = "xp.json"
WARNS_FILE = "warns.json"

intents = discord.Intents.default()
intents.members = True          # needed for welcome + auto-role
intents.message_content = True  # needed for auto-mod + XP
bot = commands.Bot(command_prefix="!", intents=intents)


# ---------- small helpers: load / save json ----------
def load_json(path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def save_json(path, data):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)


def level_for_xp(xp: int) -> int:
    """Level 1 at 0 XP, level 2 at 100, level 3 at 400, and so on."""
    return int((xp / 100) ** 0.5) + 1


async def log(guild: discord.Guild, text: str):
    """Send a line to the log channel, if one is set. Never crashes."""
    if not LOG_CHANNEL_ID:
        return
    channel = guild.get_channel(LOG_CHANNEL_ID)
    if channel:
        try:
            await channel.send(text)
        except discord.DiscordException:
            pass


def is_staff():
    """Only allow members with the staff role (or Manage Messages)."""
    async def predicate(interaction: discord.Interaction) -> bool:
        if not isinstance(interaction.user, discord.Member):
            return False
        if interaction.user.guild_permissions.manage_messages:
            return True
        if STAFF_ROLE_ID:
            role = interaction.guild.get_role(STAFF_ROLE_ID)
            if role and role in interaction.user.roles:
                return True
        await interaction.response.send_message(
            "You need the staff role (or Manage Messages) to use this.",
            ephemeral=True,
        )
        return False
    return app_commands.check(predicate)


# ---------- on ready / on join ----------
@bot.event
async def on_ready():
    try:
        synced = await bot.tree.sync()
        print(f"Logged in as {bot.user} — synced {len(synced)} slash commands.")
    except discord.DiscordException as e:
        print(f"Logged in as {bot.user} — could not sync commands: {e}")
    print("Bot is running. Invite it, then try /help in your server.")


@bot.event
async def on_member_join(member: discord.Member):
    # Auto-role
    if AUTO_ROLE_ID:
        role = member.guild.get_role(AUTO_ROLE_ID)
        if role:
            try:
                await member.add_roles(role, reason="Auto-role on join")
            except discord.DiscordException:
                pass
    # Welcome message
    if WELCOME_CHANNEL_ID:
        channel = member.guild.get_channel(WELCOME_CHANNEL_ID)
        if channel:
            embed = discord.Embed(
                title=f"Welcome, {member.display_name}!",
                description=(
                    f"Welcome to **{member.guild.name}**! 🎉\n"
                    "Read the rules, grab your roles, and say hi.\n"
                    "Need help? Click **Open Ticket** in the tickets channel."
                ),
                color=discord.Color.green(),
            )
            if member.display_avatar:
                embed.set_thumbnail(url=member.display_avatar.url)
            try:
                await channel.send(embed=embed)
            except discord.DiscordException:
                pass


# ---------- XP + spam + bad words (runs on every message) ----------
_recent_messages: dict[int, list[float]] = {}


@bot.event
async def on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    # --- spam check: 5 messages in 5 seconds ---
    now = time.time()
    times = _recent_messages.setdefault(message.author.id, [])
    times.append(now)
    _recent_messages[message.author.id] = [t for t in times if now - t < SPAM_WINDOW]
    if len(_recent_messages[message.author.id]) >= SPAM_LIMIT:
        _recent_messages[message.author.id] = []
        try:
            await message.delete()
            await message.author.timeout(
                timedelta(minutes=SPAM_TIMEOUT_MINUTES),
                reason="Spam: too many messages too fast",
            )
            await message.channel.send(
                f"{message.author.mention} was timed out for {SPAM_TIMEOUT_MINUTES} minutes for spamming.",
                delete_after=10,
            )
            await log(message.guild, f"Spam timeout: {message.author} ({message.author.id})")
        except discord.DiscordException:
            pass
        return

    # --- bad-word auto-mod ---
    text = message.content.lower()
    if any(word in text for word in BAD_WORDS):
        try:
            await message.delete()
            await message.channel.send(
                f"{message.author.mention}, watch your language please.",
                delete_after=10,
            )
            await log(message.guild, f"Auto-mod deleted a message from {message.author}: {message.content[:100]}")
        except discord.DiscordException:
            pass
        return

    # --- XP: +10 per message (max +10 per message, simple and fair) ---
    xp = load_json(XP_FILE, {})
    user_id = str(message.author.id)
    old_xp = xp.get(user_id, 0)
    new_xp = old_xp + 10
    xp[user_id] = new_xp
    save_json(XP_FILE, xp)
    if level_for_xp(new_xp) > level_for_xp(old_xp):
        try:
            await message.channel.send(
                f"🎉 {message.author.mention} just reached **level {level_for_xp(new_xp)}**!",
                delete_after=15,
            )
        except discord.DiscordException:
            pass

    await bot.process_commands(message)


# ---------- tickets ----------
class TicketView(discord.ui.View):
    """The 'Open Ticket' button. Persists after restarts."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Open Ticket", style=discord.ButtonStyle.green, emoji="🎫",
                       custom_id="open_ticket")
    async def open_ticket(self, interaction: discord.Interaction, button: discord.ui.Button):
        guild = interaction.guild
        # One open ticket per user
        existing = discord.utils.get(guild.text_channels, name=f"ticket-{interaction.user.name.lower()}")
        if existing:
            await interaction.response.send_message(
                f"You already have an open ticket: {existing.mention}", ephemeral=True
            )
            return

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=False),
            interaction.user: discord.PermissionOverwrite(
                view_channel=True, send_messages=True, read_message_history=True
            ),
        }
        if STAFF_ROLE_ID:
            staff = guild.get_role(STAFF_ROLE_ID)
            if staff:
                overwrites[staff] = discord.PermissionOverwrite(
                    view_channel=True, send_messages=True, read_message_history=True
                )

        try:
            channel = await guild.create_text_channel(
                f"ticket-{interaction.user.name.lower()}",
                overwrites=overwrites,
                reason=f"Ticket opened by {interaction.user}",
            )
        except discord.DiscordException:
            await interaction.response.send_message(
                "I could not create a ticket channel. Check my permissions (Manage Channels).",
                ephemeral=True,
            )
            return

        await channel.send(
            f"{interaction.user.mention} — thanks for opening a ticket! "
            "Staff will be with you soon. Describe your problem here.\n"
            "Staff: use **/close** to close this ticket."
        )
        await interaction.response.send_message(
            f"Ticket created: {channel.mention}", ephemeral=True
        )
        await log(guild, f"Ticket opened by {interaction.user}: {channel.mention}")


@bot.tree.command(name="setup-tickets", description="Post the Open Ticket button in this channel (staff only).")
@is_staff()
async def setup_tickets(interaction: discord.Interaction):
    embed = discord.Embed(
        title="Need help?",
        description="Click **Open Ticket** below and a private channel will be made for you and staff.",
        color=discord.Color.blurple(),
    )
    await interaction.response.send_message(embed=embed, view=TicketView())


@bot.tree.command(name="close", description="Close this ticket channel (staff only, use inside a ticket).")
@is_staff()
async def close_ticket(interaction: discord.Interaction):
    if not interaction.channel.name.startswith("ticket-"):
        await interaction.response.send_message(
            "This is not a ticket channel.", ephemeral=True
        )
        return
    await interaction.response.send_message("Closing this ticket in 5 seconds…")
    await asyncio.sleep(5)
    try:
        await interaction.channel.delete(reason=f"Ticket closed by {interaction.user}")
    except discord.DiscordException:
        pass


# ---------- moderation ----------
@bot.tree.command(name="warn", description="Warn a member. 3 warnings = 10-minute timeout (staff only).")
@app_commands.describe(member="Who to warn", reason="Why")
@is_staff()
async def warn(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason given"):
    warns = load_json(WARNS_FILE, {})
    user_id = str(member.id)
    warns[user_id] = warns.get(user_id, 0) + 1
    count = warns[user_id]
    save_json(WARNS_FILE, warns)

    await interaction.response.send_message(
        f"⚠️ {member.mention} warned ({count}/3). Reason: {reason}"
    )
    await log(interaction.guild, f"Warn {count}/3: {member} by {interaction.user} — {reason}")
    try:
        await member.send(f"You were warned in **{interaction.guild.name}** ({count}/3). Reason: {reason}")
    except discord.DiscordException:
        pass

    if count >= 3:
        warns[user_id] = 0
        save_json(WARNS_FILE, warns)
        try:
            await member.timeout(timedelta(minutes=10), reason="3 warnings reached")
            await interaction.followup.send(f"{member.mention} reached 3 warnings and was timed out for 10 minutes.")
        except discord.DiscordException:
            await interaction.followup.send("Could not time them out — check my role is above theirs.")


@bot.tree.command(name="kick", description="Kick a member (staff only).")
@app_commands.describe(member="Who to kick", reason="Why")
@is_staff()
async def kick(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason given"):
    try:
        await member.kick(reason=reason)
        await interaction.response.send_message(f"👢 {member.mention} was kicked. Reason: {reason}")
        await log(interaction.guild, f"Kick: {member} by {interaction.user} — {reason}")
    except discord.DiscordException:
        await interaction.response.send_message("Could not kick them — check my permissions and role order.", ephemeral=True)


@bot.tree.command(name="ban", description="Ban a member (staff only).")
@app_commands.describe(member="Who to ban", reason="Why")
@is_staff()
async def ban(interaction: discord.Interaction, member: discord.Member, reason: str = "No reason given"):
    try:
        await member.ban(reason=reason)
        await interaction.response.send_message(f"🔨 {member.mention} was banned. Reason: {reason}")
        await log(interaction.guild, f"Ban: {member} by {interaction.user} — {reason}")
    except discord.DiscordException:
        await interaction.response.send_message("Could not ban them — check my permissions and role order.", ephemeral=True)


@bot.tree.command(name="timeout", description="Timeout a member (staff only).")
@app_commands.describe(member="Who to timeout", minutes="How many minutes", reason="Why")
@is_staff()
async def timeout_cmd(interaction: discord.Interaction, member: discord.Member, minutes: int, reason: str = "No reason given"):
    if minutes < 1 or minutes > 10080:  # Discord max is 28 days
        await interaction.response.send_message("Minutes must be between 1 and 10080.", ephemeral=True)
        return
    try:
        await member.timeout(timedelta(minutes=minutes), reason=reason)
        await interaction.response.send_message(f"⏰ {member.mention} timed out for {minutes} minutes. Reason: {reason}")
        await log(interaction.guild, f"Timeout {minutes}m: {member} by {interaction.user} — {reason}")
    except discord.DiscordException:
        await interaction.response.send_message("Could not time them out — check my permissions and role order.", ephemeral=True)


@bot.tree.command(name="clear", description="Delete the last N messages (staff only, max 100).")
@app_commands.describe(amount="How many messages to delete")
@is_staff()
async def clear(interaction: discord.Interaction, amount: int):
    if amount < 1 or amount > 100:
        await interaction.response.send_message("Amount must be between 1 and 100.", ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    try:
        deleted = await interaction.channel.purge(limit=amount)
        await interaction.followup.send(f"🧹 Deleted {len(deleted)} messages.", ephemeral=True)
        await log(interaction.guild, f"Clear: {len(deleted)} messages deleted in #{interaction.channel.name} by {interaction.user}")
    except discord.DiscordException:
        await interaction.followup.send("Could not delete messages — check my permissions.", ephemeral=True)


# ---------- leveling / rank ----------
@bot.tree.command(name="rank", description="Show your level and XP (or someone else's).")
@app_commands.describe(member="Whose rank to show (leave empty for yours)")
async def rank(interaction: discord.Interaction, member: discord.Member = None):
    member = member or interaction.user
    xp = load_json(XP_FILE, {})
    user_xp = xp.get(str(member.id), 0)
    level = level_for_xp(user_xp)
    next_level_xp = (level ** 2) * 100
    embed = discord.Embed(title=f"{member.display_name}'s rank", color=discord.Color.gold())
    embed.add_field(name="Level", value=str(level), inline=True)
    embed.add_field(name="XP", value=f"{user_xp} / {next_level_xp}", inline=True)
    await interaction.response.send_message(embed=embed)


# ---------- giveaway ----------
@bot.tree.command(name="giveaway", description="Start a giveaway. People react 🎉 to enter (staff only).")
@app_commands.describe(minutes="How long it runs (minutes)", prize="What the winner gets")
@is_staff()
async def giveaway(interaction: discord.Interaction, minutes: int, prize: str):
    if minutes < 1 or minutes > 10080:
        await interaction.response.send_message("Minutes must be between 1 and 10080.", ephemeral=True)
        return
    embed = discord.Embed(
        title="🎉 GIVEAWAY!",
        description=f"**Prize:** {prize}\nReact with 🎉 to enter!\nEnds in {minutes} minute(s).",
        color=discord.Color.pink(),
    )
    await interaction.response.send_message(embed=embed)
    message = await interaction.original_response()
    await message.add_reaction("🎉")
    await asyncio.sleep(minutes * 60)

    # Re-fetch the message to get fresh reactions
    message = await interaction.channel.fetch_message(message.id)
    reaction = discord.utils.get(message.reactions, emoji="🎉")
    if not reaction:
        await interaction.channel.send(f"Giveaway for **{prize}** ended — nobody entered.")
        return
    users = [u async for u in reaction.users() if not u.bot]
    if not users:
        await interaction.channel.send(f"Giveaway for **{prize}** ended — nobody entered.")
        return
    winner = random.choice(users)
    await interaction.channel.send(f"🎉 Congratulations {winner.mention}! You won **{prize}**!")


# ---------- help ----------
@bot.tree.command(name="help", description="List all commands.")
async def help_cmd(interaction: discord.Interaction):
    embed = discord.Embed(title="Bot commands", color=discord.Color.blurple())
    embed.add_field(name="🎫 Tickets", value="/setup-tickets — post the Open Ticket button\n/close — close a ticket", inline=False)
    embed.add_field(name="🛡️ Moderation (staff only)", value="/warn — warn a member (3 = timeout)\n/kick — kick a member\n/ban — ban a member\n/timeout — timeout a member\n/clear — delete messages", inline=False)
    embed.add_field(name="⭐ Levels", value="/rank — show your level and XP", inline=False)
    embed.add_field(name="🎉 Fun", value="/giveaway — start a giveaway", inline=False)
    embed.add_field(name="Auto (always on)", value="Welcome message + auto-role on join\nBad-word filter\nSpam detection (5 messages in 5s)\nXP per message", inline=False)
    await interaction.response.send_message(embed=embed, ephemeral=True)


if __name__ == "__main__":
    if not TOKEN or TOKEN == "PASTE_YOUR_BOT_TOKEN_HERE":
        print("ERROR: no bot token. Copy .env.example to .env and put your token in it.")
        print("Never share your token with anyone — it is like a password for your bot.")
        raise SystemExit(1)
    bot.run(TOKEN)
