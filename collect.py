"""Collect only new public posts from Telegram channel @doc_pool.

The Telegram account session is supplied as a GitHub Actions secret. No session
data, private chats, downloaded PDFs, or full PDF text are written to the repo.
"""

import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from telethon import TelegramClient
from telethon.sessions import StringSession
from telethon.tl.types import DocumentAttributeFilename


CHANNEL = "doc_pool"
FEED = Path("feed.json")
INITIAL_SINCE = datetime(2026, 12, 8, 15, 0, tzinfo=timezone.utc)  # Dec 9 KST
MAX_SCAN = 5000
KEEP_DAYS = 7


def load_feed():
    if not FEED.exists():
        return {"channel": CHANNEL, "highest_id": 0, "posts": []}
    feed = json.loads(FEED.read_text(encoding="utf-8"))
    if feed.get("channel") != CHANNEL:
        raise ValueError("Feed is for a different channel")
    return feed


def document_name(message):
    if not message.document:
        return None
    for attribute in message.document.attributes:
        if isinstance(attribute, DocumentAttributeFilename):
            return attribute.file_name
    return None


def record(message):
    document = message.document
    return {
        "id": message.id,
        "posted_at_utc": message.date.astimezone(timezone.utc).isoformat(),
        "url": f"https://t.me/{CHANNEL}/{message.id}",
        "caption": message.message or "",
        "document_name": document_name(message),
        "document_mime": document.mime_type if document else None,
        "document_bytes": document.size if document else None,
        "pdf_read": False,
    }


async def main():
    api_id = int(os.environ["TG_API_ID"])
    api_hash = os.environ["TG_API_HASH"]
    session = os.environ["TG_SESSION"]
    feed = load_feed()
    previous_id = int(feed["highest_id"])
    now = datetime.now(timezone.utc)
    new_posts = []
    scanned = 0

    async with TelegramClient(StringSession(session), api_id, api_hash) as client:
        if not await client.is_user_authorized():
            raise RuntimeError("Telegram session has expired; feed was not updated")
        entity = await client.get_entity(CHANNEL)
        if getattr(entity, "username", "").lower() != CHANNEL:
            raise RuntimeError("Resolved Telegram channel does not match @doc_pool")
        async for message in client.iter_messages(entity, min_id=previous_id):
            scanned += 1
            if scanned > MAX_SCAN:
                raise RuntimeError("Too many unseen posts; feed was not updated")
            if previous_id == 0 and message.date < INITIAL_SINCE:
                break
            if message.id <= previous_id:
                break
            new_posts.append(record(message))

    prior = {post["id"]: post for post in feed["posts"]}
    for post in new_posts:
        prior[post["id"]] = post
    cutoff = now - timedelta(days=KEEP_DAYS)
    retained = [
        post for post in prior.values()
        if datetime.fromisoformat(post["posted_at_utc"]) >= cutoff
    ]
    retained.sort(key=lambda post: post["id"])
    updated = {
        "channel": CHANNEL,
        "checked_at_utc": now.isoformat(),
        "highest_id": max([previous_id] + [post["id"] for post in new_posts]),
        "new_post_ids": sorted(post["id"] for post in new_posts),
        "posts": retained,
        "source": "Telegram authenticated API; only @doc_pool read",
        "note": "PDF contents are not stored. Captions and filenames are public-channel material.",
    }
    FEED.write_text(json.dumps(updated, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"Checked @{CHANNEL}: {scanned} scanned, {len(new_posts)} new, {len(retained)} retained")


if __name__ == "__main__":
    asyncio.run(main())
