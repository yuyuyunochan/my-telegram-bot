import json
import logging
from pathlib import Path
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    filters,
    ContextTypes,
    ConversationHandler,
)
import telegram  # для обработки ошибок

# Настройка логирования
logging.basicConfig(format='%(asctime)s - %(name)s - %(levelname)s - %(message)s', level=logging.INFO)
logger = logging.getLogger(__name__)

# Состояния для ConversationHandler
SELECTING_SUBJECT, ENTER_COMPLETED = range(2)

# Путь к файлу с задачами
TASKS_FILE = Path("tasks.json")

# Стандартные данные (если файла нет)
DEFAULT_TASKS = {
    "Тестирование ПО": {"total": 8, "done": 1, "extra": ""},
    "ФЛП": {"total": 6, "done": 1, "extra": "(+ защита)"},
    "Операционные системы": {"total": 12, "done": 2, "extra": "до 26 ноября"},
    "Архитектура распределенных приложений": {"total": 3, "done": 0, "extra": "+ РГР"},
    "Методы машинного обучения": {"total": 7, "done": 1, "extra": "+ тест"},
    "Визуальное программирование": {"total": 8, "done": 1, "extra": "+ Курсовая работа"},
    "РТР ПО": {"total": 0, "done": 0, "extra": "Проект"},
    "Экономика": {"total": 3, "done": 0, "extra": "контрольные"},
    "Философия": {"total": 0, "done": 0, "extra": "1 доклад + тест"},
}

# Загрузка задач из файла
def load_tasks():
    if TASKS_FILE.exists():
        with open(TASKS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    else:
        save_tasks(DEFAULT_TASKS)
        return DEFAULT_TASKS

# Сохранение задач в файл
def save_tasks(tasks):
    with open(TASKS_FILE, "w", encoding="utf-8") as f:
        json.dump(tasks, f, ensure_ascii=False, indent=4)

# Форматирование вывода задач
def format_tasks(tasks):
    lines = ["⚡️ Лабораторные на этот семестр: ⚡️\n"]
    for subject, data in tasks.items():
        total = data["total"]
        done = data["done"]
        extra = data["extra"]
        left = total - done if total > 0 else "?"

        # Эмодзи-разделитель — подбираем длину
        emoji_count = max(6, (40 - len(subject)) // 2)
        emoji_line = "⚡" * emoji_count
        lines.append(f"{emoji_line} {subject} {emoji_line}")

        if total > 0:
            lines.append(f"{total} лабораторных")
            lines.append(f"✅ Выполнено {done}")
            lines.append(f"❌ Осталось {left} {extra if extra else ''}".strip())
        else:
            lines.append(f"❌ Осталось {extra}")

        lines.append("")  # пустая строка для разделения

    return "\n".join(lines).strip()

# Обработчик команды /start
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    keyboard = [
        [InlineKeyboardButton("Показать задачи", callback_data="show_tasks")],
        [InlineKeyboardButton("Изменить задачи", callback_data="edit_tasks")],
    ]
    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("Привет! Выбери действие:", reply_markup=reply_markup)

# Безопасное редактирование сообщения (игнорирует "не изменилось")
async def safe_edit_message(query, text, reply_markup=None, parse_mode=None):
    try:
        await query.edit_message_text(text=text, reply_markup=reply_markup, parse_mode=parse_mode)
    except telegram.error.BadRequest as e:
        if "Message is not modified" in str(e):
            pass  # Игнорируем, если сообщение не изменилось
        else:
            raise e

# Обработчик нажатий на кнопки
async def button_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "show_tasks":
        tasks = load_tasks()
        text = format_tasks(tasks)
        keyboard = [
            [InlineKeyboardButton("Изменить задачи", callback_data="edit_tasks")],
            [InlineKeyboardButton("Обновить", callback_data="show_tasks")],
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await safe_edit_message(query, text=text, reply_markup=reply_markup, parse_mode="Markdown")

    elif query.data == "edit_tasks":
        tasks = load_tasks()
        keyboard = []
        subjects = list(tasks.keys())
        for i, subject in enumerate(subjects):
            callback_data = f"edit_{i}"  # Короткий callback — только индекс
            keyboard.append([InlineKeyboardButton(subject, callback_data=callback_data)])
        keyboard.append([InlineKeyboardButton("⬅️ Назад", callback_data="back_to_main")])
        reply_markup = InlineKeyboardMarkup(keyboard)
        await safe_edit_message(query, "Выбери предмет для изменения:", reply_markup=reply_markup)

    elif query.data.startswith("edit_"):
        try:
            index = int(query.data[5:])  # Получаем индекс: "edit_3" → 3
            subjects = list(load_tasks().keys())
            if index < 0 or index >= len(subjects):
                raise ValueError("Неверный индекс")
            subject = subjects[index]
            context.user_data["editing_subject"] = subject
            await safe_edit_message(
                query,
                f"✏️ Введи новое количество *выполненных* работ по предмету:\n*{subject}*\n\n(Отправь число, например: 3)",
                parse_mode="Markdown"
            )
            return ENTER_COMPLETED
        except (ValueError, IndexError):
            await safe_edit_message(query, "❌ Ошибка: предмет не найден.")
            return ConversationHandler.END

    elif query.data == "back_to_main":
        keyboard = [
            [InlineKeyboardButton("Показать задачи", callback_data="show_tasks")],
            [InlineKeyboardButton("Изменить задачи", callback_data="edit_tasks")],
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await safe_edit_message(query, "Выбери действие:", reply_markup=reply_markup)

# Обработчик ввода числа выполненных работ
async def handle_completed_input(update: Update, context: ContextTypes.DEFAULT_TYPE):
    subject = context.user_data.get("editing_subject")
    if not subject:
        await update.message.reply_text("Ошибка: не выбран предмет.")
        return ConversationHandler.END

    try:
        new_done = int(update.message.text)
        tasks = load_tasks()
        if subject not in tasks:
            await update.message.reply_text("Ошибка: предмет не найден.")
            return ConversationHandler.END

        total = tasks[subject]["total"]
        if total > 0 and (new_done < 0 or new_done > total):
            await update.message.reply_text(f"Ошибка: введи число от 0 до {total}.")
            return ENTER_COMPLETED

        tasks[subject]["done"] = new_done
        save_tasks(tasks)

        await update.message.reply_text(f"✅ Обновлено: {subject} — выполнено {new_done} работ.")

        # Возвращаем главное меню
        keyboard = [
            [InlineKeyboardButton("Показать задачи", callback_data="show_tasks")],
            [InlineKeyboardButton("Изменить задачи", callback_data="edit_tasks")],
        ]
        reply_markup = InlineKeyboardMarkup(keyboard)
        await update.message.reply_text("Выбери действие:", reply_markup=reply_markup)

        return ConversationHandler.END

    except ValueError:
        await update.message.reply_text("Пожалуйста, введи целое число.")
        return ENTER_COMPLETED

# Главная функция запуска бота
def main():
    # 🔑 ВСТАВЬ СЮДА СВОЙ ТОКЕН ОТ @BotFather
    TOKEN = "8447527549:AAGRHxpBUygX5FIad5QVcrYEHXJclmKhQoc"

    application = Application.builder().token(TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CallbackQueryHandler(button_handler, pattern="^edit_")],
        states={
            ENTER_COMPLETED: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_completed_input)],
        },
        fallbacks=[CommandHandler("start", start)],
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(button_handler))
    application.add_handler(conv_handler)

    print("🚀 Бот запущен и готов к работе!")
    application.run_polling()

if __name__ == "__main__":
    main()