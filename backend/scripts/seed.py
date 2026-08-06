import asyncio

from src.infrastructure.database.session import async_session_factory
from src.modules.feedback.seed_data import seed


async def main() -> None:
    async with async_session_factory() as session:
        await seed(session)


if __name__ == "__main__":
    asyncio.run(main())
