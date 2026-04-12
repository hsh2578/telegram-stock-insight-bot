import asyncio
from db.connection import init_db, close_db, get_db
from db.vector_store import init_vector_store, count_messages

async def check():
    await init_db("data/telegram_summary.db")
    await init_vector_store()
    db = await get_db()
    async with db.execute("SELECT COUNT(*) FROM messages") as c:
        sql = (await c.fetchone())[0]
    chroma = await count_messages()
    print("SQLite:", sql)
    print("ChromaDB:", chroma)
    await close_db()

asyncio.run(check())
