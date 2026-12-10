
import os
import sqlite3
import asyncio
import logging
import time

from pathlib import Path
from contextlib import contextmanager
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from telegram import Update, BotCommand
from telegram.ext import (
    Application,
    CommandHandler,
    ContextTypes,
)

# =====================================
# CONFIGURATION
# =====================================

TOKEN = os.getenv("TELEGRAM_BOT_TOKEN")

TIMEZONE = ZoneInfo("Asia/Phnom_Penh")

DB_PATH = Path(__file__).with_name("tasks.db")

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger(__name__)


# =====================================
# DATABASE
# =====================================

@contextmanager
def connect_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row

    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with connect_db() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS tasks (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                chat_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                due_ts REAL NOT NULL,
                completed INTEGER DEFAULT 0,
                notified_15 INTEGER DEFAULT 0,
                notified_due INTEGER DEFAULT 0
            )
        """)


def insert_task(chat_id, title, due_ts):
    with connect_db() as conn:
        cursor = conn.execute("""
            INSERT INTO tasks (chat_id, title, due_ts)
            VALUES (?, ?, ?)
        """, (chat_id, title, due_ts))

        return cursor.lastrowid


def get_tasks(chat_id):
    with connect_db() as conn:
        return conn.execute("""
            SELECT * FROM tasks
            WHERE chat_id = ? AND completed = 0
            ORDER BY due_ts ASC
        """, (chat_id,)).fetchall()


def get_today_tasks(chat_id):
    now = datetime.now(TIMEZONE)

    start = now.replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()

    end = (
        now.replace(
            hour=0, minute=0, second=0, microsecond=0
        ) + timedelta(days=1)
    ).timestamp()

    with connect_db() as conn:
        return conn.execute("""
            SELECT * FROM tasks
            WHERE chat_id = ?
            AND completed = 0
            AND due_ts >= ?
            AND due_ts < ?
            ORDER BY due_ts ASC
        """, (chat_id, start, end)).fetchall()


def complete_task(chat_id, task_id):
    with connect_db() as conn:
        cursor = conn.execute("""
            UPDATE tasks
            SET completed = 1
            WHERE id = ?
            AND chat_id = ?
            AND completed = 0
        """, (task_id, chat_id))

        return cursor.rowcount > 0


def delete_task(chat_id, task_id):
    with connect_db() as conn:
        cursor = conn.execute("""
            DELETE FROM tasks
            WHERE id = ? AND chat_id = ?
        """, (task_id, chat_id))

        return cursor.rowcount > 0


def edit_task(chat_id, task_id, title, due_ts):
    with connect_db() as conn:
        cursor = conn.execute("""
            UPDATE tasks
            SET title = ?,
                due_ts = ?,
                notified_15 = 0,
                notified_due = 0
            WHERE id = ?
            AND chat_id = ?
            AND completed = 0
        """, (title, due_ts, task_id, chat_id))

        return cursor.rowcount > 0


def update_notification(task_id, field):
    if field not in ("notified_15", "notified_due"):
        raise ValueError("Invalid notification field")

    with connect_db() as conn:
        conn.execute(
            f"UPDATE tasks SET {field} = 1 WHERE id = ?",
            (task_id,)
        )


# =====================================
# FORMAT TASK
# =====================================

def format_task(task):
    due = datetime.fromtimestamp(
        task["due_ts"], TIMEZONE
    )

    return (
        f"#{task['id']} - {task['title']}\n"
        f"Date: {due.strftime('%d-%m-%Y')}\n"
        f"Time: {due.strftime('%I:%M %p')}"
    )


# =====================================
# START COMMAND
# =====================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "Hello! Welcome to NaTo Task Assistant.\n\n"
        "I can help you remember your tasks.\n\n"
        "Use /help to see all commands.\n\n"
        "Let's stay productive!"
    )


# =====================================
# HELP COMMAND
# =====================================

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message = (
        "YOUR TASK BOT COMMANDS\n\n"
        "/add DD-MM-YYYY HH:MM Task name\n"
        "Add a new task.\n\n"
        "/today\n"
        "Show today's tasks.\n\n"
        "/list\n"
        "Show upcoming tasks.\n\n"
        "/done ID\n"
        "Mark a task as completed.\n\n"
        "/delete ID\n"
        "Delete a task.\n\n"
        "/edit ID YYYY-MM-DD HH:MM New title\n"
        "Edit an existing task.\n\n"
        "/help\n"
        "Show this help message."
    )

    await update.message.reply_text(message)


# =====================================
# ADD TASK COMMAND
# =====================================

async def add_task_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args

    if len(args) < 3:
        await update.message.reply_text(
            "Usage:\n"
            "/add 2026-12-10 20:00 Study Java"
        )
        return

    try:
        due = datetime.strptime(
            args[0] + " " + args[1],
            "%Y-%m-%d %H:%M"
        ).replace(tzinfo=TIMEZONE)

        title = " ".join(args[2:]).strip()

        if not title:
            raise ValueError("Task name is required")

        if due.timestamp() <= time.time():
            await update.message.reply_text(
                "Please choose a future date and time."
            )
            return

        task_id = insert_task(
            update.effective_chat.id,
            title,
            due.timestamp()
        )

        await update.message.reply_text(
            "TASK ADDED SUCCESSFULLY!\n\n"
            f"Task ID: #{task_id}\n"
            f"Task: {title}\n"
            f"Date: {due.strftime('%d-%m-%Y')}\n"
            f"Time: {due.strftime('%I:%M %p')}\n\n"
            "I will remind you 15 minutes before "
            "and at the scheduled time."
        )

    except ValueError:
        await update.message.reply_text(
            "Invalid date or time.\n\n"
            "Example:\n"
            "/add 2026-12-10 20:00 Study Java"
        )


# =====================================
# TODAY COMMAND
# =====================================

async def today_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tasks = get_today_tasks(update.effective_chat.id)

    if not tasks:
        await update.message.reply_text(
            "You have no pending tasks today!"
        )
        return

    message = "YOUR TASKS TODAY\n\n"

    for task in tasks:
        due = datetime.fromtimestamp(
            task["due_ts"], TIMEZONE
        )

        message += (
            f"#{task['id']} - {task['title']}\n"
            f"Time: {due.strftime('%I:%M %p')}\n\n"
        )

    await update.message.reply_text(message)


# =====================================
# LIST COMMAND
# =====================================

async def list_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    tasks = get_tasks(update.effective_chat.id)

    if not tasks:
        await update.message.reply_text(
            "You have no upcoming tasks!"
        )
        return

    message = "YOUR UPCOMING TASKS\n\n"

    for task in tasks[:30]:
        message += format_task(task) + "\n\n"

    await update.message.reply_text(message)


# =====================================
# DONE COMMAND
# =====================================

async def done_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /done 1")
        return

    task_id = int(context.args[0])

    success = complete_task(
        update.effective_chat.id,
        task_id
    )

    if success:
        await update.message.reply_text(
            f"Task #{task_id} completed! Great job!"
        )
    else:
        await update.message.reply_text(
            "Task not found or already completed."
        )


# =====================================
# DELETE COMMAND
# =====================================

async def delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.args or not context.args[0].isdigit():
        await update.message.reply_text("Usage: /delete 1")
        return

    task_id = int(context.args[0])

    success = delete_task(
        update.effective_chat.id,
        task_id
    )

    if success:
        await update.message.reply_text(
            f"Task #{task_id} deleted successfully."
        )
    else:
        await update.message.reply_text(
            "Task not found."
        )


# =====================================
# EDIT COMMAND
# =====================================

async def edit_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    args = context.args

    if len(args) < 4 or not args[0].isdigit():
        await update.message.reply_text(
            "Usage:\n"
            "/edit 1 2026-12-10 21:00 Study Python"
        )
        return

    try:
        task_id = int(args[0])

        due = datetime.strptime(
            args[1] + " " + args[2],
            "%Y-%m-%d %H:%M"
        ).replace(tzinfo=TIMEZONE)

        title = " ".join(args[3:]).strip()

        if due.timestamp() <= time.time():
            await update.message.reply_text(
                "Please choose a future date and time."
            )
            return

        if not title:
            raise ValueError("Task name is required")

        success = edit_task(
            update.effective_chat.id,
            task_id,
            title,
            due.timestamp()
        )

        if success:
            await update.message.reply_text(
                f"Task #{task_id} updated successfully!"
            )
        else:
            await update.message.reply_text(
                "Task not found or already completed."
            )

    except ValueError:
        await update.message.reply_text(
            "Invalid date or time."
        )


# =====================================
# AUTOMATIC REMINDER SYSTEM
# =====================================

async def reminder_worker(app: Application):
    while True:
        try:
            now = time.time()

            with connect_db() as conn:
                tasks = conn.execute("""
                    SELECT * FROM tasks
                    WHERE completed = 0
                    AND notified_due = 0
                    ORDER BY due_ts ASC
                """).fetchall()

            for task in tasks:
                due_ts = task["due_ts"]
                task_id = task["id"]
                chat_id = task["chat_id"]
                title = task["title"]

                # Reminder at scheduled time
                if now >= due_ts:

                    due = datetime.fromtimestamp(
                        due_ts, TIMEZONE
                    )

                    if now - due_ts > 60:
                        message = (
                            "MISSED REMINDER\n\n"
                            f"Your task '{title}' was scheduled for "
                            f"{due.strftime('%I:%M %p')}.\n"
                            "The bot was offline at that time."
                        )
                    else:
                        message = (
                            "TIME TO START!\n\n"
                            f"Your task: {title}\n\n"
                            "It's time to get started!"
                        )

                    try:
                        await app.bot.send_message(
                            chat_id=chat_id,
                            text=message
                        )

                        update_notification(
                            task_id, "notified_due"
                        )

                    except Exception:
                        logger.exception(
                            "Could not send due reminder for task %s",
                            task_id
                        )

                # Reminder 15 minutes before
                elif (
                    now >= due_ts - 900
                    and not task["notified_15"]
                ):

                    try:
                        await app.bot.send_message(
                            chat_id=chat_id,
                            text=(
                                "REMINDER: 15 MINUTES LEFT!\n\n"
                                f"Your task: {title}\n\n"
                                "Get ready!"
                            )
                        )

                        update_notification(
                            task_id, "notified_15"
                        )

                    except Exception:
                        logger.exception(
                            "Could not send 15-minute reminder "
                            "for task %s",
                            task_id
                        )

        except Exception:
            logger.exception("Reminder worker error")

        await asyncio.sleep(10)


# =====================================
# BOT STARTUP
# =====================================

async def post_init(app: Application):
    await app.bot.set_my_commands([
        BotCommand("start", "Start the bot"),
        BotCommand("add", "Add a new task"),
        BotCommand("today", "Show today's tasks"),
        BotCommand("list", "Show upcoming tasks"),
        BotCommand("done", "Complete a task"),
        BotCommand("delete", "Delete a task"),
        BotCommand("edit", "Edit a task"),
        BotCommand("help", "Show help"),
    ])

    app.bot_data["reminder_task"] = asyncio.create_task(
        reminder_worker(app)
    )

    logger.info("Task reminder system started.")


# =====================================
# BOT SHUTDOWN
# =====================================

async def post_shutdown(app: Application):
    task = app.bot_data.get("reminder_task")

    if task:
        task.cancel()

        try:
            await task
        except asyncio.CancelledError:
            pass


# =====================================
# MAIN PROGRAM
# =====================================

def main():
    if not TOKEN:
        raise RuntimeError(
            "TELEGRAM_BOT_TOKEN environment variable is missing!"
        )

    init_db()

    app = (
        Application.builder()
        .token(TOKEN)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("add", add_task_command))
    app.add_handler(CommandHandler("today", today_command))
    app.add_handler(CommandHandler("list", list_command))
    app.add_handler(CommandHandler("done", done_command))
    app.add_handler(CommandHandler("delete", delete_command))
    app.add_handler(CommandHandler("edit", edit_command))

    logger.info("NaTo Task Assistant is starting...")

    app.run_polling()


if __name__ == "__main__":
    main()
