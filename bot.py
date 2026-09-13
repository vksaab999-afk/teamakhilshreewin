import os
import logging
import asyncio
from http.server import HTTPServer, BaseHTTPRequestHandler
from threading import Thread
from pymongo import MongoClient
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    ApplicationBuilder,
    CommandHandler,
    ChatJoinRequestHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# Logging Setup
logging.basicConfig(level=logging.INFO)

# ==================== CONFIGURATION ====================
BOT_TOKEN = os.environ.get("BOT_TOKEN") 

# Multiple Admins Support (Ensure IDs are integers)
ADMIN_IDS = [5785924075, 1781787281]

# MongoDB Atlas URI
MONGO_URI = os.environ.get("MONGO_URI")

# Source Chat & Message IDs
SOURCE_CHAT_ID = 5785924075
VIDEO_MSG_ID = 6         # Tutorial Video
APK_MSG_ID = 8           # VIP Hack File
NEW_POST_MSG_ID = 10     # Nayi Post
AUDIO_MSG_ID = 12        # Audio Note

REGISTRATION_LINK = "https://www.veergame45.com/#/register?invitationCode=76817249365"

# Custom Emoji IDs for Buttons
EMOJI_VIP = "5001508545976337554"
EMOJI_REG = "5271604874419647061"
EMOJI_RECOVERY = "6111716252932119427"
EMOJI_GIFT = "6069089247980165250"
# =======================================================

# --- MONGODB SETUP ---
mongo_client = MongoClient(MONGO_URI)
db = mongo_client["telegram_bot_db"]
users_collection = db["users"]

def save_user_to_mongo(user_id, first_name, username):
    try:
        users_collection.update_one(
            {"user_id": int(user_id)},
            {
                "$set": {
                    "user_id": int(user_id),
                    "first_name": first_name or "User",
                    "username": username or ""
                }
            },
            upsert=True
        )
    except Exception as e:
        logging.error(f"MongoDB Error: {e}")

# --- KEEP-ALIVE WEB SERVER ---
class SimpleHTTPRequestHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-type", "text/html")
        self.end_headers()
        self.wfile.write(bytes("<html><body><h1>Bot is Live and MongoDB Connected!</h1></body></html>", "utf-8"))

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
        # 1. Dynamic Bot Deep Link Link for Gift Code Button
        bot_info = await context.bot.get_me()
        gift_start_link = f"https://t.me/{bot_info.username}?start=claim_gift"

        # 2. Welcome Text
        welcome_text = f"👋🏻 𝐖𝐄𝐋𝐂𝐎𝐌𝐄 {first_name} ❤️‍🔥TO OUR PRIVATE SERVER 🔥\n\n"
        await context.bot.send_message(chat_id=user_id, text=welcome_text)

        # 3. Video + VIP/Reg Buttons
        video_keyboard = [
            [styled_button(" VIP CHANNEL", style="primary", icon_custom_emoji_id=EMOJI_VIP, url="https://t.me/+TlBymC-xLIVhYTE9")],
            [styled_button(" REGISTRATION LINK", style="success", icon_custom_emoji_id=EMOJI_REG, url=REGISTRATION_LINK)]
        ]
        video_reply_markup = InlineKeyboardMarkup(video_keyboard)

        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=SOURCE_CHAT_ID,
            message_id=VIDEO_MSG_ID,
            reply_markup=video_reply_markup
        )

        # 4. APK File
        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=SOURCE_CHAT_ID,
            message_id=APK_MSG_ID
        )

        # 5. Nayi Post (Message ID 10)
        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=SOURCE_CHAT_ID,
            message_id=NEW_POST_MSG_ID
        )

        # 6. Audio Message + Loss Recovery & CLAIM GIFT CODE Button (Deep Link)
        audio_keyboard = [
            [styled_button(" DM FOR LOSS RECOVERY", style="danger", icon_custom_emoji_id=EMOJI_RECOVERY, url="https://t.me/m/SzSVH7sANzA1")],
            [styled_button(" CLAIM GIFT CODE", style="success", icon_custom_emoji_id=EMOJI_GIFT, url=gift_start_link)]
        ]
        audio_reply_markup = InlineKeyboardMarkup(audio_keyboard)

        await context.bot.copy_message(
            chat_id=user_id,
            from_chat_id=SOURCE_CHAT_ID,
            message_id=AUDIO_MSG_ID,
            reply_markup=audio_reply_markup
        )

    except Exception as e:
        logging.error(f"Could not send welcome content to user {user_id}: {e}")

# --- START COMMAND ---
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    save_user_to_mongo(user.id, user.first_name, user.username)

    # Checking if user clicked 'CLAIM GIFT CODE' deep link (/start claim_gift)
    if context.args and context.args[0] == "claim_gift":
        reply_text = "Aapka gift code jaldi hi aapko mil jayega tab tak ke liye hack ka use karke profit banao 🔥"
        await update.message.reply_text(reply_text)
    else:
        # Normal Start / Join Request Flow
        await send_welcome_content(context, user.id, user.first_name)

# --- JOIN REQUEST HANDLER ---
async def handle_join_request(update: Update, context: ContextTypes.DEFAULT_TYPE):
    request = update.chat_join_request
    user = request.from_user
    save_user_to_mongo(user.id, user.first_name, user.username)
    await send_welcome_content(context, user.id, user.first_name)

# --- FIXED & FAST BROADCAST ENGINE ---
async def execute_broadcast(message_to_broadcast, context, admin_chat_id):
    # Fetch all users
    all_users = list(users_collection.find({}, {"user_id": 1}))
    target_users = [u["user_id"] for u in all_users if int(u.get("user_id", 0)) not in ADMIN_IDS]
    total_users = len(target_users)

    if total_users == 0:
        await context.bot.send_message(chat_id=admin_chat_id, text="⚠️ Broadcast ke liye koi users nahi mile!")
        return

    status_msg = await context.bot.send_message(
        chat_id=admin_chat_id, 
        text=f"🚀 **Broadcast Shuru Ho Gaya Hai!**\nTotal Target Users: `{total_users}`", 
        parse_mode="Markdown"
    )

    success_count = 0
    fail_count = 0

    for u_id in target_users:
        try:
            if message_to_broadcast.text:
                await context.bot.send_message(chat_id=u_id, text=message_to_broadcast.text, entities=message_to_broadcast.entities)
            elif message_to_broadcast.photo:
                await context.bot.send_photo(chat_id=u_id, photo=message_to_broadcast.photo[-1].file_id, caption=message_to_broadcast.caption, caption_entities=message_to_broadcast.caption_entities)
            elif message_to_broadcast.video:
                await context.bot.send_video(chat_id=u_id, video=message_to_broadcast.video.file_id, caption=message_to_broadcast.caption, caption_entities=message_to_broadcast.caption_entities)
            elif message_to_broadcast.audio:
                await context.bot.send_audio(chat_id=u_id, audio=message_to_broadcast.audio.file_id, caption=message_to_broadcast.caption, caption_entities=message_to_broadcast.caption_entities)
            elif message_to_broadcast.voice:
                await context.bot.send_voice(chat_id=u_id, voice=message_to_broadcast.voice.file_id, caption=message_to_broadcast.caption, caption_entities=message_to_broadcast.caption_entities)
            elif message_to_broadcast.document:
                await context.bot.send_document(chat_id=u_id, document=message_to_broadcast.document.file_id, caption=message_to_broadcast.caption, caption_entities=message_to_broadcast.caption_entities)
            
            success_count += 1
            await asyncio.sleep(0.04)
        except Exception as e:
            fail_count += 1
            logging.error(f"Error sending to {u_id}: {e}")

    await context.bot.send_message(
        chat_id=admin_chat_id, 
        text=f"✅ **Broadcast Completed!**\n\n🎯 Success: `{success_count}`\n⚠️ Blocked/Failed: `{fail_count}`", 
        parse_mode="Markdown"
    )

# --- DIRECT AUTOMATIC BROADCAST ---
async def auto_broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg or update.effective_user.id not in ADMIN_IDS:
        return
    if msg.text and msg.text.startswith("/"):
        return
    await execute_broadcast(msg, context, update.effective_user.id)

# --- COMMAND BASED BROADCAST ---
async def broadcast_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    admin_id = update.effective_user.id
    if admin_id not in ADMIN_IDS:
        return

    if msg.reply_to_message:
        await execute_broadcast(msg.reply_to_message, context, admin_id)
    else:
        text_after_command = msg.text.replace("/broadcast", "").strip()
        if text_after_command:
            all_users = list(users_collection.find({}, {"user_id": 1}))
            target_users = [u["user_id"] for u in all_users if int(u.get("user_id", 0)) not in ADMIN_IDS]
            
            for u_id in target_users:
                try:
                    await context.bot.send_message(chat_id=u_id, text=text_after_command)
                    await asyncio.sleep(0.04)
                except:
                    pass
            await msg.reply_text("✅ Broadcast Completed!", parse_mode="Markdown")
        else:
            await msg.reply_text("⚠️ Kripya message ke sath /broadcast likhein ya kisi message par reply karke /broadcast bhejein.")

# --- FIXED STATS COMMAND ---
async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id in ADMIN_IDS:
        try:
            total_users = users_collection.count_documents({})
            await update.message.reply_text(
                f"📊 **Bot Database Statistics**\n\n👥 **Total Registered Users:** `{total_users}`", 
                parse_mode="Markdown"
            )
        except Exception as e:
            await update.message.reply_text(f"⚠️ Error fetching stats: {e}")

def main():
    Thread(target=run_web_server, daemon=True).start()

    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    app = ApplicationBuilder().token(BOT_TOKEN).build()

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("stats", stats))
    app.add_handler(CommandHandler("broadcast", broadcast_command))
    app.add_handler(ChatJoinRequestHandler(handle_join_request))
    app.add_handler(MessageHandler(filters.User(ADMIN_IDS) & ~filters.COMMAND, auto_broadcast))

    print("Bot is running...")
    app.run_polling()

if __name__ == "__main__":
    main()
