import logging
from telegram import Update
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes
import json
import re
from datetime import datetime, timedelta
import os
from dotenv import load_dotenv
import google.generativeai as genai

# Налаштування логування
# logging.basicConfig(
#     format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
#     level=logging.INFO
# )
# logger = logging.getLogger(__name__)

# Завантаження змінних середовища з .env та ініціалізація Gemini API
load_dotenv()
genai.configure(api_key=os.environ.get("GOOGLE_API_KEY"))
_GEMINI_MODEL_ID = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
gemini_model = genai.GenerativeModel(_GEMINI_MODEL_ID)

class GiveawayBot:
    def __init__(self):
        self.giveaways = {}  # Зберігання розіграшів {user_id: [giveaways]}
    
    async def start(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Команда /start"""
        await update.message.reply_text(
            "👋 Привіт! Я бот для відстеження розіграшів.\n\n"
            "📌 Просто перешли мені пост про розіграш, і я витягну всю важливу інформацію:\n"
            "• Посилання на розіграш\n"
            "• Приз\n"
            "• Кількість переможців\n"
            "• Умови участі\n"
            "• Дата результатів\n\n"
            "Команди:\n"
            "/start - Почати роботу\n"
            "/list - Показати всі мої розіграші\n"
            "/help - Допомога"
        )
    
    async def help_command(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Команда /help"""
        await update.message.reply_text(
            "ℹ️ Як користуватися ботом:\n\n"
            "1️⃣ Перешліть мені пост з розіграшем\n"
            "2️⃣ Я автоматично витягну всі дані\n"
            "3️⃣ Збережу розіграш і нагадаю про результати\n\n"
            "📋 Команди:\n"
            "/list - Переглянути активні розіграші\n"
            "/help - Ця довідка"
        )
    
    async def list_giveaways(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Показати список розіграшів"""
        user_id = update.effective_user.id
        
        if user_id not in self.giveaways or not self.giveaways[user_id]:
            await update.message.reply_text("📭 У вас поки немає збережених розіграшів.")
            return
        
        message = "🎁 Ваші розіграші:\n\n"
        for idx, giveaway in enumerate(self.giveaways[user_id], 1):
            message += f"{idx}. {giveaway.get('prize', 'Невідомий приз')}\n"
            message += f"   📅 {giveaway.get('end_date', 'Дата не вказана')}\n"
            message += f"   🔗 {giveaway.get('link', 'Посилання відсутнє')}\n\n"
        
        await update.message.reply_text(message)
    
    def _infer_end_date_from_text(self, text: str, reference_dt: datetime | None = None) -> str | None:
        """Пробує визначити дату завершення з відносних формулювань (укр.).
        Повертає рядок у форматі "DD.MM.YYYY HH:MM" або None.
        """
        ref = reference_dt or datetime.now()

        lowered = text.lower()

        # Визначаємо день
        days_offset = 0
        if re.search(r"\bпіслязавтра\b", lowered):
            days_offset = 2
        elif re.search(r"\bзавтра\b", lowered):
            days_offset = 1
        elif re.search(r"\bсьогодні\b", lowered):
            days_offset = 0
        else:
            # не знайшли відносних згадок про день
            return None

        # Визначаємо час доби
        hour_min = (18, 0)  # значення за замовчуванням "ввечері"
        if re.search(r"вранц[ія]|зранку", lowered):
            hour_min = (9, 0)
        elif re.search(r"(опівдні|в\s*обід|обід[уаі]?)", lowered):
            hour_min = (12, 0)
        elif re.search(r"(ввечер[і]|увечер[і]|вечор[іо]м)", lowered):
            hour_min = (18, 0)
        elif re.search(r"(вночі|поночі|в\s*ноч[іи])", lowered):
            hour_min = (23, 0)

        target = (ref + timedelta(days=days_offset)).replace(hour=hour_min[0], minute=hour_min[1], second=0, microsecond=0)
        return target.strftime("%d.%m.%Y %H:%M")

    async def extract_giveaway_info(self, text: str, message_link: str = None):
        """Витягування інформації з поста за допомогою Gemini API"""
        
        today_str = datetime.now().strftime("%d.%m.%Y")
        prompt = f"""Проаналізуй цей пост про розіграш і витягни наступну інформацію у форматі JSON:

Пост:
{text}

Витягни:
- prize: назва призу (текст)
- winners_count: кількість переможців (число)
- conditions: умови участі (список рядків)
- end_date: дата та час закінчення у форматі "DD.MM.YYYY HH:MM" (якщо є)
- links: всі посилання з поста (список)

Додатково: якщо дата/час результатів вказані ВІДНОСНО (типу "сьогодні", "завтра ввечері"), розрахуй їх від поточної дати {today_str} і постав стандартні години:
- "вранці" = 09:00
- "опівдні"/"в обід" = 12:00
- "ввечері" = 18:00
- "вночі" = 23:00

Відповідай ТІЛЬКИ валідним JSON без пояснень."""

        try:
            response = gemini_model.generate_content(prompt)
            response_text = (response.text or "").strip()

            # Видалення markdown форматування якщо є
            response_text = re.sub(r'```json\n?|\n?```', '', response_text)

            giveaway_data = json.loads(response_text)

            # Додаємо посилання на повідомлення якщо є
            if message_link:
                giveaway_data['link'] = message_link

            # Якщо модель не повернула дату, пробуємо вивести її самостійно з тексту
            if not giveaway_data.get('end_date'):
                inferred = self._infer_end_date_from_text(text)
                if inferred:
                    giveaway_data['end_date'] = inferred
            print(giveaway_data)
            return giveaway_data

        except Exception as e:
            logger.error(f"Помилка витягування даних (Gemini): {e}")
            return None
    
    async def handle_forwarded_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обробка пересланих повідомлень"""
        message = update.message

        # Дата коли повідомлення було СТВОРЕНО в каналі (оригінальна дата)
        original_date = None
        forward_origin = getattr(message, "forward_origin", None)
        if forward_origin:
            original_date = getattr(forward_origin, "date", None)
        else:
            # Fallback для старих полів Bot API
            original_date = getattr(message, "forward_date", None)
            
        # Оригінальна дата відстає на 2 години від українського часу
        # Треба відкорегувати
        if original_date:
            ukraine_time = original_date + timedelta(hours=2)
            print("Original message creation date (Ukraine time):")
            print(ukraine_time)
    

        # Дата коли повідомлення було переслано
        forward_date = message.date
        print("Forwarded message date:")
        print(forward_date)
        
        # Отримуємо текст повідомлення
        text = message.text or message.caption or ""
        print("Received message text/caption:")
        print(text)

        # Чи є фото
        has_photo = bool(message.photo)
        print("Message has photo:")
        print(has_photo)
        
        if not text:
            await message.reply_text("❌ Повідомлення не містить тексту.")
            return
        
        # Витягуємо посилання з тексту
        links = re.findall(r'https?://\S+', text)
        print("Links found:")
        print(links)
        
        # Формуємо посилання на оригінальне повідомлення якщо можливо
        message_link = None
        forward_origin = getattr(message, "forward_origin", None)
        if forward_origin:
            chat = getattr(forward_origin, "chat", None)
            msg_id = getattr(forward_origin, "message_id", None)
            username = getattr(chat, "username", None) if chat else None
            if username and msg_id:
                message_link = f"https://t.me/{username}/{msg_id}"
                print("Message link constructed from forward_origin:")
                print(message_link)
        else:
            # Fallback для старих полів Bot API
            f_chat = getattr(message, "forward_from_chat", None)
            f_msg_id = getattr(message, "forward_from_message_id", None)
            if f_chat and getattr(f_chat, "username", None) and f_msg_id:
                message_link = f"https://t.me/{f_chat.username}/{f_msg_id}"
                print("Message link constructed from forward_from_chat:")
                print(message_link)
        
        # Формуємо відповідь з витягнутими даними
        response = "✅ Витягнуті дані:\n\n"
        
        if links:
            response += f"\n🔗 Знайдено посилань: {len(links)}\n"
            for link in links[:3]:
                response += f"  • {link}\n"
        
        if message_link:
            response += f"\n📍 Оригінал: {message_link}\n"
        
        await message.reply_text(response)
    
    async def handle_message(self, update: Update, context: ContextTypes.DEFAULT_TYPE):
        """Обробка будь-яких повідомлень як потенційних розіграшів"""
        await self.handle_forwarded_message(update, context)

def main():
    """Запуск бота"""
    # Токен береться з TELEGRAM_BOT_TOKEN у .env/середовищі
    TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "YOUR_BOT_TOKEN_HERE")
    if not TOKEN or TOKEN == "YOUR_BOT_TOKEN_HERE":
        logger.warning("TELEGRAM_BOT_TOKEN не налаштовано. Вкажіть токен у .env або змінних середовища.")
    
    bot = GiveawayBot()
    
    # Створюємо додаток
    application = Application.builder().token(TOKEN).build()
    
    # Додаємо обробники
    application.add_handler(CommandHandler("start", bot.start))
    application.add_handler(CommandHandler("help", bot.help_command))
    application.add_handler(CommandHandler("list", bot.list_giveaways))
    # Обробляємо ВСІ типи повідомлень (текст і медіа з підписом), крім команд
    application.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, bot.handle_message))
    
    # Запускаємо бота
    # logger.info("Бот запущено!")
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == '__main__':
    main()