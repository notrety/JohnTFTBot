import discord
import helpers
import dicts
import asyncio
import contextlib
import random
import os
import matplotlib.pyplot as plt
from collections import Counter
from discord.ui import View
from discord.ext import commands
from PIL import Image, ImageDraw, ImageFont
from pulsefire.clients import RiotAPIClient
from pulsefire.taskgroups import TaskGroup
from datetime import datetime, timedelta, timezone
import pytz

# Classify file commands as a cog that can be loaded in main
class BotCommands(commands.Cog):
    def __init__(self, bot, tft_token, lol_token, region, mass_region, champ_mapping, item_mapping, trait_icon_mapping, companion_mapping, lol_item_mapping, keystone_mapping, runes_mapping, summs_mapping, pool):
        self.bot = bot
        self.tft_token = tft_token
        self.lol_token = lol_token
        self.region = region
        self.mass_region = mass_region
        self.champ_mapping = champ_mapping
        self.item_mapping = item_mapping
        self.trait_icon_mapping = trait_icon_mapping
        self.companion_mapping = companion_mapping
        self.lol_item_mapping = lol_item_mapping
        self.keystone_mapping = keystone_mapping
        self.runes_mapping = runes_mapping
        self.summs_mapping = summs_mapping
        self.pool = pool

    # Basic test command
    @commands.command()
    async def ping(self, ctx):
        await ctx.send('Lima Oscar Lima!')

    # Command to fetch TFT stats
    @commands.command(name="stats", aliases=["stast", "s", "tft"])
    async def stats(self, ctx, *args):
        gameNum, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)
        
        if user_id:
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(user_id, self.pool, "TFT")
        else:
            region = self.region
            mass_region = self.mass_region
            puuid = await helpers.get_puuid(gameName, tagLine, mass_region, self.tft_token)
            if not puuid:
                print(f"Could not find PUUID for {gameName}#{tagLine}.")
                return f"Could not find PUUID for {gameName}#{tagLine}.", None, None
            
        rank_embed, error_message = await helpers.get_rank_embed(gameName, tagLine, region, self.tft_token, puuid, self.pool)

        if error_message:
            await ctx.send(error_message)
        else:
            await ctx.send(embed=rank_embed)

    # Command to fetch LOL stats
    @commands.command(name="leaguestats", aliases=["lstats", "ls", "lol"])
    async def leagueStats(self, ctx, *args):
        gameNum, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)
        if user_id:
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(user_id, self.pool, "League")
        else: 
            region = self.region
            mass_region = self.mass_region
            puuid = await helpers.get_puuid(gameName, tagLine, mass_region, self.lol_token)
            if not puuid:
                print(f"Could not find PUUID for {gameName}#{tagLine}.")
                return f"Could not find PUUID for {gameName}#{tagLine}.", None, None
            
        rank_embed, error_message = await helpers.get_lol_rank_embed(gameName, tagLine, region, self.lol_token, puuid, self.pool)

        if error_message:
            await ctx.send(error_message)
            return

        # Champion stats from stored Solo/Duo games (only exists for linked players)
        try:
            champ_stats = await helpers.get_champion_stats(self.pool, puuid)
        except Exception as e:
            print(f"Champion stats failed for {gameName}#{tagLine}: {e}")
            champ_stats = []
        if champ_stats:
            rank_embed.add_field(
                name="Top champions this season",
                value=helpers.format_champion_stats(champ_stats),
                inline=False
            )

        await ctx.send(embed=rank_embed)

    # Command to fetch last match data
    @commands.command(name="recent", aliases=["rs","r","rr","rn","rh","rd","rg"])
    async def recent(self, ctx, *args):
        if ctx.invoked_with == "rn":
            game_type = "Normal"
        elif ctx.invoked_with == "rg":
            game_type = "Gamemode"
        elif ctx.invoked_with == "rh":
            game_type = "Hyper Roll"
        elif ctx.invoked_with == "rd":
            game_type = "Double Up"
        else:
            game_type = "Ranked"
        
        mappings = {
            "item_mapping": self.item_mapping,     # item ID → icon path
            "companion_mapping": self.companion_mapping,     # keystone ID → icon path
            "champ_mapping": self.champ_mapping,           # rune ID → icon path
            "trait_icon_mapping": self.trait_icon_mapping            # summoner spell ID → icon path
        }

        gameNum, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)

        if not gameNum:
            gameNum = 1

        data = False
        if user_id:
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(user_id, self.pool, "TFT")
        else:
            region = self.region
            mass_region = self.mass_region
            puuid = await helpers.get_puuid(gameName, tagLine, mass_region, self.tft_token)
            if not puuid:
                print(f"Could not find PUUID for {gameName}#{tagLine}.")
                return f"Could not find PUUID for {gameName}#{tagLine}.", None, None

        show_lp = game_type == "Ranked" and data
        last_match_task = helpers.last_match(gameName, tagLine, game_type, mass_region, self.tft_token, region, gameNum)
        if show_lp:
            # Make sure the game is stored (for its LP change) while the match loads
            (result, match_id, avg_rank, master_plus_lp, time, player_placement), _ = await asyncio.gather(
                last_match_task,
                helpers.update_user_games(self.pool, user_id, self.tft_token, self.lol_token, max_age=60),
            )
        else:
            result, match_id, avg_rank, master_plus_lp, time, player_placement = await last_match_task

        lp_line = ""
        if show_lp and match_id:
            delta = await helpers.get_match_lp_delta(self.pool, "TFT", puuid, match_id)
            if delta is not None:
                lp_line = helpers.format_lp_delta(delta) + "\n"

        embed_colors = ['#F0B52B', "#B8B5B5", '#A45F00', '#595988', "#748283", '#748283', '#748283', '#748283']
        embed = discord.Embed(
            title=f"Recent {game_type} TFT Match Placements:",
            description=result,
            color=discord.Color(int(embed_colors[player_placement - 1].strip("#"), 16))
        )

        embed.set_footer(text=f"{lp_line}Average Lobby Rank: {avg_rank} {master_plus_lp} LP\nTimestamp: {time}" if master_plus_lp else f"{lp_line}Average Lobby Rank: {avg_rank}\nTimestamp: {time}")
        await ctx.send(embed=embed)

        async with RiotAPIClient(default_headers={"X-Riot-Token": self.tft_token}) as client:
            match_info = await client.get_tft_match_v1_match(region=mass_region, id=match_id)

        participants = match_info['info']['participants']

        # Sort in ascending order
        if puuid not in [p['puuid'] for p in participants]:
            await ctx.send(f"Could not find participant with PUUID: {puuid}")
            return

        participants_sorted = sorted(participants, key=lambda x: x['placement'])
        puuid_list = [p['puuid'] for p in participants_sorted]
        current_index = puuid_list.index(puuid)
        
        async def generate_multiple_boards(start, end):
            # One thin strip per player (shared with !t), stacked into one image
            board_images = await asyncio.gather(*[
                helpers.render_tft_strip(participants_sorted[i], puuid, region, self.tft_token, mappings)
                for i in range(start, end)
            ])
            combined_image = Image.new("RGBA", (1200, 600), (255, 255, 255, 0))

            current_y = 0
            for img in board_images:
                combined_image.paste(img, (0, current_y), img)
                current_y += img.height

            return combined_image
        Select_options =[
            discord.SelectOption(label=f"All Boards", value=0),
        ] + [
            discord.SelectOption(label=f"{index + 1} - {participant.get('riotIdGameName')}#{participant.get('riotIdTagline')}", value=index+1) for index, participant in enumerate(participants_sorted)
        ] 

        tft_token = self.tft_token
        # --- Dropdown View ---
        class PlayerSwitchView(discord.ui.View):
            def __init__(self, index, author_id):
                super().__init__()
                self.index = index
                self.author_id = author_id

            @discord.ui.select(placeholder="Select a board to view", options=Select_options, max_values= 1)
            async def next_player(self, interaction: discord.Interaction, select: discord.ui.Select):  
                if interaction.user.id != self.author_id:
                    await interaction.response.send_message("You cannot use this dropdown!", ephemeral=True)
                    return
                await interaction.response.defer()  # Avoid timeout
                new_index = int(interaction.data['values'][0])
                if new_index == 0:
                    top4_img = await generate_multiple_boards(0, 4)
                    bot4_img = await generate_multiple_boards(4, 8)

                    top4_img.save("top4.png")
                    bot4_img.save("bot4.png")

                    top4_file = discord.File("top4.png", filename="top4.png") 
                    bot4_file = discord.File("bot4.png", filename="bot4.png")

                    top4_embed = discord.Embed(
                        title="All Boards",
                    )
                    top4_embed.set_image(url="attachment://top4.png")

                    bot4_embed = discord.Embed(
                        # title="All Boards",
                    )
                    bot4_embed.set_image(url="attachment://bot4.png")

                    await ctx.send(embed= top4_embed, file = top4_file)
                    await ctx.send(embed= bot4_embed, file = bot4_file)

                else:
                    new_embed, new_file, _ = await helpers.generate_board_preview(new_index-1, puuid, region, mass_region, match_id, tft_token, mappings)
                    await interaction.followup.edit_message(
                        message_id=interaction.message.id,
                        embed=new_embed,
                        attachments=[new_file],
                        view=PlayerSwitchView(new_index, self.author_id)
                    )
        # index, puuid, region, mass_region, match_id, tft_token, mappings
        embed, file, _ = await helpers.generate_board_preview(current_index, puuid, region, mass_region, match_id, tft_token, mappings)
        await ctx.send(embed=embed, file=file, view=PlayerSwitchView(current_index, ctx.author.id))

    # League recent command
    @commands.command(name="recentleague", aliases=["rl","lr","lrn","lrd","lra","lrf","lrc","lrac","lrq","lr5"])
    async def recent_league(self, ctx, *args):
        if ctx.invoked_with == "lrn" or ctx.invoked_with == "lrd":
            game_type = "Draft Pick"
        elif ctx.invoked_with == "lra":
            game_type = "ARAM"
        elif ctx.invoked_with == "lrf":
            game_type = "Ranked Flex"
        elif ctx.invoked_with == "lrc":
            game_type = "Clash"
        elif ctx.invoked_with == "lrac":
            game_type = "ARAM Clash"
        elif ctx.invoked_with == "lrq":
            game_type = "Swiftplay"
        elif ctx.invoked_with == "lr5":
            game_type = "Ranked 5s"
        else:
            game_type = "Ranked Solo/Duo"

        mappings = {
            "lol_item_mapping": self.lol_item_mapping,     # item ID → icon path
            "keystone_mapping": self.keystone_mapping,     # keystone ID → icon path
            "runes_mapping": self.runes_mapping,           # rune ID → icon path
            "summs_mapping": self.summs_mapping            # summoner spell ID → icon path
        }

        game_num, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)
        # 1-indexed: !lr and !lr 1 both show the most recent match
        if not game_num:
            game_num = 1

        data = False
        if user_id:
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(user_id, self.pool, "League")
        else:
            region = self.region
            mass_region = self.mass_region
            puuid = await helpers.get_puuid(gameName, tagLine, mass_region, self.lol_token)
            if not puuid:
                print(f"Could not find PUUID for {gameName}#{tagLine}.")
                return f"Could not find PUUID for {gameName}#{tagLine}.", None, None
        
        background_color = (0,0,0,0)
        if game_type == "Ranked Solo/Duo" and data:
            await helpers.update_user_games(self.pool, user_id, self.tft_token, self.lol_token, max_age=60)
            async with self.pool.acquire() as conn:
                row = await conn.fetchrow('''
                    SELECT match_id
                    FROM league_games
                    WHERE league_puuid = $1
                    ORDER BY game_datetime DESC
                    OFFSET $2
                    LIMIT 1;
                ''', puuid, game_num - 1)
            if not row:
                return await ctx.send(f"Could not find ranked match #{game_num} for {gameName}#{tagLine}.")
            match_id = row['match_id']
        else:
            match_id = await helpers.nth_league_match(self.lol_token, mass_region, puuid, dicts.game_type_to_id.get(game_type), game_num)
            if not match_id:
                return await ctx.send(f"Could not find {game_type} match #{game_num} for {gameName}#{tagLine}.")

        lp_delta = None
        if game_type == "Ranked Solo/Duo" and data:
            lp_delta = await helpers.get_match_lp_delta(self.pool, "League", puuid, match_id)

        error, final_file, tab_embed, max_damage, max_taken, duration, blue_team, red_team, blue_win  = await helpers.league_last_match(gameName, tagLine, mass_region, self.lol_token, puuid, match_id, game_type, mappings, background_color, True, lp_delta=lp_delta, region=region)
        async def process_participant(participant, duration, mappings):
            items = []
            gameName = participant["riotIdGameName"]
            tagLine = participant["riotIdTagline"]
            cs = participant["totalMinionsKilled"] + participant["neutralMinionsKilled"]
            kills = participant["kills"]
            deaths = participant["deaths"]
            assists = participant["assists"]
            items.append(participant["item0"]) 
            items.append(participant["item1"]) 
            items.append(participant["item2"]) 
            items.append(participant["item3"]) 
            items.append(participant["item4"]) 
            items.append(participant["item5"]) 
            items.append(participant["item6"]) 
            killparticipation = participant.get("challenges", {}).get("killParticipation", 0)
            damagedealt = participant["totalDamageDealtToChampions"]
            damagetaken = participant["totalDamageTaken"]

            bold_font = ImageFont.truetype("fonts/NotoSans-Black.ttf", 18)  

            if participant["puuid"] == puuid:
                strip = Image.new("RGBA", (600, 60), "#2F3136")
            else:
                strip = Image.new("RGBA", (600, 60), background_color)
            draw = ImageDraw.Draw(strip)
            if deaths == 0:
                kda_ratio_str = "Perfect"
            else:
                kda_ratio = (kills + assists) / deaths
                kda_ratio_str = f"{kda_ratio:.2f}:1 KDA"
            cspm = cs * 60 / duration
            kda_str = f"{kills}/{deaths}/{assists}"
            cs_str = f" CS {cs} "
            cspm_str = f"{cspm:.1f}/m"

            if len(gameName) > 15:
                gameName = gameName[:14] + "…"

            champ_path = helpers.get_lol_champ_icon(participant["championId"])
            keystone_id, sub_style_id = helpers.get_perk_ids(participant)
            keystone_path = helpers.get_keystone_icon(mappings["keystone_mapping"], keystone_id)
            runes_path = helpers.get_rune_icon(mappings["runes_mapping"], sub_style_id)
            summ1_path = helpers.get_summs_icon(mappings["summs_mapping"], participant["summoner1Id"])
            summ2_path = helpers.get_summs_icon(mappings["summs_mapping"], participant["summoner2Id"])
            items = [participant[f"item{i}"] for i in range(7)]
            item_paths = [helpers.get_lol_item_icon(mappings['lol_item_mapping'], item) for item in items]

            # --- Fetch images concurrently ---
            fetch_tasks = [
                helpers.fetch_lol_icon(f"{champ_path}.png", (50,50)),
                helpers.fetch_lol_icon(keystone_path, (25,25)),
                helpers.fetch_lol_icon(runes_path, (16,16)),
                helpers.fetch_lol_icon(summ1_path, (25,25)),
                helpers.fetch_lol_icon(summ2_path, (25,25)),
                helpers.fetch_image(f"https://wiki.leagueoflegends.com/en-us/images/thumb/Gold_colored_icon.png/20px-Gold_colored_icon.png?39991", (20,20)),
            ]
            # Add item icons
            fetch_tasks.extend([helpers.fetch_lol_icon(p, (25,25)) for p in item_paths])

            # Gather all images concurrently
            images = await asyncio.gather(*fetch_tasks)
            champ_image, keystone_image, runes_image, summ1_image, summ2_image, gold_image, *item_icons = images

            try: 
                rank_info = await helpers.get_lol_rank_info(region, participant["puuid"], self.lol_token)
            except Exception as err:
                return None, f"Error fetching rank info for {gameName}#{tagLine}: {err}"
        
            tier = "UNRANKED"
            rank = "I"
            if rank_info:
                for entry in rank_info:
                    if entry['queueType'] == 'RANKED_SOLO_5x5':
                        tier = entry['tier']
                        rank = entry['rank']
            
            strip.paste(champ_image, (15,5))
            strip.paste(summ1_image, (65,5))
            strip.paste(summ2_image, (65,30))
            strip.paste(keystone_image, (90,5), keystone_image)
            strip.paste(runes_image, (94,34), runes_image)
            strip.paste(gold_image, (515,35), gold_image)
            for i, item_icon in enumerate(item_icons):
                strip.paste(item_icon, (410 + i*25, 5), item_icon)  # adjust position as needed
            
            percentMaxDamage = damagedealt / max_damage

            damage_coords = [
                410,
                35,
                410 + percentMaxDamage * 100,
                55
            ]

            damageFill_coords = [
                410 + percentMaxDamage * 100,
                35,
                510,
                55

            ]
            bbox = bold_font.getbbox(kda_str)  # (x_min, y_min, x_max, y_max)
            width1 = bbox[2] - bbox[0]         # text width

            kda_color = "#8a8a8a"
            if kda_ratio_str == "Perfect":
                kda_color = "#f78324"
            elif kda_ratio >= 5.00:
                kda_color = "#f78324"
            elif kda_ratio >= 4.00:
                kda_color = "#188ae9"
            elif kda_ratio >= 3.00:
                kda_color = "#29b0a3"

            rank_str = helpers.rank_label(tier, rank)
            damage_str = f"{damagedealt/1000:.1f}k"
            participant_gold_str = f"{participant["goldEarned"]/1000:.1f}k"

            damage_font = ImageFont.truetype("fonts/NotoSans-Black.ttf", 16)  
            bbox = bold_font.getbbox(rank_str)  # (x_min, y_min, x_max, y_max)
            text_w = bbox[2] - bbox[0]

            padding_x = 6

            x, y = 115, 5

            rect_coords = [
                x, 
                y, 
                x + text_w + padding_x, 
                30
            ]
            
            draw.rectangle([409,34,511,56], fill="black", outline=None)
            draw.rectangle(damage_coords, fill="#e94054", outline=None)
            draw.rectangle(damageFill_coords, fill="#2a2736", outline=None)
            draw.rectangle([45,35,65,55], fill="black", outline=None)
            draw.text((412,35), damage_str, font = damage_font, fill = "white")
            draw.rounded_rectangle(rect_coords, radius=8, fill=dicts.rank_to_text_fill[tier], outline=None)
            draw.text((118, 5), rank_str, font=bold_font, fill="#fdda82" if tier == "CHALLENGER" else "white")
            draw.text((130 + text_w,5), f"{gameName}", font=bold_font, fill="white")
            draw.text((115,30), kda_str, font=bold_font, fill="white")
            draw.text((125 + width1, 30), kda_ratio_str, font=bold_font, fill=kda_color)
            draw.text((535,35),participant_gold_str, font=damage_font, fill="white")

            helpers.draw_centered(draw, cs_str, damage_font, 360, y=10, fill="white")
            helpers.draw_centered(draw, cspm_str, damage_font, 360, y=30, fill="white")
            helpers.draw_centered(draw, str(participant["champLevel"]), damage_font, 55, y=35, fill="white")

            return strip

        async def build_team_image(team_participants, duration, mappings):
            # Run process_participant for each player concurrently
            strips = await asyncio.gather(*(process_participant(p, duration, mappings) for p in team_participants))

            # Each strip is 600x60 → total height = 300
            team_img = Image.new("RGBA", (600, 300), background_color)

            for i, strip in enumerate(strips):
                team_img.paste(strip, (0, i * 60)) 

            return team_img
        
        blue_img = await build_team_image(blue_team, duration, mappings)
        red_img = await build_team_image(red_team, duration, mappings)

        # Now these are PIL Images → you can save them
        blue_img.save("blue_team.png")
        red_img.save("red_team.png")

        blue_file = discord.File("blue_team.png", filename="blue_team.png")
        red_file = discord.File("red_team.png", filename="red_team.png")

        blue_embed = discord.Embed(
            # title="Victory (Blue team)" if blue_win else "Defeat (Blue team)",
            color=discord.Color.blue() if blue_win else discord.Color.red()
        )
        blue_embed.set_image(url="attachment://blue_team.png")

        red_embed = discord.Embed(
            # title="Defeat (Red team)" if blue_win else "Victory (Red team)",
            color=discord.Color.red() if blue_win else discord.Color.blue()
            )
        red_embed.set_image(url="attachment://red_team.png")

        await ctx.send(files=[final_file,blue_file,red_file], embeds=[tab_embed, blue_embed, red_embed])

    @commands.command(name="todayleague", aliases=["tl","lt"])
    async def today_league(self, ctx, *args):
        mappings = {
            "lol_item_mapping": self.lol_item_mapping,
            "keystone_mapping": self.keystone_mapping,
            "runes_mapping": self.runes_mapping,
            "summs_mapping": self.summs_mapping
        }

        game_type = "Ranked Solo/Duo"

        game_num, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)
        if not game_num:
            game_num = 0

        if user_id:
            user_id = int(user_id)
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(
                user_id, self.pool, "League"
            )
        else:
            return await ctx.send("Must be a linked user to use this command.")

        await helpers.update_user_games(self.pool, user_id, self.tft_token, self.lol_token, max_age=60)

        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        today_6am = now.replace(hour=6, minute=0, second=0, microsecond=0)

        if now < today_6am:
            today_6am -= timedelta(days=1)

        cutoff = int(today_6am.timestamp())

        async with self.pool.acquire() as conn:

            user_row = await conn.fetchrow('''
                SELECT league_puuid, region
                FROM users
                WHERE discord_id = $1;
            ''', user_id)

            if not user_row:
                await ctx.send("❌ Could not find a linked account.")
                return

            # 🔹 Fetch today's league games
            rows = await conn.fetch('''
                SELECT *
                FROM league_games
                WHERE league_puuid = $1
                AND game_datetime >= $2
                ORDER BY game_datetime DESC;
            ''', user_row['league_puuid'], cutoff * 1000)

            matches = [row['match_id'] for row in rows]
            wins = sum(row['win_loss'] for row in rows)

            first_snapshot = await conn.fetchrow('''
                SELECT elo, game_datetime
                FROM league_games
                WHERE league_puuid = $1
                AND game_datetime < $2
                AND elo IS NOT NULL
                ORDER BY game_datetime DESC
                LIMIT 1;
            ''', user_row['league_puuid'], cutoff * 1000)

            if rows:
                latest_snapshot = rows[0]
            else:
                latest_snapshot = first_snapshot

            league_diff = None

            if (first_snapshot and latest_snapshot
                    and first_snapshot['elo'] is not None and latest_snapshot['elo'] is not None):
                league_diff = latest_snapshot['elo'] - first_snapshot['elo']

                old_rank, old_tier, old_lp = helpers.lp_to_div(first_snapshot['elo'], "League", region)
                new_rank, new_tier, new_lp = helpers.lp_to_div(latest_snapshot['elo'], "League", region)
            else:
                print("Missing snapshot(s)")
                old_rank = old_tier = old_lp = "N/A"
                new_rank = new_tier = new_lp = "N/A"

        # 🔹 formatting
        if league_diff is None:
            lp_diff_emoji = "📈"
            diff_str = "N/A"
        elif league_diff < 0:
            lp_diff_emoji = "📉"
            diff_str = str(league_diff)
        else:
            lp_diff_emoji = "📈"
            diff_str = f"+{league_diff}"

        url = await helpers.get_pfp(user_row['region'], user_row['league_puuid'], self.lol_token)

        text = (
            f"{dicts.tier_to_rank_icon.get(old_rank, '')} {helpers.rank_name(old_rank, old_tier)} {old_lp} LP "
            f"→ {dicts.tier_to_rank_icon.get(new_rank, '')} {helpers.rank_name(new_rank, new_tier)} {new_lp} LP\n"
            f"{lp_diff_emoji} **LP Difference:** {diff_str}\n"
            f"🏆 **Record:** {wins} - {len(matches) - wins}"
        )

        embed = discord.Embed(
            description=text,
            color=discord.Color.blue()
        )

        embed.set_author(
            name=f"Today: {gameName}#{tagLine}",
            url=f"https://op.gg/lol/summoners/{region[:-1]}/{gameName.replace(' ', '%20')}-{tagLine}",
            icon_url="https://static.wikia.nocookie.net/leagueoflegends/images/9/9a/League_of_Legends_Update_Logo_Concept_05.jpg/revision/latest/scale-to-width-down/250"
        )

        embed.set_thumbnail(url=url)
        embed.set_footer(text="Last five matches below" if matches else "No matches played today")

        await ctx.send(embed=embed)

        if not matches:
            return

        # 🔹 Match detail rendering
        sem = asyncio.Semaphore(2)

        async def render(match_id):
            async with sem:
                return await helpers.league_last_match(
                    gameName, tagLine, mass_region, self.lol_token,
                    puuid, match_id, game_type, mappings, (0, 0, 0, 0), False,
                )

        async with ctx.typing():
            results = await asyncio.gather(
                *(render(m) for m in matches[:5]), return_exceptions=True
            )

        embeds, files = [], []
        for match_id, res in zip(matches[:5], results):
            if isinstance(res, Exception):
                print(f"Render failed for {match_id}: {res!r}")
                continue
            error, final_file, tab_embed, *_ = res
            if error:
                print(f"{match_id}: {error}")
                continue
            if tab_embed:
                embeds.append(tab_embed)
            if final_file:
                files.append(final_file)
                
        if embeds or files:
            await ctx.send(files=files, embeds=embeds)
        else:
            await ctx.send("No valid matches to display.")    

    @commands.command(name="summary", aliases=["sum","sumw"])
    async def summary(self, ctx, *args):
        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        today_6am = now.replace(hour=6, minute=0, second=0, microsecond=0)
        if now < today_6am:
            today_6am -= timedelta(days=1)
        if ctx.invoked_with == "sumw":
            today_6am -= timedelta(days=7)

        cutoff = int(today_6am.timestamp())

        guild = ctx.guild
        members = [member.id async for member in guild.fetch_members(limit=None)]
        
        entries = []

        async with self.pool.acquire() as conn:

            user_rows = await conn.fetch('''
                SELECT *
                FROM users
                WHERE discord_id = ANY($1)
            ''', members)
            
            connected_ids = [row["discord_id"] for row in user_rows]

            async with TaskGroup(asyncio.Semaphore(10)) as tg:
                for member in connected_ids:
                    await tg.create_task(
                        helpers.update_user_games(
                            self.pool, member, self.tft_token, self.lol_token, max_age=60
                        )
                    )

            print("Finished updating server games.")

            for row in user_rows:
                print(row['game_name'], row['tag_line'])
            for user_row in user_rows:
                print(f"Processing {user_row['game_name']}#{user_row['tag_line']}")

                print("  -> fetching rows")

                rows = await conn.fetch('''
                    SELECT placement, elo, game_datetime
                    FROM tft_games
                    WHERE tft_puuid = $1
                    AND game_datetime >= $2
                    ORDER BY game_datetime DESC;
                ''', user_row['tft_puuid'], cutoff * 1000)

                print("  -> rows fetched")

                print("  -> fetching first snapshot")

                print([row['placement'] for row in rows])
                placements = [row['placement'] for row in rows]

                first_snapshot = await conn.fetchrow('''
                    SELECT elo, game_datetime
                    FROM tft_games
                    WHERE tft_puuid = $1
                    AND game_datetime < $2
                    AND elo IS NOT NULL
                    ORDER BY game_datetime DESC
                    LIMIT 1;
                ''', user_row['tft_puuid'], cutoff * 1000)

                print("  -> first snapshot fetched")
                # 🔹 Snapshot logic using tft_games
                if not rows and not first_snapshot:
                    print(f"No data at all for {user_row['game_name']}")
                    continue
                
                if not rows:
                    print(f"No games since cutoff for {user_row['game_name']}")
                    continue 

                latest_snapshot = rows[0] if rows else first_snapshot

                print(f"[SUMMARY] user={user_row['game_name']} rows={len(rows)} first_snapshot={first_snapshot is not None}")

                # Skip players without a starting snapshot that has an elo
                if (not first_snapshot or first_snapshot['elo'] is None
                        or latest_snapshot['elo'] is None):
                    continue

                # 🔹 Compute LP diff
                tft_diff = latest_snapshot['elo'] - first_snapshot['elo']

                old_rank, old_tier, old_lp = helpers.lp_to_div(first_snapshot['elo'], "TFT", user_row['region'])
                new_rank, new_tier, new_lp = helpers.lp_to_div(latest_snapshot['elo'], "TFT", user_row['region'])

                entries.append({
                    "name": f"{user_row['game_name']}#{user_row['tag_line']}",
                    "old_rank": old_rank,
                    "old_tier": old_tier,
                    "old_lp": old_lp,
                    "new_rank": new_rank,
                    "new_tier": new_tier,
                    "new_lp": new_lp,
                    "tft_diff": tft_diff,
                    "matches": len(placements),
                    "avp": round(sum(placements) / len(placements), 1) if placements else 0
                })

        print("entries collected")

        if not entries:
            await ctx.send("No TFT games found for this period.")
            return

        # 🔹 Sort by LP gain
        entries.sort(key=lambda e: e["tft_diff"], reverse=True)

        # 🔹 Align LP formatting
        max_old_lp_width = max(len(str(e["old_lp"])) for e in entries)
        max_new_lp_width = max(len(str(e["new_lp"])) for e in entries)
        lp_width = max(max_old_lp_width, max_new_lp_width)

        for e in entries:
            old_lp_str = f"{e['old_lp']:>{lp_width}}"
            new_lp_str = f"{e['new_lp']:>{lp_width}}"

            e["rank_str"] = (
                f"{helpers.rank_label(e['old_rank'], e['old_tier'])} {old_lp_str} LP"
                f" -> "
                f"{helpers.rank_label(e['new_rank'], e['new_tier'])} {new_lp_str} LP"
            )

        print("rank strings prepared")

        total_lp = sum(e["tft_diff"] for e in entries)

        name_w   = max(len(e["name"]) for e in entries)
        rank_w   = max(len(e["rank_str"]) for e in entries)
        lp_w     = max(len(f"{e['tft_diff']:+}") for e in entries)
        matches_w = max(len(str(e["matches"])) for e in entries)

        lines = []
        lines.append(
            f"{'Name':<{name_w}}  {'Rank Change':<{rank_w}}  {'LP Δ':>{lp_w}}  {'Games':>{matches_w}}"
        )
        lines.append("-" * (name_w + rank_w + lp_w + matches_w + 6))

        print("header prepared")

        for e in entries:
            lp_diff_str = f"{e['tft_diff']:+}"
            matches_str = str(e["matches"])

            line = (
                f"{e['name']:<{name_w}}  "
                f"{e['rank_str']:<{rank_w}}  "
                f"{lp_diff_str:>{lp_w}}  "
                f"{matches_str:>{matches_w}}"
            )
            lines.append(line)

        title = f"**Total Server LP Change:** {'+' if total_lp >= 0 else ''}{total_lp}"

        description = "```text\n" + "\n".join(lines) + "\n```"

        print("lines prepared")

        embed = discord.Embed(
            title=title,
            description=description,
            color=discord.Color.blue()
        )

        await ctx.send(embed=embed)
        
    @commands.command(name="leaguesummary", aliases=["lsum","lsumw"])
    async def league_summary(self, ctx, *args):
        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        today_6am = now.replace(hour=6, minute=0, second=0, microsecond=0)

        if now < today_6am:
            today_6am -= timedelta(days=1)
        if ctx.invoked_with == "lsumw":
            today_6am -= timedelta(days=7)

        cutoff = int(today_6am.timestamp())

        guild = ctx.guild
        members = [member.id async for member in guild.fetch_members(limit=None)]

        entries = []

        async with self.pool.acquire() as conn:

            user_rows = await conn.fetch('''
                SELECT *
                FROM users
                WHERE discord_id = ANY($1)
            ''', members)

            connected_ids = [row["discord_id"] for row in user_rows]

            async with TaskGroup(asyncio.Semaphore(10)) as tg:
                for member in connected_ids:
                    await tg.create_task(
                        helpers.update_user_games(
                            self.pool, member, self.tft_token, self.lol_token, max_age=60
                        )
                    )

            print("Finished updating server games.")

            for user_row in user_rows:

                # 🔹 Fetch league games in range
                rows = await conn.fetch('''
                    SELECT win_loss, elo, game_datetime
                    FROM league_games
                    WHERE league_puuid = $1
                    AND game_datetime >= $2
                    ORDER BY game_datetime DESC;
                ''', user_row['league_puuid'], cutoff * 1000)

                matches = [row['win_loss'] for row in rows]

                if not rows:
                    continue

                wins = sum(matches)
                
                first_snapshot = await conn.fetchrow('''
                    SELECT elo, game_datetime
                    FROM league_games
                    WHERE league_puuid = $1
                    AND game_datetime < $2
                    AND elo IS NOT NULL
                    ORDER BY game_datetime DESC
                    LIMIT 1;
                ''', user_row['league_puuid'], cutoff * 1000)

                # 🔹 Snapshot logic from league_games
                if rows:
                    latest_snapshot = rows[0]
                else:
                    latest_snapshot = first_snapshot

                if not first_snapshot or not latest_snapshot:
                    continue

                # Skip players without a starting snapshot that has an elo
                if (not first_snapshot or first_snapshot['elo'] is None
                        or latest_snapshot['elo'] is None):
                    continue

                # 🔹 LP diff
                league_diff = latest_snapshot['elo'] - first_snapshot['elo']

                old_rank, old_tier, old_lp = helpers.lp_to_div(first_snapshot['elo'], "League", user_row['region'])
                new_rank, new_tier, new_lp = helpers.lp_to_div(latest_snapshot['elo'], "League", user_row['region'])

                entries.append({
                    "name": f"{user_row['game_name']}#{user_row['tag_line']}",
                    "old_rank": old_rank,
                    "old_tier": old_tier,
                    "old_lp": old_lp,
                    "new_rank": new_rank,
                    "new_tier": new_tier,
                    "new_lp": new_lp,
                    "league_diff": league_diff,
                    "wins": wins,
                    "losses": len(matches) - wins,
                })

        # 🔹 Sort
        entries.sort(key=lambda e: e["league_diff"], reverse=True)

        if not entries:
            await ctx.send("No League games found for this period.")
            return

        # 🔹 Formatting
        max_old_lp_width = max(len(str(e["old_lp"])) for e in entries)
        max_new_lp_width = max(len(str(e["new_lp"])) for e in entries)
        lp_width = max(max_old_lp_width, max_new_lp_width)

        for e in entries:
            old_lp_str = f"{e['old_lp']:>{lp_width}}"
            new_lp_str = f"{e['new_lp']:>{lp_width}}"

            e["rank_str"] = (
                f"{helpers.rank_label(e['old_rank'], e['old_tier'])} {old_lp_str} LP"
                f" -> "
                f"{helpers.rank_label(e['new_rank'], e['new_tier'])} {new_lp_str} LP"
            )

        total_lp = sum(e["league_diff"] for e in entries)

        name_w = max(len(e["name"]) for e in entries)
        rank_w = max(len(e["rank_str"]) for e in entries)
        lp_w = max(len(f"{e['league_diff']:+}") for e in entries)
        record_w = max(len(f"{e['wins']}-{e['losses']}") for e in entries)

        lines = []
        lines.append(
            f"{'Name':<{name_w}}  {'Rank Change':<{rank_w}}  {'LP Δ':>{lp_w}}  {'W-L':>{record_w}}"
        )
        lines.append("-" * (name_w + rank_w + lp_w + record_w + 6))

        for e in entries:
            lp_diff_str = f"{e['league_diff']:+}"
            record_str = f"{e['wins']}-{e['losses']}"

            lines.append(
                f"{e['name']:<{name_w}}  "
                f"{e['rank_str']:<{rank_w}}  "
                f"{lp_diff_str:>{lp_w}}  "
                f"{record_str:>{record_w}}"
            )

        title = f"**Total Server LP Change:** {'+' if total_lp >= 0 else ''}{total_lp}"

        embed = discord.Embed(
            title=title,
            description="```text\n" + "\n".join(lines) + "\n```",
            color=discord.Color.blue()
        )

        await ctx.send(embed=embed)
    # Redirect user to /link
    @commands.command()
    async def link(self, ctx):
        await ctx.send('Please use /link to link your account.')

    # Command to link riot and discord accounts, stored in mongodb database
    @discord.app_commands.command(name="link", description="Link discord account to riot account")
    @discord.app_commands.describe(
        region="List of regions: BR1, EUN1, EUW1, JP1, KR1, LA1, LA2, NA1, OC1, TR1, RU, PH2, SG2, TH2, TW2, VN2"
    )
    async def slash_link(self, interaction: discord.Interaction, name: str, tag: str, region: str):
        user_id = int(interaction.user.id)
        region = region.lower()
        mass_region = dicts.region_to_mass[region]

        tft_puuid = await helpers.get_puuid(name, tag, mass_region, self.tft_token)
        lol_puuid = await helpers.get_puuid(name, tag, mass_region, self.lol_token)
        if not tft_puuid or not lol_puuid:
            await interaction.response.send_message(
                f"Could not find {name}#{tag} in region {region}. "
                "Please re-link using `/link <name> <tag>`.",
                ephemeral=True
            )
            return

        async with self.pool.acquire() as conn:
            async with conn.transaction():

                row = await conn.fetchrow(
                    '''
                    SELECT tft_puuid, league_puuid
                    FROM users
                    WHERE discord_id = $1
                    ''',
                    user_id
                )

                old_tft_puuid = row["tft_puuid"] if row else None
                old_lol_puuid = row["league_puuid"] if row else None

                if row:
                    if old_tft_puuid and old_tft_puuid != tft_puuid:
                        await conn.execute(
                            'DELETE FROM tft_games WHERE tft_puuid = $1',
                            old_tft_puuid
                        )

                    if old_lol_puuid and old_lol_puuid != lol_puuid:
                        await conn.execute(
                            'DELETE FROM league_games WHERE league_puuid = $1',
                            old_lol_puuid
                        )

                await conn.execute(
                    '''
                    INSERT INTO users (
                        discord_id,
                        league_puuid,
                        tft_puuid,
                        game_name,
                        tag_line,
                        region,
                        mass_region
                    )
                    VALUES ($1, $2, $3, $4, $5, $6, $7)
                    ON CONFLICT (discord_id)
                    DO UPDATE SET
                        league_puuid = EXCLUDED.league_puuid,
                        tft_puuid = EXCLUDED.tft_puuid,
                        game_name = EXCLUDED.game_name,
                        tag_line = EXCLUDED.tag_line,
                        region = EXCLUDED.region,
                        mass_region = EXCLUDED.mass_region
                    ''',
                    user_id,
                    lol_puuid,
                    tft_puuid,
                    name.lower().replace("_", " "),
                    tag.lower(),
                    region,
                    mass_region
                )
        # Fetch this season's ranked games in the background. For an account that was
        # already linked this is just a normal incremental update.
        new_account = not row or old_tft_puuid != tft_puuid or old_lol_puuid != lol_puuid
        helpers.start_backfill(self.pool, user_id, self.tft_token, self.lol_token)

        backfill_note = (
            "\nYour ranked games from this season are being loaded in the background. "
            "This can take a few minutes, and stats will fill in as it finishes."
            if new_account else ""
        )
        await interaction.response.send_message(
            f"Your data has been linked/updated: {name}#{tag} in region {region}. "
            "If this looks incorrect, re-link using `/link <name> <tag>`."
            f"{backfill_note}",
            ephemeral=True
        )


    # Command to check leaderboard of all linked accounts for ranked tft
    @commands.command(name="lb", aliases=["leaderboard", "server", "serverlb"])
    async def lb(self, ctx):
        data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(ctx.author.id, self.pool, "TFT")
        result = ""
        server = False
        if ctx.guild and ctx.invoked_with in {"server", "serverlb"}:
            guild = ctx.guild
            members = {member.id async for member in guild.fetch_members(limit=None)}
            server = True
        else:
            members = set()

        async with self.pool.acquire() as conn:
            users = await conn.fetch('SELECT discord_id, game_name, tag_line, tft_puuid, league_puuid, region, mass_region FROM users;')
        
        # Create a list to store all users' elo and name
        user_elo_and_name = []

        async def process_user(user):

            print(f"processing {user['game_name']}")
            if server:
                if not int(user['discord_id']) in members:
                    return
            try:
                user_elo, user_tier, user_rank, user_lp = await helpers.calculate_elo(
                    user['tft_puuid'], "TFT", self.tft_token, user['region']
                )
                name_and_tag = f"{user['game_name']}#{user['tag_line']}"
                user_elo_and_name.append(
                    (user_elo, user_tier, user_rank, user_lp, name_and_tag, user['region'])
                )
            except Exception as e:
                await ctx.send(f"Error processing {user['game_name']}#{user['tag_line']}: {e}")

        async with TaskGroup(asyncio.Semaphore(20)) as tg:
            for user in users:
                await tg.create_task(process_user(user))
            
        # Sort users by their elo score (assuming user_elo is a numeric value)
        user_elo_and_name.sort(reverse=True, key=lambda x: x[0])  # Sort in descending order

        # Prepare the leaderboard result
        for index, (user_elo, user_tier, user_rank, user_lp, name_and_tag, region) in enumerate(user_elo_and_name):
            name, tag = name_and_tag.split("#")
            icon = dicts.tier_to_rank_icon[user_tier]
            if user_tier != "UNRANKED":
                if name == gameName and tag == tagLine:
                    result += f"**{index + 1}** - **[__{name_and_tag}__](https://lolchess.gg/profile/{region[:-1]}/{name.replace(" ", "%20")}-{tag}/): {icon} {helpers.rank_name(user_tier, user_rank)} • {user_lp} LP**\n"
                else:
                    result += f"**{index + 1}** - [{name_and_tag}](https://lolchess.gg/profile/{region[:-1]}/{name.replace(" ", "%20")}-{tag}/): {icon} {helpers.rank_name(user_tier, user_rank)} • {user_lp} LP\n"
            else:
                if name == gameName and tag == tagLine:
                    result += f"**{index + 1}** - **[__{name_and_tag}__](https://lolchess.gg/profile/{region[:-1]}/{name.replace(" ", "%20")}-{tag}/): {icon} {helpers.rank_name(user_tier, user_rank)}**\n"
                else:
                    result += f"**{index + 1}** - [{name_and_tag}](https://lolchess.gg/profile/{region[:-1]}/{name.replace(" ", "%20")}-{tag}/): {icon} {helpers.rank_name(user_tier, user_rank)}\n"
        
        if server:
            embed_title= "Server TFT Ranked Leaderboard"
        else:
            embed_title= "Overall TFT Ranked Leaderboard"

        lb_embed = discord.Embed(
            title=embed_title,
            description=result,
            color=discord.Color.blue()
        )

        await ctx.send(embed=lb_embed)

    @commands.command(name="leaguelb", aliases=["leagueleaderboard", "lserver", "lserverlb", "llb"])
    async def leaguelb(self, ctx, queue: str = "solo"):
        # Which ranked queue to rank by: !llb / !llb flex / !llb 5s
        queues = {
            "solo": ("RANKED_SOLO_5x5", "Solo/Duo"),
            "soloduo": ("RANKED_SOLO_5x5", "Solo/Duo"),
            "flex": ("RANKED_FLEX_SR", "Flex"),
            "5s": ("RANKED_PREMADE_5x5", "Ranked 5s"),
            "5": ("RANKED_PREMADE_5x5", "Ranked 5s"),
        }
        if queue.lower() not in queues:
            return await ctx.send("Queue should be `solo`, `flex` or `5s`, e.g. `!lserver flex`.")
        queue_type, queue_name = queues[queue.lower()]

        data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(ctx.author.id, self.pool, "TFT")
        result = ""
        server = False
        if ctx.guild and ctx.invoked_with in {"lserver", "lserverlb"}:
            guild = ctx.guild
            members = {member.id async for member in guild.fetch_members(limit=None)}
            server = True
        else:
            members = set()

        async with self.pool.acquire() as conn:
            users = await conn.fetch('SELECT discord_id, game_name, tag_line, tft_puuid, league_puuid, region, mass_region FROM users;')
        user_elo_and_name = []

        async def process_user(user):
            if server and int(user["discord_id"]) not in members:
                return

            try:
                user_elo, user_tier, user_rank, user_lp = await helpers.calculate_elo(
                    user['league_puuid'], "League", self.lol_token, user['region'], queue_type=queue_type)

                # Flex and 5s: only list players who are ranked in that queue
                if queue_type != "RANKED_SOLO_5x5" and user_tier == "UNRANKED":
                    return

                name_and_tag = f"{user['game_name']}#{user['tag_line']}"
                user_elo_and_name.append(
                    (user_elo, user_tier, user_rank, user_lp, name_and_tag, user["region"])
                )

            except Exception as e:
                await ctx.send(f"Error processing {user['game_name']}#{user['tag_line']}: {e}")

        async with TaskGroup() as tg:
            for user in users:
                await tg.create_task(process_user(user))

        user_elo_and_name.sort(reverse=True, key=lambda x: x[0])

        for index, (user_elo, user_tier, user_rank, user_lp, name_and_tag, region) in enumerate(user_elo_and_name):
            name, tag = name_and_tag.split("#")
            icon = dicts.tier_to_rank_icon[user_tier]

            profile_url = f"https://op.gg/lol/summoners/{region[:-1]}/{name.replace(' ', '%20')}-{tag}"
            if user_tier != "UNRANKED":
                text = f"{icon} {helpers.rank_name(user_tier, user_rank)} • {user_lp} LP"
            else:
                text = f"{icon} {helpers.rank_name(user_tier, user_rank)}"

            if name == gameName and tag == tagLine:
                result += f"**{index + 1}** - **[__{name_and_tag}__]({profile_url}): {text}**\n"
            else:
                result += f"**{index + 1}** - [{name_and_tag}]({profile_url}): {text}\n"

        if server:
            embed_title= f"Server LOL Ranked {queue_name} Leaderboard"
        else:
            embed_title= f"Overall LOL Ranked {queue_name} Leaderboard"

        lb_embed = discord.Embed(
            title=embed_title,
            description=result or f"No linked players are ranked in {queue_name}.",
            color=discord.Color.blue()
        )

        await ctx.send(embed=lb_embed)

    # Commnad to check the lp cutoff for challenger and grandmaster
    @commands.command(name="cutoff", aliases=["cutoffs", "challenger", "grandmaster", "grandmasters", "lpcutoff", "chall", "gm"])
    async def cutoff(self, ctx):
        sections = []
        for game, token in (("TFT", self.tft_token), ("League", self.lol_token)):
            cutoffs = helpers.get_stored_cutoffs(game, self.region)
            if not cutoffs:
                try:
                    cutoffs = await helpers.fetch_cutoffs(game, self.region, token)
                except Exception as e:
                    print(f"Cutoff fetch failed for {game}: {e}")
                    sections.append(f"**{game}**\nUnavailable")
                    continue
            challenger_cutoff, grandmaster_cutoff = cutoffs
            sections.append(
                f"**{game}**\n"
                f"<:RankChallenger:1336405530444431492> Challenger Cutoff: {challenger_cutoff}\n"
                f"<:RankGrandmaster:1336405512887078923> Grandmaster Cutoff: {grandmaster_cutoff}"
            )
        cutoff_embed = discord.Embed(
            title=f"Cutoff LPs",
            description="\n\n".join(sections),
            color=discord.Color.blue()
        )
        await ctx.send(embed=cutoff_embed)

    # Roll command 
    @commands.command()
    async def roll(self, ctx, *args):
        user = ctx.author.id
        roll_result = random.randint(1,100)
        if(args):
            if(args[0].isdigit()):
                max = int(args[0])
                if(max > 0):
                    roll_result = random.randint(1,max)

        roll_embed = discord.Embed(
            description=f"<@{user}> rolled a {roll_result}",
            color=discord.Color.blue()
        )
        await ctx.send(embed=roll_embed)

    # History command 
    @commands.command(name="history", aliases=["h","hr","hn","hh","hd","hg"])
    async def history(self, ctx, *args):
        if ctx.invoked_with == "hn":
            game_type = "Normal"
        elif ctx.invoked_with == "hg":
            game_type = "Gamemode"
        elif ctx.invoked_with == "hh":
            game_type = "Hyper Roll"
        elif ctx.invoked_with == "hd":
            game_type = "Double Up"
        else:
            game_type = "Ranked"

        gameNum, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)
        if not gameNum:
            gameNum = 20

        # pull user data if registered
        if user_id:
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(user_id, self.pool, "TFT")
        else:
            mass_region = self.mass_region
            puuid = await helpers.get_puuid(gameName, tagLine, mass_region, self.tft_token)
            if not puuid:
                print(f"Could not find PUUID for {gameName}#{tagLine}.")
                return f"Could not find PUUID for {gameName}#{tagLine}.", None, None
        
        error_message, placements, real_num_matches = await helpers.recent_matches(gameName, tagLine, puuid, game_type, mass_region, self.tft_token, gameNum)  # Unpack tuple

        if error_message:
            await ctx.send(embed=discord.Embed(description=error_message,color=discord.Color.blue()))  # Send error as embed
        else:
            top4s = 0
            firsts = 0
            total_placement = 0
            text = ""
            for idx, placement in enumerate(placements):
                if idx == 9:
                    text += dicts.number_to_num_icon[placement] + "\n"
                else:
                    text += dicts.number_to_num_icon[placement] + " "
                total_placement += placement
                if int(placement) <= 4:
                    top4s += 1
                    if int(placement) == 1:
                        firsts += 1
            avg_placement = round(total_placement / len(placements), 1)
            text += f"\n\n:first_place: Firsts: {firsts}\n:dart: Top 4s: {top4s}\n:bar_chart: Average Placement: {avg_placement}"

            x_labels = list(range(1, 9)) # sets ticks 1 to 8 at every 1
            counts = Counter(placements)
            frequencies = [counts.get(num, 0) for num in x_labels]
            max_frequency = max(frequencies)
            num_ticks = max(5, max_frequency)  # Minimum 5 ticks
            y_labels = list(range(1, num_ticks+1)) # Sets ticks = to higher freq or 5 

            # Create the plot
            fig, ax = plt.subplots()
            bar_colors = ['#F0B52B', '#969696', '#A45F00', '#595988', '#596263', '#596263', '#596263', '#596263']

            ax.bar(x_labels, frequencies, color=bar_colors)
            # ax.set_xlabel('Placement', color = "white", fontsize=14)
            ax.set_ylabel('Count', color = "white", fontsize=17)
            # ax.set_title('Placement Frequency', color = "white")
            ax.set_xticks(x_labels)
            ax.set_yticks(y_labels)
            [t.set_color('white') for t in ax.xaxis.get_ticklabels()]
            [t.set_color('white') for t in ax.yaxis.get_ticklabels()]
            ax.tick_params(axis='x', color = 'white', labelsize=16)
            ax.tick_params(axis='y', color = 'white', labelsize=16)

            for spine in ax.spines.values():
                spine.set_edgecolor('white')

            filename = 'placements.png'
            plt.tight_layout(pad=0.8)
            plt.savefig(filename,transparent=True,dpi=300)
            plt.close()
            img = Image.open(filename)
            img = img.resize((240, 180))  # Width, Height in pixels
            img.save(filename)
            embed = discord.Embed(
                title=f"Recent {real_num_matches} {game_type} Matches for {gameName}#{tagLine}",
                description=text,
                color=discord.Color.blue()
            )
            file = discord.File('placements.png', filename='placements.png')
            embed.set_image(url="attachment://placements.png")
            
            await ctx.send(file=file, embed=embed)

            os.remove("placements.png")

    @commands.command(name="today", aliases=["t"])
    async def today(self, ctx, *args): 
        gameNum, gameName, tagLine, user_id, error_message = await helpers.parse_args(ctx, args)

        if user_id:
            user_id = int(user_id)
            data, gameName, tagLine, region, mass_region, puuid = await helpers.check_data(user_id, self.pool, "TFT")
        else:
            return await ctx.send("Must be a linked user to use this command.")
            
        await helpers.update_user_games(self.pool, user_id, self.tft_token, self.lol_token, max_age=60)

        eastern = pytz.timezone("America/New_York")
        now = datetime.now(eastern)
        today_6am = now.replace(hour=6, minute=0, second=0, microsecond=0)
        if now < today_6am:
            today_6am -= timedelta(days=1)

        cutoff = int(today_6am.timestamp())

        async with self.pool.acquire() as conn:
            print("Running fetch with:", user_id, cutoff, type(cutoff))

            user_row = await conn.fetchrow('''
                SELECT league_puuid, tft_puuid, region
                FROM users
                WHERE discord_id = $1;
            ''', user_id)
            
            if not user_row:
                print(f"No user found with discord_id {user_id}")
                await ctx.send("❌ Could not find a linked TFT account for this user.")
                return
            
            # 🔹 Fetch today's games
            rows = await conn.fetch('''
                SELECT match_id, placement, elo, game_datetime, board
                FROM tft_games
                WHERE tft_puuid = $1
                AND game_datetime >= $2
                ORDER BY game_datetime DESC;
            ''', user_row['tft_puuid'], cutoff * 1000)

            print("Fetched rows:", len(rows))

            placements = [row['placement'] for row in rows]

            # most recent game yesterday
            first_snapshot = await conn.fetchrow('''
                SELECT elo, game_datetime
                FROM tft_games
                WHERE tft_puuid = $1
                AND game_datetime < $2
                AND elo IS NOT NULL
                ORDER BY game_datetime DESC
                LIMIT 1;
            ''', user_row['tft_puuid'], cutoff * 1000)

            if rows:
                latest_snapshot = rows[0]      # most recent game today
            else:
                # fallback: if no games today, use yesterday's snapshot as both first and latest
                latest_snapshot = first_snapshot

            print("first_snapshot:", first_snapshot)
            print("latest_snapshot:", latest_snapshot)

            tft_diff = 0  

            if (first_snapshot and latest_snapshot
                    and first_snapshot['elo'] is not None and latest_snapshot['elo'] is not None):
                tft_diff = latest_snapshot['elo'] - first_snapshot['elo']

                old_rank, old_tier, old_lp = helpers.lp_to_div(first_snapshot['elo'], "TFT", region)
                new_rank, new_tier, new_lp = helpers.lp_to_div(latest_snapshot['elo'], "TFT", region)
            else:
                print("Missing snapshot(s)")
                old_rank = old_tier = old_lp = "N/A"
                new_rank = new_tier = new_lp = "N/A"

        # 🔹 Formatting
        if isinstance(tft_diff, int) and tft_diff < 0:
            lp_diff_emoji = "📉"
            tft_diff_str = str(tft_diff)
        else:
            lp_diff_emoji = "📈"
            tft_diff_str = f"+{tft_diff}" if isinstance(tft_diff, int) else "N/A"

        url = await helpers.get_pfp(user_row['region'], user_row['league_puuid'], self.lol_token)

        total_placement = sum(placements)
        scores = " ".join(dicts.number_to_num_icon[p] for p in placements)

        avg_placement = round(total_placement / len(placements), 1) if placements else "N/A"

        text = (
            f"{dicts.tier_to_rank_icon.get(old_rank, '')} {helpers.rank_name(old_rank, old_tier)} {old_lp} LP -> "
            f"{dicts.tier_to_rank_icon.get(new_rank, '')} {helpers.rank_name(new_rank, new_tier)} {new_lp} LP\n"
            f"{lp_diff_emoji} **LP Difference:** {tft_diff_str}\n"
            f"📊 **Games Played:** {len(placements)}\n"
            f"⭐ **AVP:** {avg_placement}\n"
            f"🏅 **Scores:** {scores}"
        )

        embed = discord.Embed(
            description=text,
            color=discord.Color.blue()
        )

        embed.set_author(
            name=f"Today: {gameName}#{tagLine}",
            url=f"https://lolchess.gg/profile/{region[:-1]}/{gameName.replace(' ', '%20')}-{tagLine}/",
            icon_url="https://cdn-b.saashub.com/images/app/service_logos/184/6odf4nod5gmf/large.png?1627090832"
        )

        embed.set_thumbnail(url=url)
        embed.set_footer(text="Last five matches below" if rows else "No games played today")

        await ctx.send(embed=embed)

        if not rows:
            return

        # 🔹 Boards for the last 5 games today (match ids from the database, boards from Riot)
        mappings = {
            "item_mapping": self.item_mapping,
            "companion_mapping": self.companion_mapping,
            "champ_mapping": self.champ_mapping,
            "trait_icon_mapping": self.trait_icon_mapping,
        }
        recent_rows = rows[:5]
        sem = asyncio.Semaphore(2)

        placement_colors = ['#F0B52B', "#B8B5B5", '#A45F00', '#595988', "#748283", '#748283', '#748283', '#748283']

        async def render(row):
            # Thin one-row strip per game (the "All Boards" layout), with placement and LP change
            # where the name would be. LP is left off when it can't be known reliably.
            delta = await helpers.get_match_lp_delta(self.pool, "TFT", puuid, row['match_id'])
            async with sem:
                if row['board']:
                    # Stored board: no Riot match request, rank badge from the stored elo
                    participant = helpers.participant_from_board(row['board'], puuid, row['placement'])
                else:
                    # Games saved before boards were stored: fetch the match from Riot
                    participant = await helpers.fetch_tft_participant(row['match_id'], mass_region, puuid, self.tft_token)
                rank = None
                if row['elo'] is not None:
                    tier, division, _ = helpers.lp_to_div(row['elo'], "TFT", region)
                    rank = (tier, division)
                # Transparent background (no highlight): the embed provides the backdrop
                return await helpers.render_tft_strip(
                    participant, puuid, region, self.tft_token, mappings,
                    rank=rank, show_result=True, lp_delta=delta, highlight=False)

        async with ctx.typing():
            results = await asyncio.gather(*(render(r) for r in recent_rows), return_exceptions=True)

        drawn = []
        for row, res in zip(recent_rows, results):
            if isinstance(res, Exception):
                print(f"Board failed for {row['match_id']}: {res!r}")
                continue
            drawn.append((row, res))

        # Trim the empty margins, cropping every strip to the same box so they show at the same scale
        cropped = helpers.crop_to_shared_content([img for _, img in drawn])

        embeds, files = [], []
        for (row, _), strip in zip(drawn, cropped):
            filename = f"strip_{row['match_id']}.png"
            placement = row['placement']
            color = placement_colors[placement - 1] if 1 <= placement <= 8 else "#748283"
            strip_embed = discord.Embed(color=discord.Color(int(color.strip("#"), 16)))
            strip_embed.set_image(url=f"attachment://{filename}")
            embeds.append(strip_embed)
            files.append(helpers.tft_image_file(strip, filename))

        if embeds:
            await ctx.send(embeds=embeds, files=files)
        else:
            await ctx.send("Couldn't load today's boards. Try again in a moment.")

    # ------------------------------------------------------------------
    # Slash command counterparts
    # ------------------------------------------------------------------
    # Each slash command turns its options into the same arguments (and alias, for modes)
    # the ! command would get, then runs that ! command's code. Both stay in step, and the
    # logic lives in one place.

    async def _run_as_slash(self, interaction: discord.Interaction, command, invoked_with, args=(), **kwargs):
        # Defer first: many commands call Riot before their first message, and Discord
        # requires a response within 3 seconds
        await interaction.response.defer(thinking=True)
        ctx = await commands.Context.from_interaction(interaction)
        ctx.invoked_with = invoked_with  # mode aliases like "rn" / "sumw" are read from this
        ctx.typing = lambda *a, **kw: contextlib.nullcontext()  # already deferred; typing() would defer again

        sent = False
        original_send = ctx.send

        async def tracked_send(*a, **kw):
            nonlocal sent
            sent = True
            return await original_send(*a, **kw)

        ctx.send = tracked_send
        try:
            await command.callback(self, ctx, *args, **kwargs)
        except Exception as e:
            print(f"[SLASH] /{interaction.command.name} failed: {e!r}")
            if not sent:
                await interaction.followup.send("Something went wrong running that command.", ephemeral=True)
            return
        if not sent:
            # Some ! command paths stop without sending anything (e.g. an unknown Riot ID)
            await interaction.followup.send("Couldn't find anything for that. Check the player and try again.",
                                            ephemeral=True)

    @staticmethod
    def _lookup_args(game=None, user=None, riot_id=None):
        """Build the ! command arguments (parse_args format) from slash options.
        Returns (args, error)."""
        args = [str(game)] if game else []
        if riot_id:
            if "#" not in riot_id:
                return None, "Riot ID should look like `Name#TAG`."
            name, tag = riot_id.rsplit("#", 1)
            if not name.strip() or not tag.strip():
                return None, "Riot ID should look like `Name#TAG`."
            args += [name.strip(), tag.strip()]
        elif user:
            args.append(f"<@{user.id}>")
        return tuple(args), None

    async def _lookup_slash(self, interaction, command, invoked_with, game=None, user=None, riot_id=None):
        args, error = self._lookup_args(game, user, riot_id)
        if error:
            return await interaction.response.send_message(error, ephemeral=True)
        await self._run_as_slash(interaction, command, invoked_with, args)

    _WHO = {
        "user": "A linked Discord user (leave empty for yourself)",
        "riot_id": "A Riot ID like Name#TAG, for players who aren't linked",
    }

    @discord.app_commands.command(name="ping", description="Check the bot is online")
    async def slash_ping(self, interaction: discord.Interaction):
        await self._run_as_slash(interaction, self.ping, "ping")

    @discord.app_commands.command(name="stats", description="TFT ranked stats")
    @discord.app_commands.describe(**_WHO)
    async def slash_stats(self, interaction: discord.Interaction, user: discord.User = None, riot_id: str = None):
        await self._lookup_slash(interaction, self.stats, "stats", user=user, riot_id=riot_id)

    @discord.app_commands.command(name="leaguestats", description="League ranked solo/duo stats and top champions")
    @discord.app_commands.describe(**_WHO)
    async def slash_leaguestats(self, interaction: discord.Interaction, user: discord.User = None, riot_id: str = None):
        await self._lookup_slash(interaction, self.leagueStats, "ls", user=user, riot_id=riot_id)

    @discord.app_commands.command(name="recent", description="TFT match details for a recent game")
    @discord.app_commands.describe(mode="Game mode (default ranked)", game="1 = most recent game (up to 20)", **_WHO)
    @discord.app_commands.choices(mode=[
        discord.app_commands.Choice(name="Ranked", value="r"),
        discord.app_commands.Choice(name="Normal", value="rn"),
        discord.app_commands.Choice(name="Hyper Roll", value="rh"),
        discord.app_commands.Choice(name="Double Up", value="rd"),
        discord.app_commands.Choice(name="Game modes", value="rg"),
    ])
    async def slash_recent(self, interaction: discord.Interaction,
                           mode: discord.app_commands.Choice[str] = None,
                           game: discord.app_commands.Range[int, 1, 20] = None,
                           user: discord.User = None, riot_id: str = None):
        await self._lookup_slash(interaction, self.recent, mode.value if mode else "r", game, user, riot_id)

    @discord.app_commands.command(name="recentleague", description="League match details for a recent game")
    @discord.app_commands.describe(mode="Queue (default ranked solo/duo)", game="1 = most recent game", **_WHO)
    @discord.app_commands.choices(mode=[
        discord.app_commands.Choice(name="Ranked Solo/Duo", value="lr"),
        discord.app_commands.Choice(name="Ranked Flex", value="lrf"),
        discord.app_commands.Choice(name="Ranked 5s", value="lr5"),
        discord.app_commands.Choice(name="Draft Pick", value="lrn"),
        discord.app_commands.Choice(name="Swiftplay", value="lrq"),
        discord.app_commands.Choice(name="ARAM", value="lra"),
        discord.app_commands.Choice(name="Clash", value="lrc"),
        discord.app_commands.Choice(name="ARAM Clash", value="lrac"),
    ])
    async def slash_recentleague(self, interaction: discord.Interaction,
                                 mode: discord.app_commands.Choice[str] = None,
                                 game: discord.app_commands.Range[int, 1, 100] = None,
                                 user: discord.User = None, riot_id: str = None):
        await self._lookup_slash(interaction, self.recent_league, mode.value if mode else "lr", game, user, riot_id)

    @discord.app_commands.command(name="history", description="TFT placements from recent games")
    @discord.app_commands.describe(mode="Game mode (default ranked)", games="How many games (default 20)", **_WHO)
    @discord.app_commands.choices(mode=[
        discord.app_commands.Choice(name="Ranked", value="h"),
        discord.app_commands.Choice(name="Normal", value="hn"),
        discord.app_commands.Choice(name="Hyper Roll", value="hh"),
        discord.app_commands.Choice(name="Double Up", value="hd"),
        discord.app_commands.Choice(name="Game modes", value="hg"),
    ])
    async def slash_history(self, interaction: discord.Interaction,
                            mode: discord.app_commands.Choice[str] = None,
                            games: discord.app_commands.Range[int, 1, 20] = None,
                            user: discord.User = None, riot_id: str = None):
        await self._lookup_slash(interaction, self.history, mode.value if mode else "h", games, user, riot_id)

    @discord.app_commands.command(name="today", description="Today's TFT ranked games, LP change and boards (linked players)")
    @discord.app_commands.describe(user=_WHO["user"])
    async def slash_today(self, interaction: discord.Interaction, user: discord.User = None):
        await self._lookup_slash(interaction, self.today, "t", user=user)

    @discord.app_commands.command(name="todayleague", description="Today's League solo/duo games and LP change (linked players)")
    @discord.app_commands.describe(user=_WHO["user"])
    async def slash_todayleague(self, interaction: discord.Interaction, user: discord.User = None):
        await self._lookup_slash(interaction, self.today_league, "lt", user=user)

    _PERIOD = [
        discord.app_commands.Choice(name="Today", value="day"),
        discord.app_commands.Choice(name="Past week", value="week"),
    ]

    @discord.app_commands.command(name="summary", description="Server TFT summary for today or the past week")
    @discord.app_commands.describe(period="Today (default) or the past week")
    @discord.app_commands.choices(period=_PERIOD)
    @discord.app_commands.guild_only()
    async def slash_summary(self, interaction: discord.Interaction, period: discord.app_commands.Choice[str] = None):
        weekly = period is not None and period.value == "week"
        await self._run_as_slash(interaction, self.summary, "sumw" if weekly else "sum")

    @discord.app_commands.command(name="leaguesummary", description="Server League solo/duo summary for today or the past week")
    @discord.app_commands.describe(period="Today (default) or the past week")
    @discord.app_commands.choices(period=_PERIOD)
    @discord.app_commands.guild_only()
    async def slash_leaguesummary(self, interaction: discord.Interaction, period: discord.app_commands.Choice[str] = None):
        weekly = period is not None and period.value == "week"
        await self._run_as_slash(interaction, self.league_summary, "lsumw" if weekly else "lsum")

    _SCOPE = [
        discord.app_commands.Choice(name="All linked players", value="all"),
        discord.app_commands.Choice(name="This server", value="server"),
    ]

    @discord.app_commands.command(name="leaderboard", description="TFT leaderboard of linked players")
    @discord.app_commands.describe(scope="All linked players (default) or only this server")
    @discord.app_commands.choices(scope=_SCOPE)
    async def slash_leaderboard(self, interaction: discord.Interaction, scope: discord.app_commands.Choice[str] = None):
        server = scope is not None and scope.value == "server"
        await self._run_as_slash(interaction, self.lb, "server" if server else "lb")

    @discord.app_commands.command(name="leagueleaderboard", description="League leaderboard of linked players")
    @discord.app_commands.describe(scope="All linked players (default) or only this server",
                                   queue="Ranked queue to rank by (default solo/duo)")
    @discord.app_commands.choices(scope=_SCOPE, queue=[
        discord.app_commands.Choice(name="Solo/Duo", value="solo"),
        discord.app_commands.Choice(name="Flex", value="flex"),
        discord.app_commands.Choice(name="Ranked 5s", value="5s"),
    ])
    async def slash_leagueleaderboard(self, interaction: discord.Interaction,
                                      scope: discord.app_commands.Choice[str] = None,
                                      queue: discord.app_commands.Choice[str] = None):
        server = scope is not None and scope.value == "server"
        await self._run_as_slash(interaction, self.leaguelb, "lserver" if server else "llb",
                                 queue=queue.value if queue else "solo")

    @discord.app_commands.command(name="cutoff", description="Challenger and Grandmaster LP cutoffs (TFT and League)")
    async def slash_cutoff(self, interaction: discord.Interaction):
        await self._run_as_slash(interaction, self.cutoff, "cutoff")

    @discord.app_commands.command(name="roll", description="Roll a random number")
    @discord.app_commands.describe(max="Highest number (default 100)")
    async def slash_roll(self, interaction: discord.Interaction, max: discord.app_commands.Range[int, 1] = None):
        await self._run_as_slash(interaction, self.roll, "roll", (str(max),) if max else ())

    @discord.app_commands.command(name="help", description="How to use the bot")
    async def slash_help(self, interaction: discord.Interaction):
        await self._run_as_slash(interaction, self.help, "help")

    @discord.app_commands.command(name="commands", description="Full list of commands")
    async def slash_commands(self, interaction: discord.Interaction):
        await self._run_as_slash(interaction, self.commands, "commands")

    # Short how-to guide; the full command list lives in !commands
    @commands.command(name="help", aliases=["howto", "guide"])
    async def help(self, ctx):
        help_embed = discord.Embed(
            title="How to use the bot",
            description=(
                "Look up TFT and League of Legends ranks, matches and LP. "
                "Commands start with `!`, and `!commands` lists every one. "
                "Each also has a `/` version with menus for its options, e.g. `/recent mode:Double Up`."
            ),
            color=discord.Color.blue()
        )

        help_embed.add_field(name="1. Link your account (recommended)", inline=False, value=(
            "Use `/link name tag region`, e.g. `/link john_doe NA1 na1`.\n"
            "Your ranked games from this season load in the background over a few minutes."
        ))

        help_embed.add_field(name="If you're linked", inline=False, value=(
            "• Commands use your account by default: `!s`, `!r`, `!lr`, `!h`\n"
            "• Look up other linked players with `@user`: `!r @user`\n"
            "• Track your day with `!t` (TFT) and `!lt` (League)\n"
            "• Matches from `!r` and `!lr` show your LP change\n"
            "• You appear on leaderboards (`!lb`, `!llb`) and server summaries (`!sum`, `!lsum`)\n"
            "• Works on any region"
        ))

        help_embed.add_field(name="If you're not linked", inline=False, value=(
            f"• Give a Riot ID each time: `!s name tag`, `!lr name tag` "
            f"(use `_` for spaces in names)\n"
            f"• Lookups use the bot's default region ({self.region.upper()})\n"
            "• No `!t` / `!lt`, LP changes, leaderboards or summaries"
        ))

        help_embed.add_field(name="Picking a match", inline=False, value=(
            "Put a number first to go further back: `!r 3` is your 3rd most recent game.\n"
            "Letters after a command pick the mode: `!rd` double up, `!lra` ARAM. See `!commands`."
        ))

        help_embed.set_footer(text="Daily stats reset at 6am Eastern")
        await ctx.send(embed=help_embed)

    # Command to list all available commands, update as new commands are added
    @commands.command(name="commands", aliases=["command"])
    async def commands(self, ctx):
        commands_embed = discord.Embed(
            title="Commands List",
            description=(
                "**Choosing a player** (`[who]` below)\n"
                "Leave it out for yourself, or use `@user` or `name tag` "
                "(e.g. `!s john_doe NA1`, with `_` in place of spaces).\n"
                "`[n]` picks a match or count and goes first: `!r 3 @user`."
            ),
            color=discord.Color.blue()
        )

        commands_embed.add_field(name="TFT", inline=False, value=(
            "`!r [n] [who]` · Match details for the nth most recent game (default 1, up to 20)\n"
            "> Modes: `!r` ranked · `!rn` normal · `!rh` hyper roll · `!rd` double up · `!rg` game modes\n"
            "`!h [n] [who]` · Placements from the last n games (default 20)\n"
            "> Modes: `!h` ranked · `!hn` normal · `!hh` hyper roll · `!hd` double up · `!hg` game modes\n"
            "`!s [who]` · Ranked stats\n"
            "`!t [@user]` · Today's ranked games and LP change (linked players)\n"
            "`!sum` / `!sumw` · Server summary for today / the past week\n"
            "`!lb` / `!server` · Bot leaderboard, all players / this server\n"
            "`!cutoff` · Challenger and Grandmaster LP cutoffs (TFT and League)"
        ))

        commands_embed.add_field(name="League of Legends", inline=False, value=(
            "`!lr [n] [who]` · Match details for the nth most recent game (default 1)\n"
            "> Modes: `!lr` solo/duo · `!lrf` flex · `!lr5` ranked 5s · `!lrn` draft · "
            "`!lrq` swiftplay · `!lra` ARAM · `!lrc` clash · `!lrac` ARAM clash\n"
            "`!ls [who]` · Ranked solo/duo stats\n"
            "`!lt [@user]` · Today's solo/duo games and LP change (linked players)\n"
            "`!lsum` / `!lsumw` · Server solo/duo summary for today / the past week\n"
            "`!llb [queue]` / `!lserver [queue]` · Bot leaderboard, all players / this server\n"
            "> Queues: `solo` (default) · `flex` · `5s`"
        ))

        commands_embed.add_field(name="General", inline=False, value=(
            "`/link name tag region` · Link your Riot account (needed for `!t`, `!lt` and summaries)\n"
            "`!roll [max]` · Random number from 1 to max (default 100)\n"
            "`!ping` · Check the bot is online\n"
            "`!commands` · Show this list"
        ))

        commands_embed.set_footer(text="Days reset at 6am Eastern")
        await ctx.send(embed=commands_embed)

# Add this class as a cog to main
async def setup(bot):
    await bot.add_cog(BotCommands(bot, bot.tft_token, bot.lol_token, bot.region, 
                                  bot.mass_region, bot.champ_mapping, bot.item_mapping,  bot.trait_icon_mapping, bot.companion_mapping, bot.lol_item_mapping, bot.keystone_mapping, bot.runes_mapping, bot.summs_mapping, bot.pool))