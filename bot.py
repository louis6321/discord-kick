#!/usr/bin/env python3
"""Console-driven Discord role kick bot."""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import discord


TOKEN_ENV = "DISCORD_TOKEN"
GUILD_ENV = "DISCORD_GUILD_ID"
MAX_PREVIEW = 25
ONLY_ROLE_SKIP_REASON = "member has other roles"
NO_ROLE_NO_CUTOFF = ""


def load_env_file(path: Path = Path(".env")) -> None:
    """Load simple KEY=VALUE pairs without adding another dependency."""
    if not path.exists():
        return

    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        if not key or key in os.environ:
            continue

        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {"'", '"'}:
            value = value[1:-1]
        os.environ[key] = value


def is_snowflake(value: str) -> bool:
    return value.isdigit() and 17 <= len(value) <= 22


async def prompt(message: str) -> str:
    return (await asyncio.to_thread(input, message)).strip()


async def prompt_snowflake(message: str) -> int:
    while True:
        value = await prompt(message)
        if is_snowflake(value):
            return int(value)
        print("Please enter a valid Discord ID.")


async def prompt_optional_snowflake(message: str) -> int | None:
    while True:
        value = await prompt(message)
        if not value or value.lower() in {"q", "quit", "exit"}:
            return None
        if is_snowflake(value):
            return int(value)
        print("Please enter a valid Discord ID, or press Enter to quit.")


def member_label(member: discord.Member) -> str:
    username = str(member)
    display_name = member.display_name
    if display_name and display_name != member.name:
        return f"{display_name} / {username} ({member.id})"
    return f"{username} ({member.id})"


def format_joined_at(member: discord.Member) -> str:
    if member.joined_at is None:
        return "unknown join date"

    joined_at = member.joined_at
    if joined_at.tzinfo is None:
        joined_at = joined_at.replace(tzinfo=timezone.utc)

    return joined_at.astimezone(timezone.utc).strftime("%Y-%m-%d")


async def choose_guild(client: discord.Client, guild_id: str | None) -> discord.Guild:
    if guild_id:
        if not is_snowflake(guild_id):
            raise RuntimeError(f"{GUILD_ENV} must be a Discord guild/server ID.")

        guild = client.get_guild(int(guild_id))
        if guild is None:
            raise RuntimeError(
                f"The bot is not currently in guild {guild_id}, or it is not visible."
            )
        return guild

    if len(client.guilds) == 1:
        return client.guilds[0]

    print("The bot is in multiple servers:")
    for guild in sorted(client.guilds, key=lambda item: item.name.lower()):
        print(f"- {guild.name} ({guild.id})")

    guild_id_int = await prompt_snowflake("Server/guild ID: ")
    guild = client.get_guild(guild_id_int)
    if guild is None:
        raise RuntimeError("That guild ID is not one of the servers this bot can see.")
    return guild


async def fetch_members_with_role(
    guild: discord.Guild,
    role: discord.Role,
) -> list[discord.Member]:
    print("Fetching server members. This can take a moment on larger servers...")

    matches: list[discord.Member] = []
    async for member in guild.fetch_members(limit=None):
        if any(member_role.id == role.id for member_role in member.roles):
            matches.append(member)

    return sorted(matches, key=lambda member: (member.display_name.lower(), member.id))


def has_no_roles(member: discord.Member, guild: discord.Guild) -> bool:
    return all(role.id == guild.default_role.id for role in member.roles)


def joined_before_no_role_cutoff(
    member: discord.Member,
    cutoff: datetime | None,
) -> bool:
    if cutoff is None:
        return True
    if member.joined_at is None:
        return False

    joined_at = member.joined_at
    if joined_at.tzinfo is None:
        joined_at = joined_at.replace(tzinfo=timezone.utc)

    return joined_at < cutoff


async def fetch_no_role_members(
    guild: discord.Guild,
    cutoff: datetime | None,
) -> list[discord.Member]:
    print("Fetching server members. This can take a moment on larger servers...")

    matches: list[discord.Member] = []
    async for member in guild.fetch_members(limit=None):
        if has_no_roles(member, guild) and joined_before_no_role_cutoff(member, cutoff):
            matches.append(member)

    return sorted(matches, key=lambda member: (member.display_name.lower(), member.id))


async def get_bot_member(guild: discord.Guild, client: discord.Client) -> discord.Member:
    if client.user is None:
        raise RuntimeError("Discord client is not logged in.")

    bot_member = guild.me
    if bot_member is not None:
        return bot_member

    return await guild.fetch_member(client.user.id)


def member_kick_blocker(
    member: discord.Member,
    bot_member: discord.Member,
    guild: discord.Guild,
) -> str | None:
    if member.id == guild.owner_id:
        return "server owner"
    if member.id == bot_member.id:
        return "this bot account"
    if not bot_member.guild_permissions.kick_members:
        return "bot is missing Kick Members permission"
    if bot_member.top_role <= member.top_role:
        return "bot role is not above member's highest role"
    return None


def split_kickable_members(
    members: list[discord.Member],
    role: discord.Role,
    bot_member: discord.Member,
    guild: discord.Guild,
    only_role: bool,
) -> tuple[list[discord.Member], list[tuple[discord.Member, str]]]:
    kickable: list[discord.Member] = []
    skipped: list[tuple[discord.Member, str]] = []
    ignored_role_ids = {guild.default_role.id, role.id}

    for member in members:
        reason = member_kick_blocker(member, bot_member, guild)

        if reason is None and only_role and any(
            member_role.id not in ignored_role_ids for member_role in member.roles
        ):
            reason = ONLY_ROLE_SKIP_REASON

        if reason is None:
            kickable.append(member)
        else:
            skipped.append((member, reason))

    return kickable, skipped


def split_kickable_no_role_members(
    members: list[discord.Member],
    bot_member: discord.Member,
    guild: discord.Guild,
) -> tuple[list[discord.Member], list[tuple[discord.Member, str]]]:
    kickable: list[discord.Member] = []
    skipped: list[tuple[discord.Member, str]] = []

    for member in members:
        reason = member_kick_blocker(member, bot_member, guild)
        if reason is None:
            kickable.append(member)
        else:
            skipped.append((member, reason))

    return kickable, skipped


def skipped_only_for_extra_roles(skipped: list[tuple[discord.Member, str]]) -> bool:
    return all(reason == ONLY_ROLE_SKIP_REASON for _, reason in skipped)


def role_delete_blocker(role: discord.Role, bot_member: discord.Member) -> str | None:
    if role.is_default():
        return "the @everyone role cannot be deleted"
    if role.managed:
        return "Discord-managed roles cannot be deleted"
    if not bot_member.guild_permissions.manage_roles:
        return "bot is missing Manage Roles permission"
    if bot_member.top_role <= role:
        return "bot role is not above the target role"
    return None


def print_preview(
    role: discord.Role,
    members: list[discord.Member],
    kickable: list[discord.Member],
    skipped: list[tuple[discord.Member, str]],
) -> None:
    print()
    print(f"Role: @{role.name} ({role.id})")
    print(f"Members with role: {len(members)}")
    print(f"Kickable: {len(kickable)}")
    print(f"Skipped: {len(skipped)}")

    if kickable:
        print()
        print("Kick preview:")
        for member in kickable[:MAX_PREVIEW]:
            print(f"- {member_label(member)}")
        if len(kickable) > MAX_PREVIEW:
            print(f"...and {len(kickable) - MAX_PREVIEW} more")

    if skipped:
        print()
        print("Skipped:")
        for member, reason in skipped[:MAX_PREVIEW]:
            print(f"- {member_label(member)}: {reason}")
        if len(skipped) > MAX_PREVIEW:
            print(f"...and {len(skipped) - MAX_PREVIEW} more")


def print_no_role_preview(
    members: list[discord.Member],
    kickable: list[discord.Member],
    skipped: list[tuple[discord.Member, str]],
    cutoff: datetime | None,
) -> None:
    date_scope = (
        f"joined before {cutoff.date().isoformat()}"
        if cutoff is not None
        else "any join date"
    )

    print()
    print(f"No-role sweep: only @everyone, {date_scope}")
    print(f"Matching members: {len(members)}")
    print(f"Kickable: {len(kickable)}")
    print(f"Skipped: {len(skipped)}")

    if kickable:
        print()
        print("Kick preview:")
        for member in kickable[:MAX_PREVIEW]:
            print(f"- {member_label(member)}: joined {format_joined_at(member)}")
        if len(kickable) > MAX_PREVIEW:
            print(f"...and {len(kickable) - MAX_PREVIEW} more")

    if skipped:
        print()
        print("Skipped:")
        for member, reason in skipped[:MAX_PREVIEW]:
            print(
                f"- {member_label(member)}: {reason}; "
                f"joined {format_joined_at(member)}"
            )
        if len(skipped) > MAX_PREVIEW:
            print(f"...and {len(skipped) - MAX_PREVIEW} more")


def parse_no_role_cutoff(value: str) -> datetime:
    if (
        len(value) != 10
        or value[4] != "-"
        or value[7] != "-"
        or not (value[:4] + value[5:7] + value[8:]).isdigit()
    ):
        raise argparse.ArgumentTypeError("expected date in YYYY-MM-DD format")

    try:
        parsed = datetime.strptime(value, "%Y-%m-%d")
    except ValueError as exc:
        raise argparse.ArgumentTypeError("expected date in YYYY-MM-DD format") from exc

    return parsed.replace(tzinfo=timezone.utc)


async def kick_members(
    members: list[discord.Member],
    reason: str,
    delay: float,
) -> tuple[int, int]:
    kicked = 0
    failed = 0
    total = len(members)

    for index, member in enumerate(members, start=1):
        try:
            await member.kick(reason=reason)
        except discord.Forbidden:
            failed += 1
            print(f"[{index}/{total}] Forbidden: {member_label(member)}")
        except discord.HTTPException as exc:
            failed += 1
            print(f"[{index}/{total}] Failed: {member_label(member)} ({exc})")
        else:
            kicked += 1
            print(f"[{index}/{total}] Kicked: {member_label(member)}")

        if delay > 0 and index < total:
            await asyncio.sleep(delay)

    return kicked, failed


async def delete_role(role: discord.Role) -> bool:
    try:
        await role.delete(reason=f"Console role sweep completed for @{role.name}")
    except discord.Forbidden:
        print("Role deletion failed: Discord denied the Manage Roles action.")
    except discord.HTTPException as exc:
        print(f"Role deletion failed: {exc}")
    else:
        print(f"Deleted role @{role.name} ({role.id}).")
        return True

    return False


async def run_no_role_sweep(
    guild: discord.Guild,
    bot_member: discord.Member,
    args: argparse.Namespace,
) -> None:
    cutoff = args.norole_cutoff
    members = await fetch_no_role_members(guild, cutoff)
    kickable, skipped = split_kickable_no_role_members(members, bot_member, guild)
    print_no_role_preview(members, kickable, skipped, cutoff)

    if not members:
        print("No matching no-role members found. Nothing to do.")
        return

    if args.dry_run:
        print("Dry run complete. No members were kicked.")
        return

    if kickable:
        if cutoff is None:
            reason = "Console no-role sweep"
        else:
            cutoff_text = cutoff.date().isoformat()
            reason = f"Console no-role sweep for members joined before {cutoff_text}"
        kicked, failed = await kick_members(kickable, reason, args.delay)
    else:
        print("No kickable members found.")
        kicked = 0
        failed = 0

    print()
    print(f"Done. Kicked {kicked}; failed {failed}; skipped {len(skipped)}.")


async def run_role_sweep(
    guild: discord.Guild,
    bot_member: discord.Member,
    role_id: int,
    args: argparse.Namespace,
) -> None:
    role = guild.get_role(role_id)
    if role is None:
        print("That role was not found in the selected server.")
        return

    members = await fetch_members_with_role(guild, role)
    kickable, skipped = split_kickable_members(
        members,
        role,
        bot_member,
        guild,
        args.onlyrole,
    )
    print_preview(role, members, kickable, skipped)

    if not members:
        print("No members found with that role. Nothing to do.")
        return

    if args.dry_run:
        delete_blocker = role_delete_blocker(role, bot_member)
        if skipped and not skipped_only_for_extra_roles(skipped):
            print("Dry run: role would not be deleted because some members would be skipped.")
        elif delete_blocker:
            print(f"Dry run: role would not be deleted: {delete_blocker}.")
        else:
            print("Dry run: role would be deleted after the kick sweep succeeds.")
        print("Dry run complete. No members were kicked.")
        return

    if kickable:
        reason = f"Console role sweep for @{role.name} ({role.id})"
        kicked, failed = await kick_members(kickable, reason, args.delay)
    else:
        print("No kickable members found.")
        kicked = 0
        failed = 0

    deleted = False

    if failed:
        print("Role not deleted because one or more kicks failed.")
    elif skipped and not skipped_only_for_extra_roles(skipped):
        print("Role not deleted because one or more members were skipped.")
    else:
        delete_blocker = role_delete_blocker(role, bot_member)
        if delete_blocker:
            print(f"Role not deleted: {delete_blocker}.")
        else:
            deleted = await delete_role(role)

    print()
    print(
        f"Done. Kicked {kicked}; failed {failed}; "
        f"skipped {len(skipped)}; role deleted: {'yes' if deleted else 'no'}."
    )


async def run_role_kick_flow(client: discord.Client, args: argparse.Namespace) -> None:
    if client.user is None:
        raise RuntimeError("Discord client is not logged in.")

    print(f"Logged in as {client.user} ({client.user.id})")

    guild = await choose_guild(client, args.guild_id)
    print(f"Selected server: {guild.name} ({guild.id})")

    bot_member = await get_bot_member(guild, client)
    if not bot_member.guild_permissions.kick_members:
        raise RuntimeError(
            "The bot is missing the Kick Members permission in this server."
        )

    if args.norole is not None:
        await run_no_role_sweep(guild, bot_member, args)
        return

    next_role_id: int | None = None
    if args.role_id:
        if not is_snowflake(args.role_id):
            raise RuntimeError("--id must be a valid Discord role ID.")
        next_role_id = int(args.role_id)

    while True:
        if next_role_id is None:
            next_role_id = await prompt_optional_snowflake(
                "Role ID to kick, or press Enter to quit: "
            )
            if next_role_id is None:
                print("No role ID entered. Exiting.")
                return

        await run_role_sweep(guild, bot_member, next_role_id, args)
        next_role_id = None
        print()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Kick every kickable member in a Discord server with a given role, "
            "or kick no-role members."
        )
    )
    parser.add_argument(
        "--guild-id",
        default=os.getenv(GUILD_ENV),
        help=f"Discord server ID. Defaults to {GUILD_ENV} or prompts if needed.",
    )
    parser.add_argument(
        "--id",
        dest="role_id",
        help="Discord role ID to kick and delete first. Prompts when omitted.",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.75,
        help="Seconds to wait between kicks. Default: 0.75",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Preview matching members without kicking anyone or deleting a role.",
    )
    parser.add_argument(
        "--onlyrole",
        action="store_true",
        help=(
            "Only kick members whose only non-@everyone role is the target role. "
            "Members skipped for extra roles do not block deleting the target role."
        ),
    )
    parser.add_argument(
        "--norole",
        nargs="?",
        const=NO_ROLE_NO_CUTOFF,
        metavar="YYYY-MM-DD",
        help=(
            "Kick members whose only role is @everyone. Optionally provide a "
            "YYYY-MM-DD cutoff to only include members who joined before that date."
        ),
    )

    args = parser.parse_args()
    args.norole_cutoff = None
    if args.delay < 0:
        parser.error("--delay must be zero or greater")
    if args.norole is not None and args.norole != NO_ROLE_NO_CUTOFF:
        try:
            args.norole_cutoff = parse_no_role_cutoff(args.norole)
        except argparse.ArgumentTypeError as exc:
            parser.error(f"--norole {exc}")
    if args.norole is not None and args.role_id:
        parser.error("--norole cannot be combined with --id")
    if args.norole is not None and args.onlyrole:
        parser.error("--norole cannot be combined with --onlyrole")
    return args


async def main() -> int:
    load_env_file()
    args = parse_args()
    token = os.getenv(TOKEN_ENV)

    if not token:
        print(f"Set {TOKEN_ENV} in your environment or in a local .env file.")
        return 2

    intents = discord.Intents.default()
    intents.guilds = True
    intents.members = True

    client = discord.Client(intents=intents)
    started = False
    exit_code = 0

    @client.event
    async def on_ready() -> None:
        nonlocal exit_code, started
        if started:
            return
        started = True

        try:
            await run_role_kick_flow(client, args)
        except Exception as exc:
            exit_code = 1
            print(f"Error: {exc}", file=sys.stderr)
        finally:
            await client.close()

    try:
        await client.start(token)
    except discord.LoginFailure:
        print("Discord rejected the token. Check DISCORD_TOKEN.", file=sys.stderr)
        return 2
    except discord.PrivilegedIntentsRequired:
        print(
            "Discord requires Server Members Intent for this bot. "
            "Enable it in the Discord Developer Portal.",
            file=sys.stderr,
        )
        return 2
    except KeyboardInterrupt:
        await client.close()
        return 130

    return exit_code


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
