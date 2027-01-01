"""Vox Mini App: бэкенд. Кладётся рядом с основным файлом бота."""
import hashlib
import hmac
import io
import json
import os
import time
import urllib.parse

from aiohttp import web

HTML_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "miniapp.html")

CT = {
    "photo": "image/jpeg", "video": "video/mp4", "video_note": "video/mp4",
    "voice": "audio/ogg", "audio": "audio/mpeg", "sticker": "image/webp",
}


async def init_db(conn):
    await conn.execute(
        """CREATE TABLE IF NOT EXISTS vox_log (
            id BIGSERIAL PRIMARY KEY, owner_id BIGINT, chat_id BIGINT, user_id BIGINT,
            name TEXT, kind TEXT, text TEXT, new_text TEXT,
            media_type TEXT, media_file_id TEXT, ts BIGINT)"""
    )
    await conn.execute("CREATE INDEX IF NOT EXISTS vox_log_owner ON vox_log (owner_id, ts DESC)")


async def log_event(execute, fetchrow, owner_id, chat_id, user_id, name, kind, text,
                    new_text=None, media_type=None, file_id=None):
    """kind: 'deleted' или 'edited'"""
    try:
        row = await fetchrow(
            """INSERT INTO vox_log (owner_id, chat_id, user_id, name, kind, text, new_text,
                                    media_type, media_file_id, ts)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id""",
            owner_id, chat_id, user_id, name, kind, text, new_text, media_type, file_id, int(time.time()),
        )
        await execute("INSERT INTO product_events (user_id, event_name, ts) VALUES ($1,$2,$3)", owner_id, "event_saved", int(time.time()))
        return row["id"]
    except Exception as e:
        print("[miniapp] log_event error:", e)


def check_init(token: str, init_data: str):
    """Проверка подписи Telegram initData. Возвращает dict пользователя или None."""
    try:
        data = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True))
        got = data.pop("hash", None)
        if not got:
            return None
        s = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
        secret = hmac.new(b"WebAppData", token.encode(), hashlib.sha256).digest()
        calc = hmac.new(secret, s.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calc, got):
            return None
        if time.time() - int(data.get("auth_date", 0)) > 86400:
            return None
        return json.loads(data["user"])
    except Exception:
        return None


def register(app, bot, token, fetchrow, fetchall, sub_ok, bot_username):
    def user_of(r):
        u = check_init(token, r.query.get("auth", ""))
        if not u:
            raise web.HTTPUnauthorized(text="bad auth")
        return u

    async def page(r):
        return web.FileResponse(HTML_PATH, headers={"Cache-Control": "no-cache"})

    async def data(r):
        u = user_of(r)
        uid = u["id"]
        urow = await fetchrow("SELECT sub_days, stars_balance, trial_expires_at FROM users WHERE user_id=$1", uid)
        ok = await sub_ok(uid)
        await fetchall("INSERT INTO product_events (user_id, event_name, ts) VALUES ($1,$2,$3),($1,$4,$3)", uid, "app_opened", int(time.time()), "archive_opened")
        out = {
            "uid": uid, "name": u.get("first_name", ""), "bot": bot_username, "ok": ok,
            "days": urow["sub_days"] if urow else 0,
            "trial_left": max(0, (urow["trial_expires_at"] or 0) - int(time.time())) if urow else 0,
            "stars": urow["stars_balance"] if urow else 0,
            "items": [],
            "stats": {"deleted": 0, "edited": 0, "media": 0, "days": {}, "top": []},
        }
        rows = await fetchall(
            """SELECT id, name, kind, text, new_text, media_type, ts FROM vox_log
               WHERE owner_id=$1 ORDER BY ts DESC LIMIT 300""", uid)
        out["items"] = [dict(x) for x in rows]
        if rows:
            await fetchall("INSERT INTO product_events (user_id, event_name, ts) VALUES ($1,$2,$3)", uid, "archive_event_seen", int(time.time()))
        st = out["stats"]
        for x in await fetchall(
            "SELECT kind, (media_type IS NOT NULL) AS m, COUNT(*) AS c FROM vox_log "
            "WHERE owner_id=$1 GROUP BY 1,2", uid):
            if x["kind"] == "deleted":
                st["deleted"] += x["c"]
                if x["m"]:
                    st["media"] += x["c"]
            else:
                st["edited"] += x["c"]
        for x in await fetchall(
            "SELECT (ts/86400) AS d, COUNT(*) AS c FROM vox_log WHERE owner_id=$1 AND ts>$2 GROUP BY 1",
            uid, int(time.time()) - 8 * 86400):
            st["days"][int(x["d"])] = x["c"]
        st["top"] = [dict(x) for x in await fetchall(
            "SELECT name, COUNT(*) AS c FROM vox_log WHERE owner_id=$1 AND kind='deleted' "
            "GROUP BY name ORDER BY c DESC LIMIT 5", uid)]
        return web.json_response(out)

    async def media(r):
        u = user_of(r)
        try:
            rid = int(r.query.get("id", "0"))
        except ValueError:
            raise web.HTTPBadRequest()
        row = await fetchrow(
            "SELECT media_type, media_file_id FROM vox_log WHERE id=$1 AND owner_id=$2", rid, u["id"])
        if not row or not row["media_file_id"]:
            raise web.HTTPNotFound()
        try:
            buf = io.BytesIO()
            await bot.download(row["media_file_id"], destination=buf)
        except Exception:
            raise web.HTTPNotFound()
        return web.Response(
            body=buf.getvalue(),
            content_type=CT.get(row["media_type"], "application/octet-stream"),
            headers={"Cache-Control": "private, max-age=3600"},
        )

    async def delete(r):
        u = user_of(r)
        rid = r.query.get("id", "")
        if rid == "all":
            await fetchall("DELETE FROM vox_log WHERE owner_id=$1 RETURNING id", u["id"])
        elif rid.isdigit():
            await fetchall("DELETE FROM vox_log WHERE id=$1 AND owner_id=$2 RETURNING id", int(rid), u["id"])
        else:
            raise web.HTTPBadRequest()
        return web.json_response({"ok": True})

    app.router.add_post("/api/delete", delete)
    app.router.add_get("/app", page)
    app.router.add_get("/api/data", data)
    app.router.add_get("/api/media", media)
  
