# Discord Channel Summarizer Bot

A Discord bot that uses Claude to summarize the last 200 messages in a channel.

## Setup

### Prerequisites
- Python 3.10 or higher

### Installation Steps

1. **Install Python 3.10+**  
   Download from [python.org](https://www.python.org/downloads/)

2. **Install dependencies**
   ```bash
   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   ```bash
   cp .env.example .env
   ```
   Then open `.env` and fill in your tokens:
   - `DISCORD_BOT_TOKEN`: Your Discord bot token
   - `ANTHROPIC_API_KEY`: Your Anthropic API key

4. **Create a Discord application**
   - Go to https://discord.com/developers/applications
   - Click "New Application"
   - Navigate to the "Bot" tab and click "Add Bot"
   - Under the TOKEN section, click "Copy" to copy your bot token
   - Paste it into your `.env` file as `DISCORD_BOT_TOKEN`

5. **Enable Message Content Intent**
   - In your application's "Bot" settings (https://discord.com/developers/applications)
   - Scroll to "INTENTS" section
   - Enable the "Message Content Intent" toggle

6. **Invite the bot to your server**
   - Go to OAuth2 → URL Generator
   - Select scopes: `applications.commands` and `bot`
   - Select permissions: `Read Message History` and `Send Messages`
   - Copy the generated URL and open it in your browser to invite the bot

## Usage

Run the bot with:
```bash
python bot.py
```

Once running, use the `/summarize` command in any Discord channel to summarize the last 200 messages.

## Configuration

| Environment Variable | Description | Default |
|---|---|---|
| `DISCORD_BOT_TOKEN` | Discord bot authentication token (required) | N/A |
| `ANTHROPIC_API_KEY` | Anthropic API key for Claude access (required) | N/A |
| `SUMMARIZE_COOLDOWN_SECONDS` | Cooldown between summarizations per channel (in seconds) | 300 |

## Throttling

To prevent abuse and rate limiting, a per-channel cooldown is enforced. By default, each channel can request a summarization once every 300 seconds (5 minutes). Adjust the `SUMMARIZE_COOLDOWN_SECONDS` environment variable to change this behavior.
