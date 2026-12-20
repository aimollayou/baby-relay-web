"""아기 릴레이 — 웹사이트 백엔드 (Flask + SQLite, 다중 사용자용).

미니앱 미리보기(`mini-apps/baby-relay-idea/app.py`)를 실제 웹서비스 수준으로 끌어올린 것.
- 사람 구분: 카카오 로그인(세션) 또는 로컬 개발용 세션(RELAY_ALLOW_DEV_LOGIN=1, 카카오 키가 없을 때 기본 허용)
- 저장: SQLite 파일 1개(DATA_DIR/relay-web.sqlite3) — 사용자별 행 분리(user_key), 스키마 버전 관리 + migrate.py
- 사진: DATA_DIR/uploads/<사용자해시>/<파일> 에 저장. 배포 시 오브젝트 스토리지로 바꾸는 지점을 주석으로 표시.
- 알림: 웹 알림(notifications 테이블) + 이메일 발송 자리(email_outbox, 실제 발송은 아직 안 함)
- 관리자: /admin?key=RELAY_ADMIN_KEY (또는 관리자 세션)

저장하는 것: 보호자 닉네임, 아이 태명·닉네임, 출생 연·월, 성별, 동의 여부,
옷·용품 기록(인증 사진 선택, 넘김 후기), 샘플 신청·수령, 매칭·알림, 카카오 회원번호.
저장하지 않는 것: 실명, 생일의 '일', 주소·동네, 전화번호, 이메일, 비밀번호.
"""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode

import requests
from flask import (Flask, abort, jsonify, redirect, request, send_from_directory,
                   session, url_for)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data")
DB_PATH = os.environ.get("RELAY_DB_PATH") or os.path.join(DATA_DIR, "relay-web.sqlite3")
UPLOAD_DIR = os.environ.get("RELAY_UPLOAD_DIR") or os.path.join(DATA_DIR, "uploads")

KST = timezone(timedelta(hours=9))
SCHEMA_VERSION = 4
BRAND_KEY = os.environ.get("RELAY_BRAND_KEY", "").strip()

KAKAO_REST_API_KEY = os.environ.get("KAKAO_REST_API_KEY", "").strip()
KAKAO_CLIENT_SECRET = os.environ.get("KAKAO_CLIENT_SECRET", "").strip()
KAKAO_REDIRECT_URI = os.environ.get("KAKAO_REDIRECT_URI", "").strip()
KAKAO_ENABLED = bool(KAKAO_REST_API_KEY)

# 예시 데이터(예시 엄마 4명·예시 옷 4개·예시 샘플 4개·예시 짝)를 켜고 끄는 스위치. 운영에서는 0.
SEED_EXAMPLES = os.environ.get("RELAY_SEED_EXAMPLES", "1") != "0"
# 로그인 없이 로컬에서 테스트하게 해 주는 스위치. 카카오 키가 없으면 기본 1, 키가 있으면 기본 0.
ALLOW_DEV_LOGIN = os.environ.get("RELAY_ALLOW_DEV_LOGIN", "0" if KAKAO_ENABLED else "1") != "0"
# 가입 화면에 예시 아이(알콩이)를 미리 채워 둘지. 로컬 시연용.
PREFILL_EXAMPLE = os.environ.get("RELAY_PREFILL", "1" if SEED_EXAMPLES else "0") != "0"
ADMIN_KEY = os.environ.get("RELAY_ADMIN_KEY", "").strip()

MAX_PHOTO_CHARS = 120_000          # data URL(구형 미니앱 호환) 상한
MAX_UPLOAD_BYTES = 2 * 1024 * 1024  # 업로드 사진 1장 상한 (2MB)
CONDITIONS = ("깨끗", "조금 낡음", "오염")
KINDS = {"clothes": "옷", "toy": "장난감", "supply": "용품"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RELAY_HTTPS", "0") == "1"
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or "relay-dev-secret-change-me"
app.permanent_session_lifetime = timedelta(days=30)


# ── 예시 카탈로그 (층 6개·등급 3단계는 구조라 항상, 사람·옷·짝·샘플은 SEED_EXAMPLES 로 끔) ──
SEED = {
    "app": "baby-relay",
    "version": 3,
    "floors": [
        {"id": "f0", "lo": 0, "hi": 3, "label": "0~3개월"},
        {"id": "f1", "lo": 3, "hi": 6, "label": "3~6개월"},
        {"id": "f2", "lo": 6, "hi": 9, "label": "6~9개월"},
        {"id": "f3", "lo": 9, "hi": 12, "label": "9~12개월"},
        {"id": "f4", "lo": 12, "hi": 15, "label": "12~15개월"},
        {"id": "f5", "lo": 15, "hi": 18, "label": "15~18개월"},
    ],
    "people": [
        {"id": "boksunga", "guardian": "복숭아 엄마", "baby": "복숭아", "birthYm": "2025-10", "sex": "남아", "example": True},
        {"id": "bori", "guardian": "보리 엄마", "baby": "보리", "birthYm": "2026-07", "sex": "남아", "example": True},
        {"id": "damgam", "guardian": "단감 엄마", "baby": "단감", "birthYm": "2026-04", "sex": "여아", "example": True},
        {"id": "tori", "guardian": "토리 엄마", "baby": "토리", "birthYm": "2026-11", "sex": "여아", "example": True},
        {"id": "hodu", "guardian": "호두 엄마", "baby": "호두", "birthYm": "2024-10", "sex": "남아", "example": True, "graduated": True},
    ],
    "items": [
        {
            "id": "c1", "kind": "clothes", "kindLabel": "옷", "name": "기모 우주복", "size": "60",
            "fromId": "boksunga", "receivedAt": "2026-11-08",
            "rule": "같은 10월 출생 · 12개월 터울",
            "seedCert": {"at": "2026-11-20"},
            "stops": [
                {"type": "home", "birthYm": "2024-10", "label": "호두 엄마", "baby": "호두", "example": True, "role": "1번째 집", "note": "처음 입혔어요"},
                {"type": "home", "birthYm": "2025-10", "label": "복숭아 엄마", "baby": "복숭아", "example": True, "role": "2번째 집", "note": "6개월 입힘 · 깨끗"},
                {"type": "me", "role": "3번째 집"},
                {"type": "donate", "role": "나눔", "label": "우리 아가", "note": "세 집을 돌면 나눔으로"},
            ],
        },
        {
            "id": "c2", "kind": "clothes", "kindLabel": "옷", "name": "누빔 패딩 점퍼", "size": "70",
            "fromId": "boksunga", "receivedAt": "2026-11-08",
            "rule": "같은 10월 출생 · 12개월 터울",
            "seedCert": None,
            "stops": [
                {"type": "home", "birthYm": "2025-10", "label": "복숭아 엄마", "baby": "복숭아", "example": True, "role": "1번째 집", "note": "처음 입혔어요"},
                {"type": "me", "role": "2번째 집"},
                {"type": "future", "birthYm": "2027-10", "label": "2027년 10월 예정 남아", "role": "3번째 집", "note": "같은 10월 출생 · 12개월 터울"},
                {"type": "donate", "role": "나눔", "label": "우리 아가", "note": "세 집을 돌면 나눔으로"},
            ],
        },
        {
            "id": "c3", "kind": "clothes", "kindLabel": "옷", "name": "니트 조끼 세트", "size": "70",
            "fromId": "boksunga", "receivedAt": "2026-11-20",
            "rule": "같은 10월 출생 · 12개월 터울",
            "seedCert": None,
            "stops": [
                {"type": "home", "birthYm": "2025-10", "label": "복숭아 엄마", "baby": "복숭아", "example": True, "role": "1번째 집", "note": "처음 입혔어요"},
                {"type": "me", "role": "2번째 집"},
                {"type": "future", "birthYm": "2027-10", "label": "2027년 10월 예정 남아", "role": "3번째 집", "note": "같은 10월 출생 · 12개월 터울"},
                {"type": "donate", "role": "나눔", "label": "우리 아가", "note": "세 집을 돌면 나눔으로"},
            ],
        },
        {
            "id": "t1", "kind": "toy", "kindLabel": "장난감", "name": "실리콘 치발기 세트", "size": "3개월+",
            "fromId": "bori", "receivedAt": "2026-12-10",
            "rule": "개월 수 2개월 차이 · 2026년 7월생 보리",
            "seedCert": {"at": "2026-12-12"},
            "safety": "입에 넣는 장난감이에요. 세척 후 전달해 주세요.",
            "stops": [
                {"type": "home", "birthYm": "2026-07", "label": "보리 엄마", "baby": "보리", "example": True, "role": "보낸 집", "note": "3개월 입힘 · 깨끗"},
                {"type": "me", "role": "지금 쓰는 중"},
                {"type": "future", "birthYm": "2026-11", "label": "토리 엄마", "baby": "토리", "example": True, "role": "다음 집", "note": "개월 수 기준 · 1개월 차이"},
                {"type": "donate", "role": "나눔", "label": "우리 아가", "note": "다 쓰면 나눔으로"},
            ],
        },
    ],
    "pairs": [
        {"id": "p1", "from": "boksunga", "to": "me", "kind": "옷", "what": "옷 3벌", "detail": "같은 10월 출생 · 12개월 터울", "items": ["c1", "c2", "c3"], "auto": True},
        {"id": "p2", "from": "bori", "to": "me", "kind": "장난감", "what": "치발기 1개", "detail": "개월 수 2개월 차이", "items": ["t1"], "auto": True},
        {"id": "p3", "from": "damgam", "to": "bori", "kind": "장난감", "what": "장난감 1개", "detail": "개월 수 4개월 차이", "status": "넘기는 중 · 인증 대기"},
        {"id": "p4", "from": "me", "to": "future", "kind": "옷", "what": "옷 3벌", "detail": "2027년 10월생 예정 · 12개월 터울", "status": "짝꿍 기다리는 중", "items": ["c1", "c2", "c3"]},
        {"id": "p5", "from": "me", "to": "tori", "kind": "장난감", "what": "장난감", "detail": "개월 수 1개월 차이", "status": "다음 차례 (예정)"},
    ],
    "samples": [
        {"id": "s1", "brand": "예시 브랜드 A", "name": "신생아 보습 워시 50ml", "type": "consumable", "typeLabel": "소모품", "band": "0~3개월",
         "note": "한 번 쓰면 사라지는 소모품이에요. 브랜드가 우리에게 보내고, 우리가 각 가정으로 따로 보내요.",
         "seedState": {"receivedAt": "2026-12-05"}, "example": True},
        {"id": "s2", "brand": "예시 브랜드 B", "name": "실리콘 손목 딸랑이", "type": "durable", "typeLabel": "내구품", "band": "0~3개월",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s3", "brand": "예시 브랜드 C", "name": "터미타임 거울", "type": "durable", "typeLabel": "내구품", "band": "3~6개월",
         "note": "재사용할 수 있는 내구품이에요. 입에 닿는 부분은 세척 후 전달해 주세요.",
         "example": True},
        {"id": "s4", "brand": "예시 브랜드 D", "name": "아기 세탁세제 30ml", "type": "consumable", "typeLabel": "소모품", "band": "0~3개월",
         "note": "한 번 쓰면 사라지는 소모품이에요. 브랜드가 우리에게 보내고, 우리가 각 가정으로 따로 보내요.",
         "example": True},
    ],
    "grades": [
        {"id": "seed", "name": "씨앗 선배", "min": 1, "max": 3, "desc": "첫 옷을 넘긴 선배"},
        {"id": "relay", "name": "릴레이 선배", "min": 4, "max": 9, "desc": "릴레이를 이어 온 선배"},
        {"id": "gold", "name": "골드 선배", "min": 10, "max": None, "desc": "열 벌을 넘긴 베테랑 선배"},
    ],
}

ITEM_BY_ID = {i["id"]: i for i in SEED["items"]}
SAMPLE_BY_ID = {s["id"]: s for s in SEED["samples"]}


# ── DB ────────────────────────────────────────────────────────────────────
SCHEMA = """
CREATE TABLE IF NOT EXISTS schema_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS users (
    user_key TEXT PRIMARY KEY,
    auth_provider TEXT NOT NULL,          -- kakao | dev | pickle(구 미니앱)
    kakao_id TEXT,                        -- 카카오 회원번호만 (이메일·전화·이름 저장 안 함)
    status TEXT NOT NULL DEFAULT 'active',
    is_admin INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    last_login_at TEXT
);
CREATE TABLE IF NOT EXISTS profiles (
    user_key TEXT PRIMARY KEY,
    guardian_nick TEXT NOT NULL,
    baby_nick TEXT NOT NULL,
    birth_ym TEXT NOT NULL,
    sex TEXT NOT NULL,
    privacy_consent INTEGER NOT NULL DEFAULT 0,
    privacy_at TEXT,
    guardian_consent INTEGER NOT NULL DEFAULT 0,
    guardian_at TEXT,
    brand_consent INTEGER NOT NULL DEFAULT 0,
    brand_at TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS user_items (
    id TEXT PRIMARY KEY,
    owner_key TEXT NOT NULL,
    kind TEXT NOT NULL,                   -- clothes | toy | supply
    kind_label TEXT NOT NULL,
    name TEXT NOT NULL,
    size TEXT NOT NULL DEFAULT '',
    condition TEXT NOT NULL DEFAULT '깨끗',
    from_label TEXT NOT NULL DEFAULT '',
    received_at TEXT NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    photo TEXT,                           -- '/media/<해시>/<파일>' 또는 data:image/...
    giver_item_id TEXT,                   -- 선배가 넘긴 상품을 넘겨받은 복사본이면 선배 쪽 item_id
    giver_key TEXT,                       -- 그 선배의 user_key
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_records (
    user_key TEXT NOT NULL,
    item_id TEXT NOT NULL,
    cert_json TEXT,
    pass_json TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (user_key, item_id)
);
CREATE TABLE IF NOT EXISTS sample_requests (
    user_key TEXT NOT NULL,
    sample_id TEXT NOT NULL,
    applied_at TEXT,
    received_at TEXT,
    PRIMARY KEY (user_key, sample_id)
);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_key TEXT NOT NULL,               -- 선배(먼저 태어난 아이)
    to_key TEXT NOT NULL,                 -- 후배
    kind TEXT NOT NULL,                   -- clothes | toy
    detail TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'suggested',  -- suggested | certified | passed
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (from_key, to_key, kind)
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    kind TEXT NOT NULL,
    title TEXT NOT NULL,
    body TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    read_at TEXT
);
CREATE TABLE IF NOT EXISTS email_outbox (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    subject TEXT NOT NULL,
    body TEXT NOT NULL,
    created_at TEXT NOT NULL,
    sent_at TEXT
);
CREATE TABLE IF NOT EXISTS reviews (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL UNIQUE,         -- 후배(받은 사람)의 아이템 id
    giver_item_id TEXT,                   -- 선배(준 사람)의 아이템 id
    giver_key TEXT,
    reviewer_key TEXT NOT NULL,
    comment TEXT NOT NULL DEFAULT '',
    condition TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_requests (
    giver_item_id TEXT PRIMARY KEY,
    giver_key TEXT NOT NULL,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brand_campaigns (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    brand_name TEXT NOT NULL,
    title TEXT NOT NULL,
    band TEXT NOT NULL,                   -- 0~3개월 … 15~18개월
    grade TEXT NOT NULL DEFAULT 'any',    -- any | gold | relay | seed
    target_count INTEGER NOT NULL,
    questions_json TEXT,
    close_at TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brand_campaign_targets (
    campaign_id INTEGER NOT NULL,
    user_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (campaign_id, user_key)
);
CREATE INDEX IF NOT EXISTS idx_items_owner ON user_items(owner_key);
CREATE INDEX IF NOT EXISTS idx_notifs_user ON notifications(user_key, id);
CREATE INDEX IF NOT EXISTS idx_matches_to ON matches(to_key);
CREATE INDEX IF NOT EXISTS idx_matches_from ON matches(from_key);
"""


def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db():
    with db() as con:
        con.executescript(SCHEMA)
        # 스키마 v3: 필수 동의 두 번째 칸(아이 정보 수집에 대한 보호자 동의)
        pcols = {r["name"] for r in con.execute("PRAGMA table_info(profiles)")}
        if "guardian_consent" not in pcols:
            con.execute("ALTER TABLE profiles ADD COLUMN guardian_consent INTEGER NOT NULL DEFAULT 0")
        if "guardian_at" not in pcols:
            con.execute("ALTER TABLE profiles ADD COLUMN guardian_at TEXT")
        icols = {r["name"] for r in con.execute("PRAGMA table_info(user_items)")}
        if "giver_item_id" not in icols:
            con.execute("ALTER TABLE user_items ADD COLUMN giver_item_id TEXT")
        if "giver_key" not in icols:
            con.execute("ALTER TABLE user_items ADD COLUMN giver_key TEXT")
        # 예전 가입자(필수 동의를 이미 거친 사람)는 보호자 동의도 거친 것으로 본다
        con.execute(
            "UPDATE profiles SET guardian_consent=1, guardian_at=COALESCE(guardian_at, privacy_at, created_at) "
            "WHERE privacy_consent=1 AND guardian_consent=0"
        )
        con.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('version', ?)", (str(SCHEMA_VERSION),))
        con.commit()


init_db()


def now_str():
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M")


def today_str():
    return datetime.now(KST).strftime("%Y-%m-%d")


def err(message, status=400):
    return jsonify({"ok": False, "error": message}), status


# ── 세션·사용자 ────────────────────────────────────────────────────────────
def current_user_key():
    """요청을 보낸 사람의 user_key. 로그인 전이면 None.

    - 미니앱(피클): 헤더 X-User → 해시(p_...). 구 미니앱 호환용.
    - 웹: 카카오/로컬 로그인 후 session["user_key"].
    """
    x_user = request.headers.get("X-User", "").strip()
    if x_user:
        return "p_" + hashlib.sha256(("relay-pickle:" + x_user).encode("utf-8")).hexdigest()[:24]
    return session.get("user_key")


def ensure_user(con, key, provider=None, kakao_id=None):
    row = con.execute("SELECT * FROM users WHERE user_key=?", (key,)).fetchone()
    if not row:
        if provider is None:
            provider = key.split(":", 1)[0] if ":" in key else ("dev" if key.startswith("w_") else "pickle")
        if provider == "p_":
            provider = "pickle"
        if provider == "w_":
            provider = "dev"
        con.execute(
            "INSERT INTO users (user_key, auth_provider, kakao_id, created_at, last_login_at) VALUES (?,?,?,?,?)",
            (key, provider, kakao_id, now_str(), now_str()),
        )
    return con.execute("SELECT * FROM users WHERE user_key=?", (key,)).fetchone()


def start_session(con, key, provider, kakao_id=None):
    ensure_user(con, key, provider, kakao_id)
    con.execute("UPDATE users SET last_login_at=? WHERE user_key=?", (now_str(), key))
    con.commit()
    session.clear()
    session["user_key"] = key
    session.permanent = True


def is_admin_request():
    if session.get("is_admin"):
        return True
    if ADMIN_KEY and request.headers.get("X-Admin-Key", "") == ADMIN_KEY:
        return True
    return False


def user_dir(key):
    return hashlib.sha256(("relay-media:" + key).encode("utf-8")).hexdigest()[:16]


# ── 알림·이메일 자리 ───────────────────────────────────────────────────────
def notify(con, user_key, kind, title, body=""):
    con.execute(
        "INSERT INTO notifications (user_key, kind, title, body, created_at) VALUES (?,?,?,?,?)",
        (user_key, kind, title, body, now_str()),
    )
    # 이메일 발송 자리: 이메일 주소는 수집하지 않으므로(개인정보 3항목 원칙) 지금은 로그만 찍는다.
    # 배포 후 알림 채널(예: 카카오 알림톡·자체 푸시·별도 동의 받은 이메일)이 정해지면
    # 이 함수에서 email_outbox 를 읽어 실제 발송하는 워커로 바꾸면 된다.
    con.execute(
        "INSERT INTO email_outbox (user_key, subject, body, created_at) VALUES (?,?,?,?)",
        (user_key, title, body, now_str()),
    )
    app.logger.info("[notify→email-stub] user=%s kind=%s title=%s", user_key[:10], kind, title)


# ── 매칭 제안 ──────────────────────────────────────────────────────────────
def _ym_diff(a, b):
    pa, pb = a.split("-"), b.split("-")
    return (int(pb[0]) - int(pa[0])) * 12 + (int(pb[1]) - int(pa[1]))


def suggest_matches(con, key):
    """새로 프로필을 저장한 사람과 같은 달·같은 성별 1년 터울(옷), 가까운 개월 수(장난감)인
    다른 이용자를 찾아 matches·notifications 에 남긴다. 실명·연락처 없이 닉네임만 쓴다."""
    me = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
    if not me:
        return 0
    others = con.execute(
        "SELECT p.* FROM profiles p JOIN users u ON u.user_key=p.user_key "
        "WHERE p.user_key != ? AND u.status='active'", (key,)
    ).fetchall()
    made = 0
    for o in others:
        if o["sex"] != me["sex"]:
            continue
        d = _ym_diff(me["birth_ym"], o["birth_ym"])  # other - me (개월)
        kind = None
        detail = ""
        if abs(d) == 12 and me["birth_ym"][5:7] == o["birth_ym"][5:7]:
            kind = "clothes"
            detail = "같은 %d월 출생 · 12개월 터울" % int(me["birth_ym"][5:7])
        elif 1 <= abs(d) <= 6:
            kind = "toy"
            detail = "개월 수 %d개월 차이" % abs(d)
        if not kind:
            continue
        senior_key, junior_key = (o["user_key"], key) if d < 0 else (key, o["user_key"])
        senior = o if d < 0 else me
        junior = me if d < 0 else o
        row = con.execute(
            "SELECT id FROM matches WHERE from_key=? AND to_key=? AND kind=?",
            (senior_key, junior_key, kind),
        ).fetchone()
        if row:
            continue
        cur = con.execute(
            "INSERT INTO matches (from_key, to_key, kind, detail, status, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (senior_key, junior_key, kind, detail, "suggested", now_str(), now_str()),
        )
        made += 1
        what = "옷" if kind == "clothes" else "장난감·용품"
        notify(con, senior_key, "match",
               "1년 %s 엄마가 들어왔어요" % ("후배" if kind == "clothes" else "동생"),
               "%s(%s) · %s · %s" % (junior["baby_nick"], junior["guardian_nick"], junior["birth_ym"], detail))
        notify(con, junior_key, "match",
               "1년 %s 엄마가 계십니다" % ("선배" if kind == "clothes" else "위"),
               "%s(%s) · %s · %s · %s" % (senior["baby_nick"], senior["guardian_nick"], senior["birth_ym"], detail, what))
    return made


# ── 아이템 조회 ────────────────────────────────────────────────────────────
def seed_enabled():
    return SEED_EXAMPLES


def shape_user_item(row):
    kind = row["kind"]
    label = row["kind_label"] or KINDS.get(kind, "용품")
    rule = "내가 등록 · " + ("같은 달 12개월 터울로 다음 동생에게" if kind == "clothes" else "개월 수 기준으로 다음 아기에게")
    item = {
        "id": row["id"],
        "kind": kind,
        "kindLabel": label,
        "name": row["name"],
        "size": row["size"] or "",
        "fromId": None,
        "fromLabel": row["from_label"] or "직접 등록",
        "receivedAt": row["received_at"],
        "rule": rule,
        "condition": row["condition"],
        "note": row["note"] or "",
        "userAdded": True,
    }
    if row["giver_item_id"]:
        item["giverItemId"] = row["giver_item_id"]
        item["giverKey"] = row["giver_key"]
    if kind == "toy":
        item["safety"] = "입에 넣는 장난감이에요. 세척 후 전달해 주세요."
    if row["photo"]:
        item["photo"] = row["photo"]
    return item


def lookup_item(con, key, item_id):
    if SEED_EXAMPLES and item_id in ITEM_BY_ID:
        return ITEM_BY_ID[item_id]
    row = con.execute("SELECT * FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone()
    if row:
        return shape_user_item(row)
    return None


# ── 응답 모양 ──────────────────────────────────────────────────────────────
def match_list(con, key):
    rows = con.execute(
        "SELECT * FROM matches WHERE from_key=? OR to_key=? ORDER BY id DESC", (key, key)
    ).fetchall()
    out = []
    for m in rows:
        other_key = m["from_key"] if m["to_key"] == key else m["to_key"]
        op = con.execute("SELECT * FROM profiles WHERE user_key=?", (other_key,)).fetchone()
        out.append({
            "id": m["id"],
            "role": "junior" if m["to_key"] == key else "senior",
            "kind": m["kind"],
            "kindLabel": "옷" if m["kind"] == "clothes" else "장난감·용품",
            "detail": m["detail"],
            "status": m["status"],
            "otherGuardian": op["guardian_nick"] if op else "",
            "otherBaby": op["baby_nick"] if op else "",
            "otherBirthYm": op["birth_ym"] if op else "",
            "otherSex": op["sex"] if op else "",
            "createdAt": m["created_at"],
        })
    return out


REVIEW_GRADES = [
    {"id": "seed", "name": "씨앗 후기", "min": 1, "max": 3},
    {"id": "relay", "name": "릴레이 후기", "min": 4, "max": 9},
    {"id": "gold", "name": "골드 후기", "min": 10, "max": None},
]


def review_grade(count):
    """후기를 얼마나 잘 쓰는지 등급 — 프로필·검색 결과에 보여 준다."""
    cur = None
    nxt = None
    for g in REVIEW_GRADES:
        if count >= g["min"]:
            cur = g
        elif nxt is None:
            nxt = g
    return {"count": count, "grade": ({"id": cur["id"], "name": cur["name"]} if cur else None),
            "next": ({"name": nxt["name"], "remain": nxt["min"] - count} if nxt else None)}


def notif_list(con, key):
    rows = con.execute(
        "SELECT id, kind, title, body, created_at, read_at FROM notifications WHERE user_key=? ORDER BY id DESC LIMIT 30",
        (key,),
    ).fetchall()
    return [{"id": r["id"], "kind": r["kind"], "title": r["title"], "body": r["body"],
             "createdAt": r["created_at"], "read": bool(r["read_at"])} for r in rows]


def empty_me():
    return {"ok": True, "auth": {"loggedIn": False}, "profile": None,
            "consents": {"privacy": False, "privacyAt": None, "guardian": False, "guardianAt": None, "brand": False, "brandAt": None},
            "items": {}, "samples": {}, "myItems": [], "notifications": [], "unread": 0, "matches": []}


def reviews_map(con, key):
    out = {}
    for r in con.execute("SELECT * FROM reviews WHERE reviewer_key=?", (key,)):
        out[r["item_id"]] = {"comment": r["comment"], "condition": r["condition"], "createdAt": r["created_at"]}
    return out


def requests_map(con, key):
    return {r["giver_item_id"]: r["created_at"] for r in
            con.execute("SELECT giver_item_id, created_at FROM review_requests WHERE giver_key=?", (key,))}


def given_list(con, key):
    """내가 준(넘긴) 상품 목록 — 후배가 후기를 달았는지 상태까지."""
    req = {r["giver_item_id"]: r["created_at"] for r in
           con.execute("SELECT giver_item_id, created_at FROM review_requests WHERE giver_key=?", (key,))}
    out = []
    recs = con.execute("SELECT item_id, pass_json FROM item_records WHERE user_key=? AND pass_json IS NOT NULL ORDER BY updated_at DESC", (key,)).fetchall()
    for r in recs:
        item = lookup_item(con, key, r["item_id"])
        p = json.loads(r["pass_json"])
        rv = con.execute("SELECT * FROM reviews WHERE giver_item_id=? ORDER BY id DESC LIMIT 1", (r["item_id"],)).fetchone()
        review = None
        if rv:
            rp = con.execute("SELECT guardian_nick, baby_nick FROM profiles WHERE user_key=?", (rv["reviewer_key"],)).fetchone()
            review = {"comment": rv["comment"], "condition": rv["condition"], "createdAt": rv["created_at"],
                      "by": (rp["baby_nick"] if rp else "")}
        out.append({
            "itemId": r["item_id"],
            "name": (item or {}).get("name", r["item_id"]),
            "kindLabel": (item or {}).get("kindLabel", ""),
            "size": (item or {}).get("size", ""),
            "passedAt": p.get("at"), "months": p.get("months"), "condition": p.get("condition"), "comment": p.get("comment", ""),
            "review": review, "requestedAt": req.get(r["item_id"]),
        })
    return out


def me_payload(con, key):
    user = con.execute("SELECT * FROM users WHERE user_key=?", (key,)).fetchone()
    row = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
    profile = None
    consents = {"privacy": False, "privacyAt": None, "guardian": False, "guardianAt": None, "brand": False, "brandAt": None}
    if row:
        profile = {
            "guardian": row["guardian_nick"], "baby": row["baby_nick"],
            "birthYm": row["birth_ym"], "sex": row["sex"],
            "startedAt": row["created_at"], "updatedAt": row["updated_at"],
        }
        consents = {"privacy": bool(row["privacy_consent"]), "privacyAt": row["privacy_at"],
                    "guardian": bool(row["guardian_consent"]), "guardianAt": row["guardian_at"],
                    "brand": bool(row["brand_consent"]), "brandAt": row["brand_at"]}
    items = {}
    for r in con.execute("SELECT item_id, cert_json, pass_json FROM item_records WHERE user_key=?", (key,)):
        state = {}
        if r["cert_json"]:
            state["cert"] = json.loads(r["cert_json"])
        if r["pass_json"]:
            state["pass"] = json.loads(r["pass_json"])
        items[r["item_id"]] = state
    samples = {}
    for r in con.execute("SELECT sample_id, applied_at, received_at FROM sample_requests WHERE user_key=?", (key,)):
        samples[r["sample_id"]] = {"appliedAt": r["applied_at"], "receivedAt": r["received_at"]}
    my_items = [shape_user_item(r) for r in con.execute(
        "SELECT * FROM user_items WHERE owner_key=? ORDER BY created_at DESC", (key,))]
    notifs = notif_list(con, key)
    auth = {"loggedIn": True, "provider": user["auth_provider"] if user else "unknown",
            "isAdmin": bool(user and user["is_admin"]) or bool(session.get("is_admin")),
            # 제휴 링크 추적 코드(?ref=...)에 쓰는 회원 토큰 — user_key 원문은 내보내지 않는다.
            "refToken": hashlib.sha256(("relay-ref:" + key).encode("utf-8")).hexdigest()[:8]}
    # 카카오로 처음 로그인한 사람에게만: 가입 화면의 ‘보호자 닉네임’ 칸을 카카오 닉네임으로 미리 채워 준다.
    # (카카오 닉네임은 세션에만 잠시 두고 DB에 저장하지 않는다. 저장되는 건 사용자가 확인해 저장한 보호자 닉네임뿐.)
    if user and user["auth_provider"] == "kakao" and profile is None and session.get("kakao_nick"):
        auth["kakaoNick"] = session.get("kakao_nick")
    my_reviews = reviews_map(con, key)
    review_count = con.execute("SELECT COUNT(*) FROM reviews WHERE reviewer_key=?", (key,)).fetchone()[0]
    return {
        "ok": True,
        "auth": auth,
        "profile": profile, "consents": consents, "items": items, "samples": samples,
        "myItems": my_items, "notifications": notifs,
        "unread": sum(1 for n in notifs if not n["read"]),
        "matches": match_list(con, key),
        "myReviews": my_reviews,
        "reviewRequests": requests_map(con, key),
        "incomingRequests": {r["giver_item_id"]: r["created_at"] for r in con.execute(
            "SELECT rr.giver_item_id, rr.created_at FROM review_requests rr "
            "JOIN user_items ui ON ui.giver_item_id = rr.giver_item_id WHERE ui.owner_key=?", (key,))},
        "given": given_list(con, key),
        "reviewStats": review_grade(review_count),
    }


# ── 페이지 ─────────────────────────────────────────────────────────────────
@app.after_request
def security_headers(resp):
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "same-origin")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


@app.get("/")
def index():
    return send_from_directory(BASE_DIR, "index.html")


@app.get("/favicon.ico")
def favicon():
    return ("", 204)


@app.get("/admin")
def admin_page():
    key = request.args.get("key", "")
    if key and ADMIN_KEY and secrets.compare_digest(key, ADMIN_KEY):
        session["is_admin"] = True
    elif key and not ADMIN_KEY:
        return "RELAY_ADMIN_KEY 환경변수를 먼저 정해 주세요.", 403
    if not is_admin_request():
        return "관리자 키가 필요해요. /admin?key=<RELAY_ADMIN_KEY> 로 열어 주세요.", 403
    return send_from_directory(BASE_DIR, "admin.html")


@app.get("/media/<path:filename>")
def media(filename):
    key = current_user_key()
    if not key and not is_admin_request():
        abort(404)
    safe = os.path.normpath(filename)
    if safe.startswith("..") or os.path.isabs(safe):
        abort(404)
    # 본인 폴더(해시)만 접근. 관리자는 전체.
    if not is_admin_request():
        owner_dir = user_dir(key)
        if not safe.startswith(owner_dir + os.sep):
            abort(404)
    return send_from_directory(UPLOAD_DIR, safe, max_age=3600)


@app.get("/api/config")
def api_config():
    prefill = None
    if PREFILL_EXAMPLE:
        prefill = {"guardian": "티애", "baby": "알콩이", "y": "2026", "m": "10", "sex": "남아"}
    return jsonify({
        "ok": True,
        "kakaoEnabled": KAKAO_ENABLED,
        "devLogin": ALLOW_DEV_LOGIN,
        "seedEnabled": SEED_EXAMPLES,
        "prefill": prefill,
        "schemaVersion": SCHEMA_VERSION,
    })


@app.get("/api/load")
def api_load():
    out = {
        "app": SEED["app"], "version": SEED["version"], "seedEnabled": SEED_EXAMPLES,
        "floors": SEED["floors"], "grades": SEED["grades"],
        "people": [], "items": [], "pairs": [], "samples": [],
    }
    if SEED_EXAMPLES:
        out.update({"people": SEED["people"], "items": SEED["items"],
                    "pairs": SEED["pairs"], "samples": SEED["samples"]})
    return jsonify(out)


# ── 로그인 ─────────────────────────────────────────────────────────────────
@app.post("/api/auth/dev")
def auth_dev():
    if not ALLOW_DEV_LOGIN:
        return err("지금은 카카오 로그인만 쓸 수 있어요.", 403)
    key = session.get("user_key")
    with db() as con:
        if not key or not con.execute("SELECT 1 FROM users WHERE user_key=?", (key,)).fetchone():
            key = "dev:" + secrets.token_hex(8)
            start_session(con, key, "dev")
        else:
            con.execute("UPDATE users SET last_login_at=? WHERE user_key=?", (now_str(), key))
            con.commit()
        return jsonify(me_payload(con, key))


@app.get("/api/auth/kakao/start")
def auth_kakao_start():
    if not KAKAO_ENABLED:
        return redirect("/?login=unavailable")
    state = secrets.token_urlsafe(16)
    session["kakao_state"] = state
    redirect_uri = KAKAO_REDIRECT_URI or url_for("auth_kakao_callback", _external=True)
    q = urlencode({
        "client_id": KAKAO_REST_API_KEY,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "state": state,
    })
    return redirect("https://kauth.kakao.com/oauth/authorize?" + q)


@app.get("/api/auth/kakao/callback")
def auth_kakao_callback():
    if not KAKAO_ENABLED:
        return redirect("/?login=unavailable")
    if request.args.get("error"):
        return redirect("/?login=cancel")
    state = session.pop("kakao_state", None)
    if not state or request.args.get("state") != state:
        return redirect("/?login=fail")
    code = request.args.get("code", "")
    if not code:
        return redirect("/?login=fail")
    redirect_uri = KAKAO_REDIRECT_URI or url_for("auth_kakao_callback", _external=True)
    data = {"grant_type": "authorization_code", "client_id": KAKAO_REST_API_KEY,
            "redirect_uri": redirect_uri, "code": code}
    if KAKAO_CLIENT_SECRET:
        data["client_secret"] = KAKAO_CLIENT_SECRET
    try:
        tok = requests.post("https://kauth.kakao.com/oauth/token", data=data, timeout=10).json()
        access = tok.get("access_token")
        if not access:
            return redirect("/?login=fail")
        # 회원번호(id)와 닉네임만 확인한다. 이메일·전화번호·성별·생일 등은 요청·저장하지 않는다.
        # (카카오 디벨로퍼스 동의항목에서 '닉네임'만 켜 두어야 한다.)
        me = requests.get("https://kapi.kakao.com/v2/user/me",
                          headers={"Authorization": "Bearer " + access},
                          params={"property_keys": json.dumps(["kakao_account.profile"])},
                          timeout=10).json()
        kid = me.get("id")
        if kid is None:
            return redirect("/?login=fail")
        key = "kakao:" + str(kid)
        with db() as con:
            start_session(con, key, "kakao", kakao_id=str(kid))
        # 닉네임은 가입 화면의 '보호자 닉네임' 칸을 미리 채우는 데만 쓰고 세션에만 둔다(DB 저장 안 함).
        nick = ((me.get("kakao_account") or {}).get("profile") or {}).get("nickname") or ""
        if nick:
            session["kakao_nick"] = nick[:20]
        # 토큰은 저장하지 않고 버린다(로그인 확인용).
        return redirect("/")
    except Exception:
        app.logger.exception("kakao callback error")
        return redirect("/?login=fail")


@app.post("/api/auth/logout")
def auth_logout():
    session.clear()
    return jsonify({"ok": True})


@app.post("/api/account/withdraw")
def account_withdraw():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        deleted = delete_user(con, key)
    session.clear()
    return jsonify({"ok": True, "deleted": deleted})


def delete_user(con, key):
    """회원 탈퇴: 행과 사진 파일을 즉시 지운다(되돌릴 수 없음)."""
    photos = []
    for r in con.execute("SELECT photo FROM user_items WHERE owner_key=? AND photo IS NOT NULL", (key,)):
        photos.append(r["photo"])
    for r in con.execute("SELECT cert_json FROM item_records WHERE user_key=? AND cert_json IS NOT NULL", (key,)):
        try:
            p = json.loads(r["cert_json"]).get("photo")
            if p:
                photos.append(p)
        except Exception:
            pass
    d_ir = con.execute("DELETE FROM item_records WHERE user_key=?", (key,)).rowcount
    d_sr = con.execute("DELETE FROM sample_requests WHERE user_key=?", (key,)).rowcount
    d_it = con.execute("DELETE FROM user_items WHERE owner_key=?", (key,)).rowcount
    d_pr = con.execute("DELETE FROM profiles WHERE user_key=?", (key,)).rowcount
    con.execute("DELETE FROM notifications WHERE user_key=?", (key,))
    con.execute("DELETE FROM email_outbox WHERE user_key=?", (key,))
    con.execute("DELETE FROM reviews WHERE reviewer_key=? OR giver_key=?", (key, key))
    con.execute("DELETE FROM review_requests WHERE giver_key=?", (key,))
    con.execute("DELETE FROM matches WHERE from_key=? OR to_key=?", (key, key))
    con.execute("DELETE FROM users WHERE user_key=?", (key,))
    con.commit()
    # 사진 파일 삭제 (로컬 디렉토리). 배포 시 오브젝트 스토리지 삭제 호출로 교체.
    for p in photos:
        if isinstance(p, str) and p.startswith("/media/"):
            fp = os.path.join(UPLOAD_DIR, os.path.normpath(p[len("/media/"):]))
            try:
                if os.path.isfile(fp) and os.path.commonpath([UPLOAD_DIR, fp]) == UPLOAD_DIR:
                    os.remove(fp)
            except Exception:
                app.logger.warning("photo delete failed: %s", fp)
    # 남은 폴더가 비었으면 폴더도 지운다
    d = os.path.join(UPLOAD_DIR, user_dir(key))
    try:
        if os.path.isdir(d) and not os.listdir(d):
            os.rmdir(d)
    except Exception:
        pass
    return {"profile": d_pr, "items": d_it, "itemRecords": d_ir, "samples": d_sr}


# ── 프로필 ─────────────────────────────────────────────────────────────────
@app.get("/api/me")
def api_me():
    key = current_user_key()
    if not key:
        return jsonify(empty_me())
    with db() as con:
        ensure_user(con, key)
        con.commit()
        return jsonify(me_payload(con, key))


@app.post("/api/profile")
def api_profile():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    guardian = str(body.get("guardian", "")).strip()
    baby = str(body.get("baby", "")).strip()
    birth_ym = str(body.get("birthYm", "")).strip()
    sex = str(body.get("sex", "")).strip()
    privacy = bool(body.get("privacyConsent"))
    guardian_ok = bool(body.get("guardianConsent"))
    brand = bool(body.get("brandConsent"))

    if not guardian or len(guardian) > 20:
        return err("보호자 닉네임을 1~20자로 적어 주세요.")
    if not baby or len(baby) > 20:
        return err("아이 태명·닉네임을 1~20자로 적어 주세요.")
    if not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", birth_ym):
        return err("아이 생년월은 연·월까지만 골라 주세요.")
    if sex not in ("남아", "여아"):
        return err("성별을 골라 주세요.")
    if not privacy:
        return err("개인정보 수집·이용 동의(필수)가 필요해요.")
    if not guardian_ok:
        return err("아이 정보 수집에 대한 보호자 동의(필수)가 필요해요.")

    stamp = now_str()
    with db() as con:
        ensure_user(con, key)
        old = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
        if old:
            privacy_at = old["privacy_at"] or stamp
            guardian_at = old["guardian_at"] or stamp
            brand_at = old["brand_at"]
            if brand and not old["brand_consent"]:
                brand_at = stamp
            if not brand:
                brand_at = None
            con.execute(
                """UPDATE profiles SET guardian_nick=?, baby_nick=?, birth_ym=?, sex=?,
                   privacy_consent=?, privacy_at=?, guardian_consent=?, guardian_at=?,
                   brand_consent=?, brand_at=?, updated_at=?
                   WHERE user_key=?""",
                (guardian, baby, birth_ym, sex, 1, privacy_at, 1, guardian_at, 1 if brand else 0, brand_at, stamp, key),
            )
        else:
            con.execute(
                """INSERT INTO profiles (user_key, guardian_nick, baby_nick, birth_ym, sex,
                   privacy_consent, privacy_at, guardian_consent, guardian_at, brand_consent, brand_at, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, guardian, baby, birth_ym, sex, 1, stamp, 1, stamp, 1 if brand else 0, stamp if brand else None, stamp, stamp),
            )
        # 카카오 닉네임은 가입 화면 미리 채우기용으로만 쓰고, 저장이 끝나면 세션에서도 지운다.
        session.pop("kakao_nick", None)
        suggest_matches(con, key)
        con.commit()
        return jsonify(me_payload(con, key))


# ── 사진 업로드 (로컬 디렉토리 저장) ────────────────────────────────────────
def _sniff_image(data):
    if data[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    return None


@app.post("/api/photos")
def api_photo_upload():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    f = request.files.get("photo")
    if not f:
        return err("사진 파일이 없어요.")
    data = f.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        return err("사진이 너무 커요. 2MB 이하로 다시 골라 주세요.")
    ext = _sniff_image(data)
    if not ext:
        return err("JPG·PNG·WebP 이미지만 올릴 수 있어요.")
    sub = user_dir(key)
    # ▼ 배포 시 교체 지점: 이 파일 저장을 오브젝트 스토리지(S3/R2/Firebase Storage) 업로드로 바꾸고
    #   아래 url 대신 스토리지 공개/서명 URL을 돌려주면 된다. 나머지 코드는 url만 받으므로 그대로 동작.
    dest_dir = os.path.join(UPLOAD_DIR, sub)
    os.makedirs(dest_dir, exist_ok=True)
    name = uuid.uuid4().hex + ext
    with open(os.path.join(dest_dir, name), "wb") as out:
        out.write(data)
    return jsonify({"ok": True, "url": "/media/%s/%s" % (sub, name)})


# ── 옷·용품 추가 등록 ──────────────────────────────────────────────────────
@app.post("/api/items")
def api_item_add():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    kind = str(body.get("kind", "")).strip()
    name = str(body.get("name", "")).strip()
    size = str(body.get("size", "")).strip()[:12]
    condition = str(body.get("condition", "깨끗")).strip()
    from_label = str(body.get("fromLabel", "")).strip()[:20]
    received_at = str(body.get("receivedAt", "")).strip() or today_str()
    note = str(body.get("note", "")).strip()[:80]
    photo = body.get("photo")

    if kind not in KINDS:
        return err("종류를 골라 주세요.")
    if not name or len(name) > 40:
        return err("이름을 1~40자로 적어 주세요.")
    if condition not in CONDITIONS:
        return err("상태를 골라 주세요.")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", received_at):
        return err("받은 날을 YYYY-MM-DD로 적어 주세요.")
    if photo is not None and photo != "":
        if not isinstance(photo, str):
            return err("사진을 다시 골라 주세요.")
        if photo.startswith("/media/"):
            if not photo.startswith("/media/%s/" % user_dir(key)):
                return err("사진을 다시 올려 주세요.")
        elif photo.startswith("data:image/"):
            if len(photo) > MAX_PHOTO_CHARS:
                return err("사진이 너무 커요. 한 장만 다시 골라 주세요.")
        else:
            return err("사진을 다시 골라 주세요.")
    else:
        photo = None

    stamp = now_str()
    item_id = "u_" + uuid.uuid4().hex[:10]
    with db() as con:
        ensure_user(con, key)
        con.execute(
            """INSERT INTO user_items (id, owner_key, kind, kind_label, name, size, condition,
               from_label, received_at, note, photo, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (item_id, key, kind, KINDS[kind], name, size, condition, from_label, received_at, note, photo, stamp, stamp),
        )
        notify(con, key, "item", "‘%s’을(를) 옷장에 등록했어요" % name,
               "받는 날 ‘받았습니다’ 인증을 남기면 기록이 시작돼요.")
        con.commit()
        out = me_payload(con, key)
        out["createdId"] = item_id
        return jsonify(out)


# ── 인증·넘김 ──────────────────────────────────────────────────────────────
@app.post("/api/items/<item_id>/cert")
def api_item_cert(item_id):
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        item = lookup_item(con, key, item_id)
        if not item:
            return err("없는 항목이에요.", 404)
        body = request.get_json(silent=True) or {}
        photo = body.get("photo")
        if photo is not None and photo != "":
            if not isinstance(photo, str):
                return err("사진을 다시 골라 주세요.")
            if photo.startswith("/media/"):
                if not photo.startswith("/media/%s/" % user_dir(key)):
                    return err("사진을 다시 올려 주세요.")
            elif not photo.startswith("data:image/"):
                return err("사진을 다시 골라 주세요.")
            elif len(photo) > MAX_PHOTO_CHARS:
                return err("사진이 너무 커요. 한 장만 다시 골라 주세요.")
        else:
            photo = None
        stamp = now_str()
        cert = {"at": stamp, "photo": photo}
        row = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        if row:
            con.execute("UPDATE item_records SET cert_json=?, updated_at=? WHERE user_key=? AND item_id=?",
                        (json.dumps(cert, ensure_ascii=False), stamp, key, item_id))
        else:
            con.execute("INSERT INTO item_records (user_key, item_id, cert_json, pass_json, updated_at) VALUES (?,?,?,?,?)",
                        (key, item_id, json.dumps(cert, ensure_ascii=False), None, stamp))
        # 나에게 옷/장난감을 제안한 선배가 있으면 "인증 받음" 알림을 남긴다.
        kind_key = "clothes" if item.get("kind") == "clothes" else "toy"
        m = con.execute("SELECT * FROM matches WHERE to_key=? AND kind=? ORDER BY id LIMIT 1", (key, kind_key)).fetchone()
        if m:
            con.execute("UPDATE matches SET status='certified', updated_at=? WHERE id=?", (stamp, m["id"]))
            prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
            if prof:
                notify(con, m["from_key"], "cert",
                       "후배가 ‘받았습니다’ 인증을 남겼어요",
                       "%s(%s) · %s" % (prof["baby_nick"], prof["guardian_nick"], item.get("name", "")))
        con.commit()
        return jsonify(me_payload(con, key))


@app.post("/api/items/<item_id>/pass")
def api_item_pass(item_id):
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    try:
        months = int(body.get("months"))
    except (TypeError, ValueError):
        return err("몇 달 입혔는지 골라 주세요.")
    if months < 0 or months > 36:
        return err("입힌 기간은 0~36개월로 골라 주세요.")
    condition = str(body.get("condition", "")).strip()
    if condition not in CONDITIONS:
        return err("상태를 골라 주세요.")
    comment = str(body.get("comment", "")).strip()[:80]
    photo_consent = bool(body.get("photoConsent"))
    stamp = now_str()
    with db() as con:
        item = lookup_item(con, key, item_id)
        if not item:
            return err("없는 항목이에요.", 404)
        row = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        cert_json = row["cert_json"] if row else None
        if not cert_json and item.get("seedCert"):
            cert_json = json.dumps({"at": item["seedCert"]["at"], "seed": True}, ensure_ascii=False)
        if not cert_json:
            return err("받았습니다 인증을 먼저 남겨 주세요.")
        pass_obj = {"at": stamp, "months": months, "condition": condition,
                    "comment": comment, "photoConsent": photo_consent}
        if row:
            con.execute(
                "UPDATE item_records SET cert_json=?, pass_json=?, updated_at=? WHERE user_key=? AND item_id=?",
                (cert_json, json.dumps(pass_obj, ensure_ascii=False), stamp, key, item_id),
            )
        else:
            con.execute(
                "INSERT INTO item_records (user_key, item_id, cert_json, pass_json, updated_at) VALUES (?,?,?,?,?)",
                (key, item_id, cert_json, json.dumps(pass_obj, ensure_ascii=False), stamp),
            )
        kind_key = "clothes" if item.get("kind") == "clothes" else "toy"
        m = con.execute("SELECT * FROM matches WHERE from_key=? AND kind=? ORDER BY id LIMIT 1", (key, kind_key)).fetchone()
        if m:
            con.execute("UPDATE matches SET status='passed', updated_at=? WHERE id=?", (stamp, m["id"]))
            prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
            if prof:
                notify(con, m["to_key"], "relay",
                       "선배가 ‘%s’을(를) 넘길 준비가 됐대요" % item.get("name", "옷"),
                       "%s(%s) · %s개월 입힘 · %s · 연락은 두 분이 직접 주고받아요." % (
                           prof["baby_nick"], prof["guardian_nick"], months, condition))
            # 후배(매칭된 상대)의 ‘받은 상품’에 복사본을 넣어, 후배가 인증·후기를 남길 수 있게 한다.
            # (원본 선배 상품의 id를 giver_item_id로 잡아 두면, 후배 후기가 선배의 ‘준 상품’에 달린다.)
            already = con.execute("SELECT 1 FROM user_items WHERE owner_key=? AND giver_item_id=?", (m["to_key"], item_id)).fetchone()
            if not already:
                gid = "g_" + uuid.uuid4().hex[:10]
                con.execute(
                    """INSERT INTO user_items (id, owner_key, kind, kind_label, name, size, condition,
                       from_label, received_at, note, photo, giver_item_id, giver_key, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (gid, m["to_key"], item.get("kind", "clothes"), item.get("kindLabel", KINDS.get(item.get("kind", "clothes"), "옷")),
                     item.get("name", ""), item.get("size", ""), condition,
                     (prof["guardian_nick"] if prof else "선배 엄마"), today_str(), comment, None, item_id, key, stamp, stamp),
                )
        con.commit()
        return jsonify(me_payload(con, key))


@app.post("/api/items/<item_id>/review")
def api_item_review(item_id):
    """받은 상품 후기(한마디) — 내가 받은 상품에 남긴다. 선배가 넘긴 복사본이면 선배의 ‘준 상품’에 달린다."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    comment = str(body.get("comment", "")).strip()[:120]
    condition = str(body.get("condition", "")).strip()
    if condition and condition not in CONDITIONS:
        return err("상태를 골라 주세요.")
    if not comment:
        return err("한마디를 적어 주세요.")
    stamp = now_str()
    with db() as con:
        item = lookup_item(con, key, item_id)
        if not item:
            return err("없는 항목이에요.", 404)
        row = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        if not (row and row["cert_json"]):
            return err("받았습니다 인증을 먼저 남겨 주세요.")
        urow = con.execute("SELECT giver_item_id, giver_key FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone()
        giver_item_id = urow["giver_item_id"] if urow else None
        giver_key = urow["giver_key"] if urow else None
        old = con.execute("SELECT id FROM reviews WHERE item_id=?", (item_id,)).fetchone()
        if old:
            con.execute("UPDATE reviews SET comment=?, condition=?, created_at=? WHERE item_id=?", (comment, condition, stamp, item_id))
        else:
            con.execute(
                "INSERT INTO reviews (item_id, giver_item_id, giver_key, reviewer_key, comment, condition, created_at) VALUES (?,?,?,?,?,?,?)",
                (item_id, giver_item_id, giver_key, key, comment, condition, stamp),
            )
        if giver_key:
            prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
            notify(con, giver_key, "review",
                   "후배가 ‘%s’ 후기를 남겼어요" % item.get("name", "옷"),
                   "%s · %s" % ((prof["baby_nick"] + "(" + prof["guardian_nick"] + ")") if prof else "후배", comment))
        con.commit()
        return jsonify(me_payload(con, key))


@app.post("/api/review-requests/<giver_item_id>")
def api_review_request(giver_item_id):
    """[후기 좀 달아주세요] — 내가 준 상품에 후기가 없을 때 후배에게 보내는 요청.
    지금은 사이트 안 알림(notifications)으로 쏜다. 이메일·알림톡 실제 발송은 다음 단계."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    stamp = now_str()
    with db() as con:
        row = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, giver_item_id)).fetchone()
        if not (row and row["pass_json"]):
            return err("넘긴 상품에만 후기를 요청할 수 있어요.", 400)
        if con.execute("SELECT 1 FROM reviews WHERE giver_item_id=?", (giver_item_id,)).fetchone():
            return err("이미 후기가 달렸어요.")
        con.execute("INSERT OR IGNORE INTO review_requests (giver_item_id, giver_key, created_at) VALUES (?,?,?)",
                    (giver_item_id, key, stamp))
        item = lookup_item(con, key, giver_item_id)
        # 이 상품을 넘겨받은 후배(복사본 보유자)에게 사이트 안 알림을 보낸다.
        jr = con.execute("SELECT owner_key FROM user_items WHERE giver_item_id=? ORDER BY created_at DESC LIMIT 1", (giver_item_id,)).fetchone()
        if not jr:
            m = con.execute("SELECT to_key FROM matches WHERE from_key=? ORDER BY id DESC LIMIT 1", (key,)).fetchone()
            jr = m
        if jr:
            junior_key = jr["owner_key"] if "owner_key" in jr.keys() else jr["to_key"]
            prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
            who = (prof["baby_nick"] + " 선배") if prof else "선배"
            notify(con, junior_key, "review-request",
                   "%s가 후기를 부탁해요" % who,
                   "‘%s’ 잘 쓰고 있나요? 마이페이지에서 한마디 남겨 주세요." % ((item or {}).get("name", "옷")))
        con.commit()
        return jsonify(me_payload(con, key))


@app.get("/api/search")
def api_search():
    """닉네임·아이 태명 검색 — 검색 결과에도 실명·지역·연락처·식별키는 내보내지 않고,
    후기 등급·후기 수와 월령·성별만 보여 준다."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    q = str(request.args.get("q", "")).strip()[:20]
    if not q:
        return jsonify({"ok": True, "results": []})
    like = "%" + q.replace("%", "").replace("_", "") + "%"
    with db() as con:
        rows = con.execute(
            """SELECT p.guardian_nick, p.baby_nick, p.birth_ym, p.sex,
                      (SELECT COUNT(*) FROM reviews r WHERE r.reviewer_key=p.user_key) AS review_count,
                      (SELECT COUNT(*) FROM item_records ir0 WHERE ir0.user_key=p.user_key AND ir0.pass_json IS NOT NULL) AS passed
               FROM profiles p JOIN users u ON u.user_key=p.user_key
               WHERE u.status='active' AND (p.guardian_nick LIKE ? OR p.baby_nick LIKE ?)
               ORDER BY review_count DESC, p.created_at DESC LIMIT 20""",
            (like, like),
        ).fetchall()
        results = [{
            "guardian": r["guardian_nick"], "baby": r["baby_nick"],
            "birthYm": r["birth_ym"], "sex": r["sex"],
            "reviewCount": r["review_count"], "reviewGrade": review_grade(r["review_count"])["grade"],
            "passedClothes": r["passed"],
        } for r in rows]
    return jsonify({"ok": True, "results": results})


# ── 샘플 ───────────────────────────────────────────────────────────────────
def _sample_exists(sample_id):
    return SEED_EXAMPLES and sample_id in SAMPLE_BY_ID


@app.post("/api/samples/<sample_id>/apply")
def api_sample_apply(sample_id):
    if not _sample_exists(sample_id):
        return err("없는 샘플이에요.", 404)
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    stamp = now_str()
    with db() as con:
        ensure_user(con, key)
        prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
        brand_ok = bool(prof and prof["brand_consent"]) or bool(body.get("brandConsent"))
        if not brand_ok:
            return err("샘플 신청에는 후기·사진 브랜드 마케팅 동의(선택)가 필요해요.")
        if prof and body.get("brandConsent") and not prof["brand_consent"]:
            con.execute("UPDATE profiles SET brand_consent=1, brand_at=?, updated_at=? WHERE user_key=?",
                        (stamp, stamp, key))
        row = con.execute("SELECT * FROM sample_requests WHERE user_key=? AND sample_id=?", (key, sample_id)).fetchone()
        if row:
            if not row["applied_at"]:
                con.execute("UPDATE sample_requests SET applied_at=? WHERE user_key=? AND sample_id=?", (stamp, key, sample_id))
        else:
            con.execute("INSERT INTO sample_requests (user_key, sample_id, applied_at, received_at) VALUES (?,?,?,?)",
                        (key, sample_id, stamp, None))
            s = SAMPLE_BY_ID[sample_id]
            notify(con, key, "sample", "샘플 신청이 접수됐어요", "%s · %s (%s)" % (s["brand"], s["name"], s["band"]))
        con.commit()
        return jsonify(me_payload(con, key))


@app.post("/api/samples/<sample_id>/receive")
def api_sample_receive(sample_id):
    if not _sample_exists(sample_id):
        return err("없는 샘플이에요.", 404)
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    stamp = now_str()
    with db() as con:
        ensure_user(con, key)
        row = con.execute("SELECT * FROM sample_requests WHERE user_key=? AND sample_id=?", (key, sample_id)).fetchone()
        if not row or not row["applied_at"]:
            return err("먼저 샘플을 신청해 주세요.")
        if not row["received_at"]:
            con.execute("UPDATE sample_requests SET received_at=? WHERE user_key=? AND sample_id=?", (stamp, key, sample_id))
        con.commit()
        return jsonify(me_payload(con, key))


# ── 알림 ───────────────────────────────────────────────────────────────────
@app.post("/api/notifications/read")
def api_notifications_read():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        con.execute("UPDATE notifications SET read_at=? WHERE user_key=? AND read_at IS NULL", (now_str(), key))
        con.commit()
        return jsonify(me_payload(con, key))


# ── 관리자 ─────────────────────────────────────────────────────────────────
@app.get("/api/admin/summary")
def admin_summary():
    if not is_admin_request():
        return err("관리자 권한이 필요해요.", 403)
    with db() as con:
        def one(sql, *a):
            return con.execute(sql, a).fetchone()[0]
        profiles = con.execute("SELECT birth_ym, sex, COUNT(*) c FROM profiles GROUP BY birth_ym, sex ORDER BY birth_ym").fetchall()
        summary = {
            "ok": True,
            "users": one("SELECT COUNT(*) FROM users"),
            "activeUsers": one("SELECT COUNT(*) FROM users WHERE status='active'"),
            "profiles": one("SELECT COUNT(*) FROM profiles"),
            "userItems": one("SELECT COUNT(*) FROM user_items"),
            "certs": one("SELECT COUNT(*) FROM item_records WHERE cert_json IS NOT NULL"),
            "passes": one("SELECT COUNT(*) FROM item_records WHERE pass_json IS NOT NULL"),
            "samplesApplied": one("SELECT COUNT(*) FROM sample_requests WHERE applied_at IS NOT NULL"),
            "samplesReceived": one("SELECT COUNT(*) FROM sample_requests WHERE received_at IS NOT NULL"),
            "matches": one("SELECT COUNT(*) FROM matches"),
            "matchesCertified": one("SELECT COUNT(*) FROM matches WHERE status='certified'"),
            "matchesPassed": one("SELECT COUNT(*) FROM matches WHERE status='passed'"),
            "notifications": one("SELECT COUNT(*) FROM notifications"),
            "emailOutbox": one("SELECT COUNT(*) FROM email_outbox"),
            "brandConsent": one("SELECT COUNT(*) FROM profiles WHERE brand_consent=1"),
            "byMonthSex": [{"birthYm": r["birth_ym"], "sex": r["sex"], "count": r["c"]} for r in profiles],
            "seedEnabled": SEED_EXAMPLES,
            "kakaoEnabled": KAKAO_ENABLED,
            "schemaVersion": SCHEMA_VERSION,
        }
        return jsonify(summary)


@app.get("/api/admin/users")
def admin_users():
    if not is_admin_request():
        return err("관리자 권한이 필요해요.", 403)
    with db() as con:
        rows = con.execute(
            """SELECT p.user_key, p.guardian_nick, p.baby_nick, p.birth_ym, p.sex,
                      p.privacy_consent, p.brand_consent, p.created_at, u.auth_provider,
                      (SELECT COUNT(*) FROM user_items i WHERE i.owner_key=p.user_key) AS items,
                      (SELECT COUNT(*) FROM item_records r WHERE r.user_key=p.user_key AND r.pass_json IS NOT NULL) AS passes
               FROM profiles p LEFT JOIN users u ON u.user_key=p.user_key
               ORDER BY p.created_at DESC LIMIT 500"""
        ).fetchall()
        users = [{
            "keyPrefix": r["user_key"][:6] + "…",   # 식별키 전체는 화면에 내보내지 않는다
            "guardian": r["guardian_nick"], "baby": r["baby_nick"],
            "birthYm": r["birth_ym"], "sex": r["sex"],
            "privacy": bool(r["privacy_consent"]), "brand": bool(r["brand_consent"]),
            "provider": r["auth_provider"], "createdAt": r["created_at"],
            "items": r["items"], "passes": r["passes"],
        } for r in rows]
        outbox = [{"id": r["id"], "keyPrefix": r["user_key"][:6] + "…", "subject": r["subject"],
                   "body": r["body"], "createdAt": r["created_at"]}
                  for r in con.execute("SELECT * FROM email_outbox ORDER BY id DESC LIMIT 30")]
        return jsonify({"ok": True, "users": users, "outbox": outbox})


@app.get("/brand")
def brand_page():
    """브랜드용 로그인·관리 화면 — 회원과 완전히 분리된 브랜드 계정(키로 입장)."""
    key = request.args.get("key", "")
    if key and BRAND_KEY and secrets.compare_digest(key, BRAND_KEY):
        session["brand"] = request.args.get("name") or os.environ.get("RELAY_BRAND_NAME") or "테스트 브랜드"
    elif key and not BRAND_KEY:
        return "RELAY_BRAND_KEY 환경변수를 먼저 정해 주세요.", 403
    if not session.get("brand"):
        return "브랜드 키가 필요해요. /brand?key=<RELAY_BRAND_KEY> 로 열어 주세요.", 403
    return send_from_directory(BASE_DIR, "brand.html")


def _senior_grade(passed_clothes):
    cur = None
    for g in SEED["grades"]:
        if passed_clothes >= g["min"]:
            cur = g
    return cur


def _band_of(birth_ym):
    try:
        y, m = int(birth_ym[:4]), int(birth_ym[5:7])
    except Exception:
        return None, None
    now = datetime.now(KST)
    months = (now.year - y) * 12 + (now.month - m)
    for f in SEED["floors"]:
        if f["lo"] <= months < f["hi"]:
            return f["label"], months
    return ("졸업" if months >= 18 else None), months


def _brand_members(con):
    """브랜드 화면에 보여 줄 회원 목록 — 닉네임·아이 태명·월령·등급·후기 수만. 주소·연락처·실명·식별키 없음."""
    out = []
    rows = con.execute(
        """SELECT p.user_key, p.guardian_nick, p.baby_nick, p.birth_ym, p.sex,
                  (SELECT COUNT(*) FROM reviews r WHERE r.reviewer_key=p.user_key) AS review_count
           FROM profiles p JOIN users u ON u.user_key=p.user_key WHERE u.status='active'"""
    ).fetchall()
    for r in rows:
        passed = 0
        for ir in con.execute("SELECT item_id FROM item_records WHERE user_key=? AND pass_json IS NOT NULL", (r["user_key"],)):
            it = lookup_item(con, r["user_key"], ir["item_id"])
            if it and it.get("kind") == "clothes":
                passed += 1
        sg = _senior_grade(passed)
        band, months = _band_of(r["birth_ym"])
        out.append({
            "guardian": r["guardian_nick"], "baby": r["baby_nick"],
            "birthYm": r["birth_ym"], "sex": r["sex"], "months": months, "band": band,
            "seniorGrade": (sg["id"] if sg else None), "seniorGradeName": (sg["name"] if sg else "아직 선배 전"),
            "passedClothes": passed, "reviewCount": r["review_count"],
            "reviewGrade": (review_grade(r["review_count"])["grade"] or {}).get("name"),
            "_key": r["user_key"],
        })
    return out


GRADE_ORDER = {"gold": 3, "relay": 2, "seed": 1, None: 0}


@app.get("/api/brand/members")
def api_brand_members():
    if not session.get("brand"):
        return err("브랜드 인증이 필요해요.", 403)
    band = str(request.args.get("band", "")).strip()
    grade = str(request.args.get("grade", "any")).strip()
    with db() as con:
        members = _brand_members(con)
    matched = [m for m in members if (not band or m["band"] == band) and (grade == "any" or m["seniorGrade"] == grade)]
    matched.sort(key=lambda m: (-GRADE_ORDER.get(m["seniorGrade"], 0), -m["reviewCount"]))
    pub = [{k: v for k, v in m.items() if not k.startswith("_")} for m in matched]
    return jsonify({"ok": True, "brand": session.get("brand"), "total": len(matched), "members": pub[:200]})


@app.post("/api/brand/campaign")
def api_brand_campaign():
    """브랜드가 월령 구간·등급으로 대상을 골라 캠페인을 보낸다.
    선택된 회원에게는 사이트 안 알림만 간다(개인정보·연락처는 브랜드에 넘기지 않는다 — 배송은 브랜드가 직접 하는 설계,
    배송 연계가 필요해지면 회원 동의를 받은 뒤 별도 연결 지점을 만든다)."""
    if not session.get("brand"):
        return err("브랜드 인증이 필요해요.", 403)
    body = request.get_json(silent=True) or {}
    title = str(body.get("title", "")).strip()[:40]
    band = str(body.get("band", "")).strip()
    grade = str(body.get("grade", "any")).strip()
    try:
        count = int(body.get("count", 0))
    except Exception:
        count = 0
    questions = body.get("questions") or []
    if isinstance(questions, str):
        questions = [questions]
    questions = [str(q).strip()[:80] for q in questions if str(q).strip()][:2]
    close_at = str(body.get("closeAt", "")).strip()[:10]
    labels = {f["label"] for f in SEED["floors"]}
    if not title:
        return err("캠페인 제목을 적어 주세요.")
    if band not in labels:
        return err("월령 구간을 골라 주세요.")
    if grade not in ("any", "gold", "relay", "seed"):
        return err("대상 등급을 골라 주세요.")
    if count < 1 or count > 200:
        return err("보낼 인원은 1~200명으로 정해 주세요.")
    stamp = now_str()
    with db() as con:
        members = _brand_members(con)
        matched = [m for m in members if m["band"] == band and (grade == "any" or m["seniorGrade"] == grade)]
        matched.sort(key=lambda m: (-GRADE_ORDER.get(m["seniorGrade"], 0), -m["reviewCount"]))
        # 예시 데이터(시드 샘플)처럼 사람이 모자라면 데모용으로 예시 가족을 채워 알림만 띄워 본다.
        picked = matched[:count]
        cur = con.execute(
            "INSERT INTO brand_campaigns (brand_name, title, band, grade, target_count, questions_json, close_at, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (session.get("brand"), title, band, grade, count, json.dumps(questions, ensure_ascii=False), close_at or None, stamp),
        )
        cid = cur.lastrowid
        for m in picked:
            con.execute("INSERT OR IGNORE INTO brand_campaign_targets (campaign_id, user_key, created_at) VALUES (?,?,?)", (cid, m["_key"], stamp))
            qtxt = (" · 추가 질문: " + " / ".join(questions)) if questions else ""
            notify(con, m["_key"], "campaign",
                   "%s 샘플 캠페인이 도착했어요" % session.get("brand"),
                   "‘%s’ · %s · 등급 %s%s" % (title, band, ("무관" if grade == "any" else grade), qtxt))
        con.commit()
        pub = [{k: v for k, v in m.items() if not k.startswith("_")} for m in picked]
        return jsonify({"ok": True, "campaignId": cid, "brand": session.get("brand"), "band": band, "grade": grade,
                        "requested": count, "sent": len(picked), "shortfall": max(0, count - len(picked)),
                        "questions": questions, "targets": pub})


@app.get("/api/brand/campaigns")
def api_brand_campaigns():
    if not session.get("brand"):
        return err("브랜드 인증이 필요해요.", 403)
    with db() as con:
        rows = con.execute("SELECT * FROM brand_campaigns WHERE brand_name=? ORDER BY id DESC LIMIT 50", (session.get("brand"),)).fetchall()
        out = []
        for r in rows:
            sent = con.execute("SELECT COUNT(*) FROM brand_campaign_targets WHERE campaign_id=?", (r["id"],)).fetchone()[0]
            out.append({"id": r["id"], "title": r["title"], "band": r["band"], "grade": r["grade"],
                        "targetCount": r["target_count"], "sent": sent,
                        "questions": json.loads(r["questions_json"] or "[]"), "closeAt": r["close_at"], "createdAt": r["created_at"]})
    return jsonify({"ok": True, "brand": session.get("brand"), "campaigns": out})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8080"))
    app.run(host="127.0.0.1", port=port, debug=False)
