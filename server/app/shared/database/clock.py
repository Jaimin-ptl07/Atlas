from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def database_time(session: AsyncSession) -> datetime:
    """The PostgreSQL time now, unlike now(), which is when the transaction started."""
    return (await session.execute(select(func.clock_timestamp()))).scalar_one()
