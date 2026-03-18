from functools import wraps
from telegram import Update
from telegram.ext import ContextTypes
import config


def restricted(func):
    """ALLOWED_USER_IDS만 사용 가능하도록 제한"""
    @wraps(func)
    async def wrapper(update: Update, context: ContextTypes.DEFAULT_TYPE, *args, **kwargs):
        user_id = update.effective_user.id if update.effective_user else None
        if user_id not in config.ALLOWED_USER_IDS:
            await update.message.reply_text("접근 권한이 없습니다.")
            return
        return await func(update, context, *args, **kwargs)
    return wrapper
