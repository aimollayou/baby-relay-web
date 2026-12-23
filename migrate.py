#!/usr/bin/env python3
"""구 미니앱 SQLite → relay-web 다중 사용자 DB 로 마이그레이션.

사용:
    python3 migrate.py --from ../mini-apps/baby-relay-idea/data/relay.sqlite3 \
                       --to   ./data/relay-web.sqlite3

구 DB(mini-apps/baby-relay-idea/app.py)의 테이블: users(user_key, created_at),
profiles, item_records, sample_requests.
새 DB(relay-web/app.py)는 같은 이름에 users 컬럼이 늘고(auth_provider, kakao_id, status, is_admin, last_login_at),
user_items / matches / notifications / email_outbox / brands / reviews / review_requests /
brand_campaigns / brand_campaign_targets 가 추가된다.
스키마 버전은 app.py 의 SCHEMA_VERSION(현재 10)을 따른다 — brands 테이블과
user_items·sample_requests·reviews·brand_campaigns 의 brand_id 연결(브랜드관),
reviews.rating(후기 별점), 프로필의 verified_at·birth_date(생년월일·출생 예정일, 선택),
스키마 v9 의 브랜드관 쇼케이스(brands.name_en·hero_color·hero_image·story_title·story_body·materials_json·likes_base)
과 brand_likes(찜 토글), 스키마 v10 의 아기방 집들이(rooms · room_tags · room_tag_curious, 예시 집들이 4곳 시드)가 늘었다.
app.py 를 import 할 때 init_db() 가 대상 DB 에 스키마를 만들고, 예전(v7 이하) DB 파일이면
ALTER TABLE 로 새 컬럼을 붙인다.
몇 번을 다시 돌려도 같은 결과가 나온다(INSERT OR REPLACE).
"""
import argparse
import os
import sqlite3
import sys


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--from", dest="src", required=True, help="구 미니앱 sqlite 파일 경로")
    ap.add_argument("--to", dest="dst", required=True, help="새 relay-web sqlite 파일 경로")
    args = ap.parse_args()

    if not os.path.isfile(args.src):
        print("원본 DB가 없어요:", args.src, file=sys.stderr)
        return 1

    # app.py 를 불러오기 전에 대상 경로를 환경변수로 지정 (import 시 init_db 가 대상 DB에 스키마를 만든다)
    os.environ["RELAY_DB_PATH"] = os.path.abspath(args.dst)
    os.makedirs(os.path.dirname(os.path.abspath(args.dst)) or ".", exist_ok=True)
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import app as webapp  # noqa: E402

    src = sqlite3.connect(args.src)
    src.row_factory = sqlite3.Row
    dst = sqlite3.connect(os.path.abspath(args.dst))
    dst.row_factory = sqlite3.Row
    dst.executescript(webapp.SCHEMA)

    def table_exists(name):
        return src.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone() is not None

    def cols(name):
        return [r["name"] for r in src.execute("PRAGMA table_info(%s)" % name)]

    counts = {}

    # users — 구 미니앱은 피클 헤더(X-User 해시)로 들어온 사람들 → auth_provider='pickle'
    n = 0
    if table_exists("users"):
        for r in src.execute("SELECT * FROM users"):
            key = r["user_key"]
            dst.execute(
                "INSERT OR REPLACE INTO users (user_key, auth_provider, kakao_id, status, is_admin, created_at, last_login_at) "
                "VALUES (?,?,?,?,?,?,?)",
                (key, "pickle", None, "active", 0, r["created_at"] if "created_at" in r.keys() else webapp.now_str(), None),
            )
            n += 1
    counts["users"] = n

    # profiles — 3항목 원칙(닉네임·태명·생년월+성별) 외 컬럼은 구 DB에도 없다
    n = 0
    if table_exists("profiles"):
        for r in src.execute("SELECT * FROM profiles"):
            dst.execute(
                "INSERT OR REPLACE INTO profiles (user_key, guardian_nick, baby_nick, birth_ym, sex, "
                "privacy_consent, privacy_at, brand_consent, brand_at, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (r["user_key"], r["guardian_nick"], r["baby_nick"], r["birth_ym"], r["sex"],
                 r["privacy_consent"], r["privacy_at"], r["brand_consent"], r["brand_at"],
                 r["created_at"], r["updated_at"]),
            )
            n += 1
    counts["profiles"] = n

    n = 0
    if table_exists("item_records"):
        for r in src.execute("SELECT * FROM item_records"):
            dst.execute(
                "INSERT OR REPLACE INTO item_records (user_key, item_id, cert_json, pass_json, updated_at) VALUES (?,?,?,?,?)",
                (r["user_key"], r["item_id"], r["cert_json"], r["pass_json"], r["updated_at"]),
            )
            n += 1
    counts["item_records"] = n

    n = 0
    if table_exists("sample_requests"):
        for r in src.execute("SELECT * FROM sample_requests"):
            dst.execute(
                "INSERT OR REPLACE INTO sample_requests (user_key, sample_id, applied_at, received_at) VALUES (?,?,?,?)",
                (r["user_key"], r["sample_id"], r["applied_at"], r["received_at"]),
            )
            n += 1
    counts["sample_requests"] = n

    # 구 비밀번호·실명 같은 컬럼은 옮기지 않는다(구 DB에도 없음).
    dst.commit()
    dst.close()
    src.close()
    print("마이그레이션 완료 →", os.path.abspath(args.dst), "(스키마 v%d)" % webapp.SCHEMA_VERSION)
    for k, v in counts.items():
        print("  %-16s %d행" % (k, v))
    con = sqlite3.connect(os.path.abspath(args.dst))
    brand_rows = con.execute("SELECT COUNT(*) FROM brands").fetchone()[0]
    room_rows = con.execute("SELECT COUNT(*) FROM rooms").fetchone()[0]
    ver = con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()
    con.close()
    print("  brands           %d행 (예시 브랜드 포함 · 스키마 버전 %s)" % (brand_rows, ver[0] if ver else "?"))
    print("  rooms            %d행 (예시 아기방 집들이 포함)" % room_rows)
    print("참고: 사진은 구 DB의 item_records.cert_json 안 data URL 그대로 살아 있다(새 화면이 그대로 표시).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
