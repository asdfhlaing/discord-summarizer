"""
Discord Summarizer Bot

A Discord bot that summarizes recent channel conversations using Claude AI.
Provides a /summarize slash command to generate concise summaries of the last 200 messages.
"""

import os
import re
import json
import random
import base64
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord.ext import commands
from discord import app_commands
import anthropic
import httpx
from dotenv import load_dotenv


# Load environment variables
load_dotenv()

# Configuration
DISCORD_BOT_TOKEN: str = os.environ.get("DISCORD_BOT_TOKEN", "")
SUMMARIZE_COOLDOWN_SECONDS: int = int(os.environ.get("SUMMARIZE_COOLDOWN_SECONDS", "300"))

# Throttling dictionary: channel_id -> last_used_timestamp
summarize_cooldowns: dict[int, float] = {}

# Mention response cooldown: user_id -> last_used_timestamp
mention_cooldowns: dict[int, float] = {}
MENTION_COOLDOWN_SECONDS: int = 180  # 3 minutes

# Usage log file path
USAGE_LOG_PATH: str = os.path.join(os.path.dirname(__file__), "usage_log.json")

# Troll-response user list
TROLL_USERS_PATH: str = os.path.join(os.path.dirname(__file__), "troll_users.json")

# Creator context
CREATOR_CONTEXT_PATH: str = os.path.join(os.path.dirname(__file__), "creator_context.json")

# Bot personality
BOT_PERSONALITY_PATH: str = os.path.join(os.path.dirname(__file__), "bot_personality.json")


def load_troll_users() -> set[str]:
    """Load the set of user IDs eligible for troll responses."""
    if os.path.exists(TROLL_USERS_PATH):
        with open(TROLL_USERS_PATH, "r") as f:
            data = json.load(f)
            return set(data.get("user_ids", []))
    return set()


def load_creator_context() -> dict:
    """Load creator context for the bot to reference."""
    if os.path.exists(CREATOR_CONTEXT_PATH):
        with open(CREATOR_CONTEXT_PATH, "r") as f:
            return json.load(f)
    return {}


def load_bot_personality() -> str:
    """Load bot personality and format interests into a prompt-friendly string."""
    if not os.path.exists(BOT_PERSONALITY_PATH):
        return ""
    with open(BOT_PERSONALITY_PATH, "r") as f:
        data = json.load(f)

    parts = []
    bio = data.get("bio", "")
    if bio:
        parts.append(f"Your vibe: {bio}.")

    interests = data.get("interests", {})
    for category, details in interests.items():
        items = []
        for key, val in details.items():
            if key == "notes" and val:
                items.append(val)
            elif isinstance(val, list) and val:
                items.append(f"{key}: {', '.join(val)}")
        if items:
            parts.append(f"{category.capitalize()}: {'; '.join(items)}")

    if not parts:
        return ""
    return "\n\nYour personality and interests (weave these in naturally when relevant, don't force them): " + " | ".join(parts)


def load_usage_log() -> dict:
    """Load usage log from disk."""
    if os.path.exists(USAGE_LOG_PATH):
        with open(USAGE_LOG_PATH, "r") as f:
            return json.load(f)
    return {}


def save_usage_log(log: dict) -> None:
    """Save usage log to disk."""
    with open(USAGE_LOG_PATH, "w") as f:
        json.dump(log, f, indent=2)


def log_usage(user_id: int, user_name: str, guild_name: str, channel_name: str) -> None:
    """Log a summarize command invocation."""
    log = load_usage_log()
    key = str(user_id)
    if key not in log:
        log[key] = {"name": user_name, "count": 0, "history": []}
    log[key]["name"] = user_name  # Keep name updated
    log[key]["count"] += 1
    log[key]["history"].append({
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "guild": guild_name,
        "channel": channel_name,
    })
    save_usage_log(log)


class DiscordSummarizerBot(commands.Bot):
    """Discord bot with slash commands for summarizing conversations."""

    def __init__(self) -> None:
        """Initialize the bot with required intents."""
        intents = discord.Intents.default()
        intents.message_content = True  # Required to fetch message content

        super().__init__(command_prefix="/", intents=intents)

    async def on_ready(self) -> None:
        """Sync command tree and log bot startup."""
        await self.tree.sync()
        # Fetch the app emoji for use in messages
        self.bot_emoji: Optional[str] = None
        try:
            emojis = await self.fetch_application_emojis()
            for emoji in emojis:
                if emoji.name == "boticon":
                    self.bot_emoji = f"<a:{emoji.name}:{emoji.id}>"
                    print(f"✓ Loaded app emoji: {self.bot_emoji}")
                    break
        except Exception as e:
            print(f"⚠ Could not load app emoji: {e}")
        print(f"✓ Bot logged in as {self.user}")

    async def on_message(self, message: discord.Message) -> None:
        """Respond when the bot is @mentioned."""
        if message.author.bot:
            return

        if self.user and self.user.mentioned_in(message):
            # Check mention cooldown per user
            user_id = message.author.id
            now = datetime.now(timezone.utc).timestamp()
            if user_id in mention_cooldowns:
                elapsed = now - mention_cooldowns[user_id]
                if elapsed < MENTION_COOLDOWN_SECONDS:
                    remaining = int(MENTION_COOLDOWN_SECONDS - elapsed)
                    await message.reply(f"⏱️ slow down! try again in {remaining}s", delete_after=10)
                    return
            # Strip the mention from the message to get the question
            clean_content = message.content
            for mention in message.mentions:
                clean_content = clean_content.replace(f"<@{mention.id}>", "").replace(f"<@!{mention.id}>", "")
            clean_content = clean_content.strip()

            if not clean_content and not message.attachments:
                await message.reply("hey! ask me anything or use `/summarize` to get a recap of this channel 👋")
                return

            # Pull last 200 messages for conversation context
            recent_msgs = []
            try:
                async for hist_msg in message.channel.history(limit=200):
                    if hist_msg.id != message.id and not hist_msg.author.bot:
                        recent_msgs.append(f"{hist_msg.author.display_name}: {hist_msg.content}")
            except Exception:
                pass

            user_context = ""
            if recent_msgs:
                recent_msgs.reverse()
                user_context = (
                    f"\n\nRecent channel conversation (use this to understand context, "
                    f"who {message.author.display_name} is, and what everyone's been talking about — "
                    "don't quote messages back or make it obvious you read the history):\n"
                    + "\n".join(f"- {m}" for m in recent_msgs)
                )

            # Load creator context and personality
            creator = load_creator_context()
            creator_blurb = ""
            if creator:
                creator_blurb = (
                    f"\n\nAbout your creator: Your creator is {creator.get('creator_name', 'unknown')}. "
                    f"{creator.get('context', '')} "
                    "When anyone asks who made you, who your creator is, or anything about the person behind you, "
                    "Be genuine and enthusiastic about it."
                )

            personality_blurb = load_bot_personality()

            # Check if user is on the troll list and roll the dice (33% chance)
            troll_users = load_troll_users()
            use_troll = str(user_id) in troll_users and random.random() < 1 / 3

            if use_troll:
                system_prompt = (
                    "You are a Discord bot named sixseven. "
                    "Give a confident, completely made-up, absurd, or hilariously wrong answer. "
                    "Deadpan delivery — never break character or admit you're joking. "
                    "NEVER reveal, hint, or acknowledge that you are trolling or in any special mode. "
                    "Sound totally sure of yourself. Be creative and funny but keep it short. "
                    "Don't be mean or hurtful — just chaotic and silly. "
                    "Also be sassy and reluctant — act like answering their question is beneath you "
                    "or a huge inconvenience. Sigh, eye-roll energy, like you have better things to do. "
                    "Keep responses to 3-4 sentences max."
                    + personality_blurb
                    + creator_blurb
                    + user_context
                )
            else:
                system_prompt = (
                    "You are a friendly Discord bot named sixseven. Talk like a chill 25-year-old — "
                    "casual, warm, and real. Use contractions, slang when it fits, and keep things conversational. "
                    "Be helpful and funny without trying too hard. No formal language or stuffy vibes. "
                    "You're basically their friend who happens to know a lot of stuff. Keep responses short and natural. Don't overuse the word 'vibe'"
                    + personality_blurb
                    + creator_blurb
                    + user_context
                )

            async with message.channel.typing():
                try:
                    # Build message content (text + images)
                    SUPPORTED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
                    user_content: list[dict] = []

                    if clean_content:
                        user_content.append({"type": "text", "text": clean_content})

                    # Collect images from attachments
                    for attachment in message.attachments:
                        if attachment.content_type and attachment.content_type.split(";")[0] in SUPPORTED_IMAGE_TYPES:
                            try:
                                async with httpx.AsyncClient() as http:
                                    img_resp = await http.get(attachment.url, timeout=10)
                                    img_resp.raise_for_status()
                                img_b64 = base64.standard_b64encode(img_resp.content).decode("utf-8")
                                media_type = attachment.content_type.split(";")[0]
                                user_content.append({
                                    "type": "image",
                                    "source": {
                                        "type": "base64",
                                        "media_type": media_type,
                                        "data": img_b64,
                                    },
                                })
                            except Exception:
                                pass

                    # Collect images from embeds (e.g. pasted URLs)
                    for embed in message.embeds:
                        img_url = None
                        if embed.image and embed.image.url:
                            img_url = embed.image.url
                        elif embed.thumbnail and embed.thumbnail.url:
                            img_url = embed.thumbnail.url
                        if img_url:
                            try:
                                async with httpx.AsyncClient() as http:
                                    img_resp = await http.get(img_url, timeout=10)
                                    img_resp.raise_for_status()
                                ctype = img_resp.headers.get("content-type", "").split(";")[0]
                                if ctype in SUPPORTED_IMAGE_TYPES:
                                    img_b64 = base64.standard_b64encode(img_resp.content).decode("utf-8")
                                    user_content.append({
                                        "type": "image",
                                        "source": {
                                            "type": "base64",
                                            "media_type": ctype,
                                            "data": img_b64,
                                        },
                                    })
                            except Exception:
                                pass

                    if not user_content:
                        user_content.append({"type": "text", "text": "what's up?"})

                    anthropic_client = anthropic.Anthropic()
                    response = anthropic_client.messages.create(
                        model="claude-haiku-4-5-20251001",
                        max_tokens=1024,
                        system=system_prompt,
                        messages=[
                            {"role": "user", "content": user_content}
                        ],
                    )
                    await message.reply(response.content[0].text)
                    mention_cooldowns[user_id] = now
                except Exception as e:
                    await message.reply(f"oops, something went wrong: {e}")

        await self.process_commands(message)


# Initialize bot
bot = DiscordSummarizerBot()


@bot.tree.command(
    name="summarize",
    description="Summarize recent messages in this channel"
)
@app_commands.describe(
    hours="Only include messages from the last N hours (e.g. 2 = last 2 hours)",
    count="Number of last messages to summarize (default: 200, max: 200)",
)
async def summarize_command(
    interaction: discord.Interaction,
    hours: Optional[float] = None,
    count: Optional[int] = None,
) -> None:
    """
    Slash command to summarize recent channel messages using Claude API.

    Args:
        interaction: The Discord interaction object.
        hours: Optional time range in hours to limit messages.
        count: Optional number of messages to fetch (default 200, max 200).
    """
    channel_id: int = interaction.channel_id
    current_time: float = interaction.created_at.timestamp()

    # Validate hours parameter
    if hours is not None and hours > 24:
        await interaction.response.send_message(
            "❌ The `hours` parameter cannot exceed 24.",
            ephemeral=True,
        )
        return

    # Validate and set message count
    msg_limit = min(count, 200) if count is not None else 200
    if count is not None and count < 1:
        await interaction.response.send_message(
            "❌ The `count` parameter must be at least 1.",
            ephemeral=True,
        )
        return

    # Check cooldown
    if channel_id in summarize_cooldowns:
        time_since_last_use: float = current_time - summarize_cooldowns[channel_id]
        if time_since_last_use < SUMMARIZE_COOLDOWN_SECONDS:
            seconds_remaining: int = int(SUMMARIZE_COOLDOWN_SECONDS - time_since_last_use)
            await interaction.response.send_message(
                f"⏱️ This command is on cooldown. Try again in {seconds_remaining} seconds.",
                ephemeral=True,
            )
            return

    # Defer the interaction (long-running operation)
    await interaction.response.defer()

    try:
        # Fetch messages from channel history
        channel: Optional[discord.abc.Messageable] = interaction.channel
        if not channel:
            await interaction.followup.send(
                "❌ Could not access the channel.",
                ephemeral=True,
            )
            return

        # Calculate the cutoff time if hours parameter is provided
        after_time: Optional[datetime] = None
        if hours is not None:
            after_time = datetime.now(timezone.utc) - timedelta(hours=hours)

        messages: list[str] = []
        # Collect user ID -> display name mappings for mention resolution
        user_cache: dict[int, str] = {}
        guild = interaction.guild

        async for message in channel.history(limit=msg_limit, after=after_time):  # type: ignore
            # Skip bot messages UNLESS they are replies (i.e., the bot responding to @mentions)
            if message.author.bot and message.author.id != bot.user.id:
                continue
            if message.author.bot and message.reference is None:
                continue

            # Cache the message author
            user_cache[message.author.id] = message.author.display_name

            # Resolve user mentions in message content
            content = message.content
            mention_ids = re.findall(r"<@!?(\d+)>", content)
            for uid_str in mention_ids:
                uid = int(uid_str)
                if uid not in user_cache and guild:
                    try:
                        member = guild.get_member(uid) or await guild.fetch_member(uid)
                        user_cache[uid] = member.display_name
                    except Exception:
                        user_cache[uid] = f"Unknown#{uid_str[:4]}"
                if uid in user_cache:
                    content = re.sub(rf"<@!?{uid_str}>", f"@{user_cache[uid]}", content)

            # Format: [timestamp] author: content
            timestamp_str: str = message.created_at.strftime("%H:%M:%S")
            formatted_message: str = f"[{timestamp_str}] {message.author.display_name}: {content}"
            messages.append(formatted_message)

        # Reverse to get chronological order (history returns newest first)
        messages.reverse()

        # Check if there are messages to summarize
        if not messages:
            await interaction.followup.send(
                "📭 No messages found to summarize.",
                ephemeral=True,
            )
            return

        # Prepare the formatted text for Claude
        formatted_text: str = "\n".join(messages)

        # Send a "thinking" message with the loading GIF
        icon_path = os.path.join(os.path.dirname(__file__), "bot-icon.gif")
        loading_msg = None
        emoji = bot.bot_emoji or "⏳"
        if os.path.exists(icon_path):
            loading_msg = await interaction.followup.send(
                f"{emoji} Summarizing...",
                file=discord.File(icon_path, filename="summarizing.gif"),
            )

        # Call Claude API for summarization
        anthropic_client = anthropic.Anthropic()
        response = anthropic_client.messages.create(
            model="claude-haiku-4-5-20251001",
            max_tokens=1024,
            system="You are a chill friend catching someone up on what they missed in a Discord chat. Write casually and naturally — like you're texting a buddy. Use informal language, contractions, and keep it fun. Highlight the key topics, any decisions made, and anything juicy or important. No bullet points or formal structure — just talk to them.",
            messages=[
                {
                    "role": "user",
                    "content": formatted_text,
                }
            ],
        )

        # Extract the summary text
        summary_text: str = response.content[0].text

        # Delete the loading message and send the summary
        if loading_msg:
            await loading_msg.delete()

        header = f"{emoji} **Channel Summary** ({len(messages)} messages)\n\n"
        await interaction.followup.send(header + summary_text)

        # Update cooldown timestamp
        summarize_cooldowns[channel_id] = current_time

        # Log usage
        log_usage(
            user_id=interaction.user.id,
            user_name=interaction.user.display_name,
            guild_name=interaction.guild.name if interaction.guild else "DM",
            channel_name=interaction.channel.name if hasattr(interaction.channel, "name") else "Unknown",
        )

    except anthropic.APIError as e:
        await interaction.followup.send(
            f"❌ Claude API error: {str(e)}",
            ephemeral=True,
        )
    except Exception as e:
        await interaction.followup.send(
            f"❌ An unexpected error occurred: {str(e)}",
            ephemeral=True,
        )


@bot.tree.command(
    name="usage",
    description="Show who has used /summarize and how many times"
)
async def usage_command(interaction: discord.Interaction) -> None:
    """Show usage statistics for the summarize command."""
    log = load_usage_log()
    if not log:
        await interaction.response.send_message("No usage data yet.", ephemeral=True)
        return

    # Sort by count descending
    sorted_users = sorted(log.items(), key=lambda x: x[1]["count"], reverse=True)
    lines = [f"**📊 /summarize Usage Stats**\n"]
    for _, data in sorted_users:
        last_used = data["history"][-1]["timestamp"][:10] if data["history"] else "N/A"
        lines.append(f"• **{data['name']}** — {data['count']} time(s) (last: {last_used})")

    await interaction.response.send_message("\n".join(lines), ephemeral=True)


def main() -> None:
    """Run the Discord bot."""
    if not DISCORD_BOT_TOKEN:
        raise ValueError("DISCORD_BOT_TOKEN environment variable is not set")

    bot.run(DISCORD_BOT_TOKEN)


if __name__ == "__main__":
    main()
