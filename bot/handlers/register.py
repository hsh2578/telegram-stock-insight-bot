from telethon import TelegramClient, Button
from db.users_repo import add_approved_user, is_approved
import config
from utils.logger import logger


async def register_handler(client: TelegramClient, event) -> None:
    """누구나 사용 가능. 등록 요청 → 관리자에게 승인 알림"""
    user = await event.get_sender()
    user_id = user.id
    username = getattr(user, "username", None) or ""
    first_name = getattr(user, "first_name", None) or ""

    # 이미 관리자
    if user_id in config.ALLOWED_USER_IDS:
        await event.respond("✅ 이미 관리자로 등록되어 있습니다.")
        return

    # 이미 승인됨
    if await is_approved(user_id):
        await event.respond("✅ 이미 승인된 사용자입니다. 바로 사용 가능합니다.")
        return

    # 관리자에게 승인 요청 전송
    admin_id = config.ALLOWED_USER_ID
    display = f"{first_name} (@{username})" if username else first_name
    await client.send_message(
        admin_id,
        f"🔔 새 사용자 등록 요청\n\n"
        f"이름: {display}\n"
        f"ID: {user_id}\n\n"
        f"승인하시겠습니까?",
        buttons=[
            [
                Button.inline("✅ 승인", data=f"approve:{user_id}:{username}:{first_name}"),
                Button.inline("❌ 거절", data=f"reject:{user_id}"),
            ]
        ],
    )
    await event.respond("📨 등록 요청을 관리자에게 보냈습니다. 승인되면 알려드리겠습니다.")
    logger.info(f"등록 요청: {display} (ID: {user_id})")


async def approval_callback(client: TelegramClient, event) -> None:
    """관리자가 승인/거절 버튼 클릭 시 처리"""
    data = event.data.decode("utf-8")

    if data.startswith("approve:"):
        parts = data.split(":", 3)
        user_id = int(parts[1])
        username = parts[2] if len(parts) > 2 else ""
        first_name = parts[3] if len(parts) > 3 else ""

        await add_approved_user(user_id, username or None, first_name or None)

        display = f"{first_name} (@{username})" if username else first_name or str(user_id)
        await event.edit(f"✅ {display} (ID: {user_id}) 승인 완료!")

        # 사용자에게 승인 알림
        try:
            await client.send_message(user_id, "✅ 등록이 승인되었습니다! 이제 봇을 사용할 수 있습니다.\n\n/start 를 입력해 명령어 목록을 확인하세요.")
        except Exception as e:
            logger.warning(f"승인 알림 전송 실패 (user_id={user_id}): {e}")

    elif data.startswith("reject:"):
        user_id = int(data.split(":")[1])
        await event.edit(f"❌ 사용자 (ID: {user_id}) 등록 거절됨.")

        try:
            await client.send_message(user_id, "❌ 등록 요청이 거절되었습니다.")
        except Exception as e:
            logger.warning(f"거절 알림 전송 실패 (user_id={user_id}): {e}")
