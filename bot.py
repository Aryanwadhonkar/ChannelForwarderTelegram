#!/usr/bin/env python3
"""
Backs up messages from a Telegram channel into one or more other chats,
and keeps mirroring new messages as they come in.

Setup is interactive on first run - no config file to hand-edit, no
constants to fill in at the top of the script. Everything (API
credentials, source channel, destinations) gets asked for once and
saved to config.json next to this file.

Tested on Linux and Termux (Android). Should work anywhere Pyrogram
runs, since there's nothing platform-specific here.

Install:
    pip install pyrogram tgcrypto

Run:
    python tgsync.py

If a private channel has no invite link or username (old channel you
joined ages ago, nothing to paste in), there's an option in the menu
that resolves it by having you forward one message from it into your
own Saved Messages - Telegram hands back the chat info from that,
even without a link.
"""

import asyncio
import json
import logging
import os
import sys

try:
    from pyrogram import Client, filters, errors, idle
except ImportError:
    print("Missing dependency. Run: pip install pyrogram tgcrypto")
    sys.exit(1)

# Pyrogram logs its own internal chatter (like the "Waiting for X seconds
# before continuing" throttle notices) at INFO level. Not errors, just
# noisy for production - bump it to WARNING so only real problems from
# Pyrogram itself show up. Our own progress messages are plain print()
# calls and aren't affected by this.
logging.getLogger("pyrogram").setLevel(logging.WARNING)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(BASE_DIR, "config.json")
STATUS_FILE = os.path.join(BASE_DIR, "backup_status.txt")
SESSION_NAME = "tgsync_session"
BATCH_SIZE = 200


def load_config():
    if not os.path.exists(CONFIG_FILE):
        return {}
    try:
        with open(CONFIG_FILE, "r") as f:
            return json.load(f)
    except Exception:
        print("config.json looks corrupted, starting fresh.")
        return {}


def save_config(cfg):
    with open(CONFIG_FILE, "w") as f:
        json.dump(cfg, f, indent=2)


def ask(text, default=None):
    suffix = f" [{default}]" if default is not None else ""
    val = input(f"{text}{suffix}: ").strip()
    return val if val else default


def ensure_credentials(cfg):
    if cfg.get("api_id") and cfg.get("api_hash"):
        return cfg

    print("Need your Telegram API credentials (get them at https://my.telegram.org).")
    while True:
        raw = ask("API ID")
        if raw and raw.isdigit():
            cfg["api_id"] = int(raw)
            break
        print("That doesn't look like a number, try again.")
    cfg["api_hash"] = ask("API HASH")
    save_config(cfg)
    return cfg


def clean_id(val):
    if isinstance(val, int):
        return val
    if isinstance(val, str):
        val = val.strip()
        if val.lstrip("-").isdigit():
            return int(val)
    return val


async def try_resolve(app, identifier):
    identifier = clean_id(identifier)
    try:
        return await app.get_chat(identifier)
    except Exception:
        return None


async def resolve_via_forward(app):
    print("\nForward any one message from the channel to your Saved Messages,")
    input("then hit Enter here: ")

    try:
        async for msg in app.get_chat_history("me", limit=30):
            origin = getattr(msg, "forward_from_chat", None)
            if origin is not None:
                print(f"Found it: {origin.title} ({origin.id})")
                return origin
    except Exception as e:
        print(f"Couldn't read Saved Messages: {e}")
        return None

    print("No forwarded message with channel info found in your last 30 saved messages.")
    print("If the channel has content protection / 'restrict saving' turned on, forwards")
    print("won't carry origin info and this won't work for that channel.")
    return None


async def resolve_channel(app, label):
    while True:
        print(f"\nSetting {label} channel:")
        print("  1) link or @username")
        print("  2) numeric ID")
        print("  3) no link/username (forward-to-Saved-Messages trick)")
        choice = ask("Pick one", "1")

        chat = None
        if choice == "1":
            val = ask("Paste link or @username")
            if val:
                chat = await try_resolve(app, val)
        elif choice == "2":
            val = ask("Numeric ID")
            if val:
                chat = await try_resolve(app, val)
        elif choice == "3":
            chat = await resolve_via_forward(app)
        else:
            continue

        if chat:
            if ask(f"Use '{chat.title}' ({chat.id}) as {label}? (y/n)", "y").lower().startswith("y"):
                return chat.id
        elif not ask("Didn't resolve. Try again? (y/n)", "y").lower().startswith("y"):
            return None


def get_last_copied_id():
    if not os.path.exists(STATUS_FILE):
        return 0
    try:
        with open(STATUS_FILE) as f:
            return int(f.read().strip())
    except ValueError:
        return 0


def save_last_copied_id(message_id):
    with open(STATUS_FILE, "w") as f:
        f.write(str(message_id))


def fingerprint(msg):
    """
    A rough content signature used to match a copied message in the
    destination back to its original in the source. Not perfect (two
    identical text messages would collide), but good enough to find a
    resume point when local progress tracking has been wiped.
    """
    if msg.photo:
        return ("photo", msg.photo.file_unique_id)
    if msg.video:
        return ("video", msg.video.file_unique_id)
    if msg.document:
        return ("document", msg.document.file_unique_id)
    if msg.audio:
        return ("audio", msg.audio.file_unique_id)
    if msg.text:
        return ("text", msg.text)
    if msg.caption:
        return ("caption", msg.caption)
    return None


async def recover_progress(app, source_id, dest_id, scan_limit=20000):
    """
    Used when backup_status.txt has been lost (e.g. reinstalling Termux).
    Takes the most recent message already sitting in the destination
    channel, and searches backward through the source channel's history
    for a message with matching content, to figure out where to resume.
    """
    print("reading last message from destination...")
    last_dest = None
    async for m in app.get_chat_history(dest_id, limit=1):
        last_dest = m
        break

    if not last_dest:
        print("destination channel is empty - nothing to match against.")
        return None

    target = fingerprint(last_dest)
    if not target:
        print("couldn't fingerprint that message (unsupported message type).")
        return None

    print(f"searching source history for a match (up to {scan_limit} messages back)...")
    checked = 0
    async for msg in app.get_chat_history(source_id, limit=scan_limit):
        if fingerprint(msg) == target:
            print(f"match found - source message {msg.id}")
            return msg.id
        checked += 1
        if checked % 1000 == 0:
            print(f"...checked {checked} messages, still looking")

    print("no match found in that range. Either the content is further back")
    print("than scan_limit, or the destination's last message doesn't have a")
    print("unique-enough fingerprint (e.g. plain text with no distinguishing content).")
    return None


async def safe_copy(app, target_chat, from_chat, message_id):
    try:
        await app.copy_message(chat_id=target_chat, from_chat_id=from_chat, message_id=message_id)
        return True
    except errors.FloodWait as e:
        await asyncio.sleep(e.value + 1)
        try:
            await app.copy_message(chat_id=target_chat, from_chat_id=from_chat, message_id=message_id)
            return True
        except Exception:
            return False
    except Exception:
        return False


async def safe_copy_group(app, target_chat, from_chat, message_id):
    """
    Copies a whole album (grouped photos/videos) as one unit instead of
    splitting it into separate messages. message_id can be any message
    from the group - Pyrogram pulls in the rest on its own.
    """
    try:
        await app.copy_media_group(chat_id=target_chat, from_chat_id=from_chat, message_id=message_id)
        return True
    except errors.FloodWait as e:
        await asyncio.sleep(e.value + 1)
        try:
            await app.copy_media_group(chat_id=target_chat, from_chat_id=from_chat, message_id=message_id)
            return True
        except Exception:
            return False
    except Exception:
        return False


async def run_backup(app, source_id, dest_ids):
    start_id = get_last_copied_id()
    handled_groups = set()

    latest_msg = None
    try:
        async for msg in app.get_chat_history(source_id, limit=1):
            latest_msg = msg
            break
    except Exception as e:
        print(f"Couldn't read source channel history: {e}")
        return

    if not latest_msg:
        print("Source channel looks empty.")
        return

    end_id = latest_msg.id
    print(f"Latest message in source is {end_id}, last copied was {start_id}.")

    if start_id >= end_id:
        print("Already up to date.")
        return

    for i in range(start_id + 1, end_id + 1, BATCH_SIZE):
        batch_ids = list(range(i, min(i + BATCH_SIZE, end_id + 1)))
        try:
            messages = await app.get_messages(source_id, batch_ids)
            valid = [m for m in messages if m and not m.empty and not m.service]

            for message in valid:
                if message.media_group_id:
                    if message.media_group_id in handled_groups:
                        continue
                    handled_groups.add(message.media_group_id)
                    tasks = [safe_copy_group(app, d, source_id, message.id) for d in dest_ids]
                else:
                    tasks = [safe_copy(app, d, source_id, message.id) for d in dest_ids]
                await asyncio.gather(*tasks)

            if valid:
                print(f"copied through {batch_ids[-1]}")
            save_last_copied_id(batch_ids[-1])
            await asyncio.sleep(1.5)

        except errors.FloodWait as e:
            print(f"flood wait, sleeping {e.value}s")
            await asyncio.sleep(e.value + 2)
        except Exception as e:
            print(f"batch error: {e}")

    print("Backup caught up.")


async def menu(app, cfg):
    while True:
        print("\n--- tgsync ---")
        print(f"source:       {cfg.get('source', '(not set)')}")
        print(f"destinations: {cfg.get('destinations', [])}")
        print("1) start backup + live sync")
        print("2) set source channel")
        print("3) add destination channel")
        print("4) remove a destination")
        print("5) resolve a channel with no link/username")
        print("6) refresh peer cache (fixes 'Peer id invalid' spam)")
        print("7) recover progress (no backup_status.txt, e.g. after reinstall)")
        print("8) quit")
        choice = ask("choice", "1")

        if choice == "1":
            if not cfg.get("source") or not cfg.get("destinations"):
                print("set a source and at least one destination first.")
                continue
            return

        elif choice == "2":
            new_id = await resolve_channel(app, "source")
            if new_id:
                cfg["source"] = new_id
                save_config(cfg)

        elif choice == "3":
            new_id = await resolve_channel(app, "destination")
            if new_id:
                dests = cfg.get("destinations", [])
                if new_id not in dests:
                    dests.append(new_id)
                cfg["destinations"] = dests
                save_config(cfg)

        elif choice == "4":
            dests = cfg.get("destinations", [])
            if not dests:
                print("no destinations set.")
                continue
            for idx, d in enumerate(dests, 1):
                print(f"  {idx}) {d}")
            sel = ask("number to remove (blank to cancel)")
            if sel and sel.isdigit() and 1 <= int(sel) <= len(dests):
                dests.pop(int(sel) - 1)
                cfg["destinations"] = dests
                save_config(cfg)

        elif choice == "5":
            chat = await resolve_via_forward(app)
            if chat:
                print(f"resolved: {chat.id} - use option 2 or 3 to assign it")

        elif choice == "6":
            print("refreshing peer cache...")
            async for _ in app.get_dialogs(limit=500):
                pass
            cfg["dialogs_warmed"] = True
            save_config(cfg)
            print("done.")

        elif choice == "7":
            if not cfg.get("source") or not cfg.get("destinations"):
                print("set a source and at least one destination first.")
                continue
            dest = cfg["destinations"][0]
            found_id = await recover_progress(app, cfg["source"], dest)
            if found_id:
                if ask(f"Set resume point to message {found_id}? (y/n)", "y").lower().startswith("y"):
                    save_last_copied_id(found_id)
                    print("saved. option 1 will now resume from there.")

        elif choice == "8":
            sys.exit(0)


async def main():
    cfg = ensure_credentials(load_config())
    app = Client(SESSION_NAME, api_id=cfg["api_id"], api_hash=cfg["api_hash"])

    await app.start()
    me = await app.get_me()
    print(f"logged in as {me.first_name} (@{me.username or 'no username'})")

    # Pyrogram fires background tasks to dispatch incoming updates for every
    # chat this account is in, not just source/destination. If an update
    # arrives for some other chat whose peer isn't cached, that background
    # task raises "Peer id invalid" with nobody around to catch it - which
    # is what produces the "Task exception was never retrieved" tracebacks.
    # It's harmless (doesn't touch source/destination or the backup at all),
    # but it's not something worth clean logs tolerating in production, so
    # this filters that specific, known case out while still surfacing any
    # other unexpected error the normal way.
    def quiet_known_noise(loop, context):
        exc = context.get("exception")
        if isinstance(exc, ValueError) and "Peer id invalid" in str(exc):
            return
        loop.default_exception_handler(context)

    asyncio.get_running_loop().set_exception_handler(quiet_known_noise)

    try:
        # Warms up Pyrogram's local peer cache for every chat this account is
        # in. Without this, an update from ANY channel you're a member of
        # (not just the source) can crash the update dispatcher with "Peer
        # id invalid" before your filters even run, since it has no cached
        # info to resolve that peer with. This is itself rate-limited by
        # Telegram the same way get_messages is, so it's slow - only run it
        # once and remember that in config.json, instead of eating that
        # cost on every restart.
        if not cfg.get("dialogs_warmed"):
            print("warming up peer cache (one-time, can take a bit)...")
            async for _ in app.get_dialogs(limit=500):
                pass
            cfg["dialogs_warmed"] = True
            save_config(cfg)

        await menu(app, cfg)

        source = cfg["source"]
        dests = cfg["destinations"]

        if not await try_resolve(app, source):
            print("can't access the saved source channel anymore - reconfigure it (option 2).")
            return

        handled_groups = set()

        async def expire(group_id, delay=60):
            await asyncio.sleep(delay)
            handled_groups.discard(group_id)

        @app.on_message(filters.chat(source) & ~filters.service)
        async def on_new_message(client, message):
            if message.media_group_id:
                if message.media_group_id in handled_groups:
                    return
                handled_groups.add(message.media_group_id)
                await asyncio.sleep(1.5)  # let the rest of the album arrive
                await asyncio.gather(*[safe_copy_group(app, d, source, message.id) for d in dests])
                save_last_copied_id(message.id)
                asyncio.create_task(expire(message.media_group_id))
            else:
                await asyncio.gather(*[safe_copy(app, d, source, message.id) for d in dests])
                save_last_copied_id(message.id)

        await run_backup(app, source, dests)

        print("listening for new messages, ctrl+c to stop")
        await idle()
    finally:
        # Runs even on Ctrl+C or an unexpected error - this is what flushes
        # newly resolved peers (like a destination you just added) to the
        # session file. Skipping this is what caused a freshly added peer
        # to vanish the moment the process was interrupted before reaching
        # this line normally.
        await app.stop()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nstopped")
