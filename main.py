import re
import discord
import requests
import os
import pytz
import datetime
import asyncio
import helpers
import asyncpg
from discord.ext import commands
from dotenv import load_dotenv
from config import config

load_dotenv()

async def create_pool():
    params = config()
    pool = await asyncpg.create_pool(**params, min_size=2, max_size=10)
    print("Connection pool created.")
    return pool

# Get the token
bot_token = os.getenv("DISCORD_BOT_TOKEN")
tft_token = os.getenv("TFT_API_TOKEN")
lol_token = os.getenv("LOL_API_TOKEN")

# Setting json urls
json_url = "https://raw.communitydragon.org/latest/cdragon/tft/en_us.json"
item_json_url = "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/tftitems.json"
lol_item_json_url = "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/items.json"
companion_json_url = "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/companions.json"
keystone_json_url = "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/perks.json"
runes_json_url = "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/perkstyles.json"
summs_json_url = "https://raw.communitydragon.org/latest/plugins/rcp-be-lol-game-data/global/default/v1/summoner-spells.json"

# Setting champion and trait mapping
response = requests.get(json_url)
if response.status_code == 200:
    data = response.json()  # Assuming data is a dictionary
    
    # Access the 'sets' property
    sets_data = data.get("sets", {})  # Get the 'sets' dictionary, default to empty if not found
    
    # The set comes from helpers.CURRENT_TFT_SET. If CommunityDragon hasn't published that
    # set's data yet, fall back to the newest set it has so the bot still starts.
    set_key = str(helpers.CURRENT_TFT_SET)
    if set_key not in sets_data:
        available = sorted((k for k in sets_data if k.isdigit()), key=int)
        fallback = available[-1] if available else None
        print(f"[WARN] CommunityDragon has no data for TFT Set {set_key} yet; "
              f"using Set {fallback} champion/trait data until it does")
        set_key = fallback
    current_set = sets_data.get(set_key, {}) if set_key else {}
    
    # Access the 'champions' and 'traits' lists within current set
    champ_mapping = current_set.get("champions", [])  # Get the 'champions' list, default to empty list if not found
    trait_icon_mapping = current_set.get("traits", []) # Get the 'traits' list, default to empty list if not found
    print("Traits and Champions parsed successfully")
else:
    print("Failed to fetch data")

# Setting item mapping based on item json
response = requests.get(item_json_url)
if response.status_code == 200:
    item_mapping = response.json()  # Assuming data is a dictionary
    print("Items parsed successfully")
else:
    print("Failed to fetch data")

# Setting item mapping based on item json
response = requests.get(lol_item_json_url)
if response.status_code == 200:
    lol_item_mapping = response.json()  # Assuming data is a dictionary
    print("Lol items parsed successfully")
else:
    print("Failed to fetch data")

response = requests.get(companion_json_url)
if response.status_code == 200:
    companion_mapping = response.json()  # Assuming data is a dictionary
    print("Companions parsed successfully")
else:
    print("Failed to fetch data")
response = requests.get(keystone_json_url)
if response.status_code == 200:
    keystone_mapping = response.json()  # Assuming data is a dictionary
    print("Keystones parsed successfully")
else:
    print("Failed to fetch data")

response = requests.get(runes_json_url)
if response.status_code == 200:
    runes_data = response.json() 
    runes_mapping = runes_data.get("styles", [])
    print("Runes parsed successfully")
else:
    print("Failed to fetch data")

response = requests.get(summs_json_url)
if response.status_code == 200:
    summs_mapping = response.json()  # Assuming data is a dictionary
    print("Summoner spells parsed successfully")
else:
    print("Failed to fetch data")

# Data Dragon: TFT champion, trait and item icons (CommunityDragon is the fallback)
try:
    helpers.load_ddragon_tft()
except Exception as e:
    print(f"[WARN] Data Dragon TFT data failed to load, using CommunityDragon only: {e}")

# Enable all necessary intents
intents = discord.Intents.default()
intents.message_content = True  # Enable message content intent
intents.members = True          # Enable server members intent
intents.presences = True        # Enable presence intent

def bot_prefix(bot, message): 
    # Only match if "!" is followed by a letter
    if re.match(r"^![a-zA-Z]", message.content):
        return "!"
    return commands.when_mentioned(bot, message)

# Create bot instance
# help_command=None: !help is the custom how-to guide in commands.py, not discord.py's command list
bot = commands.Bot(command_prefix=bot_prefix, intents=intents, case_insensitive=True, help_command=None)
# Define regions
mass_region = "americas"
region = "na1"        

# Take a snapshot of games and LP for !today command
async def scheduler(pool, interval_minutes=5):
    """Runs the scheduled task every N minutes in the background."""
    await bot.wait_until_ready()
    eastern = pytz.timezone("America/New_York")

    print(f"Background scheduler started. Updating every {interval_minutes} minutes.")
    
    interval = interval_minutes * 60
    while not bot.is_closed():
        cycle_start = asyncio.get_running_loop().time()
        start_time = datetime.datetime.now(eastern).strftime("%Y-%m-%d %H:%M:%S %Z")
        try:
            await helpers.update_db_games(pool, tft_token, lol_token)
            elapsed = asyncio.get_running_loop().time() - cycle_start
            print(f"Updated games at {start_time} (cycle took {elapsed:.0f}s)")
        except Exception as e:
            print(f"Scheduler failed at {start_time}: {e}")

        # Next cycle starts `interval` after this one started (immediately if it ran long)
        elapsed = asyncio.get_running_loop().time() - cycle_start
        await asyncio.sleep(max(0, interval - elapsed))


# Store Challenger/Grandmaster cutoffs once a day per region, at that server's ladder
# reset time (helpers.LADDER_RESET_TIME, server-local). Checks every minute; a region
# is only fetched when its reset has passed since it was last stored.
async def cutoff_scheduler(pool, check_seconds=60):
    await bot.wait_until_ready()

    try:
        await helpers.ensure_cutoff_table(pool)
        await helpers.load_cutoffs(pool)
    except Exception as e:
        print(f"Cutoff setup failed: {e}")

    while not bot.is_closed():
        try:
            await helpers.update_due_cutoffs(pool, tft_token, lol_token, region)
        except Exception as e:
            print(f"Cutoff update failed: {e}")
        await asyncio.sleep(check_seconds)


# Show bot is online and invoke scheduled snapshot functionality
@bot.event
async def on_ready():
    pool = await create_pool()

    bot.tft_token = tft_token
    bot.lol_token = lol_token
    bot.region = region
    bot.mass_region = mass_region
    bot.champ_mapping = champ_mapping
    bot.item_mapping = item_mapping
    bot.trait_icon_mapping = trait_icon_mapping
    bot.companion_mapping = companion_mapping
    bot.lol_item_mapping = lol_item_mapping
    bot.keystone_mapping = keystone_mapping
    bot.runes_mapping = runes_mapping
    bot.summs_mapping = summs_mapping
    bot.pool = pool

    try:
        await helpers.ensure_game_indexes(pool)
    except Exception as e:
        print(f"Index setup failed: {e}")

    # Champion icon emojis for !ls (uploaded with sync_champion_emojis.py)
    try:
        await helpers.load_app_emojis(bot)
    except Exception as e:
        print(f"Loading application emojis failed: {e}")

    bot.loop.create_task(scheduler(pool, interval_minutes=5))
    bot.loop.create_task(cutoff_scheduler(pool))
    # Fill stored boards for this set's games saved before boards were stored (resumes after restarts)
    helpers.start_board_backfill(pool, tft_token)
    try:
        await bot.load_extension('commands')
        await bot.tree.sync()
        print(f"Synced slash commands for {bot.user}")
        # await helpers.find_missing_games(pool, tft_token, lol_token)

    except Exception as e:
        print(f"Failed to load extension: {e}")

    print(f'Bot is online as {bot.user}')

@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        await ctx.send("Sorry, that command does not exist. Please check the available commands using `!commands`.")

@bot.event
async def on_command(ctx):
    timestamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"Command used: {ctx.command} at {timestamp}")

@bot.event
async def on_close():
    await bot.pool.close()

bot.run(bot_token)