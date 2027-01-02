"""Kiểm tra / dọn bài đã lên lịch trên Facebook Page.

Chạy trong GitHub Actions (nơi có secret FB_PAGE_ACCESS_TOKEN), không chạy
trên máy cá nhân để tránh lộ token.

Ví dụ:
    python scripts/fb_ops.py --action list
    python scripts/fb_ops.py --action delete --post-id 779128505447030_123456
"""

from __future__ import annotations

import argparse
import base64
import os
import sys
from datetime import datetime, timedelta, timezone

import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
from worker.scheduler import build_slots

GRAPH = "https://graph.facebook.com"
VN = timezone(timedelta(hours=7))


def _get(path: str, params: dict, token: str) -> dict:
    params = {**params, "access_token": token}
    with httpx.Client(timeout=60) as client:
        r = client.get(f"{GRAPH}/{path}", params=params)
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise SystemExit(f"Graph API lỗi {r.status_code}: {data}")
    return data


def _delete(path: str, token: str) -> dict:
    with httpx.Client(timeout=60) as client:
        r = client.delete(f"{GRAPH}/{path}", params={"access_token": token})
    data = r.json() if r.content else {}
    if r.status_code >= 400:
        raise SystemExit(f"Graph API lỗi {r.status_code}: {data}")
    return data


def _post_form(path: str, data: dict, token: str) -> dict:
    body = {**data, "access_token": token}
    with httpx.Client(timeout=60) as client:
        r = client.post(f"{GRAPH}/{path}", data=body)
    payload = r.json() if r.content else {}
    if r.status_code >= 400:
        raise SystemExit(f"Graph API lỗi {r.status_code}: {payload}")
    return payload


def _edit_message(path: str, message: str, token: str) -> dict:
    return _post_form(path, {"message": message}, token)


def reschedule_posts(
    version: str,
    page_id: str,
    token: str,
    time_windows: list[str],
    posts_per_day: int,
) -> int:
    """Dời toàn bộ bài đang hẹn giờ sang các khung giờ mới, theo thứ tự cũ."""
    data = _get(
        f"{version}/{page_id}/scheduled_posts",
        {
            "fields": "id,message,scheduled_publish_time,created_time",
            "limit": 100,
        },
        token,
    )
    posts = sorted(
        data.get("data") or [],
        key=lambda p: int(p.get("scheduled_publish_time") or 0),
    )
    if not posts:
        print("Không có bài nào đang hẹn giờ để dời.")
        return 0
    now = datetime.now(timezone.utc)
    slots = build_slots(
        now=now,
        posts_per_day=max(1, int(posts_per_day)),
        time_windows=time_windows,
        jitter_minutes=0,
        timezone_name="Asia/Ho_Chi_Minh",
        horizon_days=30,
        taken=[],
        count=len(posts),
    )
    if len(slots) < len(posts):
        raise SystemExit(
            f"Không đủ khung giờ trống: cần {len(posts)}, tính được {len(slots)}"
        )
    print(f"Dời {len(posts)} bài sang khung giờ mới:")
    failed = 0
    for post, slot in zip(posts, slots):
        post_id = str(post.get("id"))

        def ts(value: int | float) -> str:
            return datetime.fromtimestamp(int(value), tz=timezone.utc).astimezone(VN).strftime(
                "%d/%m/%Y %H:%M"
            )

        old_ts = int(post.get("scheduled_publish_time") or 0)
        new_ts = int(slot.timestamp())
        try:
            res = _post_form(
                f"{version}/{post_id}",
                {"scheduled_publish_time": new_ts},
                token,
            )
        except SystemExit as exc:
            failed += 1
            print(f"LỖI {post_id}: {exc}")
            continue
        print(f"OK {post_id} | {ts(old_ts)} -> {ts(new_ts)} | {res}")
    if failed:
        print(f"Có {failed}/{len(posts)} bài dời lịch thất bại.")
        return 1
    print("Đã dời lịch xong toàn bộ.")
    return 0


def photo_count(post: dict) -> int:
    total = 0
    for att in (post.get("attachments") or {}).get("data") or []:
        subs = (att.get("subattachments") or {}).get("data") or []
        total += len(subs) or 1
    return total


def fmt_ts(value) -> str:
    if not value:
        return "(không rõ)"
    try:
        dt = datetime.fromtimestamp(int(value), tz=timezone.utc)
    except (TypeError, ValueError):
        return str(value)
    return dt.astimezone(VN).strftime("%d/%m/%Y %H:%M")


def diagnose_page(version: str, page_id: str, token: str) -> int:
    fields = (
        "id,name,link,username,is_published,is_permanently_closed,"
        "fan_count,followers_count,category,can_post,verification_status,"
        "has_transitioned_to_new_page_experience,phone,website"
    )
    data = _get(f"{version}/{page_id}", {"fields": fields}, token)
    for key, value in data.items():
        print(f"{key}: {value}")
    return 0


def _print_post(post: dict) -> None:
    print(
        f"- {post.get('id')} | {fmt_ts(post.get('created_time'))} | "
        f"published={post.get('is_published')} | hidden={post.get('is_hidden')} | "
        f"privacy={post.get('privacy')} | {post.get('permalink_url')}\n"
        f"  {((post.get('message') or '').splitlines() or [''])[0][:90]}"
    )


def diagnose_posts(version: str, page_id: str, token: str, limit: int = 10) -> int:
    fields = (
        "id,message,created_time,is_published,is_hidden,is_expired,privacy,"
        "permalink_url,status_type,shares,reactions.summary(total_count),"
        "comments.summary(total_count),attachments{subattachments}"
    )
    data = _get(
        f"{version}/{page_id}/posts",
        {"fields": fields, "limit": limit},
        token,
    )
    posts = data.get("data") or []
    print(f"Bài trên Page (mới nhất): {len(posts)}")
    for post in posts:
        _print_post(post)
        if post.get("attachments"):
            print(f"  ảnh: {photo_count(post)}")
    return 0


def diagnose_feed(version: str, page_id: str, token: str, limit: int = 10) -> int:
    fields = (
        "id,message,created_time,is_published,is_hidden,privacy,"
        "permalink_url,shares,reactions.summary(total_count),"
        "comments.summary(total_count)"
    )
    data = _get(f"{version}/{page_id}/feed", {"fields": fields, "limit": limit}, token)
    posts = data.get("data") or []
    print(f"Feed công khai của Page: {len(posts)}")
    for post in posts:
        _print_post(post)
    return 0


def diagnose_post(version: str, post_id: str, token: str) -> int:
    fields = (
        "id,message,created_time,is_published,is_hidden,is_expired,privacy,"
        "permalink_url,status_type,targeting,feed_targeting,shares,"
        "reactions.summary(total_count),comments.summary(total_count),"
        "attachments{subattachments}"
    )
    data = _get(f"{version}/{post_id}", {"fields": fields}, token)
    for key, value in data.items():
        if key == "attachments":
            print(f"attachments: {photo_count(data)} ảnh")
        else:
            print(f"{key}: {value}")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--action",
        choices=["list", "delete", "edit", "reschedule", "page", "posts", "feed", "post"],
        default="list",
    )
    parser.add_argument("--post-id", default="")
    parser.add_argument("--message-b64", default="")
    parser.add_argument("--time-windows", default="12:00,20:30")
    parser.add_argument("--posts-per-day", type=int, default=2)
    args = parser.parse_args()

    page_id = (os.getenv("FB_PAGE_ID") or "").strip()
    token = (os.getenv("FB_PAGE_ACCESS_TOKEN") or "").strip()
    version = (os.getenv("FB_GRAPH_VERSION") or "v26.0").strip()
    if not page_id or not token:
        raise SystemExit("Thiếu FB_PAGE_ID / FB_PAGE_ACCESS_TOKEN")

    if args.action == "page":
        return diagnose_page(version, page_id, token)
    if args.action == "posts":
        return diagnose_posts(version, page_id, token)
    if args.action == "feed":
        return diagnose_feed(version, page_id, token)
    if args.action == "post":
        if not args.post_id:
            raise SystemExit("Thiếu --post-id")
        return diagnose_post(version, args.post_id, token)
    if args.action == "delete":
        if not args.post_id:
            raise SystemExit("Thiếu --post-id")
        res = _delete(f"{version}/{args.post_id}", token)
        print(f"Đã xóa {args.post_id}: {res}")
        return 0
    if args.action == "edit":
        if not args.post_id or not args.message_b64:
            raise SystemExit("Thiếu --post-id hoặc --message-b64")
        message = base64.b64decode(args.message_b64).decode("utf-8")
        res = _edit_message(f"{version}/{args.post_id}", message, token)
        print(f"Đã sửa caption {args.post_id}: {res}")
        return 0
    if args.action == "reschedule":
        windows = [w.strip() for w in args.time_windows.split(",") if w.strip()]
        if not windows:
            raise SystemExit("Thiếu --time-windows, ví dụ 12:00,20:30")
        return reschedule_posts(
            version, page_id, token, windows, max(1, int(args.posts_per_day))
        )

    data = _get(
        f"{version}/{page_id}/scheduled_posts",
        {
            "fields": "id,message,scheduled_publish_time,created_time,attachments{subattachments}",
            "limit": 25,
        },
        token,
    )
    posts = data.get("data") or []
    print(f"Bài đang hẹn giờ trên Page: {len(posts)}")
    for post in posts:
        first_line = (post.get("message") or "").strip().splitlines()[:1]
        print(
            f"- {post.get('id')} | {fmt_ts(post.get('scheduled_publish_time'))} | "
            f"{photo_count(post)} ảnh | {first_line[0][:70] if first_line else ''}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
