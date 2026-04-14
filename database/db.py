"""
База данных MasterBy — PostgreSQL через asyncpg.
"""
import asyncpg
import os
import json
import logging
from datetime import datetime, timedelta
from typing import Optional

log = logging.getLogger(__name__)
DATABASE_URL = os.getenv("DATABASE_URL", "")

_pool: Optional[asyncpg.Pool] = None

async def get_pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DATABASE_URL, min_size=2, max_size=10)
    return _pool

async def close_pool():
    global _pool
    if _pool:
        await _pool.close()
        _pool = None

def row_to_dict(row) -> Optional[dict]:
    return dict(row) if row else None

def rows_to_list(rows) -> list:
    return [dict(r) for r in rows]

async def init_db():
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY, tg_id BIGINT UNIQUE NOT NULL,
            username VARCHAR(64), name VARCHAR(128), phone VARCHAR(20), city VARCHAR(64),
            is_executor INTEGER DEFAULT 0, is_customer INTEGER DEFAULT 0,
            is_banned INTEGER DEFAULT 0, is_verified INTEGER DEFAULT 0,
            is_pro INTEGER DEFAULT 0, pro_until TIMESTAMP,
            rating REAL DEFAULT 0.0, reviews_cnt INTEGER DEFAULT 0,
            sub_until TIMESTAMP, latitude REAL, longitude REAL,
            created_at TIMESTAMP DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS executor_profiles (
            user_id INTEGER PRIMARY KEY REFERENCES users(id),
            categories TEXT DEFAULT '[]', description TEXT DEFAULT '',
            portfolio TEXT DEFAULT '[]', avg_price INTEGER DEFAULT 0,
            total_orders INTEGER DEFAULT 0, favorites_cnt INTEGER DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS orders (
            id SERIAL PRIMARY KEY, customer_id INTEGER NOT NULL REFERENCES users(id),
            category VARCHAR(64) NOT NULL, subcategory VARCHAR(64),
            description TEXT NOT NULL, price_from INTEGER DEFAULT 0,
            price_to INTEGER DEFAULT 0, is_negotiable INTEGER DEFAULT 0,
            city VARCHAR(64) NOT NULL, district VARCHAR(64),
            photos TEXT DEFAULT '[]', status VARCHAR(20) DEFAULT 'new',
            executor_id INTEGER REFERENCES users(id),
            latitude REAL, longitude REAL, is_urgent INTEGER DEFAULT 0,
            photo_after TEXT DEFAULT '[]', reminded INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS responses (
            id SERIAL PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
            executor_id INTEGER NOT NULL REFERENCES users(id),
            message TEXT NOT NULL, price INTEGER DEFAULT 0,
            status VARCHAR(20) DEFAULT 'pending', created_at TIMESTAMP DEFAULT NOW(),
            UNIQUE(order_id, executor_id)
        );
        CREATE TABLE IF NOT EXISTS reviews (
            id SERIAL PRIMARY KEY, order_id INTEGER NOT NULL REFERENCES orders(id),
            from_user_id INTEGER NOT NULL REFERENCES users(id),
            to_user_id INTEGER NOT NULL REFERENCES users(id),
            rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
            comment TEXT, created_at TIMESTAMP DEFAULT NOW(),
            UNIQUE(order_id, from_user_id)
        );
        CREATE TABLE IF NOT EXISTS subscriptions (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            amount REAL NOT NULL, period_start TIMESTAMP NOT NULL,
            period_end TIMESTAMP NOT NULL, status VARCHAR(20) DEFAULT 'active',
            created_at TIMESTAMP DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS favorites (
            customer_id INTEGER NOT NULL REFERENCES users(id),
            executor_id INTEGER NOT NULL REFERENCES users(id),
            created_at TIMESTAMP DEFAULT NOW(),
            PRIMARY KEY (customer_id, executor_id)
        );
        CREATE TABLE IF NOT EXISTS verifications (
            id SERIAL PRIMARY KEY, user_id INTEGER UNIQUE NOT NULL REFERENCES users(id),
            doc_photo VARCHAR(256), status VARCHAR(20) DEFAULT 'pending',
            created_at TIMESTAMP DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS boosts (
            id SERIAL PRIMARY KEY, user_id INTEGER REFERENCES users(id),
            order_id INTEGER REFERENCES orders(id), type VARCHAR(20) NOT NULL,
            expires_at TIMESTAMP NOT NULL, amount REAL DEFAULT 0,
            created_at TIMESTAMP DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS analytics (
            id SERIAL PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id),
            event VARCHAR(64) NOT NULL, meta TEXT DEFAULT '{}',
            created_at TIMESTAMP DEFAULT NOW()
        );
        CREATE TABLE IF NOT EXISTS referrals (
            id SERIAL PRIMARY KEY, referrer_id INTEGER NOT NULL REFERENCES users(id),
            referred_id INTEGER NOT NULL REFERENCES users(id),
            bonus_given INTEGER DEFAULT 0, created_at TIMESTAMP DEFAULT NOW(),
            UNIQUE(referred_id)
        );
        """)
    log.info("✅ PostgreSQL БД инициализирована")

async def is_banned(tg_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT is_banned FROM users WHERE tg_id=$1", tg_id)
        return bool(row and row["is_banned"])

async def ban_user(tg_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET is_banned=1 WHERE tg_id=$1", tg_id)

async def unban_user(tg_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET is_banned=0 WHERE tg_id=$1", tg_id)

async def get_user(tg_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return row_to_dict(await conn.fetchrow("SELECT * FROM users WHERE tg_id=$1", tg_id))

async def get_user_by_id(user_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return row_to_dict(await conn.fetchrow("SELECT * FROM users WHERE id=$1", user_id))

async def create_user(tg_id: int, username: str = None) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO users (tg_id, username) VALUES ($1,$2) ON CONFLICT (tg_id) DO NOTHING",
            tg_id, username)
    return await get_user(tg_id)

async def update_user(tg_id: int, **kwargs):
    if not kwargs: return
    pool = await get_pool()
    fields = ", ".join(f"{k}=${i+2}" for i, k in enumerate(kwargs))
    async with pool.acquire() as conn:
        await conn.execute(f"UPDATE users SET {fields} WHERE tg_id=$1", tg_id, *kwargs.values())

async def get_executor_profile(user_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return row_to_dict(await conn.fetchrow("SELECT * FROM executor_profiles WHERE user_id=$1", user_id))

async def upsert_executor_profile(user_id: int, **kwargs):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO executor_profiles (user_id) VALUES ($1) ON CONFLICT (user_id) DO NOTHING", user_id)
        if kwargs:
            fields = ", ".join(f"{k}=${i+2}" for i, k in enumerate(kwargs))
            await conn.execute(f"UPDATE executor_profiles SET {fields} WHERE user_id=$1", user_id, *kwargs.values())

async def update_executor_total_orders(executor_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("""
            UPDATE executor_profiles SET total_orders=(
                SELECT COUNT(*) FROM orders WHERE executor_id=$1 AND status='done'
            ) WHERE user_id=$1""", executor_id)

async def create_order(customer_id: int, **kwargs) -> int:
    pool = await get_pool()
    cols = ["customer_id"] + list(kwargs.keys())
    vals = [customer_id] + list(kwargs.values())
    ph = ", ".join(f"${i+1}" for i in range(len(vals)))
    async with pool.acquire() as conn:
        row = await conn.fetchrow(f"INSERT INTO orders ({', '.join(cols)}) VALUES ({ph}) RETURNING id", *vals)
        return row["id"]

async def get_order(order_id: int) -> Optional[dict]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return row_to_dict(await conn.fetchrow("SELECT * FROM orders WHERE id=$1", order_id))

async def update_order(order_id: int, **kwargs):
    if not kwargs: return
    pool = await get_pool()
    fields = ", ".join(f"{k}=${i+2}" for i, k in enumerate(kwargs))
    async with pool.acquire() as conn:
        await conn.execute(f"UPDATE orders SET {fields} WHERE id=$1", order_id, *kwargs.values())

async def get_orders_for_executor(user_id: int, city: str, categories: list) -> list:
    if not categories: return []
    pool = await get_pool()
    ph = ", ".join(f"${i+3}" for i in range(len(categories)))
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT o.*, u.name as customer_name, u.rating as customer_rating
            FROM orders o JOIN users u ON u.id=o.customer_id
            WHERE o.status='new' AND o.city=$1 AND o.category IN ({ph}) AND o.customer_id!=$2
            ORDER BY o.created_at DESC LIMIT 20""", city, user_id, *categories)
        return rows_to_list(rows)

async def get_orders_by_district(user_id: int, city: str, district: str, categories: list) -> list:
    if not categories: return []
    pool = await get_pool()
    ph = ", ".join(f"${i+4}" for i in range(len(categories)))
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT o.*, u.name as customer_name, u.rating as customer_rating
            FROM orders o JOIN users u ON u.id=o.customer_id
            WHERE o.status='new' AND o.city=$1 AND o.district=$2 AND o.category IN ({ph}) AND o.customer_id!=$3
            ORDER BY o.created_at DESC LIMIT 20""", city, district, user_id, *categories)
        return rows_to_list(rows)

async def get_orders_near_location(user_id: int, lat: float, lon: float, categories: list, radius_km: float=10) -> list:
    if not categories: return []
    pool = await get_pool()
    ph = ", ".join(f"${i+2}" for i in range(len(categories)))
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT o.*, u.name as customer_name, u.rating as customer_rating,
                   COALESCE(o.latitude,u.latitude) as order_lat,
                   COALESCE(o.longitude,u.longitude) as order_lon
            FROM orders o JOIN users u ON u.id=o.customer_id
            WHERE o.status='new' AND o.category IN ({ph}) AND o.customer_id!=$1
              AND (o.latitude IS NOT NULL OR u.latitude IS NOT NULL)
            ORDER BY o.created_at DESC LIMIT 100""", user_id, *categories)
    import math
    def hav(lat1,lon1,lat2,lon2):
        R=6371; dlat=math.radians(lat2-lat1); dlon=math.radians(lon2-lon1)
        a=math.sin(dlat/2)**2+math.cos(math.radians(lat1))*math.cos(math.radians(lat2))*math.sin(dlon/2)**2
        return R*2*math.asin(math.sqrt(a))
    result=[]
    for row in rows:
        r=dict(row)
        if r.get("order_lat") and r.get("order_lon"):
            d=hav(lat,lon,r["order_lat"],r["order_lon"])
            if d<=radius_km:
                r["distance_str"]=f"{int(d*1000)} м" if d<1 else f"{round(d,1)} км"
                r["distance_km"]=round(d,3); result.append(r)
    return sorted(result,key=lambda x:x["distance_km"])

async def get_customer_orders(customer_id: int) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return rows_to_list(await conn.fetch("SELECT * FROM orders WHERE customer_id=$1 ORDER BY created_at DESC", customer_id))

async def get_urgent_orders(user_id: int, city: str, categories: list) -> list:
    if not categories: return []
    pool = await get_pool()
    ph = ", ".join(f"${i+3}" for i in range(len(categories)))
    async with pool.acquire() as conn:
        rows = await conn.fetch(f"""
            SELECT o.*, u.name as customer_name, u.rating as customer_rating
            FROM orders o JOIN users u ON u.id=o.customer_id
            WHERE o.status='new' AND o.is_urgent=1 AND o.city=$1 AND o.category IN ({ph}) AND o.customer_id!=$2
            ORDER BY o.created_at DESC LIMIT 10""", city, user_id, *categories)
        return rows_to_list(rows)

async def get_stale_orders(hours: int=2) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT o.*, u.tg_id as customer_tg_id, u.name as customer_name
            FROM orders o JOIN users u ON u.id=o.customer_id
            WHERE o.status='new'
              AND o.created_at < NOW() - ($1 || ' hours')::INTERVAL
              AND (SELECT COUNT(*) FROM responses r WHERE r.order_id=o.id)=0
              AND o.reminded=0""", str(hours))
        return rows_to_list(rows)

async def create_response(order_id: int, executor_id: int, message: str, price: int) -> Optional[int]:
    pool = await get_pool()
    async with pool.acquire() as conn:
        try:
            row = await conn.fetchrow(
                "INSERT INTO responses (order_id,executor_id,message,price) VALUES ($1,$2,$3,$4) RETURNING id",
                order_id, executor_id, message, price)
            return row["id"]
        except asyncpg.UniqueViolationError:
            return None

async def get_responses_for_order(order_id: int) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT r.*, u.name, u.rating, u.reviews_cnt, u.tg_id as executor_tg_id
            FROM responses r JOIN users u ON u.id=r.executor_id
            WHERE r.order_id=$1 ORDER BY u.rating DESC""", order_id)
        return rows_to_list(rows)

async def accept_response(response_id: int, order_id: int, executor_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE responses SET status='accepted' WHERE id=$1", response_id)
        await conn.execute("UPDATE responses SET status='rejected' WHERE order_id=$1 AND id!=$2", order_id, response_id)
        await conn.execute("UPDATE orders SET status='active', executor_id=$1 WHERE id=$2", executor_id, order_id)

async def get_executor_responses(executor_id: int) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT r.*, o.category, o.description, o.city, o.status as order_status, u.name as customer_name
            FROM responses r JOIN orders o ON o.id=r.order_id JOIN users u ON u.id=o.customer_id
            WHERE r.executor_id=$1 ORDER BY r.created_at DESC""", executor_id)
        return rows_to_list(rows)

async def create_review(order_id: int, from_user_id: int, to_user_id: int, rating: int, comment: str) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        try:
            await conn.execute(
                "INSERT INTO reviews (order_id,from_user_id,to_user_id,rating,comment) VALUES ($1,$2,$3,$4,$5)",
                order_id, from_user_id, to_user_id, rating, comment)
            await conn.execute("""
                UPDATE users SET
                    rating=(SELECT AVG(rating) FROM reviews WHERE to_user_id=$1),
                    reviews_cnt=(SELECT COUNT(*) FROM reviews WHERE to_user_id=$1)
                WHERE id=$1""", to_user_id)
            return True
        except asyncpg.UniqueViolationError:
            return False

async def get_reviews_for_user(user_id: int, limit: int=10) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT r.*, u.name as author_name FROM reviews r JOIN users u ON u.id=r.from_user_id
            WHERE r.to_user_id=$1 ORDER BY r.created_at DESC LIMIT $2""", user_id, limit)
        return rows_to_list(rows)

async def has_review(order_id: int, from_user_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow("SELECT 1 FROM reviews WHERE order_id=$1 AND from_user_id=$2", order_id, from_user_id) is not None

async def activate_subscription(user_id: int, days: int=30, amount: float=15.0):
    now=datetime.utcnow(); end=now+timedelta(days=days)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO subscriptions (user_id,amount,period_start,period_end) VALUES ($1,$2,$3,$4)", user_id, amount, now, end)
        await conn.execute("UPDATE users SET sub_until=$1 WHERE id=$2", end, user_id)

async def has_active_subscription(user_id: int) -> bool:
    return True  # FREE PERIOD — убери эту строку когда включишь оплату

async def toggle_favorite(customer_id: int, executor_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        row = await conn.fetchrow("SELECT 1 FROM favorites WHERE customer_id=$1 AND executor_id=$2", customer_id, executor_id)
        if row:
            await conn.execute("DELETE FROM favorites WHERE customer_id=$1 AND executor_id=$2", customer_id, executor_id)
            await conn.execute("UPDATE executor_profiles SET favorites_cnt=GREATEST(0,favorites_cnt-1) WHERE user_id=$1", executor_id)
            return False
        await conn.execute("INSERT INTO favorites (customer_id,executor_id) VALUES ($1,$2)", customer_id, executor_id)
        await conn.execute("UPDATE executor_profiles SET favorites_cnt=favorites_cnt+1 WHERE user_id=$1", executor_id)
        return True

async def get_favorites(customer_id: int) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT u.*, ep.categories, ep.description, ep.avg_price
            FROM favorites f JOIN users u ON u.id=f.executor_id
            LEFT JOIN executor_profiles ep ON ep.user_id=u.id
            WHERE f.customer_id=$1 ORDER BY f.created_at DESC""", customer_id)
        return rows_to_list(rows)

async def submit_verification(user_id: int, doc_photo: str):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute(
            "INSERT INTO verifications (user_id,doc_photo,status) VALUES ($1,$2,'pending') ON CONFLICT (user_id) DO UPDATE SET doc_photo=$2,status='pending'",
            user_id, doc_photo)

async def approve_verification(user_id: int):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE verifications SET status='approved' WHERE user_id=$1", user_id)
        await conn.execute("UPDATE users SET is_verified=1 WHERE id=$1", user_id)

async def get_pending_verifications() -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("SELECT v.*, u.name, u.tg_id FROM verifications v JOIN users u ON u.id=v.user_id WHERE v.status='pending'")
        return rows_to_list(rows)

async def create_boost(user_id: int=None, order_id: int=None, boost_type: str="profile", hours: int=48, amount: float=0):
    expires=datetime.utcnow()+timedelta(hours=hours)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO boosts (user_id,order_id,type,expires_at,amount) VALUES ($1,$2,$3,$4,$5)", user_id, order_id, boost_type, expires, amount)

async def is_boosted(entity_id: int, boost_type: str) -> bool:
    col="order_id" if boost_type=="order" else "user_id"
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow(f"SELECT 1 FROM boosts WHERE {col}=$1 AND type=$2 AND expires_at>NOW()", entity_id, boost_type) is not None

async def track_event(user_id: int, event: str, meta: dict=None):
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("INSERT INTO analytics (user_id,event,meta) VALUES ($1,$2,$3)", user_id, event, json.dumps(meta or {}))

async def get_executor_analytics(user_id: int) -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        pv = await conn.fetchval("SELECT COUNT(*) FROM analytics WHERE user_id=$1 AND event='profile_view'", user_id) or 0
        tr = await conn.fetchval("SELECT COUNT(*) FROM responses WHERE executor_id=$1", user_id) or 0
        do = await conn.fetchval("SELECT COUNT(*) FROM orders WHERE executor_id=$1 AND status='done'", user_id) or 0
        acc = await conn.fetchval("SELECT COUNT(*) FROM responses WHERE executor_id=$1 AND status='accepted'", user_id) or 0
        ar = await conn.fetchval("SELECT AVG(rating) FROM reviews WHERE to_user_id=$1", user_id) or 0
        return {"profile_views":pv,"total_responses":tr,"done_orders":do,"conversion":round(acc/max(tr,1)*100,1),"avg_rating":round(ar,2)}

async def create_referral(referrer_id: int, referred_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        try:
            await conn.execute("INSERT INTO referrals (referrer_id,referred_id) VALUES ($1,$2)", referrer_id, referred_id)
            return True
        except Exception:
            return False

async def get_referral_count(user_id: int) -> int:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchval("SELECT COUNT(*) FROM referrals WHERE referrer_id=$1", user_id) or 0

async def activate_pro(user_id: int, days: int=30):
    end=datetime.utcnow()+timedelta(days=days)
    pool = await get_pool()
    async with pool.acquire() as conn:
        await conn.execute("UPDATE users SET is_pro=1, pro_until=$1 WHERE id=$2", end, user_id)

async def is_pro(user_id: int) -> bool:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return await conn.fetchrow("SELECT 1 FROM users WHERE id=$1 AND is_pro=1 AND pro_until>NOW()", user_id) is not None

async def get_matching_executors(order: dict) -> list:
    pool = await get_pool()
    async with pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT u.tg_id, u.name, u.id, ep.categories, ep.avg_price
            FROM users u JOIN executor_profiles ep ON ep.user_id=u.id
            WHERE u.is_executor=1 AND u.city=$1 AND u.id!=$2 AND u.is_banned=0
        """, order.get("city"), order.get("customer_id"))
    matched=[]
    for row in rows:
        r=dict(row); cats=json.loads(r.get("categories") or "[]")
        if order.get("category") in cats:
            score=70
            if r.get("avg_price") and order.get("price_from"):
                if order["price_from"]<=r["avg_price"]<=(order.get("price_to") or 99999): score+=20
            matched.append({**r,"score":score})
    return sorted(matched,key=lambda x:x["score"],reverse=True)

async def get_stats() -> dict:
    pool = await get_pool()
    async with pool.acquire() as conn:
        return {
            "users":         await conn.fetchval("SELECT COUNT(*) FROM users") or 0,
            "executors":     await conn.fetchval("SELECT COUNT(*) FROM users WHERE is_executor=1") or 0,
            "customers":     await conn.fetchval("SELECT COUNT(*) FROM users WHERE is_customer=1") or 0,
            "orders":        await conn.fetchval("SELECT COUNT(*) FROM orders") or 0,
            "active_orders": await conn.fetchval("SELECT COUNT(*) FROM orders WHERE status='new'") or 0,
            "done_orders":   await conn.fetchval("SELECT COUNT(*) FROM orders WHERE status='done'") or 0,
            "revenue":       await conn.fetchval("SELECT COALESCE(SUM(amount),0) FROM subscriptions WHERE status='active'") or 0,
            "active_subs":   await conn.fetchval("SELECT COUNT(*) FROM subscriptions WHERE status='active'") or 0,
        }
