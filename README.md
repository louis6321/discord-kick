# Discord Role Kick Bot

A small console bot for kicking every kickable member in a Discord server who has a specific role.

## Discord Setup

1. Create a bot in the Discord Developer Portal.
2. Enable the privileged **Server Members Intent** for the bot.
3. Invite the bot to your server with the **Kick Members** and **Manage Roles** permissions.
4. In your server role list, move the bot's role above the role members you want it to kick and above the role it should delete.

The bot cannot kick the server owner, itself, or anyone whose highest role is equal to or above the bot's highest role.
The bot deletes the target role after the kick sweep only if every member with that role was kicked successfully.

## Ubuntu 24.04 LTS

```bash
sudo apt update
sudo apt install -y python3 python3-venv

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
nano .env

python3 bot.py
```

If the bot is in more than one server, either set `DISCORD_GUILD_ID` in `.env` or enter the server ID when prompted.

## Usage

Run the bot:

```bash
source .venv/bin/activate
python3 bot.py
```

Then paste the role ID when prompted. The bot prints a preview, shows members it must skip, immediately kicks the kickable members, and deletes the role if the full sweep succeeds.
After each sweep, it prompts for another role ID. Press Enter, or type `q`, `quit`, or `exit`, to stop the bot.

Run with the role ID already provided:

```bash
python3 bot.py --id 123456789012345678
```

When `--id` is used, that role is processed first, then the bot prompts for the next role ID.

Preview without kicking or deleting the role:

```bash
python3 bot.py --dry-run --id 123456789012345678
```

Use a slower kick pace if needed:

```bash
python3 bot.py --delay 2
```

Only kick members whose only non-`@everyone` role is the target role:

```bash
python3 bot.py --onlyrole --id 123456789012345678
```

With `--onlyrole`, members who also have other roles are skipped. If those extra roles are the only reason anyone was skipped, the bot can still delete the target role after the sweep. This applies to the initial `--id` role and every follow-up role ID entered during the same run.

Kick members with no roles:

```bash
python3 bot.py --dry-run --norole
python3 bot.py --norole
```

`--norole` matches members whose only role is `@everyone`. It does not prompt for a role ID and does not ask for confirmation, so use `--dry-run` first.

Limit the no-role sweep to members who joined before a date:

```bash
python3 bot.py --dry-run --norole 2026-01-01
python3 bot.py --norole 2026-01-01
```
