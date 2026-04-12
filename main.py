import asyncio
from db.connection import init_db, close_db
from db.vector_store import init_vector_store
from crawler.client import init_userbot, stop_userbot, get_userbot
from scheduler.collector import start_scheduler, stop_scheduler, set_bot_client
from bot.application import register_handlers
import config
from utils.logger import logger

RETRY_DELAY = 10  # 크래시 후 재시작 대기 시간(초)


async def run_bot() -> None:
    client = await init_userbot()
    register_handlers(client)
    set_bot_client(client)
    start_scheduler()
    logger.info("봇 실행 중. Ctrl+C로 종료.")
    try:
        await client.run_until_disconnected()
    finally:
        stop_scheduler()
        await stop_userbot()


async def main() -> None:
    logger.info("텔레그램 주식 요약 봇 시작")
    await init_db(config.DB_PATH)
    try:
        await init_vector_store()
    except Exception as e:
        logger.warning(f"ChromaDB 초기화 실패 (봇은 정상 작동, RAG 검색만 제한됨): {e}")

    while True:
        try:
            await run_bot()
            break  # 정상 종료(KeyboardInterrupt 등)
        except KeyboardInterrupt:
            break
        except Exception as e:
            logger.error(f"봇 크래시: {e} — {RETRY_DELAY}초 후 재시작")
            await asyncio.sleep(RETRY_DELAY)

    await close_db()
    logger.info("종료 완료")


if __name__ == "__main__":
    asyncio.run(main())
