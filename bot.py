import asyncio
import os
import sys
from pyrogram import Client, filters, errors, idle

# --- CONFIGURATION ---
API_ID = 1234567           
API_HASH = "YOUR_API_HASH_HERE"

# Your provided IDs
DB_CHANNEL = "-1234567890123"      # Source
FORWARD_CHANNELS = [
    "-1234567890123",              # Destination
]

BATCH_SIZE = 200 
STATUS_FILE = "backup_status.txt"
SESSION_NAME = "my_backup_session"

app = Client(SESSION_NAME, api_id=API_ID, api_hash=API_HASH)

# --- HELPER FUNCTIONS ---
def clean_id(val):
    if isinstance(val, int): return val
    if isinstance(val, str):
        val = val.strip()
        if val.lstrip("-").isdigit():
            return int(val)
    return val

def get_last_copied_id():
    if os.path.exists(STATUS_FILE):
        with open(STATUS_FILE, "r") as f:
            try:
                return int(f.read().strip())
            except ValueError:
                return 0
    return 0

def save_last_copied_id(message_id):
    with open(STATUS_FILE, "w") as f:
        f.write(str(message_id))

async def safe_copy(target_chat, from_chat, message_id):
    try:
        await app.copy_message(chat_id=target_chat, from_chat_id=from_chat, message_id=message_id)
        return True
    except errors.FloodWait as e:
        print(f"⏳ FloodWait: Sleeping {e.value}s...")
        await asyncio.sleep(e.value + 1)
        try:
            await app.copy_message(chat_id=target_chat, from_chat_id=from_chat, message_id=message_id)
        except:
            pass
    except Exception:
        pass
    return False

# --- DIAGNOSTIC FIX ---
async def force_refresh_dialogs():
    print("--- 🔄 Refreshing Chat List (Please wait)... ---")
    # This forces Telegram to send us the keys for all your channels
    # We scan up to 500 chats to ensure we find the private channel
    async for dialog in app.get_dialogs(limit=500):
        pass
    print("--- ✅ Refresh Complete ---")

async def verify_channel_access(channel_id):
    try:
        chat = await app.get_chat(channel_id)
        print(f"   ✅ Confirmed access to: {chat.title}")
        return True
    except Exception as e:
        print(f"\n❌ ERROR: Still cannot access Channel ID {channel_id}")
        return False

# --- BACKUP LOGIC ---
async def fast_batch_backup(source_id, dest_ids):
    start_id = get_last_copied_id()
    
    print("--- 📊 Checking latest message ID... ---")
    latest_msg = None
    try:
        async for msg in app.get_chat_history(source_id, limit=1):
            latest_msg = msg
            break
    except Exception as e:
        print(f"❌ Error reading history: {e}")
        return

    if not latest_msg:
        print("❌ Source channel appears empty.")
        return

    end_id = latest_msg.id
    print(f"--- 🎯 Source Top ID: {end_id} | Resuming from: {start_id} ---")

    if start_id >= end_id:
        print("✅ Up to date!")
        return

    print(f"--- 🚀 Starting Batch Backup ---")
    
    for i in range(start_id + 1, end_id + 1, BATCH_SIZE):
        batch_ids = list(range(i, min(i + BATCH_SIZE, end_id + 1)))
        
        try:
            messages = await app.get_messages(source_id, batch_ids)
            valid_messages = [m for m in messages if m and not m.empty and not m.service]
            
            if valid_messages:
                for message in valid_messages:
                    tasks = [safe_copy(dest, source_id, message.id) for dest in dest_ids]
                    await asyncio.gather(*tasks)
                print(f"   ✅ Copied up to ID {batch_ids[-1]}")
            
            save_last_copied_id(batch_ids[-1])
            await asyncio.sleep(1.5)

        except errors.FloodWait as e:
            print(f"⏳ FloodWait: Sleeping {e.value}s...")
            await asyncio.sleep(e.value + 2)
        except Exception as e:
            print(f"❌ Batch Error: {e}")

    print("--- ✅ Complete ---")

# --- MAIN ---
async def main():
    print("--- 🔐 Authenticating... ---")
    await app.start()

    # 1. THE FIX: Force Refresh Dialogs
    await force_refresh_dialogs()

    # 2. Resolve IDs
    real_source = clean_id(DB_CHANNEL)
    real_dests = [clean_id(d) for d in FORWARD_CHANNELS]
    
    # 3. Validation
    if not await verify_channel_access(real_source):
        print("--- 🕵️ DEBUGGING: Listing channels I CAN see ---")
        async for dialog in app.get_dialogs(limit=20):
            if str(dialog.chat.id).startswith("-100"):
                print(f"   - {dialog.chat.title}: {dialog.chat.id}")
        print("\n👇 IF YOUR CHANNEL IS NOT ABOVE:")
        print("1. You are logged into the wrong account.")
        print("2. Or you haven't joined the channel yet.")
        sys.exit()

    # 4. Live Listener
    print("--- 🟢 Live Listener Active ---")
    @app.on_message(filters.chat(real_source) & ~filters.service)
    async def live_handler(client, message):
        print(f"⚡ New Live Message: {message.id}")
        tasks = [safe_copy(d, real_source, message.id) for d in real_dests]
        await asyncio.gather(*tasks)
        save_last_copied_id(message.id)

    # 5. Run Backup
    await fast_batch_backup(real_source, real_dests)
    
    await idle()
    await app.stop()

if __name__ == "__main__":
    app.run(main())
