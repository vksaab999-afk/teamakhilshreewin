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
    CallbackQueryHandler,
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

# Default Source Chat & Message IDs
DEFAULT_SOURCE_CHAT_ID = 5785924075
DEFAULT_CONFIG = {
    "video_chat_id": DEFAULT_SOURCE_CHAT_ID,
    "video_msg_id": 6,
    "video_enabled": True,
    "apk_chat_id": DEFAULT_SOURCE_CHAT_ID,
    "apk_msg_id": 9214,
    "apk_enabled": True,
    "new_post_chat_id": DEFAULT_SOURCE_CHAT_ID,
    "new_post_msg_id": 9212,
    "new_post_enabled": True,
    "audio_chat_id": DEFAULT_SOURCE_CHAT_ID,
    "audio_msg_id": 12,
    "audio_enabled": True,
}

START_SLOTS = [
    ("1", "video", "Video Message"),
    ("2", "apk", "APK File"),
    ("3", "new_post", "New Post"),
    ("4", "audio", "Audio Message"),
]

DEFAULT_BUTTON_LINKS = {
    "vip_url": "https://t.me/+TlBymC-xLIVhYTE9",
    "reg_url": "https://maanwin40.com/register?inviteCode=YTRG7BN&from=web",
    "recovery_url": "https://t.me/m/SzSVH7sANzA1"
}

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
    btn_config_collection = db["btn_config"]
    custom_buttons_collection = db["post_custom_buttons"]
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
            return DEFAULT_CONFIG.copy()
        merged = DEFAULT_CONFIG.copy()
        merged.update(config)
        return merged
    except Exception as e:
        logger.error(f"MongoDB Config Fetch Error: {e}")
        return DEFAULT_CONFIG.copy()

def get_button_links():
    try:
        config = btn_config_collection.find_one({"type": "btn_config"})
        if not config:
            return DEFAULT_BUTTON_LINKS.copy()
        merged = DEFAULT_BUTTON_LINKS.copy()
        merged.update(config)
        return merged
    except Exception as e:
        logger.error(f"MongoDB Button Config Fetch Error: {e}")
        return DEFAULT_BUTTON_LINKS.copy()

def get_custom_buttons_for_slot(slot_key: str):
    try:
        return list(custom_buttons_collection.find({"slot_key": slot_key}, {"_id": 0}).sort("btn_id", 1))
    except Exception as e:
        logger.error(f"MongoDB Custom Buttons Fetch Error for {slot_key}: {e}")
        return []

def get_all_custom_buttons():
    try:
        return list(custom_buttons_collection.find({}, {"_id": 0}).sort("btn_id", 1))
    except Exception as e:
        logger.error(f"MongoDB All Custom Buttons Fetch Error: {e}")
        return []

def get_next_custom_btn_id() -> int:
    last_btn = custom_buttons_collection.find_one(sort=[("btn_id", -1)])
    if last_btn and "btn_id" in last_btn:
        return int(last_btn["btn_id"]) + 1
    return 1

def _get_builtin_buttons_catalog(btn_links: dict, gift_start_link: str):
    return [
        {
            "key": "vip_url",
            "label": "VIP CHANNEL",
            "slot_label": "Video Message",
            "url": btn_links["vip_url"],
            "button": styled_button(" VIP CHANNEL", style="primary", icon_custom_emoji_id=EMOJI_VIP, url=btn_links["vip_url"]),
        },
        {
            "key": "reg_url",
            "label": "REGISTRATION LINK",
            "slot_label": "Video Message",
            "url": btn_links["reg_url"],
            "button": styled_button(" REGISTRATION LINK", style="success", icon_custom_emoji_id=EMOJI_REG, url=btn_links["reg_url"]),
        },
        {
            "key": "recovery_url",
            "label": "DM FOR LOSS RECOVERY",
            "slot_label": "Audio Message",
            "url": btn_links["recovery_url"],
            "button": styled_button(" DM FOR LOSS RECOVERY", style="danger", icon_custom_emoji_id=EMOJI_RECOVERY, url=btn_links["recovery_url"]),
        },
        {
            "key": "gift_url",
            "label": "CLAIM GIFT CODE",
            "slot_label": "Audio Message",
            "url": gift_start_link,
            "button": styled_button(" CLAIM GIFT CODE", style="success", icon_custom_emoji_id=EMOJI_GIFT, url=gift_start_link),
        },
    ]

def get_all_active_post_buttons(btn_links: dict, gift_start_link: str):
    disabled_keys = set(btn_links.get("disabled_builtin_keys") or [])
    slot_labels = {key: label for _, key, label in START_SLOTS}
    items = []

    for item in _get_builtin_buttons_catalog(btn_links, gift_start_link):
        if item["key"] not in disabled_keys:
            items.append({
                "kind": "builtin",
                "key": item["key"],
                "label": item["label"],
                "slot_label": item["slot_label"],
                "url": item["url"],
            })

    for b in get_all_custom_buttons():
        items.append({
            "kind": "custom",
            "btn_id": b["btn_id"],
            "label": b["text"],
            "slot_label": slot_labels.get(b.get("slot_key"), b.get("slot_key")),
            "url": b["url"],
        })

    return items

def build_slot_markup(slot_key: str, builtin_items=None):
    rows = []
    for item in (builtin_items or []):
        rows.append([item["button"]])
    for b in get_custom_buttons_for_slot(slot_key):
        rows.append([InlineKeyboardButton(text=b["text"], url=b["url"])])
    return InlineKeyboardMarkup(rows) if rows else None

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
        btn_links = get_button_links()
        disabled_keys = set(btn_links.get("disabled_builtin_keys") or [])

        bot_info = await context.bot.get_me()
        gift_start_link = f"https://t.me/{bot_info.username}?start=claim_gift"
        builtin_map = {
            item["key"]: item
            for item in _get_builtin_buttons_catalog(btn_links, gift_start_link)
            if item["key"] not in disabled_keys
        }

        # 1. Welcome Text
        welcome_text = f"👋🏻 𝐖𝐄𝐋𝐂𝐎𝐌𝐄 {first_name} ❤️‍🔥TO OUR PRIVATE SERVER 🔥\n\n"
        await context.bot.send_message(chat_id=user_id, text=welcome_text)

        # 2. Video Message
        if cfg.get("video_enabled", True):
            video_builtins = [builtin_map[k] for k in ("vip_url", "reg_url") if k in builtin_map]
            await context.bot.copy_message(
                chat_id=user_id,
                from_chat_id=cfg.get("video_chat_id", DEFAULT_SOURCE_CHAT_ID),
                message_id=int(cfg.get("video_msg_id", 6)),
                reply_markup=build_slot_markup("video", video_builtins)
            )

        # 3. APK File
        if cfg.get("apk_enabled", True):
            await context.bot.copy_message(
                chat_id=user_id,
                from_chat_id=cfg.get("apk_chat_id", DEFAULT_SOURCE_CHAT_ID),
                message_id=int(cfg.get("apk_msg_id", 9214)),
                reply_markup=build_slot_markup("apk")
            )

        # 4. New Post
        if cfg.get("new_post_enabled", True):
            await context.bot.copy_message(
                chat_id=user_id,
                from_chat_id=cfg.get("new_post_chat_id", DEFAULT_SOURCE_CHAT_ID),
                message_id=int(cfg.get("new_post_msg_id", 9212)),
                reply_markup=build_slot_markup("new_post")
            )

        # 5. Audio Message
        if cfg.get("audio_enabled", True):
            audio_builtins = [builtin_map[k] for k in ("recovery_url", "gift_url") if k in builtin_map]
            await context.bot.copy_message(
                chat_id=user_id,
                from_chat_id=cfg.get("audio_chat_id", DEFAULT_SOURCE_CHAT_ID),
                message_id=int(cfg.get("audio_msg_id", 12)),
                reply_markup=build_slot_markup("audio", audio_builtins)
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

# --- HELPER FOR /start POST SLOTS ---
def _slot_by_key_or_num(value: str):
    cleaned = value.strip().lower()
    for num, key, label in START_SLOTS:
        if cleaned in (num, key):
            return num, key, label
    return None

def _delete_start_slot_by_num(target_num: str):
    found = _slot_by_key_or_num(target_num)
    if not found:
        return None, "invalid"
    num, key, label = found
    cfg = get_bot_config()
    if not cfg.get(f"{key}_enabled", True):
        return label, "already_off"
    config_collection.update_one(
        {"type": "welcome_config"},
        {"$set": {"type": "welcome_config", f"{key}_enabled": False}},
        upsert=True
    )
    return label, "deleted"

# --- ADMIN COMMAND: /addbutton ---
async def cmd_addbutton(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    keyboard = []
    lines = ["🔘 **Add Custom Button to Post**\n\nKis post ke saath naya button add karna hai uska number ya button chunein:\n"]
    for num, key, label in START_SLOTS:
        lines.append(f"• **`{num}`** — {label}")
        keyboard.append([InlineKeyboardButton(f"{num}. {label}", callback_data=f"addbtn_slot_{key}")])
    keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="addbtn_cancel")])

    admin_states.update_one(
        {"admin_id": user_id},
        {"$set": {"mode": "ADD_BTN_SLOT"}},
        upsert=True
    )
    lines.append("\n*(Number `1-4` likhein, button dabayein, ya `/cancel` karein)*")
    await update.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

# --- ADMIN COMMAND: /deletebutton ---
async def cmd_deletebutton(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    btn_links = get_button_links()
    bot_info = await context.bot.get_me()
    gift_start_link = f"https://t.me/{bot_info.username}?start=claim_gift"
    active_buttons = get_all_active_post_buttons(btn_links, gift_start_link)

    if not active_buttons:
        await update.message.reply_text("📭 Posts ke saath abhi koi active button nahi hai. Naya button add karne ke liye `/addbutton` likhein.", parse_mode="Markdown")
        return

    if context.args:
        try:
            idx = int(context.args[0])
        except ValueError:
            await update.message.reply_text("⚠️ Kripya valid button number likhein, jaise `/deletebutton 1`.")
            return

        if idx < 1 or idx > len(active_buttons):
            await update.message.reply_text(f"⚠️ Galat number! `1` se `{len(active_buttons)}` ke beech ka number likhein.", parse_mode="Markdown")
            return

        chosen = active_buttons[idx - 1]
        if chosen["kind"] == "builtin":
            disabled_keys = list(dict.fromkeys((btn_links.get("disabled_builtin_keys") or []) + [chosen["key"]]))
            btn_config_collection.update_one(
                {"type": "btn_config"},
                {"$set": {"type": "btn_config", "disabled_builtin_keys": disabled_keys}},
                upsert=True
            )
        else:
            custom_buttons_collection.delete_one({"btn_id": chosen["btn_id"]})

        await update.message.reply_text(
            f"✅ Button **`{idx}`** (**{chosen['label']}** — *{chosen['slot_label']}*) delete ho gaya hai.",
            parse_mode="Markdown"
        )
        return

    lines = ["🗑 **Posts Ke Saath Lage Buttons List:**\n"]
    for i, b in enumerate(active_buttons, start=1):
        lines.append(f"• **`{i}`** — **{b['label']}** (*{b['slot_label']}*)\n  `{b['url']}`")
    lines.append("\nKisi button ko delete karne ke liye likhein: `/deletebutton <number>` (jaise `/deletebutton 1`)")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

# --- ADMIN COMMAND: /add ---
async def cmd_add(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    cfg = get_bot_config()
    keyboard = []
    lines = ["➕ **`/start` Post Add / Set Mode**\n\nKis post/slot ko add ya update karna hai uska number ya button chunein:\n"]
    for num, key, label in START_SLOTS:
        status = "ON ✅" if cfg.get(f"{key}_enabled", True) else "OFF ❌"
        lines.append(f"• **`{num}`** — {label} (`{status}`)")
        keyboard.append([InlineKeyboardButton(f"{num}. {label} ({status})", callback_data=f"addslot_{key}")])
    keyboard.append([InlineKeyboardButton("❌ Cancel", callback_data="addslot_cancel")])

    admin_states.update_one(
        {"admin_id": user_id},
        {"$set": {"mode": "ADD_SLOT_PICK"}},
        upsert=True
    )
    lines.append("\n*(Number `1-4` likhein, button dabayein, ya `/cancel` karein)*")
    await update.message.reply_text("\n".join(lines), reply_markup=InlineKeyboardMarkup(keyboard), parse_mode="Markdown")

# --- ADMIN COMMAND: /delete ---
async def cmd_delete(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    if context.args:
        label, status = _delete_start_slot_by_num(context.args[0])
        if status == "deleted":
            await update.message.reply_text(f"✅ **`{label}`** `/start` se delete (OFF) kar diya gaya hai. Wapas add karne ke liye `/add` use karein.", parse_mode="Markdown")
        elif status == "already_off":
            await update.message.reply_text(f"⚠️ **`{label}`** pehle se hi OFF/deleted hai.", parse_mode="Markdown")
        else:
            await update.message.reply_text("⚠️ Galat number! `/delete 1`, `/delete 2`, `/delete 3`, ya `/delete 4` likhein.")
        return

    cfg = get_bot_config()
    active_items = [(num, key, label) for num, key, label in START_SLOTS if cfg.get(f"{key}_enabled", True)]

    if not active_items:
        await update.message.reply_text("📭 `/start` mein abhi koi active post nahi bacha. Naya post add karne ke liye `/add` likhein.")
        return

    lines = ["🗑 **`/start` Active Posts List:**\n"]
    for num, key, label in active_items:
        msg_id = cfg.get(f"{key}_msg_id")
        lines.append(f"• **`{num}`** — {label} (Msg ID: `{msg_id}`)")
    lines.append("\nKisi post ko delete karne ke liye likhein: `/delete <number>` (jaise `/delete 3`)")
    await update.message.reply_text("\n".join(lines), parse_mode="Markdown")

# --- ADMIN COMMAND: /update ---
async def cmd_update(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    admin_states.update_one(
        {"admin_id": user_id},
        {"$set": {"mode": "UPDATE_FLOW", "step": "VIDEO", "temp_data": {}}},
        upsert=True
    )
    await update.message.reply_text("⚙️ **Welcome Content Update Mode Started!**\n\n**Step 1:** Naya **Video Message** bhejein ya forward karein:\n\n*(Kahi bhi **done** likhne par itna update save ho jayega)*", parse_mode="Markdown")

# --- ADMIN COMMAND: /updatebutton ---
async def cmd_updatebutton(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    links = get_button_links()
    keyboard = [
        [InlineKeyboardButton("1️⃣ VIP Channel Link", callback_data="btn_vip_url")],
        [InlineKeyboardButton("2️⃣ Registration Link", callback_data="btn_reg_url")],
        [InlineKeyboardButton("3️⃣ Loss Recovery Link", callback_data="btn_recovery_url")],
        [InlineKeyboardButton("❌ Cancel", callback_data="btn_cancel")]
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)

    await update.message.reply_text(
        "🔘 **Button Link Update Menu**\n\n"
        "Jiss button ka Link/CTA change karna hai us par click karein:\n\n"
        f"• **VIP Channel Link:** `{links['vip_url']}`\n"
        f"• **Registration Link:** `{links['reg_url']}`\n"
        f"• **Recovery Link:** `{links['recovery_url']}`",
        reply_markup=reply_markup,
        parse_mode="Markdown"
    )

# --- CALLBACK QUERY HANDLER FOR BUTTON UPDATE & /add SLOT & /addbutton ---
async def handle_button_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    if user_id not in ADMIN_IDS:
        return

    data = query.data

    if data == "addbtn_cancel":
        admin_states.delete_one({"admin_id": user_id})
        await query.edit_message_text("❌ Add button cancel kar diya gaya.")
        return

    if data.startswith("addbtn_slot_"):
        slot_key = data.replace("addbtn_slot_", "", 1)
        matched = next((item for item in START_SLOTS if item[1] == slot_key), None)
        if not matched:
            return
        _, key, label = matched
        admin_states.update_one(
            {"admin_id": user_id},
            {"$set": {"mode": "ADD_BTN_TEXT", "slot_key": key, "slot_label": label}},
            upsert=True
        )
        await query.edit_message_text(
            f"✏️ **`{label}`** ke button ka **Text / Name** bhejein:\n*(Cancel karne ke liye `/cancel` likhein)*",
            parse_mode="Markdown"
        )
        return

    if data.startswith("addslot_"):
        if data == "addslot_cancel":
            admin_states.delete_one({"admin_id": user_id})
            await query.edit_message_text("❌ Add post cancel kar diya gaya.")
            return
        slot_key = data.replace("addslot_", "", 1)
        matched = next((item for item in START_SLOTS if item[1] == slot_key), None)
        if not matched:
            return
        _, key, label = matched
        admin_states.update_one(
            {"admin_id": user_id},
            {"$set": {"mode": "ADD_SLOT_CONTENT", "slot_key": key, "slot_label": label}},
            upsert=True
        )
        await query.edit_message_text(
            f"📩 **`{label}`** ke liye naya message/media bhejein ya forward karein:\n*(Cancel karne ke liye `/cancel` likhein)*",
            parse_mode="Markdown"
        )
        return

    if data == "btn_cancel":
        admin_states.delete_one({"admin_id": user_id})
        await query.edit_message_text("❌ Button update cancel kar diya gaya.")
        return

    target_key = data.replace("btn_", "")
    admin_states.update_one(
        {"admin_id": user_id},
        {"$set": {"mode": "UPDATE_BTN_FLOW", "target_key": target_key}},
        upsert=True
    )

    labels = {
        "vip_url": "VIP Channel Link",
        "reg_url": "Registration Link",
        "recovery_url": "Loss Recovery Link"
    }

    await query.edit_message_text(
        f"✏️ **Updating {labels.get(target_key, 'Button Link')}**\n\n"
        "Kripya naya Link (URL) bhejien:\n"
        "*(Link bhejne ke baad chat me **done** likhein)*",
        parse_mode="Markdown"
    )

# --- ADMIN COMMAND: /cancel ---
async def cmd_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    admin_states.delete_one({"admin_id": user_id})
    await update.message.reply_text("❌ Flow cancel kar diya gaya hai.")

# --- SAVE PARTIAL DATA FUNCTION ---
def save_updates_to_db(temp_data):
    current_cfg = get_bot_config()
    update_dict = {"type": "welcome_config"}

    update_dict["video_chat_id"] = temp_data.get("video_chat_id", current_cfg.get("video_chat_id", DEFAULT_SOURCE_CHAT_ID))
    update_dict["video_msg_id"] = temp_data.get("video_msg_id", current_cfg.get("video_msg_id", 6))
    update_dict["video_enabled"] = current_cfg.get("video_enabled", True)

    update_dict["apk_chat_id"] = temp_data.get("apk_chat_id", current_cfg.get("apk_chat_id", DEFAULT_SOURCE_CHAT_ID))
    update_dict["apk_msg_id"] = temp_data.get("apk_msg_id", current_cfg.get("apk_msg_id", 9214))
    update_dict["apk_enabled"] = current_cfg.get("apk_enabled", True)

    update_dict["new_post_chat_id"] = temp_data.get("new_post_chat_id", current_cfg.get("new_post_chat_id", DEFAULT_SOURCE_CHAT_ID))
    update_dict["new_post_msg_id"] = temp_data.get("new_post_msg_id", current_cfg.get("new_post_msg_id", 9212))
    update_dict["new_post_enabled"] = current_cfg.get("new_post_enabled", True)

    update_dict["audio_chat_id"] = temp_data.get("audio_chat_id", current_cfg.get("audio_chat_id", DEFAULT_SOURCE_CHAT_ID))
    update_dict["audio_msg_id"] = temp_data.get("audio_msg_id", current_cfg.get("audio_msg_id", 12))
    update_dict["audio_enabled"] = current_cfg.get("audio_enabled", True)

    config_collection.update_one(
        {"type": "welcome_config"},
        {"$set": update_dict},
        upsert=True
    )

# --- ADMIN MESSAGE HANDLER ---
async def handle_admin_messages(update: Update, context: ContextTypes.DEFAULT_TYPE):
    msg = update.message
    if not msg:
        return

    user_id = update.effective_user.id
    if user_id not in ADMIN_IDS:
        return

    state = admin_states.find_one({"admin_id": user_id})

    # A1. /addbutton SLOT SELECTION BY TEXT
    if state and state.get("mode") == "ADD_BTN_SLOT":
        text = msg.text.strip() if msg.text else ""
        matched = _slot_by_key_or_num(text)
        if not matched:
            await msg.reply_text("⚠️ Kripya `1`, `2`, `3`, ya `4` likhein, upar button dabayein, ya `/cancel` karein.", parse_mode="Markdown")
            return
        _, key, label = matched
        admin_states.update_one(
            {"admin_id": user_id},
            {"$set": {"mode": "ADD_BTN_TEXT", "slot_key": key, "slot_label": label}},
            upsert=True
        )
        await msg.reply_text(
            f"✏️ **`{label}`** ke button ka **Text / Name** bhejein:\n*(Cancel karne ke liye `/cancel` likhein)*",
            parse_mode="Markdown"
        )
        return

    # A2. /addbutton BUTTON TEXT CAPTURE
    if state and state.get("mode") == "ADD_BTN_TEXT":
        btn_text = msg.text.strip() if msg.text else ""
        if not btn_text:
            await msg.reply_text("⚠️ Kripya button ka text bhejein.")
            return
        admin_states.update_one(
            {"admin_id": user_id},
            {"$set": {"mode": "ADD_BTN_URL", "btn_text": btn_text}},
            upsert=True
        )
        await msg.reply_text(
            f"🔗 Button Text: **{btn_text}**\n\nAb button ka **Link (URL)** (`https://...`) bhejein:\n*(Cancel karne ke liye `/cancel` likhein)*",
            parse_mode="Markdown"
        )
        return

    # A3. /addbutton BUTTON URL CAPTURE & SAVE
    if state and state.get("mode") == "ADD_BTN_URL":
        btn_url = msg.text.strip() if msg.text else ""
        if not (btn_url.startswith("http://") or btn_url.startswith("https://")):
            await msg.reply_text("⚠️ Kripya valid URL/Link (`https://...`) bhejein.", parse_mode="Markdown")
            return

        slot_key = state.get("slot_key")
        slot_label = state.get("slot_label", slot_key)
        btn_text = state.get("btn_text")
        btn_id = get_next_custom_btn_id()

        custom_buttons_collection.insert_one({
            "btn_id": btn_id,
            "slot_key": slot_key,
            "text": btn_text,
            "url": btn_url
        })
        admin_states.delete_one({"admin_id": user_id})
        await msg.reply_text(
            f"✅ **Button Added!**\n\n"
            f"🆔 Button ID: `{btn_id}`\n"
            f"📌 Post: **{slot_label}**\n"
            f"🔘 Text: **{btn_text}**\n"
            f"🔗 URL: `{btn_url}`",
            parse_mode="Markdown"
        )
        return

    # B1. /add SLOT SELECTION BY TEXT
    if state and state.get("mode") == "ADD_SLOT_PICK":
        text = msg.text.strip() if msg.text else ""
        matched = _slot_by_key_or_num(text)
        if not matched:
            await msg.reply_text("⚠️ Kripya `1`, `2`, `3`, ya `4` likhein, upar button dabayein, ya `/cancel` karein.", parse_mode="Markdown")
            return
        _, key, label = matched
        admin_states.update_one(
            {"admin_id": user_id},
            {"$set": {"mode": "ADD_SLOT_CONTENT", "slot_key": key, "slot_label": label}},
            upsert=True
        )
        await msg.reply_text(
            f"📩 **`{label}`** ke liye naya message/media bhejein ya forward karein:\n*(Cancel karne ke liye `/cancel` likhein)*",
            parse_mode="Markdown"
        )
        return

    # B2. /add SLOT CONTENT CAPTURE
    if state and state.get("mode") == "ADD_SLOT_CONTENT":
        key = state.get("slot_key")
        label = state.get("slot_label", key)
        config_collection.update_one(
            {"type": "welcome_config"},
            {
                "$set": {
                    "type": "welcome_config",
                    f"{key}_chat_id": msg.chat_id,
                    f"{key}_msg_id": msg.message_id,
                    f"{key}_enabled": True,
                }
            },
            upsert=True
        )
        admin_states.delete_one({"admin_id": user_id})
        await msg.reply_text(
            f"✅ **`{label}`** (`/start`) mein add/update ho gaya hai! Ab `/start` karke check kar sakte hain.",
            parse_mode="Markdown"
        )
        return

    # 1. BUTTON UPDATE FLOW
    if state and state.get("mode") == "UPDATE_BTN_FLOW":
        text = msg.text.strip() if msg.text else ""
        target_key = state.get("target_key")

        if text.lower() == "/cancel":
            admin_states.delete_one({"admin_id": user_id})
            await msg.reply_text("❌ Button link update cancel ho gaya.")
            return

        if text.lower() in ["done", "/done"]:
            new_url = state.get("new_url")
            if not new_url:
                await msg.reply_text("⚠️ Aapne koi naya Link bhejha hi nahi! Flow cancel kar diya gaya.")
            else:
                current_btn_cfg = get_button_links()
                disabled_keys = [k for k in (current_btn_cfg.get("disabled_builtin_keys") or []) if k != target_key]
                btn_config_collection.update_one(
                    {"type": "btn_config"},
                    {"$set": {"type": "btn_config", target_key: new_url, "disabled_builtin_keys": disabled_keys}},
                    upsert=True
                )
                await msg.reply_text("🎉 **Buttons Configuration Updated Successfully!**\nAb se naye link ke saath buttons bheje jayenge.")
            admin_states.delete_one({"admin_id": user_id})
            return

        if text.startswith("http://") or text.startswith("https://"):
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"new_url": text}}
            )
            await msg.reply_text(f"✅ Naya Link Received: `{text}`\n\nIs link ko save karne ke liye **done** likhein.", parse_mode="Markdown")
        else:
            await msg.reply_text("⚠️ Kripya valid URL/Link (https://...) bhejein.")
        return

    # 2. MESSAGE UPDATE FLOW
    if state and state.get("mode") == "UPDATE_FLOW":
        text = msg.text.strip() if msg.text else ""
        step = state.get("step")
        temp_data = state.get("temp_data", {})

        if text.lower() == "/cancel":
            admin_states.delete_one({"admin_id": user_id})
            await msg.reply_text("❌ Update cancel ho gaya.")
            return

        if text.lower() in ["done", "/done"]:
            if not temp_data:
                await msg.reply_text("⚠️ Aapne abhi tak koi naya message nahi bheja hai! Update cancel kar diya gaya.")
            else:
                save_updates_to_db(temp_data)
                await msg.reply_text("🎉 **Update Done!**\nAb aap /start karke test kar sakte hain.")
            admin_states.delete_one({"admin_id": user_id})
            return

        chat_id = msg.chat_id
        msg_id = msg.message_id

        if step == "VIDEO":
            temp_data["video_chat_id"] = chat_id
            temp_data["video_msg_id"] = msg_id
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "APK", "temp_data": temp_data}}
            )
            await msg.reply_text("✅ Video Captured!\n\n**Step 2:** Ab **APK File** Message bhejein ya forward karein:\n*(Aap **done** likh kar sirf video update kar sakte hain)*", parse_mode="Markdown")
            return

        elif step == "APK":
            temp_data["apk_chat_id"] = chat_id
            temp_data["apk_msg_id"] = msg_id
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "POST", "temp_data": temp_data}}
            )
            await msg.reply_text("✅ APK File Captured!\n\n**Step 3:** Ab **Nayi Post** Message bhejein ya forward karein:\n*(Bas **done** likh kar save kar sakte hain)*", parse_mode="Markdown")
            return

        elif step == "POST":
            temp_data["new_post_chat_id"] = chat_id
            temp_data["new_post_msg_id"] = msg_id
            admin_states.update_one(
                {"admin_id": user_id},
                {"$set": {"step": "AUDIO", "temp_data": temp_data}}
            )
            await msg.reply_text("✅ Post Captured!\n\n**Step 4:** Ab **Audio Note** Message bhejein ya forward karein:\n*(Bas **done** likh kar save kar sakte hain)*", parse_mode="Markdown")
            return

        elif step == "AUDIO":
            temp_data["audio_chat_id"] = chat_id
            temp_data["audio_msg_id"] = msg_id
            
            save_updates_to_db(temp_data)
            admin_states.delete_one({"admin_id": user_id})
            await msg.reply_text("🎉 **Update Done!**\nSaare messages update ho chuke hain! Ab aap /start karke test kar sakte hain.")
            return

    # Normal Broadcast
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
    app.add_handler(CommandHandler("add", cmd_add))
    app.add_handler(CommandHandler("delete", cmd_delete))
    app.add_handler(CommandHandler("addbutton", cmd_addbutton))
    app.add_handler(CommandHandler("deletebutton", cmd_deletebutton))
    app.add_handler(CommandHandler("update", cmd_update))
    app.add_handler(CommandHandler("updatebutton", cmd_updatebutton))
    app.add_handler(CommandHandler("cancel", cmd_cancel))
    
    app.add_handler(CallbackQueryHandler(handle_button_callback))
    app.add_handler(ChatJoinRequestHandler(handle_join_request))
    app.add_handler(MessageHandler(filters.User(ADMIN_IDS) & ~filters.COMMAND, handle_admin_messages))

    logger.info("Bot application built successfully. Starting polling...")
    
    await app.initialize()
    await app.start()
    await app.updater.start_polling(drop_pending_updates=True)
    
    await asyncio.Event().wait()

def main():
    Thread(target=run_web_server, daemon=True).start()
    try:
        asyncio.run(run_bot())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Bot stopped.")

if __name__ == "__main__":
    main()
