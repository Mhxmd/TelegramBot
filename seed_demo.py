import asyncio
import os

os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///./demo.db")

from sqlalchemy import select
from core.db import Base, engine, AsyncSessionLocal
from core.models import Product, User


async def main():
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with AsyncSessionLocal() as session:
        async with session.begin():
            existing = (await session.execute(select(Product).limit(1))).scalar_one_or_none()
            if existing is not None:
                print("Demo data already seeded.")
                return

            seller = User(role="seller")
            session.add(seller)
            await session.flush()

            session.add_all([
                Product(
                    sku="XCH-KEY-01",
                    seller_id=seller.id,
                    title="Keychron Q1 Mechanical Keyboard",
                    description="Custom aluminum 75% mechanical keyboard, hot-swappable.",
                    price_minor=18900,
                    currency="SGD",
                    stock=5,
                    reserved_stock=0,
                ),
                Product(
                    sku="XCH-AUD-02",
                    seller_id=seller.id,
                    title="Sony WH-1000XM5 Headphones",
                    description="Wireless noise-canceling over-ear headphones.",
                    price_minor=42900,
                    currency="SGD",
                    stock=3,
                    reserved_stock=0,
                ),
                Product(
                    sku="XCH-TON-03",
                    seller_id=seller.id,
                    title="Ledger Nano X Hardware Wallet",
                    description="Bluetooth hardware wallet for TON & EVM self-custody.",
                    price_minor=21500,
                    currency="SGD",
                    stock=8,
                    reserved_stock=0,
                ),
            ])
            print("Seeded 3 demo products into demo.db.")


if __name__ == "__main__":
    asyncio.run(main())
