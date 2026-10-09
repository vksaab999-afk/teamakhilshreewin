import os
import logging
import asyncio
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from pymongo import MongoClient
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import Forbidden, RetryAfter, TelegramError
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ChatJoinRequestHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# Logging Setup
logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO
)
logger = logging.getLogger(__name__)

# ==================== CONFIGURATION ====================
BOT_TOKEN = os.environ.get("BOT_TOKEN")
MONGO_URI = os.environ.get("MONGO_URI")

if not BOT_TOKEN or not MONGO_URI:
    raise ValueError("Missing critical environment variables: BOT_TOKEN or MONGO_URI")

ADMIN_IDS = [5785924075, 1781787281]

DEFAULT_SOURCE_CHAT_ID = 5785924075
DEFAULT_CONFIG = {
    "source_chat_id": DEFAULT_SOURCE_CHAT_ID,
    "video_msg_id": 6,
    "apk_msg_id": 9214,
    "new_post_msg_id": 9212,
    "audio_msg_id": 12
}

REGISTRATION_LINK = "https://maanwin40.com/register?inviteCode=YTRG7BN&from=web"

EMOJI_VIP = "5001508545976337554"
EMOJI_REG = "5271604874419647061"
EMOJI_RECOVERY = "6111716252932119427"
EMOJI_GIFT = "6069089247980165250"
# =======================================================

# --- MONGODB SETUP ---
try:
    mongo_client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000, connectTimeoutMS=5000)
    db = mongo_client["telegram_bot_db"]
    users_collection = db["users"]
    config_collection = db["bot_config"]
    admin_states = db["admin_states"]
    logger.info("MongoDB Initialized Successfully")
except Exception as e:
    logger.error(f"MongoDB Initial Connection Error: {e}")

def save_user_to_mongo(user_id: int, first_name: str, username: str):
    try:
        users_collection.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "user_id": user_id,
                    "first_name": first_name,
                    "username": username
                }
            },
            upsert=True
        )
    except Exception as e:
        logger.error(f"MongoDB Error saving user {user_id}: {e}")

def get_bot_config():
    try:
        config = config_collection.find_one({"type": "welcome_config"})
        if not config:
            return DEFAULT_CONFIG
        return config
    except Exception as e:
        logger.error(f"MongoDB Config Fetch Error: {e}")
        return DEFAULT_CONFIG

# --- KEEP-ALIVE WEB SERVER ---
class SimpleHTTPRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(bytes("<html><body><h1>Bot is Live!</h1></body></html>", "utf-8"))

    def do_HEAD(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()

    def log_message(self, format, *args):
        return

def run_web_server():
    port = int(os.environ.get("PORT", 8080))
    server = HTTPServer(("0.0.0.0", port), SimpleHTTPRequestHandler)
    server.serve_forever()

# --- STYLED BUTTON HELPER ---
def styled_button(text, *, style, icon_custom_emoji_id=None, url=None, callback_data=None):
    action = {"url": url} if url else {"callback_data": callback_data or "noop"}
    modern = {"text": text, **action, "style": style}
    if icon_custom_emoji_id:
        modern["icon_custom_emoji_id"] = icon_custom_emoji_id

    try:
        return InlineKeyboardButton(**modern)
    except TypeError:
        api_kwargs = {"style": style}
        if icon_custom_emoji_id:
            api_kwargs["icon_custom_emoji_id"] = icon_custom_emoji_id
        try:
            return InlineKeyboardButton(text=text, api_kwargs=api_kwargs, **action)
        except TypeError:
            return InlineKeyboardButton(text=text, **action)

# --- WELCOME MESSAGES SENDER FUNCTION ---
async def send_welcome_content(context: ContextTypes.DEFAULT_TYPE, user_id: int, first_name: str):
    try:
        cfg = get_bot_config()
        source_chat = cfg.get("source_chat_id", DEFAULT_SOURCE_CHAT_ID)
        
        bot_info = await context.bot.get_me()
        gift_start_link = f"https://t.me/{bot_info.username}?start=claim_gift"

        welcome_text = f"👋🏻 𝐖𝐄𝐋𝐂𝐎𝐌𝐄 {first_name} ❤️‍🔥TO OUR PRIVATE SERVER 🔥\n\n"
        await context.bot.send_message(chat_id=user_id, text=welcome_text)

        video_keyboard = [
            [styled_button(" VIP CHANNEL", style="primary", icon_custom_emoji_id=EMOJI_VIP, url="https://t.me/+TlBymC-xLIVhYTE9")],
            [styled_button(" REGISTRATION LINK", style="success", icon_custom_emoji_id=EMOJI_REG, url=REGISTRATION_LINK)]
        ]
        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=source_chat,
            message_id=int(cfg["video_msg_id"]),
            reply_markup=InlineKeyboardMarkup(video_keyboard)
        )

        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=source_chat,
            message_id=int(cfg["apk_msg_id"])
        )

        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=source_chat,
            message_id=int(cfg["new_post_msg_id"])
        )

        audio_keyboard = [
            [styled_button(" DM FOR LOSS RECOVERY", style="danger", icon_custom_emoji_id=EMOJI_RECOVERY, url="https://t.me/m/SzSVH7sANzA1")],
            [styled_button(" CLAIM GIFT CODE", style="success", icon_custom_emoji_id=EMOJI_GIFT, url=gift_start_link)]
        ]
        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=source_chat,
            message_id=int(cfg["audio_msg_id"]),
            reply_markup=InlineKeyboardMarkup(audio_keyboard)
        )

    except Exception as e:
        logger.error(f"Could not send welcome content to user {user_id}: {e}")

# --- START COMMAND ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user_to_mongo(user.id, user.first_name, user.username)

    if context.args and context.args[0] == "claim_gift":
        reply_text = "Aapka gift code jaldi hi aapko mil jayega tab tak ke liye hack ka use karke profit banao 🔥"
        await update.message.reply_text(reply_text)
    else:
        await send_welcome_content(context, user.id, user.first_name)

# --- JOIN REQUEST HANDLER ---
async def handle_join_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    request = update.chat_join_request
    user = request.from_user
    save_user_to_mongo(user.id, user.first_name, user.username)
    await send_welcome_content(context, user.id, user.first_name)

# --- ADMIN COMMAND: /msgid ---
async def cmd_msgid(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    admin_states.update_one(
        {"admin_id": user_id},
        {"$set": {"mode": "GET_MSG_ID"}},
        upsert=True
    )
    await update.message.reply_text("🔎 **Msg ID Mode Active!**\nAb aap jo bhi message bhejein/forward karein, main uski Message ID bata dunga.\n\nCancel karne ke liye `/cancel` likhein.", parse_mode="Markdown")

# --- ADMIN COMMAND: /update ---
async def cmd_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    admin_states.update_one(
        {"admin_id": user_id},
        {"$set": {"mode": "UPDATE_FLOW", "step": "VIDEO_MSG_ID", "temp_data": {}}},
        upsert=True
    )
    await update.message.reply_text("⚙️ **Welcome Content Update Flow Started!**\n\n**Step 1:** Kripya naye **Video** ki Message ID bhejein:")

# --- ADMIN COMMAND: /cancel ---
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    admin_states.delete_one({"admin_id": user_id})
    await update.message.reply_text("❌ Sabhi active modes cancel kar diye gaye hain.")

# --- ADMIN MESSAGE HANDLER ---
async def handle_admin_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    user_id = update.effective_user.id

    if user_id not in ADMIN_IDS:
        return

    state = admin_states.find_one({"admin_id": user_id})
    
    if state and state.get("mode") == "GET_MSG_ID":
        reply_msg = f"🆔 **Message Details:**\n\n• **Message ID:** `{msg.message_id}`\n• **Chat ID:** `{msg.chat_id}`"
        if msg.forward_from_chat:
            reply_msg += f"\n• **Forwarded From Chat ID:** `{msg.forward_from_chat.id}`"
            reply_msg += f"\n• **Forwarded Msg ID:** `{msg.forward_from_message_id}`"
        await msg.reply_text(reply_msg, parse_mode="Markdown")
        return

    if state and state.get("mode") == "UPDATE_FLOW":
        text = msg.text.strip() if msg.text else ""
        step = state.get("step")
        temp_data = state.get("temp_data", {})

        if step == "VIDEO_MSG_ID":
            if not text.isdigit():
                await msg.reply_text("⚠️ Kripya valid numeric Message ID bhejein.")
                return
            temp_data["video_msg_id"] = int(text)
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "APK_MSG_ID", "temp_data": temp_data}}
            )
            await msg.reply_text("✅ Video ID saved!\n\n**Step 2:** Ab **APK File** ki Message ID bhejein:")
            return

        elif step == "APK_MSG_ID":
            if not text.isdigit():
                await msg.reply_text("⚠️ Kripya valid numeric Message ID bhejein.")
                return
            temp_data["apk_msg_id"] = int(text)
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "NEW_POST_MSG_ID", "temp_data": temp_data}}
            )
            await msg.reply_text("✅ APK File ID saved!\n\n**Step 3:** Ab **Nayi Post** ki Message ID bhejein:")
            return

        elif step == "NEW_POST_MSG_ID":
            if not text.isdigit():
                await msg.reply_text("⚠️ Kripya valid numeric Message ID bhejein.")
                return
            temp_data["new_post_msg_id"] = int(text)
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "AUDIO_MSG_ID", "temp_data": temp_data}}
            )
            await msg.reply_text("✅ Nayi Post ID saved!\n\n**Step 4:** Ab **Audio Note** ki Message ID bhejein:")
            return

        elif step == "AUDIO_MSG_ID":
            if not text.isdigit():
                await msg.reply_text("⚠️ Kripya valid numeric Message ID bhejein.")
                return
            temp_data["audio_msg_id"] = int(text)
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "WAIT_DONE", "temp_data": temp_data}}
            )
            await msg.reply_text(
                "✅ Audio ID saved!\n\n"
                "📌 **Summary of New IDs:**\n"
                f"• Video ID: `{temp_data['video_msg_id']}`\n"
                f"• APK ID: `{temp_data['apk_msg_id']}`\n"
                f"• New Post ID: `{temp_data['new_post_msg_id']}`\n"
                f"• Audio ID: `{temp_data['audio_msg_id']}`\n\n"
                "Inhe apply karne ke liye chat me **`done`** likhein, ya cancel ke liye `/cancel` likhein.",
                parse_mode="Markdown"
            )
            return

        elif step == "WAIT_DONE":
            if text.lower() == "done":
                config_collection.update_one(
                    {"type": "welcome_config"},
                    {
                        "$set": {
                            "type": "welcome_config",
                            "source_chat_id": DEFAULT_SOURCE_CHAT_ID,
                            "video_msg_id": temp_data["video_msg_id"],
                            "apk_msg_id": temp_data["apk_msg_id"],
                            "new_post_msg_id": temp_data["new_post_msg_id"],
                            "audio_msg_id": temp_data["audio_msg_id"]
                        }
                    },
                    upsert=True
                )
                admin_states.delete_one({"admin_id": user_id})
                await msg.reply_text("🎉 **Backend Updated Successfully!**\nAb se naye users ko inhi IDs par welcome content bheja jayega.", parse_mode="Markdown")
            else:
                await msg.reply_text("⚠️ Update apply karne ke liye **`done`** likhein ya `/cancel` karein.")
            return

    if not (msg.text and msg.text.startswith("/")):
        await execute_broadcast(msg, context, user_id)

# --- BROADCAST LOGIC ---
async def execute_broadcast(message_to_broadcast, context: ContextTypes.DEFAULT_TYPE, admin_chat_id: int):
    users = list(users_collection.find({"user_id": {"$nin": ADMIN_IDS}}, {"user_id": 1}))
    total_users = len(users)

    if total_users == 0:
        await context.bot.send_message(chat_id=admin_chat_id, text="⚠️ Database me aur koi user nahi hai!")
        return

    success_count = 0
    blocked_count = 0

    for u in users:
        u_id = u["user_id"]
        try:
            await context.bot.copy_message(
                chat_id=u_id,
                from_chat_id=message_to_broadcast.chat_id,
                message_id=message_to_broadcast.message_id
            )
            success_count += 1
            await asyncio.sleep(0.05)

        except RetryAfter as e:
            await asyncio.sleep(e.retry_after)
            await context.bot.copy_message(
                chat_id=u_id,
                from_chat_id=message_to_broadcast.chat_id,
                message_id=message_to_broadcast.message_id
            )
            success_count += 1
        except Forbidden:
            users_collection.delete_one({"user_id": u_id})
            blocked_count += 1
        except TelegramError as e:
            logger.error(f"Telegram error sending to {u_id}: {e}")
        except Exception as e:
            logger.error(f"Unexpected error sending to {u_id}: {e}")

    await context.bot.send_message(
        chat_id=admin_chat_id,
        text=f"✅ **Broadcast Completed!**\n\n"
             f"📊 Delivered: `{success_count}`\n"
             f"🚫 Removed (Blocked/Deleted): `{blocked_count}`",
        parse_mode="Markdown"
    )

# --- COMMAND BASED BROADCAST ---
async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if update.effective_user.id not in ADMIN_IDS:
        return

    if msg.reply_to_message:
        await execute_broadcast(msg.reply_to_message, context, update.effective_user.id)
    else:
        text_after_command = msg.text.replace("/broadcast", "").strip()
        if text_after_command:
            users = list(users_collection.find({"user_id": {"$nin": ADMIN_IDS}}, {"user_id": 1}))
            for u in users:
                try:
                    await context.bot.send_message(chat_id=u["user_id"], text=text_after_command)
                    await asyncio.sleep(0.05)
                except Forbidden:
                    users_collection.delete_one({"user_id": u["user_id"]})
                except Exception:
                    pass
            await msg.reply_text("✅ Broadcast Completed!")
        else:
            await msg.reply_text("⚠️ Kripya message ke sath /broadcast likhein ya kisi message par reply karke /broadcast bhejein.")

# --- STATS COMMAND ---
async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id in ADMIN_IDS:
        total_users = users_collection.count_documents({})
        await update.message.reply_text(f"📊 **Total Users:** `{total_users}`", parse_mode="Markdown")

async def run_bot():
    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("broadcast", broadcast_command))
    app.add_handler(CommandHandler("msgid", cmd_msgid))
    app.add_handler(CommandHandler("update", cmd_update))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    
    app.add_handler(ChatJoinRequestHandler(handle_join_request))
    app.add_handler(MessageHandler(filters.User(ADMIN_IDS), handle_admin_messages))

    logger.info("Bot application built successfully. Starting polling...")
    
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    
    # Keep the bot running asynchronously
    await asyncio.Event().wait()

def main():
    Thread(target=run_web_server, daemon=True).start()
    try:
        asyncio.run(run_bot())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")

if __name__ == "__main__":
    main()
