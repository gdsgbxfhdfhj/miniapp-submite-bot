"""
Mini App Submission Bot for Telegram
File: miniapp_submit_bot.py

Features:
- Conversation-based submission flow for developers
- Stores submissions in SQLite (id, name, link, description, genre, developer, media_file_id, status, created_at)
- Forwards submissions to ADMIN_CHAT_ID (a private admin group) with Approve / Reject inline buttons
- When approved, posts a formatted announcement to CHANNEL_ID (the channel @MiniAppGamesHub)
- Admins can also approve/reject via inline buttons in the admin group

Requirements:
- python 3.8+
- python-telegram-bot (tested on v13.x)

Install:
    pip install python-telegram-bot==13.17

Configuration (environment variables):
- BOT_TOKEN: Telegram bot token from BotFather
- ADMIN_CHAT_ID: numeric chat id of admin group (or your user id for single-admin)
- CHANNEL_ID: @username or numeric id of your channel (e.g. -1001234567890)

Run:
    export BOT_TOKEN="123:ABC..."
    export ADMIN_CHAT_ID="-100..."
    export CHANNEL_ID="@MiniAppGamesHub"
    python miniapp_submit_bot.py

"""

import os
import logging
import sqlite3
import html
from datetime import datetime
from functools import wraps

from telegram import (
    Bot,
    Update,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
    ParseMode,
)
from telegram.ext import (
    Updater,
    CommandHandler,
    MessageHandler,
    Filters,
    ConversationHandler,
    CallbackContext,
    CallbackQueryHandler,
)

# ---- CONFIG ----
BOT_TOKEN = os.getenv("BOT_TOKEN")
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID")  # string, e.g. -1001234567890
CHANNEL_ID = os.getenv("CHANNEL_ID")  # e.g. @MiniAppGamesHub or -100...
DB_PATH = os.getenv("DB_PATH", "submissions.db")

if not BOT_TOKEN:
    raise RuntimeError("Please set BOT_TOKEN environment variable")
if not ADMIN_CHAT_ID:
    raise RuntimeError("Please set ADMIN_CHAT_ID environment variable")
if not CHANNEL_ID:
    raise RuntimeError("Please set CHANNEL_ID environment variable")

# ---- Logging ----
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# ---- Database helpers ----
def init_db():
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        '''CREATE TABLE IF NOT EXISTS submissions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT,
            link TEXT,
            description TEXT,
            genre TEXT,
            developer TEXT,
            media_file_id TEXT,
            media_type TEXT,
            submitter_username TEXT,
            status TEXT DEFAULT 'pending',
            created_at TEXT
        )'''
    )
    conn.commit()
    conn.close()

def insert_submission(data: dict) -> int:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        'INSERT INTO submissions (name, link, description, genre, developer, media_file_id, media_type, submitter_username, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)',
        (
            data.get('name'),
            data.get('link'),
            data.get('description'),
            data.get('genre'),
            data.get('developer'),
            data.get('media_file_id'),
            data.get('media_type'),
            data.get('submitter_username'),
            datetime.utcnow().isoformat(),
        )
    )
    sub_id = cur.lastrowid
    conn.commit()
    conn.close()
    return sub_id

def update_submission_status(sub_id: int, status: str):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute('UPDATE submissions SET status = ? WHERE id = ?', (status, sub_id))
    conn.commit()
    conn.close()

def get_submission(sub_id: int) -> dict:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute('SELECT id, name, link, description, genre, developer, media_file_id, media_type, submitter_username, status, created_at FROM submissions WHERE id = ?', (sub_id,))
    row = cur.fetchone()
    conn.close()
    if not row:
        return None
    keys = ['id','name','link','description','genre','developer','media_file_id','media_type','submitter_username','status','created_at']
    return dict(zip(keys,row))

# ---- Conversation states ----
(
    NAME,
    LINK,
    DESCRIPTION,
    GENRE,
    MEDIA,
    DEVELOPER,
    CONFIRM,
) = range(7)

# ---- Helpers ----
def restricted(func):
    @wraps(func)
    def wrapped(update: Update, context: CallbackContext, *args, **kwargs):
        user_id = str(update.effective_user.id)
        if user_id != ADMIN_CHAT_ID and str(update.effective_chat.id) != ADMIN_CHAT_ID:
            logger.warning("Unauthorized access denied for %s.", user_id)
            update.message.reply_text("You are not authorized to use this command.")
            return
        return func(update, context, *args, **kwargs)
    return wrapped

# ---- Bot handlers ----

def start(update: Update, context: CallbackContext):
    text = (
        "👋 Welcome to Mini App Games Hub Submission Bot!\n\n"
        "If you're a Mini App developer, you can submit your game here.\n"
        "We will review submissions and feature the best ones on the channel.\n\n"
        "To start, send /submit"
    )
    update.message.reply_text(text)


def submit_start(update: Update, context: CallbackContext):
    update.message.reply_text("Great! What's the *name* of your game?", parse_mode=ParseMode.MARKDOWN)
    return NAME


def name_received(update: Update, context: CallbackContext):
    context.user_data['name'] = update.message.text.strip()
    update.message.reply_text("Send the Mini App link (example: t.me/YourBot?startapp=...)")
    return LINK


def link_received(update: Update, context: CallbackContext):
    context.user_data['link'] = update.message.text.strip()
    update.message.reply_text("Write a short description (1-2 sentences).")
    return DESCRIPTION


def description_received(update: Update, context: CallbackContext):
    context.user_data['description'] = update.message.text.strip()
    reply_keyboard = [['Casual','Puzzle','Arcade'],['RPG','Strategy','Other']]
    update.message.reply_text("Choose a genre:", reply_markup=ReplyKeyboardMarkup(reply_keyboard, one_time_keyboard=True))
    return GENRE


def genre_received(update: Update, context: CallbackContext):
    context.user_data['genre'] = update.message.text.strip()
    update.message.reply_text("Send a screenshot or short video (or send /skip to continue without media).")
    return MEDIA


def media_received(update: Update, context: CallbackContext):
    media_file_id = None
    media_type = None
    if update.message.photo:
        media_type = 'photo'
        media_file_id = update.message.photo[-1].file_id
    elif update.message.video:
        media_type = 'video'
        media_file_id = update.message.video.file_id
    else:
        update.message.reply_text("Please send a photo or video, or /skip.")
        return MEDIA

    context.user_data['media_file_id'] = media_file_id
    context.user_data['media_type'] = media_type
    update.message.reply_text("What's the developer / studio name? (or your name)")
    return DEVELOPER


def skip_media(update: Update, context: CallbackContext):
    context.user_data['media_file_id'] = None
    context.user_data['media_type'] = None
    update.message.reply_text("What's the developer / studio name? (or your name)")
    return DEVELOPER


def developer_received(update: Update, context: CallbackContext):
    context.user_data['developer'] = update.message.text.strip()

    # Summary & confirm
    s = context.user_data
    summary = (
        f"Please confirm your submission:\n\n"
        f"Name: {html.escape(s.get('name',''))}\n"
        f"Link: {html.escape(s.get('link',''))}\n"
        f"Genre: {html.escape(s.get('genre',''))}\n"
        f"Developer: {html.escape(s.get('developer',''))}\n"
        f"Description: {html.escape(s.get('description',''))}\n"
    )
    update.message.reply_text(summary)
    update.message.reply_text("Send /confirm to submit or /cancel to abort.")
    return CONFIRM


def confirm_received(update: Update, context: CallbackContext):
    s = context.user_data
    payload = {
        'name': s.get('name'),
        'link': s.get('link'),
        'description': s.get('description'),
        'genre': s.get('genre'),
        'developer': s.get('developer'),
        'media_file_id': s.get('media_file_id'),
        'media_type': s.get('media_type'),
        'submitter_username': update.effective_user.username or str(update.effective_user.id),
    }
    sub_id = insert_submission(payload)

    # send to admin group
    admin_text = (
        f"📨 New Game Submission (ID: {sub_id})\n\n"
        f"🎮 *Name:* {html.escape(payload['name'])}\n"
        f"🔗 *Link:* {html.escape(payload['link'])}\n"
        f"🧾 *Genre:* {html.escape(payload['genre'])}\n"
        f"👤 *Developer:* {html.escape(payload['developer'])}\n"
        f"📝 *Description:* {html.escape(payload['description'])}\n"
        f"👤 *Submitter:* @{payload['submitter_username']}\n"
    )

    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton('✅ Approve', callback_data=f'approve:{sub_id}'), InlineKeyboardButton('❌ Reject', callback_data=f'reject:{sub_id}')]
    ])

    bot = context.bot
    if payload['media_file_id'] and payload['media_type'] == 'photo':
        bot.send_photo(chat_id=ADMIN_CHAT_ID, photo=payload['media_file_id'], caption=admin_text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)
    elif payload['media_file_id'] and payload['media_type'] == 'video':
        bot.send_video(chat_id=ADMIN_CHAT_ID, video=payload['media_file_id'], caption=admin_text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)
    else:
        bot.send_message(chat_id=ADMIN_CHAT_ID, text=admin_text, parse_mode=ParseMode.MARKDOWN, reply_markup=keyboard)

    update.message.reply_text("✅ Your submission has been sent for review. We'll notify you if it's approved.")
    context.user_data.clear()
    return ConversationHandler.END


def cancel(update: Update, context: CallbackContext):
    update.message.reply_text('Submission canceled.')
    context.user_data.clear()
    return ConversationHandler.END


def button_callback(update: Update, context: CallbackContext):
    query = update.callback_query
    query.answer()
    data = query.data
    bot = context.bot

    if data.startswith('approve:'):
        sub_id = int(data.split(':',1)[1])
        sub = get_submission(sub_id)
        if not sub:
            query.edit_message_text('Submission not found.')
            return
        if sub['status'] == 'approved':
            query.edit_message_text('Already approved.')
            return
        update_submission_status(sub_id, 'approved')

        # Post to channel
        caption = (
            f"🎮 *{html.escape(sub['name'])}*\n"
            f"🔗 {html.escape(sub['link'])}\n"
            f"*Genre:* {html.escape(sub['genre'])}\n"
            f"*Developer:* {html.escape(sub['developer'])}\n\n"
            f"{html.escape(sub['description'])}\n"
            f"#MiniApp #TelegramGame"
        )
        if sub['media_file_id'] and sub['media_type'] == 'photo':
            bot.send_photo(chat_id=CHANNEL_ID, photo=sub['media_file_id'], caption=caption, parse_mode=ParseMode.MARKDOWN)
        elif sub['media_file_id'] and sub['media_type'] == 'video':
            bot.send_video(chat_id=CHANNEL_ID, video=sub['media_file_id'], caption=caption, parse_mode=ParseMode.MARKDOWN)
        else:
            bot.send_message(chat_id=CHANNEL_ID, text=caption, parse_mode=ParseMode.MARKDOWN)

        query.edit_message_text(f"✅ Submission {sub_id} approved and posted to channel.")

    elif data.startswith('reject:'):
        sub_id = int(data.split(':',1)[1])
        sub = get_submission(sub_id)
        if not sub:
            query.edit_message_text('Submission not found.')
            return
        update_submission_status(sub_id, 'rejected')
        query.edit_message_text(f"❌ Submission {sub_id} has been rejected.")

# Admin convenience commands
@restricted
def list_pending(update: Update, context: CallbackContext):
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("SELECT id, name, developer, created_at FROM submissions WHERE status = 'pending' ORDER BY id DESC LIMIT 50")
    rows = cur.fetchall()
    conn.close()
    if not rows:
        update.message.reply_text('No pending submissions.')
        return
    text = 'Pending submissions:\n'
    for r in rows:
        text += f"ID {r[0]} — {r[1]} by {r[2]} (submitted {r[3]})\n"
    update.message.reply_text(text)

@restricted
def approve_cmd(update: Update, context: CallbackContext):
    if not context.args:
        update.message.reply_text('Usage: /approve <submission_id>')
        return
    try:
        sub_id = int(context.args[0])
    except ValueError:
        update.message.reply_text('Invalid id')
        return
    sub = get_submission(sub_id)
    if not sub:
        update.message.reply_text('Submission not found')
        return
    if sub['status'] == 'approved':
        update.message.reply_text('Already approved')
        return
    update_submission_status(sub_id, 'approved')
    # post to channel (same logic as in callback)
    caption = (
        f"🎮 *{html.escape(sub['name'])}*\n"
        f"🔗 {html.escape(sub['link'])}\n"
        f"*Genre:* {html.escape(sub['genre'])}\n"
        f"*Developer:* {html.escape(sub['developer'])}\n\n"
        f"{html.escape(sub['description'])}\n"
        f"#MiniApp #TelegramGame"
    )
    bot = context.bot
    if sub['media_file_id'] and sub['media_type'] == 'photo':
        bot.send_photo(chat_id=CHANNEL_ID, photo=sub['media_file_id'], caption=caption, parse_mode=ParseMode.MARKDOWN)
    elif sub['media_file_id'] and sub['media_type'] == 'video':
        bot.send_video(chat_id=CHANNEL_ID, video=sub['media_file_id'], caption=caption, parse_mode=ParseMode.MARKDOWN)
    else:
        bot.send_message(chat_id=CHANNEL_ID, text=caption, parse_mode=ParseMode.MARKDOWN)
    update.message.reply_text(f'Approved and posted submission {sub_id}.')

@restricted
def reject_cmd(update: Update, context: CallbackContext):
    if not context.args:
        update.message.reply_text('Usage: /reject <submission_id> [reason]')
        return
    try:
        sub_id = int(context.args[0])
    except ValueError:
        update.message.reply_text('Invalid id')
        return
    reason = ' '.join(context.args[1:]) if len(context.args) > 1 else None
    update_submission_status(sub_id, 'rejected')
    update.message.reply_text(f'Rejected submission {sub_id}.')
    if reason:
        context.bot.send_message(chat_id=ADMIN_CHAT_ID, text=f'Reason: {reason}')

# ---- Main ----

def main():
    init_db()
    updater = Updater(token=BOT_TOKEN, use_context=True)
    dp = updater.dispatcher

    conv = ConversationHandler(
        entry_points=[CommandHandler('submit', submit_start)],
        states={
            NAME: [MessageHandler(Filters.text & ~Filters.command, name_received)],
            LINK: [MessageHandler(Filters.text & ~Filters.command, link_received)],
            DESCRIPTION: [MessageHandler(Filters.text & ~Filters.command, description_received)],
            GENRE: [MessageHandler(Filters.text & ~Filters.command, genre_received)],
            MEDIA: [MessageHandler(Filters.photo | Filters.video, media_received), CommandHandler('skip', skip_media)],
            DEVELOPER: [MessageHandler(Filters.text & ~Filters.command, developer_received)],
            CONFIRM: [CommandHandler('confirm', confirm_received), CommandHandler('cancel', cancel)],
        },
        fallbacks=[CommandHandler('cancel', cancel)],
        allow_reentry=True,
    )

    dp.add_handler(CommandHandler('start', start))
    dp.add_handler(conv)
    dp.add_handler(CallbackQueryHandler(button_callback))
    dp.add_handler(CommandHandler('pending', list_pending))
    dp.add_handler(CommandHandler('approve', approve_cmd))
    dp.add_handler(CommandHandler('reject', reject_cmd))

    logger.info('Bot starting...')
    updater.start_polling()
    updater.idle()

if __name__ == '__main__':
    main()
