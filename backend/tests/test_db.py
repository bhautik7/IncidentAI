from sqlalchemy import text

from app.config import Settings
from app.db import make_engine


async def test_postgres_answers_select_one(db_url: str) -> None:
    engine = make_engine(Settings(database_url=db_url))
    try:
        async with engine.connect() as conn:
            result = await conn.execute(text("SELECT 1"))
            assert result.scalar_one() == 1
    finally:
        await engine.dispose()
