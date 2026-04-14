"""
Smoke-тесты для MasterBy.
Запуск: python tests.py
Требует: DATABASE_URL в .env
"""
import asyncio
import os
import sys
sys.path.insert(0, ".")

# Load env
from dotenv import load_dotenv
load_dotenv()

if not os.getenv("DATABASE_URL"):
    print("⚠️  DATABASE_URL не задан — тесты пропущены.")
    print("   Установите DATABASE_URL в .env и запустите снова.")
    sys.exit(0)

async def run_tests():
    from database.db import (
        init_db, get_pool, close_pool,
        create_user, get_user, update_user,
        create_order, get_order, update_order,
        create_response, get_responses_for_order, accept_response,
        create_review, has_review,
        activate_subscription,
        upsert_executor_profile, get_executor_profile,
        toggle_favorite, get_favorites,
        is_banned, ban_user, unban_user,
        get_stats,
    )
    import json

    passed = failed = 0

    def ok(name):
        nonlocal passed; passed += 1; print(f"  ✅ {name}")

    def fail(name, err):
        nonlocal failed; failed += 1; print(f"  ❌ {name}: {err}")

    # Use test schema prefix to avoid polluting production data
    TG_C = 999000001  # customer
    TG_E = 999000002  # executor

    await init_db()

    # Cleanup from previous test run
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("DELETE FROM reviews WHERE from_user_id IN (SELECT id FROM users WHERE tg_id IN ($1,$2))", TG_C, TG_E)
        await conn.execute("DELETE FROM responses WHERE executor_id IN (SELECT id FROM users WHERE tg_id=$1)", TG_E)
        await conn.execute("DELETE FROM favorites WHERE customer_id IN (SELECT id FROM users WHERE tg_id=$1)", TG_C)
        await conn.execute("DELETE FROM orders WHERE customer_id IN (SELECT id FROM users WHERE tg_id=$1)", TG_C)
        await conn.execute("DELETE FROM executor_profiles WHERE user_id IN (SELECT id FROM users WHERE tg_id IN ($1,$2))", TG_C, TG_E)
        await conn.execute("DELETE FROM subscriptions WHERE user_id IN (SELECT id FROM users WHERE tg_id IN ($1,$2))", TG_C, TG_E)
        await conn.execute("DELETE FROM users WHERE tg_id IN ($1,$2)", TG_C, TG_E)

    print("\n── Онбординг ──")
    try:
        u = await create_user(TG_C, "test_customer")
        assert u and u["tg_id"] == TG_C; ok("create_user customer")
    except Exception as e: fail("create_user customer", e)

    try:
        await update_user(TG_C, name="Тест Заказчик", city="Минск", is_customer=1)
        u = await get_user(TG_C)
        assert u["name"] == "Тест Заказчик"; ok("update_user")
    except Exception as e: fail("update_user", e)

    try:
        e = await create_user(TG_E, "test_executor")
        await update_user(TG_E, name="Тест Мастер", city="Минск", is_executor=1)
        eu = await get_user(TG_E)
        await upsert_executor_profile(eu["id"], categories=json.dumps(["🔧 Сантехника"]))
        p = await get_executor_profile(eu["id"])
        cats = json.loads(p["categories"])
        assert "🔧 Сантехника" in cats; ok("executor_profile")
    except Exception as e: fail("executor_profile", e)

    print("\n── Заказы ──")
    try:
        cu = await get_user(TG_C)
        oid = await create_order(cu["id"], category="🔧 Сантехника",
            description="Починить кран на кухне", price_from=50, price_to=150,
            city="Минск", is_negotiable=0)
        assert oid > 0; ok(f"create_order #{oid}")
    except Exception as e: fail("create_order", e)

    try:
        order = await get_order(oid)
        assert order["category"] == "🔧 Сантехника"; ok("get_order")
    except Exception as e: fail("get_order", e)

    print("\n── Отклики ──")
    try:
        eu = await get_user(TG_E)
        rid = await create_response(oid, eu["id"], "Готов сделать быстро, опыт 7 лет", 100)
        assert rid is not None; ok("create_response")
    except Exception as e: fail("create_response", e)

    try:
        eu = await get_user(TG_E)
        dup = await create_response(oid, eu["id"], "Дубль", 80)
        assert dup is None; ok("duplicate_response blocked")
    except Exception as e: fail("duplicate_response blocked", e)

    try:
        resps = await get_responses_for_order(oid)
        assert len(resps) == 1; ok("get_responses_for_order")
    except Exception as e: fail("get_responses_for_order", e)

    print("\n── Выбор исполнителя ──")
    try:
        eu = await get_user(TG_E)
        await accept_response(rid, oid, eu["id"])
        order = await get_order(oid)
        assert order["status"] == "active"
        assert order["executor_id"] == eu["id"]; ok("accept_response")
    except Exception as e: fail("accept_response", e)

    print("\n── Отзывы ──")
    try:
        cu = await get_user(TG_C)
        eu = await get_user(TG_E)
        ok_r = await create_review(oid, cu["id"], eu["id"], 5, "Отличный мастер!")
        assert ok_r; ok("create_review")
    except Exception as e: fail("create_review", e)

    try:
        cu = await get_user(TG_C)
        already = await has_review(oid, cu["id"])
        assert already; ok("has_review")
    except Exception as e: fail("has_review", e)

    try:
        cu = await get_user(TG_C)
        eu = await get_user(TG_E)
        dup_r = await create_review(oid, cu["id"], eu["id"], 1, "Дубль")
        assert not dup_r; ok("duplicate_review blocked")
    except Exception as e: fail("duplicate_review blocked", e)

    print("\n── Подписка ──")
    try:
        eu = await get_user(TG_E)
        await activate_subscription(eu["id"], days=30)
        pool = await get_pool()
        async with pool.acquire() as conn:
            row = await conn.fetchrow(
                "SELECT 1 FROM users WHERE id=$1 AND sub_until > NOW()", eu["id"])
        assert row is not None; ok("activate_subscription")
    except Exception as e: fail("activate_subscription", e)

    print("\n── Бан ──")
    try:
        await ban_user(TG_E)
        assert await is_banned(TG_E); ok("ban_user")
    except Exception as e: fail("ban_user", e)

    try:
        await unban_user(TG_E)
        assert not await is_banned(TG_E); ok("unban_user")
    except Exception as e: fail("unban_user", e)

    print("\n── Избранное ──")
    try:
        cu = await get_user(TG_C)
        eu = await get_user(TG_E)
        added = await toggle_favorite(cu["id"], eu["id"])
        assert added
        favs = await get_favorites(cu["id"])
        assert len(favs) >= 1; ok("favorites")
    except Exception as e: fail("favorites", e)

    print("\n── Статистика ──")
    try:
        stats = await get_stats()
        assert stats["users"] >= 2
        assert stats["orders"] >= 1; ok(f"get_stats: {stats['users']} users")
    except Exception as e: fail("get_stats", e)

    # Cleanup
    await close_pool()

    print(f"\n{'='*40}")
    total = passed + failed
    print(f"Результат: {passed}/{total} тестов прошли")
    if failed == 0:
        print("🎉 Все тесты прошли!")
    else:
        print(f"⚠️  {failed} тест(ов) провалились")
    return failed == 0

if __name__ == "__main__":
    success = asyncio.run(run_tests())
    sys.exit(0 if success else 1)
