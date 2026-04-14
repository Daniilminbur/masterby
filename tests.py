"""
Базовые тесты ключевых сценариев.
Запуск: python tests.py
"""
import asyncio
import os
import sys

os.environ["DB_PATH"] = "/tmp/masterby_test.db"
sys.path.insert(0, ".")

async def run_tests():
    from database.db import (
        init_db, create_user, get_user, update_user,
        create_order, get_order, create_response,
        get_responses_for_order, accept_response,
        create_review, has_review,
        activate_subscription, has_active_subscription,
        upsert_executor_profile, get_executor_profile,
        toggle_favorite, get_favorites,
        is_banned, ban_user, unban_user,
        get_stats,
    )
    import json
    from database.migrations import run_migrations
    # Clean slate
    db_path = os.environ["DB_PATH"]
    if os.path.exists(db_path):
        os.remove(db_path)

    passed = 0
    failed = 0

    def ok(name):
        nonlocal passed
        passed += 1
        print(f"  ✅ {name}")

    def fail(name, err):
        nonlocal failed
        failed += 1
        print(f"  ❌ {name}: {err}")

    await init_db()
    await run_migrations()

    # ── Онбординг ──────────────────────────────────────────
    print("\n── Онбординг ──")
    try:
        u = await create_user(111, "customer")
        assert u["tg_id"] == 111
        ok("create_user")
    except Exception as e:
        fail("create_user", e)

    try:
        await update_user(111, name="Клиент", city="Минск", is_customer=1)
        u = await get_user(111)
        assert u["name"] == "Клиент"
        ok("update_user")
    except Exception as e:
        fail("update_user", e)

    # ── Исполнитель ─────────────────────────────────────────
    print("\n── Исполнитель ──")
    try:
        e = await create_user(222, "executor")
        await update_user(222, name="Мастер", city="Минск", is_executor=1)
        eu = await get_user(222)
        await upsert_executor_profile(eu["id"], categories=json.dumps(["🔧 Ремонт"]))
        p = await get_executor_profile(eu["id"])
        import json as _j; cats = _j.loads(p["categories"]); assert "🔧 Ремонт" in cats
        ok("executor_profile")
    except Exception as e:
        fail("executor_profile", e)

    # ── Заказ ───────────────────────────────────────────────
    print("\n── Заказы ──")
    try:
        cu = await get_user(111)
        oid = await create_order(cu["id"], category="🔧 Ремонт",
            description="Починить кран", price_from=100, price_to=200,
            city="Минск", is_negotiable=0)
        assert oid > 0
        ok("create_order")
    except Exception as e:
        fail("create_order", e)

    try:
        order = await get_order(oid)
        assert order["category"] == "🔧 Ремонт"
        ok("get_order")
    except Exception as e:
        fail("get_order", e)

    # ── Отклик ──────────────────────────────────────────────
    print("\n── Отклики ──")
    try:
        eu = await get_user(222)
        rid = await create_response(oid, eu["id"], "Готов взяться, опыт 5 лет!", 150)
        assert rid is not None
        ok("create_response")
    except Exception as e:
        fail("create_response", e)

    try:
        # Duplicate response should return None
        eu = await get_user(222)
        rid2 = await create_response(oid, eu["id"], "Дубль", 100)
        assert rid2 is None
        ok("duplicate_response blocked")
    except Exception as e:
        fail("duplicate_response blocked", e)

    try:
        resps = await get_responses_for_order(oid)
        assert len(resps) == 1
        ok("get_responses_for_order")
    except Exception as e:
        fail("get_responses_for_order", e)

    # ── Выбор исполнителя ───────────────────────────────────
    print("\n── Выбор исполнителя ──")
    try:
        eu = await get_user(222)
        await accept_response(rid, oid, eu["id"])
        order = await get_order(oid)
        assert order["status"] == "active"
        assert order["executor_id"] == eu["id"]
        ok("accept_response")
    except Exception as e:
        fail("accept_response", e)

    # ── Отзывы ──────────────────────────────────────────────
    print("\n── Отзывы ──")
    try:
        cu = await get_user(111)
        eu = await get_user(222)
        ok_review = await create_review(oid, cu["id"], eu["id"], 5, "Отличный мастер!")
        assert ok_review
        ok("create_review")
    except Exception as e:
        fail("create_review", e)

    try:
        already = await has_review(oid, cu["id"])
        assert already
        ok("has_review")
    except Exception as e:
        fail("has_review", e)

    try:
        dup = await create_review(oid, cu["id"], eu["id"], 3, "Дубль")
        assert not dup
        ok("duplicate_review blocked")
    except Exception as e:
        fail("duplicate_review blocked", e)

    # ── Подписка ────────────────────────────────────────────
    print("\n── Подписка ──")
    try:
        import aiosqlite as _sql
        eu = await get_user(222)
        # Direct DB check bypassing the free-mode override
        async def _real_check(uid):
            async with _sql.connect(os.environ["DB_PATH"]) as db:
                async with db.execute(
                    "SELECT 1 FROM users WHERE id=? AND sub_until > datetime('now')", (uid,)
                ) as cur:
                    return await cur.fetchone() is not None
        no_sub = await _real_check(eu["id"])
        assert not no_sub
        ok("no subscription by default")
        await activate_subscription(eu["id"], days=30)
        has_sub = await _real_check(eu["id"])
        assert has_sub
        ok("activate_subscription")
    except Exception as e:
        fail("subscription", e)

    # ── Бан ─────────────────────────────────────────────────
    print("\n── Бан ──")
    try:
        await ban_user(222)
        assert await is_banned(222)
        ok("ban_user")
    except Exception as e:
        fail("ban_user", e)

    try:
        await unban_user(222)
        assert not await is_banned(222)
        ok("unban_user")
    except Exception as e:
        fail("unban_user", e)

    # ── Избранное ────────────────────────────────────────────
    print("\n── Избранное ──")
    try:
        cu = await get_user(111)
        eu = await get_user(222)
        # Toggle twice to ensure clean state
        await toggle_favorite(cu["id"], eu["id"])  # might remove if already there
        added = await toggle_favorite(cu["id"], eu["id"])
        # Now we know state - if False it was added then removed, add again
        if not added:
            added = await toggle_favorite(cu["id"], eu["id"])
        assert added
        favs = await get_favorites(cu["id"])
        assert len(favs) >= 1
        ok("favorites")
    except Exception as e:
        fail("favorites", e)

    # ── Статистика ───────────────────────────────────────────
    print("\n── Статистика ──")
    try:
        stats = await get_stats()
        assert stats["users"] >= 2
        assert stats["orders"] >= 1
        ok(f"get_stats: {stats['users']} users, {stats['orders']} orders")
    except Exception as e:
        fail("get_stats", e)

    # ── Итог ─────────────────────────────────────────────────
    total = passed + failed
    print(f"\n{'='*40}")
    print(f"Результат: {passed}/{total} тестов прошли")
    if failed == 0:
        print("🎉 Все тесты прошли!")
    else:
        print(f"⚠️  {failed} тест(ов) провалились!")
    return failed == 0

if __name__ == "__main__":
    success = asyncio.run(run_tests())
    sys.exit(0 if success else 1)
