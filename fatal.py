import discord
from discord.ext import commands
from discord import app_commands
from discord.ui import View, Button
import os, time, json, asyncio
from collections import defaultdict
from dotenv import load_dotenv

load_dotenv()

intents = discord.Intents.all()
bot = commands.Bot(command_prefix="!", intents=intents)

LOG_CHANNEL_NAME = "anti-nuke-logs"
WELCOME_CHANNEL = "welcome"
BACKUP_FILE = "backup.json"

WHITELIST = set()
LIMIT = 3

trackers = {
    "channel_delete": defaultdict(list),
    "channel_create": defaultdict(list),
    "role_create": defaultdict(list),
    "ban": defaultdict(list),
    "kick": defaultdict(list),
}

# =========================
# BACKUP SYSTEM
# =========================
def save_backup(data):
    with open(BACKUP_FILE, "w") as f:
        json.dump(data, f, indent=2)

def load_backup():
    if not os.path.exists(BACKUP_FILE):
        return {}
    with open(BACKUP_FILE, "r") as f:
        return json.load(f)

async def backup_guild(guild):
    data = {"roles": [], "channels": []}

    for role in guild.roles:
        if role.is_default():
            continue
        data["roles"].append({
            "name": role.name,
            "perm": role.permissions.value,
            "color": role.color.value,
            "pos": role.position
        })

    for ch in guild.channels:
        data["channels"].append({
            "name": ch.name,
            "type": str(ch.type),
            "cat": ch.category.name if ch.category else None
        })

    all_data = load_backup()
    all_data[str(guild.id)] = data
    save_backup(all_data)

def get_backup(guild_id):
    return load_backup().get(str(guild_id))

# =========================
# HELPERS
# =========================
def is_whitelisted(uid, guild):
    return uid in WHITELIST or uid == guild.owner_id

async def log(guild, msg):
    for c in guild.text_channels:
        if c.name == LOG_CHANNEL_NAME:
            await c.send(msg)

async def punish(guild, user_id, reason):
    m = guild.get_member(user_id)
    if not m:
        return
    try:
        await m.ban(reason=reason)
    except:
        pass

# =========================
# READY
# =========================
@bot.event
async def on_ready():
    print(f"🔥 {bot.user} ready")

    for g in bot.guilds:
        await backup_guild(g)

    await bot.tree.sync()

# =========================
# DETECTION
# =========================
async def handle_action(guild, user, action):
    if is_whitelisted(user.id, guild):
        return

    now = time.time()
    t = trackers[action][user.id]
    t[:] = [x for x in t if now - x < 60]
    t.append(now)

    if len(t) >= LIMIT:
        await punish(guild, user.id, f"Nuke detected: {action}")
        await log(guild, f"💀 Nuker banned: {user}")
        await rebuild_server(guild)

# =========================
# EVENTS
# =========================
@bot.event
async def on_guild_channel_delete(channel):
    async for e in channel.guild.audit_logs(limit=1):
        await handle_action(channel.guild, e.user, "channel_delete")

@bot.event
async def on_guild_channel_create(channel):
    async for e in channel.guild.audit_logs(limit=1):
        await handle_action(channel.guild, e.user, "channel_create")
    try:
        await channel.delete()
    except:
        pass

@bot.event
async def on_guild_role_create(role):
    async for e in role.guild.audit_logs(limit=1):
        await handle_action(role.guild, e.user, "role_create")
    try:
        await role.delete()
    except:
        pass

@bot.event
async def on_member_ban(guild, user):
    async for e in guild.audit_logs(limit=1):
        await handle_action(guild, e.user, "ban")

@bot.event
async def on_member_remove(member):
    async for e in member.guild.audit_logs(limit=1):
        await handle_action(member.guild, e.user, "kick")

# =========================
# AUTO REBUILD
# =========================
async def rebuild_server(guild):
    backup = get_backup(guild.id)
    if not backup:
        return

    await log(guild, "⚠️ AUTO REBUILD STARTED")

    for ch in guild.channels:
        try:
            await ch.delete()
        except:
            pass

    for r in guild.roles:
        if r.is_default():
            continue
        try:
            await r.delete()
        except:
            pass

    await asyncio.sleep(2)

    for r in sorted(backup["roles"], key=lambda x: x["pos"]):
        try:
            await guild.create_role(
                name=r["name"],
                permissions=discord.Permissions(r["perm"]),
                color=discord.Color(r["color"])
            )
        except:
            pass

    cats = {}
    for ch in backup["channels"]:
        if ch["cat"] and ch["cat"] not in cats:
            try:
                cats[ch["cat"]] = await guild.create_category(ch["cat"])
            except:
                pass

    for ch in backup["channels"]:
        try:
            cat = cats.get(ch["cat"])
            if ch["type"] == "text":
                await guild.create_text_channel(ch["name"], category=cat)
            elif ch["type"] == "voice":
                await guild.create_voice_channel(ch["name"], category=cat)
        except:
            pass

    await log(guild, "✅ AUTO REBUILD DONE")

# =========================
# BUTTON PANEL
# =========================
class ControlPanel(View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="Rebuild", style=discord.ButtonStyle.danger)
    async def rebuild_btn(self, interaction, button):
        await interaction.response.send_message("Rebuilding...", ephemeral=True)
        await rebuild_server(interaction.guild)

    @discord.ui.button(label="Lockdown", style=discord.ButtonStyle.secondary)
    async def lockdown_btn(self, interaction, button):
        for ch in interaction.guild.text_channels:
            await ch.set_permissions(interaction.guild.default_role, send_messages=False)
        await interaction.response.send_message("Locked", ephemeral=True)

# =========================
# SLASH COMMANDS
# =========================
@bot.tree.command(name="panel")
async def panel(interaction: discord.Interaction):
    await interaction.response.send_message(
        embed=discord.Embed(
            title="🛡️ Control Panel",
            description="Manage your server",
            color=discord.Color.purple()
        ),
        view=ControlPanel()
    )

@bot.tree.command(name="ping")
async def ping(interaction: discord.Interaction):
    await interaction.response.send_message(f"{round(bot.latency*1000)}ms")

@bot.tree.command(name="say")
async def say(interaction: discord.Interaction, message: str):
    embed = discord.Embed(description=message, color=discord.Color.purple())
    await interaction.response.send_message(embed=embed)

@bot.tree.command(name="avatar")
async def avatar(interaction: discord.Interaction, user: discord.Member=None):
    user = user or interaction.user
    embed = discord.Embed(title=user.name)
    embed.set_image(url=user.display_avatar.url)
    await interaction.response.send_message(embed=embed)

# =========================
# WELCOME (MIMU STYLE)
# =========================
@bot.event
async def on_member_join(member):
    for ch in member.guild.text_channels:
        if ch.name == WELCOME_CHANNEL:
            embed = discord.Embed(
                title="✨ Welcome!",
                description=f"{member.mention} welcome to **{member.guild.name}** 💖",
                color=discord.Color.pink()
            )
            embed.set_thumbnail(url=member.display_avatar.url)
            await ch.send(embed=embed)

# =========================
# RUN
# =========================
bot.run(os.getenv("DISCORD_TOKEN"))