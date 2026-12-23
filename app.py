"""베베 릴레이 — 웹사이트 백엔드 (Flask + SQLite, 다중 사용자용).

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
import base64
import hashlib
import io
import json
import os
import re
import secrets
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from urllib.parse import quote, unquote, urlencode

import requests
from flask import (Flask, Response, abort, jsonify, redirect, request,
                   send_from_directory, session, url_for)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.environ.get("DATA_DIR") or os.path.join(BASE_DIR, "data")
DB_PATH = os.environ.get("RELAY_DB_PATH") or os.path.join(DATA_DIR, "relay-web.sqlite3")
UPLOAD_DIR = os.environ.get("RELAY_UPLOAD_DIR") or os.path.join(DATA_DIR, "uploads")

KST = timezone(timedelta(hours=9))
# v10: 아기방 집들이(rooms · room_tags · room_tag_curious — 사진 위 + 제품 태그 · 궁금해요 토글)
SCHEMA_VERSION = 10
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

# ── 포인트·응모 규칙 (2026-12-22 사용자 확정 · 스키마 v7) ───────────────────
# ① 보상 구조: 넘김 완료가 단일 항목으로 최대(공급 쪽). 등록만으로는 지급하지 않는다.
#    받음 인증·후기·넘김 보상은 모두 받음 인증과 연결되고, 같은 사진 재사용은 막는다.
# ② 응모: 포인트로 응모하고 낙찰 때 차감. 첫 응모는 본인 인증 후에만.
#    용어는 화면·문서 모두 '응모'로 통일한다('베팅' 금지).
POINTS_SIGNUP = 100      # 가입 보너스 (인증 전에는 보이기만 하고 응모 불가)
POINTS_PASS = 30         # 넘김 완료 — 단일 항목 최대
POINTS_CERT = 10         # 받음 인증
POINTS_REVIEW = 10       # 후기 (받음 인증 뒤에만)
POINTS_REGISTER = 0      # 등록만으로는 0
POINTS_ROOM = 20         # 첫 아기방 집들이 등록 (스키마 v10 · 1회만)
POINT_AWARDS = {"signup": POINTS_SIGNUP, "cert": POINTS_CERT, "pass": POINTS_PASS, "review": POINTS_REVIEW,
                "room": POINTS_ROOM}
POINT_REASON_LABELS = {
    "signup": "가입 보너스", "cert": "받음 인증", "pass": "넘김 완료", "review": "후기",
    "room": "아기방 집들이",
    "apply_win": "응모 낙찰 차감", "apply_cancel": "응모 취소", "admin": "운영 조정",
}
APPLY_MIN_POINTS = 1     # 응모 최저 포인트
APPLY_MAX_POINTS = 20    # 응모 최고 한도 (물건마다 이 상한으로 독식 방지)
# 아직 정하지 않은 규칙(내부용 · 회원·브랜드 화면에 노출하지 않음):
#   포인트 유효기간 / 최고 한도 동점 처리 / 미낙첨·취소 시 반환 — ideas/베베-릴레이-남은-결정.md
POINTS_RULES = {
    "signup": POINTS_SIGNUP, "pass": POINTS_PASS, "cert": POINTS_CERT, "review": POINTS_REVIEW,
    "room": POINTS_ROOM,
    "register": POINTS_REGISTER, "applyMin": APPLY_MIN_POINTS, "applyMax": APPLY_MAX_POINTS,
    "verifyRequired": True, "deductOn": "win",
    "note": "등록만은 0P · 후기·넘김 보상은 받음 인증과 연결 · 낙찰 때만 차감 · 첫 응모는 본인 인증 후",
}

# ── 후기 사진 브랜드 사용 동의 (2026-12-22 사용자 확정) ──────────────────────
# ① 기본은 막는다 — 후기 사진은 앱 안에서만 보이고, 브랜드 사용은 기본 불가.
# ② 얼굴이 가려진 사진(뒷모습·손·옷만)은 기본 허용. 얼굴이 노출된 사진만 선택 동의 대상.
# ③ 동의는 마이페이지에서 언제든 철회 가능 — 철회하면 이후 브랜드 사용이 멈춘다.
# ④ 브랜드에 넘기는 것은 옷·사이즈 같은 지표와 동의된 사진만.
# 저장: 스키마 변경 없이 item_records.cert_json(사진이 있는 레코드)에
#   faceHidden / brandUseConsent / consentAt / revokedAt 를 둔다(넘김 후기 pass_json 에도 같은 값을 비춘다).
PHOTO_BRAND_CONSENT_TEXT = "이 사진을 협찬 브랜드가 홍보에 사용하는 데 동의합니다(선택, 언제든 철회 가능)"
PHOTO_CONSENT_BRAND_NOTE = ("브랜드에는 동의된 사진만 넘어갑니다 — 얼굴이 가려진 사진(뒷모습·손·옷만)은 기본 허용, "
                             "얼굴이 노출된 사진은 후기 작성 시 별도 선택 동의를 받은 것만 쓸 수 있습니다(동의는 언제든 철회 가능). "
                             "옷·사이즈 같은 지표는 비식별 집계로만 제공합니다.")
PHOTO_CONSENT_STATUS_LABELS = {
    "face_hidden": "얼굴 가려짐 · 브랜드 사용 허용(기본)",
    "consented": "얼굴 노출 · 동의함 · 브랜드 사용 가능",
    "blocked": "얼굴 노출 · 동의 안 함 · 브랜드 사용 불가",
    "revoked": "동의 철회됨 · 브랜드 사용 불가",
    "none": "사진 없음",
}
PHOTO_RULES = {
    "defaultBlocked": True,
    "faceHiddenDefaultAllowed": True,
    "consentOptional": True,
    "revocable": True,
    "consentText": PHOTO_BRAND_CONSENT_TEXT,
    "brandNote": PHOTO_CONSENT_BRAND_NOTE,
    "faceOptions": [
        {"value": "shown", "label": "얼굴 나옴", "hint": "선택 동의를 체크한 경우에만 브랜드가 쓸 수 있어요"},
        {"value": "hidden", "label": "얼굴 안 나옴", "hint": "뒷모습·손·옷만 — 브랜드 사용 기본 허용"},
    ],
}

# ── 10초 등록: 원터치 칩 옵션 (스키마 v6) ───────────────────────────────────
ITEM_STATUS_TYPES = ("새상품", "중고")
CONDITION_GRADES = ("최상", "상", "중")
BOX_TAG_STATUSES = ("있음", "택만 있음", "없음")
USAGE_COUNT_BANDS = ("미사용", "1~3회", "4~10회", "10회 이상")
LAUNDRY_STATUSES = ("세탁 완료", "세탁 미완료", "사용 전 세탁 권장")
# 옛 'condition'(깨끗·조금 낡음·오염) 호환: 새 상태 등급을 못 받았을 때만 기본값으로 옮긴다.
GRADE_TO_CONDITION = {"최상": "깨끗", "상": "깨끗", "중": "조금 낡음"}

# ── 다음 사이즈 자동 알림 (스키마 v6) ─────────────────────────────────────┐
SIZE_ALERT_SIZES = ("60호", "70호", "75호", "80호", "85호", "90호", "95호", "100호", "110호")
SIZE_ALERT_CATEGORIES = ("전체", "바디슈트", "우주복", "외출복", "실내복", "잠옷", "모자", "양말", "신발", "턱받이", "장난감", "용품")
SIZE_ALERT_SEASONS = ("봄/가을", "여름", "겨울", "사계절")
SIZE_ALERT_CATEGORY_WORDS = {
    "바디슈트": ("바디슈트", "바디수트", "바디 수트"),
    "우주복": ("우주복",),
    "외출복": ("외출", "점퍼", "패딩", "가디건", "코트", "재킷", "자켓", "맨투맨"),
    "실내복": ("실내복", "내복", "상하복", "반팔", "긴팔", "조끼", "니트", "원피스", "팬츠", "바지"),
    "잠옷": ("잠옷", "수면"),
    "모자": ("모자", "비니", "캡"),
    "양말": ("양말",),
    "신발": ("신발", "슈즈", "부츠"),
    "턱받이": ("턱받이",),
    "장난감": ("치발기", "장난감", "딸랑이", "거울", "블록"),
    "용품": ("워시", "로션", "세제", "크림", "기저귀", "물티슈"),
}
SEASON_WORDS = {
    "겨울": ("패딩", "기모", "누빔", "코트", "털", "방한", "목도리", "부츠", "겨울"),
    "여름": ("반팔", "민소매", "나시", "여름", "린넨", "메쉬", "반바지"),
    "봄/가을": ("가디건", "맨투맨", "자켓", "재킷", "긴팔", "니트", "조끼", "가을", "봄"),
}

# ── 사진 AI 인식: 샘플 사진 프리셋 (API 키 없이도 체험) ─────────────────────
PHOTO_PRESETS = (
    {"id": "blue-dog-75-bodysuit", "label": "블루독 75호 바디슈트", "brand": "블루독", "name": "바디슈트",
     "kind": "clothes", "size": "75호", "recommendedAge": "6~9개월", "brandSlug": "", "accent": "#5E7FA8"},
    {"id": "cocori-80-onesie", "label": "코코리 80호 오가닉 우주복", "brand": "코코리", "name": "오가닉 우주복",
     "kind": "clothes", "size": "80호", "recommendedAge": "6~9개월", "brandSlug": "cocori", "accent": "#3F6B3A"},
    {"id": "agabang-90-padding", "label": "아가방 90호 누빔 점퍼", "brand": "아가방", "name": "누빔 점퍼",
     "kind": "clothes", "size": "90호", "recommendedAge": "9~12개월", "brandSlug": "", "accent": "#B4522A"},
)
PHOTO_PRESET_BY_ID = {p["id"]: p for p in PHOTO_PRESETS}
# 파일 이름에 자주 보이는 아기 브랜드 (DB 브랜드 이름·슬러그도 함께 본다)
KNOWN_BRANDS = ("블루독", "아가방", "압소바", "해피랜드", "베베드피노", "미니밤바", "세인트폴", "카터스",
                "유니클로", "자라", "올리브", "조이", "에그", "베이비랩", "폴로", "갭", "H&M")
ITEM_NAME_WORDS = (
    ("바디슈트", "바디슈트", "clothes"), ("바디수트", "바디슈트", "clothes"),
    ("우주복", "우주복", "clothes"), ("배냇저고리", "배냇저고리", "clothes"),
    ("수면조끼", "수면조끼", "clothes"), ("누빔점퍼", "누빔 점퍼", "clothes"), ("누빔", "누빔 점퍼", "clothes"),
    ("패딩", "패딩 점퍼", "clothes"), ("점퍼", "점퍼", "clothes"), ("가디건", "가디건", "clothes"),
    ("니트", "니트", "clothes"), ("조끼", "조끼", "clothes"), ("상하복", "상하복", "clothes"),
    ("원피스", "원피스", "clothes"), ("팬츠", "팬츠", "clothes"), ("바지", "바지", "clothes"),
    ("반팔", "반팔", "clothes"), ("긴팔", "긴팔", "clothes"), ("내복", "내복", "clothes"),
    ("속싸개", "속싸개", "clothes"), ("겉싸개", "겉싸개", "clothes"), ("양말", "양말", "clothes"),
    ("모자", "모자", "clothes"), ("신발", "신발", "clothes"), ("턱받이", "턱받이", "clothes"),
    ("치발기", "치발기", "toy"), ("딸랑이", "딸랑이", "toy"), ("장난감", "장난감", "toy"),
    ("거울", "거울", "toy"), ("워시", "보습 워시", "supply"), ("로션", "로션", "supply"),
    ("세제", "세제", "supply"), ("크림", "크림", "supply"), ("기저귀", "기저귀", "supply"),
)
SIZE_AGE_BANDS = ((60, "0~3개월"), (70, "3~6개월"), (80, "6~9개월"), (90, "9~12개월"),
                  (100, "12~18개월"), (110, "18~24개월"))

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 6 * 1024 * 1024
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_SECURE"] = os.environ.get("RELAY_HTTPS", "0") == "1"
app.secret_key = os.environ.get("FLASK_SECRET_KEY") or "relay-dev-secret-change-me"
app.permanent_session_lifetime = timedelta(days=30)


def _seed_photo(bg, fg, label):
    """예시 브랜드 후기·인증 사진 자리 — 외부 리소스 없이 쓰는 작은 SVG data URI."""
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' width='320' height='240' viewBox='0 0 320 240'>"
        "<rect width='320' height='240' fill='%s'/>"
        "<circle cx='256' cy='54' r='34' fill='%s' opacity='.28'/>"
        "<path d='M0 192 Q80 142 160 184 T320 170 V240 H0 Z' fill='%s' opacity='.24'/>"
        "<text x='20' y='44' font-family='sans-serif' font-size='17' font-weight='700' fill='%s'>%s</text>"
        "</svg>"
    ) % (bg, fg, fg, fg, label)
    return "data:image/svg+xml;charset=utf-8," + quote(svg)


# ── 아기방 집들이 (스키마 v10) — 기본 공간 커버 일러스트 ───────────────────
ROOM_ZONES = ("침대존", "수유존", "이유식존", "놀이방", "전체방")
ROOM_MAX_TAGS = 12
_ROOM_COVER_CACHE = {}

def _room_cover_svg(zone):
    """기본 공간 일러스트 — 아기 얼굴 없이 침대·수유·이유식·놀이방·전체방을 따뜻하게 표현한 정적 SVG data URI."""
    zone = zone if zone in ROOM_ZONES else "전체방"
    if zone in _ROOM_COVER_CACHE:
        return _ROOM_COVER_CACHE[zone]
    wall, floor, rug, accent, sky = {
        "침대존": ("#F7EBDD", "#E7D3BC", "#F3C9A8", "#F5E453", "#BFD6EA"),
        "수유존": ("#F3EEE6", "#E2D3C2", "#E4F6F0", "#9BE0D3", "#C9D8EC"),
        "이유식존": ("#FBF1DE", "#E6D5B8", "#F7D7C4", "#F5E453", "#C5DCEB"),
        "놀이방": ("#EEF4EC", "#DED5C2", "#CFE7D9", "#C3BCF7", "#D6E2F2"),
        "전체방": ("#F7F1E6", "#E3D4C0", "#DCE9F7", "#F7D7C4", "#C7D9EE"),
    }[zone]
    base = (
        "<rect width='800' height='560' fill='%s'/>"
        "<rect y='430' width='800' height='130' fill='%s'/>"
        "<rect x='70' y='64' width='176' height='196' rx='18' fill='#FFFFFF' stroke='#1E2028' stroke-width='4'/>"
        "<rect x='86' y='80' width='144' height='164' rx='10' fill='%s'/>"
        "<path d='M158 80 V244 M86 162 H230' stroke='#FFFFFF' stroke-width='6' opacity='.85'/>"
        "<rect x='40' y='58' width='34' height='214' rx='14' fill='%s' stroke='#1E2028' stroke-width='4'/>"
        "<rect x='242' y='58' width='34' height='214' rx='14' fill='%s' stroke='#1E2028' stroke-width='4'/>"
        "<ellipse cx='470' cy='498' rx='280' ry='36' fill='%s' opacity='.92'/>"
    ) % (wall, floor, sky, accent, accent, rug)
    if zone == "침대존":
        scene = (
            "<path d='M498 280 V116' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='466' cy='142' r='21' fill='#9BE0D3' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='498' cy='164' r='17' fill='#F5E453' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='530' cy='142' r='21' fill='#C3BCF7' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M256 434 L322 434 L306 392 L272 392 Z' fill='#F5E453' stroke='#1E2028' stroke-width='4' stroke-linejoin='round'/>"
            "<rect x='286' y='434' width='8' height='34' fill='#1E2028' opacity='.55'/>"
            "<rect x='340' y='292' width='340' height='168' rx='24' fill='#FFFFFF' stroke='#1E2028' stroke-width='4'/>"
            "<rect x='352' y='310' width='316' height='26' rx='10' fill='#F3EEE2'/>"
            "<path d='M384 324 V452 M424 324 V452 M464 324 V452 M504 324 V452 M544 324 V452 M584 324 V452 M624 324 V452'"
            " stroke='#1E2028' stroke-width='3' opacity='.5'/>"
            "<rect x='358' y='384' width='304' height='58' rx='18' fill='#F7D7C4'/>"
            "<path d='M358 392 Q430 372 504 392 T662 392' fill='none' stroke='#1E2028' stroke-width='3' opacity='.35'/>"
        )
    elif zone == "수유존":
        scene = (
            "<rect x='296' y='286' width='264' height='160' rx='46' fill='#F7D7C4' stroke='#1E2028' stroke-width='4'/>"
            "<rect x='322' y='326' width='212' height='92' rx='30' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='278' y='306' width='44' height='156' rx='22' fill='#F3C9A8' stroke='#1E2028' stroke-width='4'/>"
            "<rect x='534' y='306' width='44' height='156' rx='22' fill='#F3C9A8' stroke='#1E2028' stroke-width='4'/>"
            "<rect x='344' y='340' width='86' height='64' rx='18' fill='#9BE0D3' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M604 452 V372 M696 452 V372' stroke='#1E2028' stroke-width='4'/>"
            "<rect x='596' y='356' width='108' height='18' rx='9' fill='#FFFFFF' stroke='#1E2028' stroke-width='4'/>"
            "<path d='M616 356 L652 356 L642 322 L626 322 Z' fill='#F5E453' stroke='#1E2028' stroke-width='3' stroke-linejoin='round'/>"
            "<rect x='668' y='304' width='22' height='14' rx='5' fill='#9BE0D3' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='666' y='318' width='26' height='38' rx='9' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
        )
    elif zone == "이유식존":
        scene = (
            "<rect x='300' y='330' width='340' height='20' rx='10' fill='#FFFFFF' stroke='#1E2028' stroke-width='4'/>"
            "<path d='M332 350 V452 M608 350 V452' stroke='#1E2028' stroke-width='5'/>"
            "<path d='M408 330 Q408 296 452 296 Q496 296 496 330 Z' fill='#9BE0D3' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M530 326 L582 258' stroke='#1E2028' stroke-width='5' stroke-linecap='round'/>"
            "<ellipse cx='590' cy='248' rx='14' ry='19' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='636' y='248' width='134' height='14' rx='7' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='652' y='202' width='28' height='46' rx='8' fill='#F5E453' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='690' y='214' width='24' height='34' rx='8' fill='#C3BCF7' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='724' y='194' width='26' height='54' rx='8' fill='#F7D7C4' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M470 330 V318 M446 330 V322 M494 330 V322' stroke='#1E2028' stroke-width='2' opacity='.35'/>"
        )
    elif zone == "놀이방":
        scene = (
            "<path d='M262 92 Q420 148 600 92' fill='none' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M300 108 L322 144 L344 116 Z' fill='#F5E453' stroke='#1E2028' stroke-width='3' stroke-linejoin='round'/>"
            "<path d='M408 128 L430 162 L452 130 Z' fill='#F7D7C4' stroke='#1E2028' stroke-width='3' stroke-linejoin='round'/>"
            "<path d='M516 116 L538 148 L560 108 Z' fill='#C3BCF7' stroke='#1E2028' stroke-width='3' stroke-linejoin='round'/>"
            "<rect x='260' y='332' width='420' height='148' rx='28' fill='#CFE7D9' stroke='#1E2028' stroke-width='4'/>"
            "<path d='M330 332 V480 M400 332 V480 M470 332 V480 M540 332 V480 M610 332 V480 M260 382 H680 M260 432 H680'"
            " stroke='#FFFFFF' stroke-width='3' opacity='.85'/>"
            "<circle cx='342' cy='398' r='33' fill='#F5E453' stroke='#1E2028' stroke-width='4'/>"
            "<path d='M311 398 Q342 374 373 398 Q342 422 311 398 Z' fill='none' stroke='#F4715E' stroke-width='4'/>"
            "<rect x='470' y='410' width='46' height='46' rx='8' fill='#C3BCF7' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='522' y='432' width='42' height='42' rx='8' fill='#F7D7C4' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='480' y='364' width='40' height='40' rx='8' fill='#9BE0D3' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='606' cy='398' r='26' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='590' cy='376' r='10' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='622' cy='376' r='10' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<circle cx='598' cy='394' r='3' fill='#1E2028'/><circle cx='614' cy='394' r='3' fill='#1E2028'/>"
        )
    else:
        scene = (
            "<rect x='296' y='304' width='232' height='148' rx='22' fill='#FFFFFF' stroke='#1E2028' stroke-width='4'/>"
            "<path d='M340 304 V452 M392 304 V452 M446 304 V452 M498 304 V452' stroke='#1E2028' stroke-width='3' opacity='.5'/>"
            "<rect x='314' y='384' width='198' height='50' rx='16' fill='#9BE0D3'/>"
            "<rect x='560' y='262' width='160' height='14' rx='7' fill='#FFFFFF' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='574' y='216' width='30' height='46' rx='8' fill='#F5E453' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='614' y='206' width='26' height='56' rx='8' fill='#F7D7C4' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='650' y='224' width='28' height='38' rx='8' fill='#C3BCF7' stroke='#1E2028' stroke-width='3'/>"
            "<rect x='688' y='212' width='22' height='50' rx='8' fill='#9BE0D3' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M300 430 L360 430 L350 470 L310 470 Z' fill='#F7D7C4' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M330 430 Q302 404 314 378 Q340 396 330 430 Z' fill='#A8D5B5' stroke='#1E2028' stroke-width='3'/>"
            "<path d='M332 430 Q360 400 372 380 Q382 410 332 430 Z' fill='#BFE3C9' stroke='#1E2028' stroke-width='3'/>"
        )
    svg = ("<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 800 560' role='img' aria-label='아기방 공간 일러스트'>"
           + base + scene + "</svg>")
    uri = "data:image/svg+xml;charset=utf-8," + quote(svg)
    _ROOM_COVER_CACHE[zone] = uri
    return uri


# ── 예시 카탈로그 (층 6개·등급 3단계는 구조라 항상, 사람·옷·짝·샘플·브랜드는 SEED_EXAMPLES 로 끔) ──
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
            "brandSlug": "cocori", "fromId": "boksunga", "receivedAt": "2026-11-08",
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
            "brandSlug": "cocori", "fromId": "boksunga", "receivedAt": "2026-11-08",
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
            "brandSlug": "atelier-bom", "fromId": "boksunga", "receivedAt": "2026-11-20",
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
            "brandSlug": "mothers", "fromId": "bori", "receivedAt": "2026-12-10",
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
        {"id": "s1", "brand": "하루베이비", "brandSlug": "haru-baby", "name": "신생아 보습 워시 50ml", "type": "consumable", "typeLabel": "소모품", "band": "0~3개월", "track": "testbed",
         "targetCount": 12, "closeAt": "2027-01-15",
         "note": "한 번 쓰면 사라지는 소모품이에요. 브랜드가 우리에게 보내고, 우리가 각 가정으로 따로 보내요.",
         "seedState": {"receivedAt": "2026-12-05"}, "example": True},
        {"id": "s2", "brand": "마더스", "brandSlug": "mothers", "name": "실리콘 손목 딸랑이", "type": "durable", "typeLabel": "내구품", "band": "0~3개월", "track": "testbed",
         "targetCount": 10, "closeAt": "2027-01-20",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s3", "brand": "마더스", "brandSlug": "mothers", "name": "터미타임 거울", "type": "durable", "typeLabel": "내구품", "band": "3~6개월", "track": "testbed",
         "targetCount": 8, "closeAt": "2027-01-10",
         "note": "재사용할 수 있는 내구품이에요. 입에 닿는 부분은 세척 후 전달해 주세요.",
         "example": True},
        {"id": "s4", "brand": "하루베이비", "brandSlug": "haru-baby", "name": "아기 세탁세제 30ml", "type": "consumable", "typeLabel": "소모품", "band": "0~3개월", "track": "testbed",
         "targetCount": 15, "closeAt": "2027-02-05",
         "note": "한 번 쓰면 사라지는 소모품이에요. 브랜드가 우리에게 보내고, 우리가 각 가정으로 따로 보내요.",
         "example": True},
        {"id": "s5", "brand": "코코리", "brandSlug": "cocori", "name": "순면 배냇저고리 세트", "type": "durable", "typeLabel": "내구품", "band": "0~3개월", "track": "testbed",
         "targetCount": 10, "closeAt": "2027-01-18",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s6", "brand": "코코리", "brandSlug": "cocori", "name": "기모 우주복", "type": "durable", "typeLabel": "내구품", "band": "9~12개월", "track": "testbed",
         "targetCount": 6, "closeAt": "2027-01-25",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s7", "brand": "코코리", "brandSlug": "cocori", "name": "누빔 겉싸개", "type": "durable", "typeLabel": "내구품", "band": "3~6개월", "track": "testbed",
         "targetCount": 8, "closeAt": "2027-02-10",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s8", "brand": "아뜰리에 봄", "brandSlug": "atelier-bom", "name": "오가닉 턱받이 2장", "type": "durable", "typeLabel": "내구품", "band": "3~6개월", "track": "testbed",
         "targetCount": 12, "closeAt": "2027-01-30",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s9", "brand": "아뜰리에 봄", "brandSlug": "atelier-bom", "name": "아기 손싸개 핸드메이드", "type": "durable", "typeLabel": "내구품", "band": "0~3개월", "track": "testbed",
         "targetCount": 10, "closeAt": "2027-01-12",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s10", "brand": "아뜰리에 봄", "brandSlug": "atelier-bom", "name": "핸드메이드 모자", "type": "durable", "typeLabel": "내구품", "band": "6~9개월", "track": "testbed",
         "targetCount": 8, "closeAt": "2027-02-01",
         "note": "재사용할 수 있는 내구품이에요. 다 쓰면 옷과 함께 다음 집으로 갈 수 있어요.",
         "example": True},
        {"id": "s11", "brand": "하루베이비", "brandSlug": "haru-baby", "name": "보습 로션 30ml", "type": "consumable", "typeLabel": "소모품", "band": "3~6개월", "track": "testbed",
         "targetCount": 14, "closeAt": "2027-01-22",
         "note": "한 번 쓰면 사라지는 소모품이에요. 브랜드가 우리에게 보내고, 우리가 각 가정으로 따로 보내요.",
         "example": True},
        {"id": "s12", "brand": "마더스", "brandSlug": "mothers", "name": "실리콘 이유식 스푼", "type": "durable", "typeLabel": "내구품", "band": "6~9개월", "track": "testbed",
         "targetCount": 10, "closeAt": "2027-02-12",
         "note": "재사용할 수 있는 내구품이에요. 입에 닿는 부분은 세척 후 전달해 주세요.",
         "example": True},
        {"id": "s13", "brand": "코코리", "brandSlug": "", "name": "촬영용 배냇저고리 (라벨 미스)", "type": "durable", "typeLabel": "내구품", "band": "0~3개월",
         "track": "b-grade", "targetCount": 6, "closeAt": "2027-01-28",
         "note": "촬영·화보용 샘플의 라벨 미스 이월분이에요. KC 인증 완료, 입는 데 문제없는 제품만 보내요. 라벨 컷 허용 · 되팔기 금지.",
         "example": True},
        {"id": "s14", "brand": "코코리", "brandSlug": "", "name": "촬영 샘플 속싸개 (실밥 정리)", "type": "durable", "typeLabel": "내구품", "band": "3~6개월",
         "track": "b-grade", "targetCount": 6, "closeAt": "2027-02-04",
         "note": "촬영 샘플로 쓴 속싸개예요. 실밥 정리만 한 제품이라 입는 데 문제없어요. KC 인증 완료 · 라벨 컷 허용 · 되팔기 금지.",
         "example": True},
        {"id": "s15", "brand": "아뜰리에 봄", "brandSlug": "", "name": "촬영 샘플 실리콘 턱받이 (미세 오염)", "type": "durable", "typeLabel": "내구품", "band": "3~6개월",
         "track": "b-grade", "targetCount": 8, "closeAt": "2027-02-08",
         "note": "촬영용 턱받이에 단순 미세 오염이 있어요. 단추 탈락·날카로운 부자재는 없고 KC 인증을 마쳤어요. 라벨 컷 허용 · 되팔기 금지.",
         "example": True},
        {"id": "s16", "brand": "아뜰리에 봄", "brandSlug": "", "name": "사이즈 품절 이월 모자 (라벨 미스)", "type": "durable", "typeLabel": "내구품", "band": "9~12개월",
         "track": "b-grade", "targetCount": 6, "closeAt": "2027-02-14",
         "note": "사이즈가 품절돼 남은 이월 재고 모자예요. 라벨 미스가 있지만 KC 인증 완료·사용에 문제없어요. 라벨 컷 허용 · 되팔기 금지.",
         "example": True},
    ],
    "grades": [
        {"id": "seed", "name": "씨앗 선배", "min": 1, "max": 3, "desc": "첫 옷을 넘긴 선배"},
        {"id": "relay", "name": "릴레이 선배", "min": 4, "max": 9, "desc": "릴레이를 이어 온 선배"},
        {"id": "gold", "name": "골드 선배", "min": 10, "max": None, "desc": "열 벌을 넘긴 베테랑 선배"},
    ],
    # 예시 브랜드 4곳 — 실제 브랜드는 brands 테이블에 들어간다(관리자 화면에서 추가·수정).
    # records: 이 브랜드 옷을 받은 가정의 인증·넘김·후기 기록. 데이터 지표는 이 기록에서 매번 집계한다.
    "brands": [
        {
            "slug": "cocori", "name": "코코리", "accent": "#3F6B3A", "nameEn": "COCORI",
            "tagline": "피부가 예민한 아기부터 입는 유기농 면 옷\n봉제선은 바깥으로, 목둘레는 넉넉하게",
            "intro": "코코리는 유기농 면 원단으로 아기 옷을 만드는 작은 브랜드예요. 봉제선을 바깥으로 돌리고 목둘레를 넉넉하게 잡아 옷을 갈아입히기 좋아요. 계절마다 같은 디자인을 사이즈만 바꿔 이어 만들어서, 형제·자매 옷으로 물려 입기 좋아요.",
            "items": ["아동복", "속싸개", "배냇저고리", "기모 우주복"], "link": "", "example": True,
            "heroColor": "#3F6B3A", "heroImage": "",
            "storyTitle": "2026 WINTER · 배냇저고리에서 기모 우주복까지",
            "storyBody": "코코리는 유기농 면 원단으로 아기 옷을 만드는 작은 브랜드예요.\n봉제선을 바깥으로 돌리고 목둘레를 넉넉하게 잡아, 아기가 옷을 갈아입을 때 덜 부딪히게 했어요.\n\n계절마다 같은 디자인을 사이즈만 바꿔 이어 만들어요.\n그래서 형제·자매가 같은 옷을 물려 입거나, 다음 아기에게 그대로 넘기기에 좋아요.\n\n원단은 깨끗한 물로 여러 번 빤 뒤 기계로 말려 보풀과 수축을 확인하고,\n재봉 단계마다 실밥과 단추 고정을 두 번씩 살펴요.\n\n한 벌이 여러 집을 지날수록 우리가 만든 옷의 이야기도 길어집니다.",
            "materials": ["오가닉 코튼 100%", "KC 인증 완료", "바깥 봉제선", "세탁 후 수축 점검"],
            "likesBase": 128,
            "records": [
                {"guardian": "복숭아 엄마", "baby": "복숭아", "sex": "남아", "birthYm": "2025-10", "certAt": "2026-08-14",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 6, "condition": "깨끗", "rating": 5, "comment": "기모 우주복, 목이 넉넉해서 입히기 편했어요. 세탁해도 보풀지 않았어요.", "photo": True},
                {"guardian": "보리 엄마", "baby": "보리", "sex": "남아", "birthYm": "2026-07", "certAt": "2026-10-02",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "택만 있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 3, "condition": "깨끗", "rating": 5, "comment": "배냇저고리 순면이 부드러워요. 신생아 때 매일 입혔어요.", "photo": True},
                {"guardian": "단감 엄마", "baby": "단감", "sex": "여아", "birthYm": "2026-04", "certAt": "2026-11-03",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "없음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 4, "condition": "조금 낡음", "rating": 4, "comment": "속싸개 두 장 돌려 썼어요. 살짝 늘었지만 쓸 만해요.", "photo": True},
                {"guardian": "토리 엄마", "baby": "토리", "sex": "여아", "birthYm": "2026-11", "certAt": "2026-12-01",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "사용 전 세탁 권장", "months": 2, "condition": "깨끗", "rating": 4, "comment": "신생아 속싸개로 딱 좋아요.", "photo": False},
                {"guardian": "호두 엄마", "baby": "호두", "sex": "남아", "birthYm": "2024-10", "certAt": "2026-02-20",
                 "conditionGrade": "중", "itemStatusType": "중고", "boxTagStatus": "없음", "usageCountBand": "10회 이상", "laundryStatus": "세탁 미완료", "months": 8, "condition": "오염", "rating": 3, "comment": "겨울 내내 입혔어요. 이유식 얼룩은 아직 남아 있어요.", "photo": True},
                {"guardian": "티애", "baby": "알콩이", "sex": "남아", "birthYm": "2026-10", "certAt": "2026-12-10",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 1, "condition": "깨끗", "rating": 5, "comment": "배냇저고리 촉감이 좋아요.", "photo": False},
            ],
        },
        {
            "slug": "mothers", "name": "마더스", "accent": "#845000", "tagline": "이유식 시작부터 손에 쥐어 주는 장난감까지\n실리콘과 나무를 단순하게, 오래 쓰도록",
            "intro": "마더스는 아기가 입에 대는 용품을 실리콘과 나무로 만드는 브랜드예요. 이유식 스푼, 치발기, 터미타임 거울처럼 매일 쓰는 물건을 오래 쓸 수 있게 단순하게 만들었어요. 세척이 쉬워 다음 아기에게 넘기기 좋아요.",
            "items": ["이유식 용품", "실리콘 식기", "치발기", "놀이 용품"], "link": "", "example": True,
            "nameEn": "MOTHERS", "heroColor": "#845000", "heroImage": "",
            "storyTitle": "2026 WINTER · 매일 쓰는 이유식과 놀이 도구",
            "storyBody": "마더스는 아기가 입에 대는 용품을 실리콘과 나무로 만드는 브랜드예요.\n이유식 스푼, 치발기, 터미타임 거울처럼 매일 쓰는 물건을 오래 쓸 수 있게 단순하게 만들었어요.\n\n실리콘은 식품용으로 쓰는 재질만 골라 색을 적게 들였고,\n모서리는 둥글게, 따로 떨어지는 작은 부품은 없게 설계했어요.\n세척이 쉬워 물로 헹군 뒤 식기세척기에 넣어도 모양이 그대로예요.\n\n같은 이유식 스푼을 둘째가 다시 쓰고, 다 쓰면 다음 아기에게 넘기는 일이 자연스럽도록.\n오래 보여 줄 수 있는 도구를 만드는 게 마더스의 기준이에요.",
            "materials": ["식품용 실리콘", "KC 인증 완료", "BPA-free", "식기세척기 사용 가능"],
            "likesBase": 96,
            "records": [
                {"guardian": "보리 엄마", "baby": "보리", "sex": "남아", "birthYm": "2026-07", "certAt": "2026-11-20",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 2, "condition": "깨끗", "rating": 5, "comment": "실리콘 손목 딸랑이, 손에 끼우면 계속 흔들어요.", "photo": True},
                {"guardian": "단감 엄마", "baby": "단감", "sex": "여아", "birthYm": "2026-04", "certAt": "2026-10-15",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "택만 있음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 5, "condition": "깨끗", "rating": 5, "comment": "터미타임 거울 보며 엎드려 있는 시간이 늘었어요.", "photo": True},
                {"guardian": "복숭아 엄마", "baby": "복숭아", "sex": "남아", "birthYm": "2025-10", "certAt": "2026-09-05",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "없음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 7, "condition": "조금 낡음", "rating": 4, "comment": "실리콘 스푼을 이 갈면서 썼어요. 흠집은 조금 났어요.", "photo": True},
                {"guardian": "호두 엄마", "baby": "호두", "sex": "남아", "birthYm": "2024-10", "certAt": "2026-01-10",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "없음", "usageCountBand": "10회 이상", "laundryStatus": "세탁 완료", "months": 9, "condition": "조금 낡음", "rating": 4, "comment": "돌까지 잘 썼어요. 소리는 안 나고 깨끗하게 씻겨요.", "photo": False},
                {"guardian": "토리 엄마", "baby": "토리", "sex": "여아", "birthYm": "2026-11", "certAt": "2026-12-05",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "사용 전 세탁 권장", "months": 1, "condition": "깨끗", "rating": 5, "comment": "치발기 촉감이 말랑해요.", "photo": True},
                {"guardian": "티애", "baby": "알콩이", "sex": "남아", "birthYm": "2026-10", "certAt": "2026-12-15",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "택만 있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 2, "condition": "깨끗", "rating": 4, "comment": "손목 딸랑이 소리가 은은해요.", "photo": False},
            ],
        },
        {
            "slug": "atelier-bom", "name": "아뜰리에 봄", "accent": "#B4522A", "nameEn": "ATELIER BOM",
            "tagline": "한 켤레씩 손으로 만드는 아기 신발과 모자\n발을 조이지 않는 넉넉한 코, 부드러운 면 안감",
            "intro": "아뜰리에 봄은 아기 신발과 모자, 턱받이를 한 땀씩 손으로 만드는 공방이에요. 발을 조이지 않는 넉넉한 코와 부드러운 면 안감으로 돌 전후 아기들이 편하게 신을 수 있어요. 소량으로 만들어 사이즈가 나올 때마다 천천히 풀려요.",
            "items": ["아기 신발", "모자", "턱받이", "손싸개"], "link": "", "example": True,
            "heroColor": "#B4522A", "heroImage": "",
            "storyTitle": "2026 WINTER · 한 땀씩 손으로 엮은 겨울",
            "storyBody": "아뜰리에 봄은 아기 신발과 모자, 턱받이를 한 땀씩 손으로 만드는 공방이에요.\n발을 조이지 않는 넉넉한 코와 부드러운 면 안감으로, 돌 전후 아기가 편하게 신을 수 있게 했어요.\n\n소량으로 만들어 사이즈가 나올 때마다 천천히 풀려요.\n같은 사이즈라도 한 명의 손끝이 끝까지 만지기 때문에, 봉제선마다 조금씩 다른 결이 남아요.\n\n턱받이는 침이 많은 시기에 두 장을 돌려 쓸 수 있게 했고,\n손싸개는 두 겹 면으로 만들어 밤에 손이 시리지 않게 했어요.",
            "materials": ["핸드메이드", "KC 인증 완료", "오가닉 코튼 안감", "소량 생산"],
            "likesBase": 74,
            "records": [
                {"guardian": "단감 엄마", "baby": "단감", "sex": "여아", "birthYm": "2026-04", "certAt": "2026-11-22",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 3, "condition": "깨끗", "rating": 5, "comment": "오가닉 턱받이, 침 많은 시기에 두 장 돌려 썼어요.", "photo": True},
                {"guardian": "복숭아 엄마", "baby": "복숭아", "sex": "남아", "birthYm": "2025-10", "certAt": "2026-06-12",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 5, "condition": "깨끗", "rating": 5, "comment": "첫 걸음 신발로 신겼어요. 발등이 넉넉해요.", "photo": True},
                {"guardian": "호두 엄마", "baby": "호두", "sex": "남아", "birthYm": "2024-10", "certAt": "2025-12-01",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "없음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 6, "condition": "조금 낡음", "rating": 4, "comment": "돌 지나고 신발만 신고 다녔어요. 밑창이 살짝 닳았어요.", "photo": True},
                {"guardian": "토리 엄마", "baby": "토리", "sex": "여아", "birthYm": "2026-11", "certAt": "2026-12-08",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 1, "condition": "깨끗", "rating": 5, "comment": "손싸개 핸드메이드라 마감이 고와요.", "photo": False},
                {"guardian": "보리 엄마", "baby": "보리", "sex": "남아", "birthYm": "2026-07", "certAt": "2026-12-14",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "택만 있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 2, "condition": "깨끗", "rating": 4, "comment": "모자가 깊어서 벗겨지지 않아요.", "photo": True},
                {"guardian": "티애", "baby": "알콩이", "sex": "남아", "birthYm": "2026-10", "certAt": "2026-12-16",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 2, "condition": "깨끗", "rating": 4, "comment": "손싸개 두 겹이라 따뜻해요.", "photo": False},
            ],
        },
        {
            "slug": "haru-baby", "name": "하루베이비", "accent": "#4C6A8A", "nameEn": "HARU BABY",
            "tagline": "매일 저녁 목욕 시간을 위한 순한 씻김\n향료와 색소를 뺀 성분만 담았어요",
            "intro": "하루베이비는 아기 목욕과 세탁에 쓰는 제품을 만드는 브랜드예요. 향료와 색소를 빼고 순한 성분만 담았어요. 한 번 쓰면 사라지는 소모품이라, 가정마다 한 통씩 나눠 전하고 어떤 월령에 많이 쓰는지 기록으로 남겨요.",
            "items": ["보습 워시", "로션", "세탁세제", "목욕 용품"], "link": "", "example": True,
            "heroColor": "#4C6A8A", "heroImage": "",
            "storyTitle": "2026 WINTER · 목욕과 세탁의 매일",
            "storyBody": "하루베이비는 아기 목욕과 세탁에 쓰는 제품을 만드는 브랜드예요.\n향료와 색소를 빼고, 아기 피부에 남는 성분을 적게 담았어요.\n\n거품은 적게, 헹굼은 쉽게.\n목욕 뒤에 남는 미끌거림이 없도록 성분표를 매번 다시 확인해요.\n\n한 번 쓰면 사라지는 소모품이라, 가정마다 한 통씩 나눠 전하고\n어떤 월령에 가장 많이 쓰는지 기록으로 남겨요.\n그 기록이 다음 제품을 만드는 근거가 됩니다.",
            "materials": ["무향료", "무색소", "피부 자극 테스트 완료", "KC 인증 완료"],
            "likesBase": 61,
            "records": [
                {"guardian": "토리 엄마", "baby": "토리", "sex": "여아", "birthYm": "2026-11", "certAt": "2026-11-25",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 1, "condition": "깨끗", "rating": 5, "comment": "신생아 보습 워시 자극 없이 순해요.", "photo": True},
                {"guardian": "호두 엄마", "baby": "호두", "sex": "남아", "birthYm": "2024-10", "certAt": "2025-01-08",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "택만 있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 3, "condition": "깨끗", "rating": 4, "comment": "세탁세제 향이 거의 없어서 좋았어요.", "photo": True},
                {"guardian": "보리 엄마", "baby": "보리", "sex": "남아", "birthYm": "2026-07", "certAt": "2026-10-10",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 2, "condition": "깨끗", "rating": 5, "comment": "목욕 뒤 로션이 잘 발려요.", "photo": False},
                {"guardian": "단감 엄마", "baby": "단감", "sex": "여아", "birthYm": "2026-04", "certAt": "2026-10-20",
                 "conditionGrade": "상", "itemStatusType": "중고", "boxTagStatus": "없음", "usageCountBand": "4~10회", "laundryStatus": "세탁 미완료", "months": 4, "condition": "조금 낡음", "rating": 4, "comment": "거품이 적어 헹구기 편해요.", "photo": True},
                {"guardian": "복숭아 엄마", "baby": "복숭아", "sex": "남아", "birthYm": "2025-10", "certAt": "2026-08-08",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음", "usageCountBand": "4~10회", "laundryStatus": "세탁 완료", "months": 6, "condition": "깨끗", "rating": 5, "comment": "겨울에도 피부가 덜 건조해요.", "photo": True},
                {"guardian": "티애", "baby": "알콩이", "sex": "남아", "birthYm": "2026-10", "certAt": "2026-12-12",
                 "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "택만 있음", "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "months": 1, "condition": "깨끗", "rating": 4, "comment": "워시 거품이 부드러워요.", "photo": False},
            ],
        },
    ],
}

ITEM_BY_ID = {i["id"]: i for i in SEED["items"]}
SAMPLE_BY_ID = {s["id"]: s for s in SEED["samples"]}
BRAND_BY_SLUG = {b["slug"]: b for b in SEED["brands"]}

# ── 예시 아기방 집들이 4곳 (스키마 v10) — is_seed=1 · 화면에 '예시 집들이' 배지로 표시 ──
# 사진은 아기 얼굴 없이 공간만 그린 기본 일러스트(_room_cover_svg)를 쓴다.
SEED_ROOMS = [
    {
        "title": "잠투정 줄인 6개월 침대존", "zone": "침대존", "babyMonths": 6, "areaText": "3평",
        "authorName": "복숭아 엄마", "createdAt": "2026-12-19 09:30", "curiousBase": 4,
        "body": "암막 커튼으로 낮잠을 길게 재웠어요. 침대 옆 손이 닿는 곳에 촉감 거울과 치발기를 두니 뒤집기 연습이 자연스러워졌어요. 잠들기 전엔 불을 주황빛으로 낮춰요.",
        "tags": [
            {"label": "기모 우주복", "brandSlug": "cocori", "sampleId": "s6", "isRelayed": True, "posX": 32, "posY": 58, "curiousCount": 12},
            {"label": "터미타임 거울", "brandSlug": "mothers", "sampleId": "s3", "isRelayed": True, "posX": 68, "posY": 38, "curiousCount": 9},
            {"label": "누빔 겉싸개", "brandSlug": "cocori", "sampleId": "s7", "isRelayed": True, "posX": 52, "posY": 72, "curiousCount": 6},
            {"label": "우드 모빌", "brandSlug": "", "isRelayed": False, "posX": 50, "posY": 18, "curiousCount": 3},
        ],
    },
    {
        "title": "밤수유 동선 짧게 만든 수유존", "zone": "수유존", "babyMonths": 2, "areaText": "베드 옆 코너",
        "authorName": "토리 엄마", "createdAt": "2026-12-19 15:10", "curiousBase": 3,
        "body": "수유등은 주황빛으로 낮게 두고, 물컵과 기저귀를 바구니 하나에 모았어요. 새벽에 일어나도 세 걸음 안에 다 닿아요.",
        "tags": [
            {"label": "실리콘 손목 딸랑이", "brandSlug": "mothers", "sampleId": "s2", "isRelayed": False, "posX": 30, "posY": 55, "curiousCount": 7},
            {"label": "보습 로션 30ml", "brandSlug": "haru-baby", "sampleId": "s11", "isRelayed": True, "posX": 70, "posY": 48, "curiousCount": 5},
            {"label": "순면 배냇저고리 세트", "brandSlug": "cocori", "sampleId": "s5", "isRelayed": True, "posX": 48, "posY": 76, "curiousCount": 8},
        ],
    },
    {
        "title": "이유식 시작한 7개월 이유식존", "zone": "이유식존", "babyMonths": 7, "areaText": "식탁 코너",
        "authorName": "보리 엄마", "createdAt": "2026-12-20 11:00", "curiousBase": 5,
        "body": "이유식 의자 옆에 스푼과 턱받이를 바구니에 꽂아 두었어요. 컵은 손이 닿는 낮은 선반에 두니 스스로 잡으려고 해요.",
        "tags": [
            {"label": "실리콘 이유식 스푼", "brandSlug": "mothers", "sampleId": "s12", "isRelayed": True, "posX": 42, "posY": 52, "curiousCount": 11},
            {"label": "오가닉 턱받이 2장", "brandSlug": "atelier-bom", "sampleId": "s8", "isRelayed": True, "posX": 60, "posY": 70, "curiousCount": 6},
            {"label": "보습 워시 50ml", "brandSlug": "haru-baby", "sampleId": "s1", "isRelayed": False, "posX": 76, "posY": 42, "curiousCount": 4},
        ],
    },
    {
        "title": "뒤집기 연습하는 놀이방", "zone": "놀이방", "babyMonths": 5, "areaText": "거실 코너",
        "authorName": "단감 엄마", "createdAt": "2026-12-20 17:40", "curiousBase": 2,
        "body": "매트 가장자리를 벽에 붙이고 장난감은 세 개만 꺼내 두어요. 주말마다 바구니 안 장난감을 바꿔 주면 관심이 오래가요.",
        "tags": [
            {"label": "터미타임 거울", "brandSlug": "mothers", "sampleId": "s3", "isRelayed": True, "posX": 36, "posY": 50, "curiousCount": 10},
            {"label": "실리콘 손목 딸랑이", "brandSlug": "mothers", "sampleId": "s2", "isRelayed": True, "posX": 64, "posY": 64, "curiousCount": 5},
            {"label": "아기 손싸개 핸드메이드", "brandSlug": "atelier-bom", "sampleId": "s9", "isRelayed": True, "posX": 72, "posY": 36, "curiousCount": 4},
        ],
    },
]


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
    birth_date TEXT,                      -- 선택: 생년월일 또는 출생 예정일 (YYYY-MM-DD). 없으면 birth_ym 으로 폴백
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
    brand_id INTEGER,                     -- brands.id (브랜드관 연결, 선택)
    brand_name TEXT NOT NULL DEFAULT '',  -- AI·직접 입력한 브랜드 이름 (선택)
    item_status_type TEXT,                -- 새상품 | 중고
    condition_grade TEXT,                 -- 최상 | 상 | 중
    box_tag_status TEXT,                  -- 있음 | 택만 있음 | 없음
    usage_count_band TEXT,                -- 미사용 | 1~3회 | 4~10회 | 10회 이상
    laundry_status TEXT,                  -- 세탁 완료 | 세탁 미완료 | 사용 전 세탁 권장
    care_label_photo TEXT,                -- 케어라벨·사이즈 택 사진 경로 (선택)
    ai_recognized INTEGER NOT NULL DEFAULT 0,  -- AI 자동 인식 사용 여부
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
CREATE TABLE IF NOT EXISTS brands (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    slug TEXT NOT NULL UNIQUE,            -- 주소용 영문 키 (/api/brands/<slug>)
    name TEXT NOT NULL,
    tagline TEXT NOT NULL DEFAULT '',     -- 2줄 철학 소개 (줄바꿈으로 두 줄)
    intro TEXT NOT NULL DEFAULT '',       -- 소개 문단
    items_json TEXT NOT NULL DEFAULT '[]', -- 취급 품목 태그
    link TEXT NOT NULL DEFAULT '',        -- 공식 링크(선택) — 브랜드관 website_url 로도 노출
    logo TEXT NOT NULL DEFAULT '',        -- data:image/... 또는 ''(이니셜 원형)
    accent TEXT NOT NULL DEFAULT '',      -- 이니셜 원형 배경색(선택)
    is_seed INTEGER NOT NULL DEFAULT 0,   -- 1 = 예시 브랜드(RELAY_SEED_EXAMPLES=0 이면 숨김)
    -- 스키마 v9: 브랜드관 쇼케이스(29CM 스타일 룩북)
    name_en TEXT NOT NULL DEFAULT '',     -- 영문명 (히어로 상단)
    hero_color TEXT NOT NULL DEFAULT '',  -- 히어로 배경 컬러 #RRGGBB
    hero_image TEXT NOT NULL DEFAULT '',  -- 선택: data:image/… 또는 https URL
    story_title TEXT NOT NULL DEFAULT '', -- 룩북/스토리 제목 (예: 2026 WINTER)
    story_body TEXT NOT NULL DEFAULT '',  -- 브랜드 철학·소재·제작 이야기 본문
    materials_json TEXT NOT NULL DEFAULT '[]', -- 소재/인증 키워드 태그
    likes_base INTEGER NOT NULL DEFAULT 0,     -- 예시용 기본 찜 수 (실제 토글은 brand_likes 에 쌓인다)
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS brand_likes (
    brand_id INTEGER NOT NULL,
    liker_key TEXT NOT NULL,              -- 로그인 u:<user_key> 또는 기기(세션) a:<토큰>
    created_at TEXT NOT NULL,
    PRIMARY KEY (brand_id, liker_key)
);
-- 스키마 v10: 아기방 집들이 — 사진 위 + 제품 태그 · 궁금해요 토글
CREATE TABLE IF NOT EXISTS rooms (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL DEFAULT '',    -- 쓴 사람 (시드는 'seed')
    author_name TEXT NOT NULL DEFAULT '', -- 보호자 닉네임
    title TEXT NOT NULL,
    zone TEXT NOT NULL DEFAULT '전체방',  -- 침대존 | 수유존 | 이유식존 | 놀이방 | 전체방
    baby_months INTEGER,                  -- 개월 수 (선택)
    area_text TEXT NOT NULL DEFAULT '',   -- 예: 3평 / 거실 코너 (선택)
    body TEXT NOT NULL DEFAULT '',        -- 짧은 소개/팁
    image_url TEXT NOT NULL DEFAULT '',   -- data:image/ · https:// · /media/… · 기본 공간 일러스트
    is_seed INTEGER NOT NULL DEFAULT 0,
    curious_count_base INTEGER NOT NULL DEFAULT 0,  -- 시드용 기본 궁금해요
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS room_tags (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    room_id INTEGER NOT NULL,
    label TEXT NOT NULL,                  -- 제품명
    brand_slug TEXT NOT NULL DEFAULT '',  -- brands.slug (선택)
    sample_id TEXT,                       -- 샘플 연결 (선택)
    relay_item_id TEXT,                   -- 릴레이 아이템 연결 (선택)
    is_relayed INTEGER NOT NULL DEFAULT 0, -- '릴레이로 받았어요' 배지
    pos_x REAL NOT NULL DEFAULT 50,       -- 0~100%
    pos_y REAL NOT NULL DEFAULT 50,       -- 0~100%
    curious_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS room_tag_curious (
    tag_id INTEGER NOT NULL,
    liker_key TEXT NOT NULL,              -- 로그인 u:<user_key> 또는 비로그인 세션 a:<토큰>
    created_at TEXT NOT NULL,
    PRIMARY KEY (tag_id, liker_key)
);
CREATE TABLE IF NOT EXISTS sample_requests (
    user_key TEXT NOT NULL,
    sample_id TEXT NOT NULL,
    applied_at TEXT,
    received_at TEXT,
    brand_id INTEGER,                     -- brands.id (시드 샘플이면 해당 브랜드)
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
    ref_item_id TEXT,                     -- 사이즈 알림 매칭 등에서 연결된 옷·용품 id (선택)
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
    rating INTEGER,                       -- 별점 1~5 (선택)
    brand_id INTEGER,                     -- brands.id (브랜드 옷 후기면 연결)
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
    brand_id INTEGER,                     -- brands.id (브랜드관 연결, 선택)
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
CREATE TABLE IF NOT EXISTS size_alerts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    sizes_json TEXT NOT NULL DEFAULT '[]',       -- 희망 사이즈 ["75호","80호"]
    categories_json TEXT NOT NULL DEFAULT '[]',  -- 희망 카테고리 ["바디슈트","전체"]
    seasons_json TEXT NOT NULL DEFAULT '[]',     -- 희망 계절 ["봄/가을","겨울"] (빈 배열=무관)
    brand TEXT NOT NULL DEFAULT '',              -- 원하는 브랜드 (빈 문자열=무관)
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS size_alert_matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id INTEGER NOT NULL,
    user_key TEXT NOT NULL,
    item_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (alert_id, item_id)
);
CREATE TABLE IF NOT EXISTS item_interests (
    item_id TEXT NOT NULL,
    user_key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    PRIMARY KEY (item_id, user_key)
);
-- 스키마 v7: 포인트 장부 · 응모 · 사진 재사용 방지
CREATE TABLE IF NOT EXISTS points_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    delta INTEGER NOT NULL,               -- + 적립 / - 차감
    reason TEXT NOT NULL,                 -- signup | cert | pass | review | apply_win | admin
    note TEXT NOT NULL DEFAULT '',
    ref_item_id TEXT,                     -- 같은 보상이 두 번 쌓이지 않게 하는 기준
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS item_applications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    applicant_key TEXT NOT NULL,
    points INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'applied',   -- applied | won | lost | cancelled
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE (item_id, applicant_key)
);
CREATE TABLE IF NOT EXISTS photo_fingerprints (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_key TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    ref_item_id TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE (user_key, sha256)
);
CREATE INDEX IF NOT EXISTS idx_points_user ON points_ledger(user_key, id);
CREATE INDEX IF NOT EXISTS idx_applications_item ON item_applications(item_id);
CREATE INDEX IF NOT EXISTS idx_applications_user ON item_applications(applicant_key);
CREATE UNIQUE INDEX IF NOT EXISTS idx_points_once ON points_ledger(user_key, reason, ref_item_id)
    WHERE ref_item_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_items_owner ON user_items(owner_key);
CREATE INDEX IF NOT EXISTS idx_size_alerts_user ON size_alerts(user_key);
CREATE INDEX IF NOT EXISTS idx_size_matches_user ON size_alert_matches(user_key);
CREATE INDEX IF NOT EXISTS idx_items_brand ON user_items(brand_id);
CREATE INDEX IF NOT EXISTS idx_reviews_brand ON reviews(brand_id);
CREATE INDEX IF NOT EXISTS idx_campaigns_brand ON brand_campaigns(brand_id);
CREATE INDEX IF NOT EXISTS idx_notifs_user ON notifications(user_key, id);
CREATE INDEX IF NOT EXISTS idx_brand_likes_brand ON brand_likes(brand_id);
CREATE INDEX IF NOT EXISTS idx_rooms_created ON rooms(created_at);
CREATE INDEX IF NOT EXISTS idx_room_tags_room ON room_tags(room_id);
CREATE INDEX IF NOT EXISTS idx_room_tags_brand ON room_tags(brand_slug);
CREATE INDEX IF NOT EXISTS idx_room_curious_tag ON room_tag_curious(tag_id);
CREATE INDEX IF NOT EXISTS idx_matches_to ON matches(to_key);
CREATE INDEX IF NOT EXISTS idx_matches_from ON matches(from_key);
"""


def db():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    return con


def _ensure_column(con, table, column, ddl):
    """컬럼이 없을 때만 ALTER TABLE 한다. 추가했으면 True."""
    cols = {r["name"] for r in con.execute("PRAGMA table_info(%s)" % table)}
    if column in cols:
        return False
    try:
        con.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, column, ddl))
    except sqlite3.OperationalError as exc:
        # 다른 워커가 같은 컬럼을 방금 추가한 경우
        if "duplicate column" not in str(exc).lower():
            raise
        return False
    return True


def _migrate(con):
    """쓰기 잠금(BEGIN IMMEDIATE) 안에서 실행하는 스키마 점검과 예시 브랜드 시드."""
    # 스키마 v3: 필수 동의 두 번째 칸(아이 정보 수집에 대한 보호자 동의)
    _ensure_column(con, "profiles", "guardian_consent", "INTEGER NOT NULL DEFAULT 0")
    _ensure_column(con, "profiles", "guardian_at", "TEXT")
    # 스키마 v7: 본인 인증 시각(첫 응모 전에 한 번 확인)
    _ensure_column(con, "profiles", "verified_at", "TEXT")
    # 스키마 v8: 생년월일·출생 예정일 (날짜 단위, 선택). 없으면 birth_ym 의 1일로 본다
    _ensure_column(con, "profiles", "birth_date", "TEXT")
    # 스키마 v4: 넘겨준 옷 연결
    _ensure_column(con, "user_items", "giver_item_id", "TEXT")
    _ensure_column(con, "user_items", "giver_key", "TEXT")
    # 스키마 v5: 브랜드관(brands) + samples·items·reviews·brand_campaigns 의 brand_id 연결 + 후기 별점
    _ensure_column(con, "user_items", "brand_id", "INTEGER")
    _ensure_column(con, "sample_requests", "brand_id", "INTEGER")
    _ensure_column(con, "reviews", "brand_id", "INTEGER")
    _ensure_column(con, "reviews", "rating", "INTEGER")
    _ensure_column(con, "brand_campaigns", "brand_id", "INTEGER")
    _ensure_column(con, "brands", "is_seed", "INTEGER NOT NULL DEFAULT 0")
    # 스키마 v9: 브랜드관 쇼케이스 컬럼 (영문명·히어로·룩북·소재 키워드·기본 찜 수)
    _ensure_column(con, "brands", "name_en", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(con, "brands", "hero_color", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(con, "brands", "hero_image", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(con, "brands", "story_title", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(con, "brands", "story_body", "TEXT NOT NULL DEFAULT ''")
    _ensure_column(con, "brands", "materials_json", "TEXT NOT NULL DEFAULT '[]'")
    _ensure_column(con, "brands", "likes_base", "INTEGER NOT NULL DEFAULT 0")
    con.execute(
        "CREATE TABLE IF NOT EXISTS brand_likes (brand_id INTEGER NOT NULL, liker_key TEXT NOT NULL, "
        "created_at TEXT NOT NULL, PRIMARY KEY (brand_id, liker_key))"
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_brand_likes_brand ON brand_likes(brand_id)")
    # 예시 브랜드 4곳을 brands 테이블에 넣어 둔다(is_seed=1). RELAY_SEED_EXAMPLES=0 이면 화면·API 에서 빠진다.
    stamp = datetime.now(KST).strftime("%Y-%m-%d %H:%M")
    for b in SEED["brands"]:
        old = con.execute("SELECT id, is_seed FROM brands WHERE slug=?", (b["slug"],)).fetchone()
        if old and not old["is_seed"]:
            continue  # 운영자가 같은 slug 로 만든 진짜 브랜드가 있으면 건드리지 않는다
        mats_json = json.dumps(b.get("materials") or [], ensure_ascii=False)
        if old:
            con.execute(
                "UPDATE brands SET name=?, tagline=?, intro=?, items_json=?, link=?, accent=?, name_en=?, hero_color=?, "
                "hero_image=?, story_title=?, story_body=?, materials_json=?, likes_base=?, updated_at=? WHERE id=?",
                (b["name"], b.get("tagline", ""), b.get("intro", ""),
                 json.dumps(b.get("items") or [], ensure_ascii=False), b.get("link", ""), b.get("accent", ""),
                 b.get("nameEn", ""), b.get("heroColor", b.get("accent", "")), b.get("heroImage", ""),
                 b.get("storyTitle", ""), b.get("storyBody", ""), mats_json, int(b.get("likesBase") or 0), stamp, old["id"]),
            )
        else:
            con.execute(
                "INSERT INTO brands (slug, name, tagline, intro, items_json, link, logo, accent, is_seed, "
                "name_en, hero_color, hero_image, story_title, story_body, materials_json, likes_base, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (b["slug"], b["name"], b.get("tagline", ""), b.get("intro", ""),
                 json.dumps(b.get("items") or [], ensure_ascii=False), b.get("link", ""), "", b.get("accent", ""), 1,
                 b.get("nameEn", ""), b.get("heroColor", b.get("accent", "")), b.get("heroImage", ""),
                 b.get("storyTitle", ""), b.get("storyBody", ""), mats_json, int(b.get("likesBase") or 0), stamp, stamp),
            )
    # 스키마 v10: 예시 아기방 집들이 4곳 (is_seed=1 · 제목으로 한 번만 넣는다)
    con.execute(
        "CREATE TABLE IF NOT EXISTS rooms (id INTEGER PRIMARY KEY AUTOINCREMENT, user_key TEXT NOT NULL DEFAULT '', "
        "author_name TEXT NOT NULL DEFAULT '', title TEXT NOT NULL, zone TEXT NOT NULL DEFAULT '전체방', "
        "baby_months INTEGER, area_text TEXT NOT NULL DEFAULT '', body TEXT NOT NULL DEFAULT '', "
        "image_url TEXT NOT NULL DEFAULT '', is_seed INTEGER NOT NULL DEFAULT 0, "
        "curious_count_base INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS room_tags (id INTEGER PRIMARY KEY AUTOINCREMENT, room_id INTEGER NOT NULL, "
        "label TEXT NOT NULL, brand_slug TEXT NOT NULL DEFAULT '', sample_id TEXT, relay_item_id TEXT, "
        "is_relayed INTEGER NOT NULL DEFAULT 0, pos_x REAL NOT NULL DEFAULT 50, pos_y REAL NOT NULL DEFAULT 50, "
        "curious_count INTEGER NOT NULL DEFAULT 0)"
    )
    con.execute(
        "CREATE TABLE IF NOT EXISTS room_tag_curious (tag_id INTEGER NOT NULL, liker_key TEXT NOT NULL, "
        "created_at TEXT NOT NULL, PRIMARY KEY (tag_id, liker_key))"
    )
    con.execute("CREATE INDEX IF NOT EXISTS idx_rooms_created ON rooms(created_at)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_room_tags_room ON room_tags(room_id)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_room_tags_brand ON room_tags(brand_slug)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_room_curious_tag ON room_tag_curious(tag_id)")
    for rm in SEED_ROOMS:
        old_room = con.execute("SELECT id FROM rooms WHERE is_seed=1 AND title=?", (rm["title"],)).fetchone()
        if old_room:
            continue
        rcur = con.execute(
            "INSERT INTO rooms (user_key, author_name, title, zone, baby_months, area_text, body, image_url, "
            "is_seed, curious_count_base, created_at) VALUES (?,?,?,?,?,?,?,?,1,?,?)",
            ("seed", rm.get("authorName", ""), rm["title"], rm["zone"], rm.get("babyMonths"), rm.get("areaText", ""),
             rm.get("body", ""), _room_cover_svg(rm.get("coverZone") or rm["zone"]),
             int(rm.get("curiousBase") or 0), rm.get("createdAt") or stamp),
        )
        rid = rcur.lastrowid
        for t in rm.get("tags") or []:
            con.execute(
                "INSERT INTO room_tags (room_id, label, brand_slug, sample_id, relay_item_id, is_relayed, pos_x, pos_y, curious_count) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (rid, t["label"], t.get("brandSlug") or "", t.get("sampleId"), t.get("relayItemId"),
                 1 if t.get("isRelayed") else 0, float(t.get("posX", 50)), float(t.get("posY", 50)),
                 int(t.get("curiousCount") or 0)),
            )
    # 스키마 v6: 10초 등록(사진 AI 인식·원터치 칩) + 다음 사이즈 자동 알림
    for col, ddl in (
        ("brand_name", "TEXT NOT NULL DEFAULT ''"),
        ("item_status_type", "TEXT"),
        ("condition_grade", "TEXT"),
        ("box_tag_status", "TEXT"),
        ("usage_count_band", "TEXT"),
        ("laundry_status", "TEXT"),
        ("care_label_photo", "TEXT"),
        ("ai_recognized", "INTEGER NOT NULL DEFAULT 0"),
    ):
        _ensure_column(con, "user_items", col, ddl)
    _ensure_column(con, "notifications", "ref_item_id", "TEXT")
    con.execute("CREATE INDEX IF NOT EXISTS idx_notifs_ref ON notifications(ref_item_id)")
    # 예전 가입자(필수 동의를 이미 거친 사람)는 보호자 동의도 거친 것으로 본다
    con.execute(
        "UPDATE profiles SET guardian_consent=1, guardian_at=COALESCE(guardian_at, privacy_at, created_at) "
        "WHERE privacy_consent=1 AND guardian_consent=0"
    )
    con.execute("INSERT OR REPLACE INTO schema_meta (key, value) VALUES ('version', ?)", (str(SCHEMA_VERSION),))


def init_db():
    """앱 부팅 시 스키마 준비.

    gunicorn 워커가 2개 이상이면 모든 워커가 import 직후 이 함수를 동시에 실행한다.
    Render 무료 인스턴스는 부팅할 때마다 디스크가 새것이라 매번 스키마를 처음부터 만든다.
    쓰기 잠금(BEGIN IMMEDIATE)으로 순서를 세우지 않으면 한 워커가 방금 추가한 컬럼을
    다른 워커가 또 추가하려다 'duplicate column name' 으로 죽어 서버가 아예 뜨지 않는다.
    """
    os.makedirs(DATA_DIR, exist_ok=True)
    con = sqlite3.connect(DB_PATH, timeout=30, isolation_level=None)
    con.row_factory = sqlite3.Row
    try:
        con.execute("PRAGMA busy_timeout=30000")
        con.execute("PRAGMA journal_mode=WAL")
        for attempt in range(6):
            try:
                con.executescript(SCHEMA)
                con.execute("BEGIN IMMEDIATE")
                try:
                    _migrate(con)
                except BaseException:
                    if con.in_transaction:
                        con.execute("ROLLBACK")
                    raise
                con.execute("COMMIT")
                return
            except sqlite3.OperationalError as exc:
                if con.in_transaction:
                    con.execute("ROLLBACK")
                msg = str(exc).lower()
                if ("locked" not in msg and "busy" not in msg) or attempt == 5:
                    raise
                time.sleep(1 + attempt)
    finally:
        con.close()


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
def notify(con, user_key, kind, title, body="", ref_item_id=None):
    con.execute(
        "INSERT INTO notifications (user_key, kind, title, body, ref_item_id, created_at) VALUES (?,?,?,?,?,?)",
        (user_key, kind, title, body, ref_item_id, now_str()),
    )
    # 이메일 발송 자리: 이메일 주소는 수집하지 않으므로(개인정보 3항목 원칙) 지금은 로그만 찍는다.
    # 배포 후 알림 채널(예: 카카오 알림톡·자체 푸시·별도 동의 받은 이메일)이 정해지면
    # 이 함수에서 email_outbox 를 읽어 실제 발송하는 워커로 바꾸면 된다.
    con.execute(
        "INSERT INTO email_outbox (user_key, subject, body, created_at) VALUES (?,?,?,?)",
        (user_key, title, body, now_str()),
    )
    app.logger.info("[notify→email-stub] user=%s kind=%s title=%s", user_key[:10], kind, title)


# ── 포인트 · 본인 인증 · 응모 (스키마 v7) ─────────────────────────────────
def points_balance(con, key):
    return int(con.execute("SELECT COALESCE(SUM(delta),0) FROM points_ledger WHERE user_key=?", (key,)).fetchone()[0])


def award_points(con, user_key, reason, ref_item_id=None, note="", delta=None):
    """포인트 적립(한 번만). 같은 (사용자·이유·기준)으로 이미 적립됐으면 0을 돌려준다."""
    if ref_item_id is not None:
        old = con.execute(
            "SELECT 1 FROM points_ledger WHERE user_key=? AND reason=? AND ref_item_id=?",
            (user_key, reason, ref_item_id),
        ).fetchone()
        if old:
            return 0
    amt = int(delta) if delta is not None else int(POINT_AWARDS.get(reason, 0))
    if not amt:
        return 0
    label = POINT_REASON_LABELS.get(reason, reason)
    con.execute(
        "INSERT INTO points_ledger (user_key, delta, reason, note, ref_item_id, created_at) VALUES (?,?,?,?,?,?)",
        (user_key, amt, reason, note or label, ref_item_id, now_str()),
    )
    return amt


def is_verified(con, key):
    row = con.execute("SELECT verified_at FROM profiles WHERE user_key=?", (key,)).fetchone()
    return bool(row and row["verified_at"])


def points_ledger_list(con, key, limit=30):
    out = []
    for r in con.execute(
        "SELECT id, delta, reason, note, ref_item_id, created_at FROM points_ledger WHERE user_key=? ORDER BY id DESC LIMIT ?",
        (key, limit),
    ):
        out.append({"id": r["id"], "delta": r["delta"], "reason": r["reason"],
                    "label": POINT_REASON_LABELS.get(r["reason"], r["reason"]),
                    "note": r["note"], "refItemId": r["ref_item_id"], "createdAt": r["created_at"]})
    return out


def my_applications(con, key):
    out = []
    for r in con.execute(
        "SELECT a.*, i.name, i.size, i.brand_name, p.baby_nick, p.guardian_nick, i.owner_key "
        "FROM item_applications a JOIN user_items i ON i.id=a.item_id "
        "LEFT JOIN profiles p ON p.user_key=i.owner_key "
        "WHERE a.applicant_key=? ORDER BY a.id DESC LIMIT 30", (key,)
    ):
        out.append({"id": r["id"], "itemId": r["item_id"], "points": r["points"], "status": r["status"],
                    "name": r["name"], "size": r["size"], "brand": r["brand_name"] or "",
                    "ownerBaby": r["baby_nick"] or "", "ownerGuardian": r["guardian_nick"] or "",
                    "createdAt": r["created_at"], "updatedAt": r["updated_at"]})
    return out


def incoming_applications_count(con, key):
    return int(con.execute(
        "SELECT COUNT(*) FROM item_applications a JOIN user_items i ON i.id=a.item_id "
        "WHERE i.owner_key=? AND a.status='applied'", (key,)).fetchone()[0])


def points_payload(con, key):
    return {
        "balance": points_balance(con, key),
        "verified": is_verified(con, key),
        "rules": POINTS_RULES,
        "ledger": points_ledger_list(con, key),
        "applications": my_applications(con, key),
        "incomingApplications": incoming_applications_count(con, key),
    }


def photo_sha(photo):
    if not isinstance(photo, str) or not photo:
        return None
    return hashlib.sha256(photo.encode("utf-8")).hexdigest()


def photo_used_elsewhere(con, key, sha, item_id):
    """같은 사용자가 같은 사진을 다른 옷 인증에 다시 쓰는 것을 막는다(뮤즈2 지적)."""
    row = con.execute("SELECT ref_item_id FROM photo_fingerprints WHERE user_key=? AND sha256=?", (key, sha)).fetchone()
    return bool(row and row["ref_item_id"] != item_id)


# ── 후기 사진 브랜드 사용 동의 — 저장·계산 헬퍼 ────────────────────────────
def _json_or_none(raw):
    if not raw:
        return None
    try:
        val = json.loads(raw)
    except Exception:
        return None
    return val if isinstance(val, dict) else None


def photo_consent_state(rec):
    """cert_json 사전의 사진 동의 상태.
    브랜드 사용 가능 = 사진 있음 · 철회 아님 · (얼굴 가려짐[기본 허용] 또는 동의 체크).
    필드가 없는 예전 기록은 얼굴 노출·동의 없음으로 보아 기본 막힘."""
    rec = rec or {}
    has_photo = bool(rec.get("photo"))
    face_hidden = bool(rec.get("faceHidden"))
    consent = bool(rec.get("brandUseConsent"))
    consent_at = rec.get("consentAt")
    revoked_at = rec.get("revokedAt")
    if not has_photo:
        status = "none"
    elif revoked_at:
        status = "revoked"
    elif face_hidden:
        status = "face_hidden"
    elif consent:
        status = "consented"
    else:
        status = "blocked"
    usable = bool(has_photo and not revoked_at and (face_hidden or consent))
    return {
        "hasPhoto": has_photo, "faceHidden": face_hidden,
        "brandUseConsent": consent, "consentAt": consent_at, "revokedAt": revoked_at,
        "brandUsable": usable, "status": status,
        "statusLabel": PHOTO_CONSENT_STATUS_LABELS.get(status, ""),
    }


def apply_photo_consent(rec, face_hidden, consent, stamp):
    """cert_json 사전에 사진 동의를 반영한다(동의 체크 = 선택 · 얼굴 가려짐 = 기본 허용 · 철회 시각 기록).
    철회된 사진은 다시 동의를 체크해야 풀린다."""
    old_consent = bool(rec.get("brandUseConsent"))
    rec["faceHidden"] = bool(face_hidden)
    rec["brandUseConsent"] = bool(consent)
    if consent:
        if not rec.get("consentAt") or rec.get("revokedAt"):
            rec["consentAt"] = stamp
        rec["revokedAt"] = None
    elif face_hidden:
        rec["revokedAt"] = None
    elif old_consent and not rec.get("revokedAt"):
        rec["revokedAt"] = stamp
    return rec


def _mirror_consent_to_pass(pass_rec, cert):
    """넘김 후기(pass_json)에 사진 동의 상태를 비춰 둔다."""
    if pass_rec is None:
        return None
    for k in ("faceHidden", "brandUseConsent", "consentAt", "revokedAt"):
        pass_rec[k] = cert.get(k)
    return pass_rec


def photo_consent_list(con, key):
    """마이페이지 — 내가 받음 인증 사진을 남긴 옷의 브랜드 사용 동의 상태."""
    out = []
    rows = con.execute(
        "SELECT ui.id, ui.name, ui.kind_label, ir.cert_json FROM user_items ui "
        "JOIN item_records ir ON ir.user_key = ui.owner_key AND ir.item_id = ui.id "
        "WHERE ui.owner_key=? ORDER BY ui.created_at", (key,)).fetchall()
    for r in rows:
        cert = _json_or_none(r["cert_json"]) or {}
        st = photo_consent_state(cert)
        if not st["hasPhoto"]:
            continue
        item = {"itemId": r["id"], "name": r["name"], "kindLabel": r["kind_label"] or "",
                "photo": cert.get("photo")}
        item.update(st)
        out.append(item)
    return out


def photo_consent_counts(con, user_key=None):
    """관리자 요약·마이페이지 요약 — 사진 동의·철회 카운트."""
    counts = {"photoTotal": 0, "photoBrandUsable": 0, "photoFaceHidden": 0, "photoConsented": 0,
              "photoRevoked": 0, "photoBlocked": 0}
    sql = "SELECT cert_json FROM item_records WHERE cert_json IS NOT NULL"
    args = ()
    if user_key:
        sql += " AND user_key=?"
        args = (user_key,)
    for r in con.execute(sql, args):
        cert = _json_or_none(r["cert_json"]) or {}
        st = photo_consent_state(cert)
        if not st["hasPhoto"]:
            continue
        counts["photoTotal"] += 1
        if st["status"] == "face_hidden":
            counts["photoFaceHidden"] += 1
        elif st["status"] == "consented":
            counts["photoConsented"] += 1
        elif st["status"] == "revoked":
            counts["photoRevoked"] += 1
        else:
            counts["photoBlocked"] += 1
        if st["brandUsable"]:
            counts["photoBrandUsable"] += 1
    return counts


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
    rk = row.keys()
    if "brand_id" in rk and row["brand_id"]:
        item["brandId"] = row["brand_id"]
    if "brand_name" in rk and row["brand_name"]:
        item["brand"] = row["brand_name"]
    # 스키마 v6: 10초 등록(원터치 칩·케어라벨 사진·AI 인식 여부)
    if "item_status_type" in rk:
        item["itemStatusType"] = row["item_status_type"] or None
        item["conditionGrade"] = row["condition_grade"] or None
        item["boxTagStatus"] = row["box_tag_status"] or None
        item["usageCountBand"] = row["usage_count_band"] or None
        item["laundryStatus"] = row["laundry_status"] or None
        item["aiRecognized"] = bool(row["ai_recognized"])
        if row["care_label_photo"]:
            item["careLabelPhoto"] = row["care_label_photo"]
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
        "SELECT id, kind, title, body, ref_item_id, created_at, read_at FROM notifications WHERE user_key=? ORDER BY id DESC LIMIT 30",
        (key,),
    ).fetchall()
    out = []
    for r in rows:
        n = {"id": r["id"], "kind": r["kind"], "title": r["title"], "body": r["body"],
             "createdAt": r["created_at"], "read": bool(r["read_at"])}
        if r["ref_item_id"]:
            n["refItemId"] = r["ref_item_id"]
        out.append(n)
    return out


def empty_me():
    return {"ok": True, "auth": {"loggedIn": False}, "profile": None,
            "consents": {"privacy": False, "privacyAt": None, "guardian": False, "guardianAt": None, "brand": False, "brandAt": None},
            "items": {}, "samples": {}, "myItems": [], "notifications": [], "unread": 0, "matches": [],
            "points": {"balance": 0, "verified": False, "rules": POINTS_RULES, "ledger": [], "applications": [], "incomingApplications": 0},
            "photoConsents": [],
            "photoConsentSummary": {"photoTotal": 0, "photoBrandUsable": 0, "photoFaceHidden": 0, "photoConsented": 0,
                                    "photoRevoked": 0, "photoBlocked": 0}}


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
            "birthYm": row["birth_ym"],
            "birthDate": (row["birth_date"] if "birth_date" in row.keys() else None) or None,
            "sex": row["sex"],
            "verified": bool(row["verified_at"]), "verifiedAt": row["verified_at"],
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
        "points": points_payload(con, key),
        "photoConsents": photo_consent_list(con, key),
        "photoConsentSummary": photo_consent_counts(con, key),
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


@app.get("/story")
def story_page():
    """전용 브랜드 스토리 페이지 — 로그인 없이 누구나 열람(투자자·협찬사·신규 방문자 링크 공유)."""
    return send_from_directory(BASE_DIR, "story.html")


@app.get("/story/en")
def story_en_page():
    """전용 브랜드 스토리 영문 페이지 — 한국어 /story 와 같은 디자인·구성."""
    return send_from_directory(BASE_DIR, "story-en.html")


@app.get("/brands")
def brands_directory_page():
    """입점 브랜드 디렉터리 — 브랜드관 목록 뷰(로그인 없이 열람)."""
    return send_from_directory(BASE_DIR, "brand-page.html")


@app.get("/brands/<slug>")
def brand_showcase_page(slug):
    """입점 브랜드 전용 브랜드관 — 29CM 브랜드 페이지 스타일 4단 구조(히어로·캠페인·룩북·샘플/릴레이)."""
    with db() as con:
        brand = find_brand(con, slug)
    if not brand:
        return ("<!DOCTYPE html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                "<title>없는 브랜드 · 베베 릴레이</title></head>"
                "<body style=\"background:#FAF7EE;color:#1E2028;font-family:sans-serif;padding:40px 20px\">"
                "<h1 style=\"font-size:22px;margin:0 0 12px\">없는 브랜드예요</h1>"
                "<p><a href=\"/brands\" style=\"color:#3B57D9;font-weight:700\">브랜드 목록으로 →</a></p>"
                "</body></html>"), 404
    return send_from_directory(BASE_DIR, "brand-page.html")


@app.get("/rooms")
def rooms_page():
    """아기방 집들이 — 목록 뷰 (GET /rooms). 로그인 없이 누구나 열람."""
    return send_from_directory(BASE_DIR, "rooms.html")


@app.get("/rooms/<int:room_id>")
def room_detail_page(room_id):
    """아기방 집들이 — 상세 뷰 (GET /rooms/<id>). 없는 id·예시 꺼짐은 404."""
    with db() as con:
        row = con.execute("SELECT * FROM rooms WHERE id=?", (room_id,)).fetchone()
    if not row or (row["is_seed"] and not SEED_EXAMPLES):
        return ("<!DOCTYPE html><html lang=\"ko\"><head><meta charset=\"utf-8\">"
                "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">"
                "<title>없는 아기방 · 베베 릴레이</title></head>"
                "<body style=\"background:#FAF7EE;color:#1E2028;font-family:sans-serif;padding:40px 20px\">"
                "<h1 style=\"font-size:22px;margin:0 0 12px\">없는 아기방 집들이예요</h1>"
                "<p><a href=\"/rooms\" style=\"color:#3B57D9;font-weight:700\">아기방 집들이 목록으로 →</a></p>"
                "</body></html>"), 404
    return send_from_directory(BASE_DIR, "rooms.html")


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
        "aiVisionEnabled": bool(_vision_provider()[0]),
        "itemOptions": {
            "statusTypes": list(ITEM_STATUS_TYPES),
            "conditionGrades": list(CONDITION_GRADES),
            "boxTagStatuses": list(BOX_TAG_STATUSES),
            "usageCountBands": list(USAGE_COUNT_BANDS),
            "laundryStatuses": list(LAUNDRY_STATUSES),
        },
        "photoPresets": [dict(p) for p in PHOTO_PRESETS],
        "sizeAlertOptions": {
            "sizes": list(SIZE_ALERT_SIZES),
            "categories": list(SIZE_ALERT_CATEGORIES),
            "seasons": list(SIZE_ALERT_SEASONS),
        },
        "pointRules": dict(POINTS_RULES),
        "photoRules": dict(PHOTO_RULES),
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
    for r in con.execute("SELECT care_label_photo FROM user_items WHERE owner_key=? AND care_label_photo IS NOT NULL", (key,)):
        photos.append(r["care_label_photo"])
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
    con.execute("DELETE FROM size_alerts WHERE user_key=?", (key,))
    con.execute("DELETE FROM size_alert_matches WHERE user_key=? OR item_id IN (SELECT id FROM user_items WHERE owner_key=?)", (key, key))
    con.execute("DELETE FROM item_interests WHERE user_key=? OR item_id IN (SELECT id FROM user_items WHERE owner_key=?)", (key, key))
    con.execute("DELETE FROM item_applications WHERE applicant_key=? OR item_id IN (SELECT id FROM user_items WHERE owner_key=?)", (key, key))
    con.execute("DELETE FROM points_ledger WHERE user_key=?", (key,))
    con.execute("DELETE FROM photo_fingerprints WHERE user_key=?", (key,))
    con.execute("UPDATE notifications SET ref_item_id=NULL WHERE ref_item_id IN (SELECT id FROM user_items WHERE owner_key=?)", (key,))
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
    birth_date = str(body.get("birthDate", "") or "").strip() or None
    sex = str(body.get("sex", "")).strip()
    privacy = bool(body.get("privacyConsent"))
    guardian_ok = bool(body.get("guardianConsent"))
    brand = bool(body.get("brandConsent"))

    if not guardian or len(guardian) > 20:
        return err("보호자 닉네임을 1~20자로 적어 주세요.")
    if not baby or len(baby) > 20:
        return err("아이 태명·닉네임을 1~20자로 적어 주세요.")
    if birth_date:
        # 날짜 단위(생년월일 또는 출생 예정일). 오늘 이전이면 생년월일, 이후면 출생 예정일로 쓴다.
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", birth_date):
            return err("아이 생년월일(또는 출생 예정일)을 날짜로 골라 주세요.")
        try:
            bd = datetime.strptime(birth_date, "%Y-%m-%d")
        except ValueError:
            return err("아이 생년월일(또는 출생 예정일)을 날짜로 골라 주세요.")
        if bd.year < 2000 or bd.year > datetime.now(KST).year + 2:
            return err("아이 생년월일(또는 출생 예정일)을 날짜로 골라 주세요.")
        birth_ym = birth_date[:7]
    elif not re.fullmatch(r"\d{4}-(0[1-9]|1[0-2])", birth_ym):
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
                """UPDATE profiles SET guardian_nick=?, baby_nick=?, birth_ym=?, birth_date=?, sex=?,
                   privacy_consent=?, privacy_at=?, guardian_consent=?, guardian_at=?,
                   brand_consent=?, brand_at=?, updated_at=?
                   WHERE user_key=?""",
                (guardian, baby, birth_ym, birth_date, sex, 1, privacy_at, 1, guardian_at, 1 if brand else 0, brand_at, stamp, key),
            )
        else:
            con.execute(
                """INSERT INTO profiles (user_key, guardian_nick, baby_nick, birth_ym, birth_date, sex,
                   privacy_consent, privacy_at, guardian_consent, guardian_at, brand_consent, brand_at, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (key, guardian, baby, birth_ym, birth_date, sex, 1, stamp, 1, stamp, 1 if brand else 0, stamp if brand else None, stamp, stamp),
            )
            # 가입 보너스 100P — 인증 전에는 보이기만 하고 응모 버튼은 막힌다.
            award_points(con, key, "signup", ref_item_id="signup", note="가입 보너스")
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


def _save_upload(f, key):
    """업로드 사진 1장을 검사(형식·2MB)하고 본인 폴더에 저장한다. (url, bytes, ext) 반환."""
    data = f.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise ValueError("사진이 너무 커요. 2MB 이하로 다시 골라 주세요.")
    ext = _sniff_image(data)
    if not ext:
        raise ValueError("JPG·PNG·WebP 이미지만 올릴 수 있어요.")
    sub = user_dir(key)
    # ▼ 배포 시 교체 지점: 이 파일 저장을 오브젝트 스토리지(S3/R2/Firebase Storage) 업로드로 바꾸고
    #   아래 url 대신 스토리지 공개/서명 URL을 돌려주면 된다. 나머지 코드는 url만 받으므로 그대로 동작.
    dest_dir = os.path.join(UPLOAD_DIR, sub)
    os.makedirs(dest_dir, exist_ok=True)
    name = uuid.uuid4().hex + ext
    with open(os.path.join(dest_dir, name), "wb") as out:
        out.write(data)
    return "/media/%s/%s" % (sub, name), data, ext


def _media_path(url):
    return os.path.join(UPLOAD_DIR, os.path.normpath(url[len("/media/"):]))


def _own_media_url(key, url):
    """이미 본인 폴더에 올라간 사진 경로인지 확인하고 돌려준다(아니면 None)."""
    if not isinstance(url, str) or not url.startswith("/media/%s/" % user_dir(key)):
        return None
    fp = _media_path(url)
    try:
        if os.path.isfile(fp) and os.path.commonpath([UPLOAD_DIR, fp]) == UPLOAD_DIR:
            return url
    except Exception:
        pass
    return None


def _mime_of(data):
    ext = _sniff_image(data)
    return {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp"}.get(ext, "image/jpeg")


@app.post("/api/photos")
def api_photo_upload():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    f = request.files.get("photo")
    if not f:
        return err("사진 파일이 없어요.")
    try:
        url, _, _ = _save_upload(f, key)
    except ValueError as e:
        return err(str(e))
    return jsonify({"ok": True, "url": url})


# ── 사진·케어라벨 AI 인식 (10초 등록) ────────────────────────────────────────
def _norm_text(s):
    return re.sub(r"[\s_\-\(\)\[\]\.]+", "", str(s or "")).lower()


def _vision_provider():
    """환경변수에 있는 비전 모델 키를 고른다: OPENAI_API_KEY → ANTHROPIC_API_KEY → GEMINI_API_KEY."""
    for name, env in (("openai", "OPENAI_API_KEY"), ("anthropic", "ANTHROPIC_API_KEY"), ("gemini", "GEMINI_API_KEY")):
        k = os.environ.get(env, "").strip()
        if k:
            return name, k
    return None, ""


VISION_PROMPT = (
    "너는 아기 옷·용품 사진을 보고 브랜드·제품명·사이즈를 읽는 도우미야. "
    "첫 번째 사진은 제품 사진, 두 번째 사진은 케어라벨·사이즈 택 사진이야. "
    "보이는 글자만 정확히 읽고, 모르면 빈 문자열로 둬. "
    "반드시 JSON 하나만 답해: "
    '{"brand":"브랜드명 또는 빈칸","name":"제품명(예: 바디슈트, 우주복)","kind":"clothes|toy|supply",'
    '"size":"예: 75호 또는 80","recommendedAge":"예: 6~9개월 또는 빈칸","color":"대표 색"}'
)


def _parse_vision_json(text):
    if not isinstance(text, str):
        return {}
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```[a-zA-Z]*\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    i, j = t.find("{"), t.rfind("}")
    if i == -1 or j == -1 or j <= i:
        return {}
    try:
        obj = json.loads(t[i:j + 1])
    except Exception:
        return {}
    return obj if isinstance(obj, dict) else {}


def _vision_analyze(imgs):
    """imgs: [(mime, bytes)] — 키가 있을 때만 실제 비전 모델을 부른다. 실패하면 None(→ 규칙 기반으로 계속)."""
    provider, key = _vision_provider()
    if not provider or not imgs:
        return None
    try:
        if provider == "openai":
            content = [{"type": "text", "text": VISION_PROMPT}]
            for mime, data in imgs:
                content.append({"type": "image_url", "image_url": {
                    "url": "data:%s;base64,%s" % (mime, base64.b64encode(data).decode("ascii"))}})
            r = requests.post(
                "https://api.openai.com/v1/chat/completions",
                headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"},
                json={"model": os.environ.get("RELAY_VISION_MODEL_OPENAI", "gpt-4o-mini"),
                      "messages": [{"role": "user", "content": content}], "max_tokens": 300},
                timeout=25)
            r.raise_for_status()
            text = r.json()["choices"][0]["message"]["content"]
            return _parse_vision_json(text)
        if provider == "anthropic":
            content = [{"type": "text", "text": VISION_PROMPT}]
            for mime, data in imgs:
                content.append({"type": "image", "source": {
                    "type": "base64", "media_type": mime, "data": base64.b64encode(data).decode("ascii")}})
            r = requests.post(
                "https://api.anthropic.com/v1/messages",
                headers={"x-api-key": key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                json={"model": os.environ.get("RELAY_VISION_MODEL_ANTHROPIC", "claude-3-5-sonnet-latest"),
                      "max_tokens": 300, "messages": [{"role": "user", "content": content}]},
                timeout=25)
            r.raise_for_status()
            parts = r.json().get("content") or []
            text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
            return _parse_vision_json(text)
        if provider == "gemini":
            parts = [{"text": VISION_PROMPT}]
            for mime, data in imgs:
                parts.append({"inline_data": {"mime_type": mime,
                                              "data": base64.b64encode(data).decode("ascii")}})
            model = os.environ.get("RELAY_VISION_MODEL_GEMINI", "gemini-2.0-flash")
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/%s:generateContent" % model,
                params={"key": key}, json={"contents": [{"parts": parts}]}, timeout=25)
            r.raise_for_status()
            cand = (r.json().get("candidates") or [{}])[0]
            text = "".join(p.get("text", "") for p in ((cand.get("content") or {}).get("parts") or []))
            return _parse_vision_json(text)
    except Exception as exc:
        app.logger.warning("vision analyze failed (%s): %s", provider, exc)
    return None


def _clean_vision_result(d):
    if not isinstance(d, dict):
        return {}
    out = {
        "brand": re.sub(r"\s+", " ", str(d.get("brand") or "")).strip()[:30],
        "name": re.sub(r"\s+", " ", str(d.get("name") or "")).strip()[:40],
        "kind": str(d.get("kind") or "").strip(),
        "size": str(d.get("size") or "").strip()[:12],
        "recommendedAge": str(d.get("recommendedAge") or "").strip()[:12],
        "color": str(d.get("color") or "").strip()[:10],
    }
    if out["kind"] not in KINDS:
        out["kind"] = ""
    if not out["recommendedAge"] and out["size"]:
        out["recommendedAge"] = _size_age_label(out["size"])
    return {k: v for k, v in out.items() if v}


def _size_age_label(size_text):
    """사이즈(호) → 추천 월령. 예: 75호 → 6~9개월."""
    m = re.search(r"(\d{2,3})", str(size_text or ""))
    if not m:
        return ""
    n = int(m.group(1))
    if n < 40:
        return ""
    for hi, label in SIZE_AGE_BANDS:
        if n <= hi:
            return label
    return "24개월+"


def _match_brand_in_text(text, con):
    """파일 이름 등에서 브랜드 찾기 → (브랜드 이름, brands.slug 또는 '')."""
    raw = str(text or "")
    norm = _norm_text(raw)
    if not norm:
        return "", ""
    cands = []
    brands = list_brands(con)
    for b in brands:
        cands.append((b["name"], b["slug"], b["name"]))
    for name in KNOWN_BRANDS:
        cands.append((name, "", name))
    cands.sort(key=lambda c: len(_norm_text(c[0])), reverse=True)
    for name, slug, display in cands:
        n = _norm_text(name)
        if n and n in norm:
            return display, slug
    low = raw.lower()
    for b in brands:
        if b["slug"] and b["slug"].lower() in low:
            return b["name"], b["slug"]
    return "", ""


def _extract_size_from_text(text):
    t = str(text or "")
    m = re.search(r"(\d{2,3})\s*호", t)
    if m:
        return "%d호" % int(m.group(1))
    m = re.search(r"(\d{2,3})\s*(?:cm|센티|센치)", t, re.I)
    if m:
        return "%d호" % int(m.group(1))
    m = re.search(r"(?:^|[_\-\s\(])(FREE|XS|S|M|L|XL)(?:[_\-\s\)]|$)", t, re.I)
    if m:
        return m.group(1).upper()
    m = re.search(r"(?:^|[_\-\s])(\d{2,3})(?:[_\-\s]|$)", t)
    if m:
        n = int(m.group(1))
        if 45 <= n <= 130:
            return "%d호" % n
    return ""


def _extract_age_from_text(text):
    t = str(text or "")
    m = re.search(r"(\d{1,2})\s*[-~]\s*(\d{1,2})\s*(?:개월|months?)", t, re.I)
    if m:
        return "%s~%s개월" % (m.group(1), m.group(2))
    if "신생아" in t:
        return "0~3개월"
    m = re.search(r"(\d{1,2})\s*(?:개월|months?)", t, re.I)
    if m:
        n = int(m.group(1))
        if 0 <= n <= 36:
            return "%d개월" % n
    return ""


def _extract_item_name(text):
    t = str(text or "")
    for key, name, kind in ITEM_NAME_WORDS:
        if key in t:
            return name, kind
    return "", ""


def _image_color_hint(data):
    """업로드 이미지의 대표 색(규칙 기반). Pillow 가 없으면 None."""
    try:
        from PIL import Image
        im = Image.open(io.BytesIO(data)).convert("RGB")
        im.thumbnail((24, 24))
        px = list(im.getdata())
        if not px:
            return ""
        r = sum(p[0] for p in px) / len(px)
        g = sum(p[1] for p in px) / len(px)
        b = sum(p[2] for p in px) / len(px)
        mx, mn = max(r, g, b), min(r, g, b)
        if mx - mn < 18:
            if mx > 215:
                return "하양"
            if mx < 70:
                return "검정"
            return "회색"
        if r >= g and r >= b:
            if g > 150 and b < 150 and r - g < 45:
                return "주황"
            if b > 140 and g < 140:
                return "분홍"
            return "빨강"
        if g >= r and g >= b:
            if b > 140 and r > 120:
                return "민트"
            return "초록"
        if b >= r and b >= g:
            if r > 150:
                return "보라"
            return "파랑"
        return "베이지"
    except Exception:
        return ""


def _heuristic_analyze(con, photo_name, care_name, photo_bytes=None):
    """API 키가 없는 로컬/테스트 환경용: 파일 이름 + 업로드 이미지(대표 색)로 읽는다."""
    out = {"brand": "", "brand_slug": "", "name": "", "kind": "", "size": "",
           "recommendedAge": "", "color": "", "notes": []}
    pn, cn = str(photo_name or ""), str(care_name or "")
    b, slug = _match_brand_in_text(pn, con)
    if b:
        out["brand"], out["brand_slug"] = b, slug
        out["notes"].append("제품 사진 파일 이름에서 브랜드를 읽었어요.")
    else:
        b2, slug2 = _match_brand_in_text(cn, con)
        if b2:
            out["brand"], out["brand_slug"] = b2, slug2
            out["notes"].append("케어라벨 사진 파일 이름에서 브랜드를 읽었어요.")
    name, kind = _extract_item_name(pn)
    if name:
        out["name"], out["kind"] = name, kind
        out["notes"].append("제품 사진 파일 이름에서 제품 종류를 읽었어요.")
    else:
        name2, kind2 = _extract_item_name(cn)
        if name2:
            out["name"], out["kind"] = name2, kind2
            out["notes"].append("케어라벨 사진 파일 이름에서 제품 종류를 읽었어요.")
    size_c = _extract_size_from_text(cn)
    size_p = _extract_size_from_text(pn)
    if size_c:
        out["size"] = size_c
        out["notes"].append("케어라벨 사진에서 사이즈를 읽었어요.")
    elif size_p:
        out["size"] = size_p
        out["notes"].append("제품 사진 파일 이름에서 사이즈를 읽었어요.")
    age = _extract_age_from_text(pn + " " + cn)
    if not age and out["size"]:
        age = _size_age_label(out["size"])
    out["recommendedAge"] = age
    if photo_bytes:
        c = _image_color_hint(photo_bytes)
        if c:
            out["color"] = c
            out["notes"].append("사진의 대표 색은 ‘%s’예요." % c)
    return out


def _preset_photo(p):
    """샘플 사진 프리셋용 일러스트(data URI) — 외부 리소스 없이 화면을 보여 준다."""
    accent = p.get("accent", "#B4522A")
    svg = (
        "<svg xmlns='http://www.w3.org/2000/svg' width='360' height='300' viewBox='0 0 360 300'>"
        "<rect width='360' height='300' fill='#F4ECE1'/>"
        "<rect x='18' y='18' width='324' height='264' rx='28' fill='%s' opacity='.16'/>"
        "<path d='M142 84 L162 66 Q180 78 198 66 L218 84 L246 112 L226 136 L214 124 L214 214 Q180 228 146 214 L146 124 L134 136 L114 112 Z' fill='%s' opacity='.86'/>"
        "<path d='M162 66 Q180 86 198 66' fill='none' stroke='#ffffff' stroke-width='4' opacity='.7'/>"
        "<circle cx='158' cy='150' r='4' fill='#ffffff' opacity='.8'/><circle cx='202' cy='150' r='4' fill='#ffffff' opacity='.8'/>"
        "<rect x='24' y='234' width='196' height='34' rx='17' fill='#ffffff' opacity='.9'/>"
        "<text x='38' y='257' font-family='sans-serif' font-size='15' font-weight='700' fill='#2B241E'>%s · %s</text>"
        "<text x='300' y='56' text-anchor='end' font-family='sans-serif' font-size='15' font-weight='800' fill='%s'>%s</text>"
        "</svg>"
    ) % (accent, accent, p["brand"][:10], p["name"][:12], accent, p["size"])
    return "data:image/svg+xml;charset=utf-8," + quote(svg)


@app.get("/api/items/analyze-presets")
def api_analyze_presets():
    return jsonify({"ok": True, "presets": [dict(p) for p in PHOTO_PRESETS],
                    "aiVisionEnabled": bool(_vision_provider()[0])})


@app.post("/api/items/analyze-photo")
def api_item_analyze_photo():
    """제품 사진(+케어라벨 사진)을 저장·분석해 브랜드·제품명·종류·사이즈·추천 월령을 돌려준다.
    - 환경변수에 OPENAI_API_KEY / ANTHROPIC_API_KEY / GEMINI_API_KEY 가 있으면 비전 모델을 부른다.
    - 키가 없으면 파일 이름 + 이미지 대표 색으로 읽고, 샘플 프리셋({preset})도 제공한다.
    """
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    is_json = request.is_json
    body = (request.get_json(silent=True) or {}) if is_json else {}
    preset_id = str((body.get("preset") if is_json else request.form.get("preset")) or "").strip()
    preset = PHOTO_PRESET_BY_ID.get(preset_id) if preset_id else None
    if preset_id and not preset:
        return err("없는 샘플 사진이에요.")
    photo_file = request.files.get("photo")
    care_file = request.files.get("carePhoto")
    photo_in = str((body.get("photoUrl") if is_json else request.form.get("photoUrl")) or "").strip()
    care_in = str((body.get("carePhotoUrl") if is_json else request.form.get("carePhotoUrl")) or "").strip()
    photo_url = care_url = None
    photo_bytes = care_bytes = None
    photo_name = care_name = ""
    try:
        if photo_file and (photo_file.filename or ""):
            photo_name = os.path.basename(photo_file.filename or "")
            photo_url, photo_bytes, _ = _save_upload(photo_file, key)
        elif photo_in:
            photo_url = _own_media_url(key, photo_in)
            if not photo_url:
                return err("사진을 다시 올려 주세요.")
            with open(_media_path(photo_url), "rb") as fh:
                photo_bytes = fh.read(MAX_UPLOAD_BYTES + 1)
        if care_file and (care_file.filename or ""):
            care_name = os.path.basename(care_file.filename or "")
            care_url, care_bytes, _ = _save_upload(care_file, key)
        elif care_in:
            care_url = _own_media_url(key, care_in)
            if not care_url:
                return err("케어라벨 사진을 다시 올려 주세요.")
            with open(_media_path(care_url), "rb") as fh:
                care_bytes = fh.read(MAX_UPLOAD_BYTES + 1)
    except ValueError as e:
        return err(str(e))
    if not preset and not photo_url and not care_url:
        return err("사진을 먼저 골라 주세요.")

    imgs = []
    if photo_bytes:
        imgs.append((_mime_of(photo_bytes), photo_bytes))
    if care_bytes:
        imgs.append((_mime_of(care_bytes), care_bytes))
    vision = _clean_vision_result(_vision_analyze(imgs)) if imgs else {}
    with db() as con:
        heur = _heuristic_analyze(con, photo_name, care_name, photo_bytes)
        brands = list_brands(con)

    if preset:
        brand, name, kind = preset["brand"], preset["name"], preset["kind"]
        size, age = preset["size"], preset.get("recommendedAge", "")
        brand_slug = preset.get("brandSlug", "")
        if brand_slug and not any(b["slug"] == brand_slug for b in brands):
            brand_slug = ""
        if not photo_url:
            photo_url = _preset_photo(preset)
        source, confidence, ai_recognized = "preset", "high", True
        notes = ["샘플 사진으로 체험했어요."]
        message = ("샘플 사진에서 ‘%s’을 채웠어요. 아래에서 사이즈를 포함해 직접 고칠 수 있어요."
                   % " ".join(x for x in (brand, name, size) if x))
    else:
        brand = vision.get("brand") or heur.get("brand") or ""
        name = vision.get("name") or heur.get("name") or ""
        kind = vision.get("kind") or heur.get("kind") or ""
        size = vision.get("size") or heur.get("size") or ""
        age = vision.get("recommendedAge") or heur.get("recommendedAge") or ""
        brand_slug = heur.get("brand_slug") or ""
        if brand:
            for b in brands:
                if _norm_text(b["name"]) == _norm_text(brand):
                    brand_slug = b["slug"]
                    break
            if brand_slug and not any(b["slug"] == brand_slug for b in brands):
                brand_slug = ""
        color = vision.get("color") or heur.get("color") or ""
        notes = heur.get("notes") or []
        if vision:
            notes = ["AI 비전 모델이 사진에서 읽었어요."] + notes
        if vision:
            source = "vision"
        elif heur.get("brand") or heur.get("name") or heur.get("size"):
            source = "filename"
        elif color:
            source = "image"
        else:
            source = "none"
        found = [x for x in (brand, name, size) if x]
        if source in ("vision",):
            confidence = "high"
        elif len(found) >= 2:
            confidence = "high"
        elif found:
            confidence = "medium"
        else:
            confidence = "low"
        ai_recognized = bool(source in ("vision",) or brand or name or size)
        desc = " ".join(found)
        if source == "vision":
            message = "AI가 사진에서 ‘%s’을 읽었어요. 아래에서 사이즈를 포함해 직접 고칠 수 있어요." % desc
        elif source == "filename":
            message = "사진 파일 이름에서 ‘%s’을 읽었어요. 아래에서 직접 고칠 수 있어요." % desc
        elif source == "image":
            message = "사진을 저장했어요. 이름은 아직 읽지 못해 대표 색만 찾았어요. 아래 칸에 직접 적어 주세요."
        else:
            message = "사진을 저장했어요. 이름을 읽지 못했어요. 아래 칸에 직접 적어 주세요."

    out = {
        "ok": True, "aiRecognized": ai_recognized, "source": source, "confidence": confidence,
        "brand": brand, "name": name, "kind": kind, "kindLabel": KINDS.get(kind, ""),
        "size": size, "recommendedAge": age, "brandSlug": brand_slug,
        "color": (vision.get("color") or heur.get("color") or ""),
        "photoUrl": photo_url, "carePhotoUrl": care_url,
        "notes": notes, "message": message, "presetId": preset["id"] if preset else None,
    }
    return jsonify(out)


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
    brand_name = str(body.get("brand", "")).strip()[:30]
    condition_in = str(body.get("condition", "") or "").strip()
    condition_grade = str(body.get("conditionGrade", "") or "").strip()
    item_status_type = str(body.get("itemStatusType", "") or "").strip()
    box_tag_status = str(body.get("boxTagStatus", "") or "").strip()
    usage_count_band = str(body.get("usageCountBand", "") or "").strip()
    laundry_status = str(body.get("laundryStatus", "") or "").strip()
    ai_recognized = 1 if body.get("aiRecognized") else 0
    from_label = str(body.get("fromLabel", "")).strip()[:20]
    received_at = str(body.get("receivedAt", "")).strip() or today_str()
    note = str(body.get("note", "")).strip()[:80]
    photo = body.get("photo")
    care_label_photo = body.get("careLabelPhoto")
    brand_slug = str(body.get("brandSlug", "")).strip()[:40]

    if kind not in KINDS:
        return err("종류를 골라 주세요.")
    if not name or len(name) > 40:
        return err("이름을 1~40자로 적어 주세요.")
    if condition_grade and condition_grade not in CONDITION_GRADES:
        return err("상태 등급을 골라 주세요.")
    if item_status_type and item_status_type not in ITEM_STATUS_TYPES:
        return err("구분을 골라 주세요.")
    if box_tag_status and box_tag_status not in BOX_TAG_STATUSES:
        return err("박스·택 상태를 골라 주세요.")
    if usage_count_band and usage_count_band not in USAGE_COUNT_BANDS:
        return err("사용 횟수를 골라 주세요.")
    if laundry_status and laundry_status not in LAUNDRY_STATUSES:
        return err("세탁 상태를 골라 주세요.")
    if condition_in:
        if condition_in not in CONDITIONS:
            return err("상태를 골라 주세요.")
        condition = condition_in
    else:
        condition = GRADE_TO_CONDITION.get(condition_grade, "깨끗")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", received_at):
        return err("받은 날을 YYYY-MM-DD로 적어 주세요.")
    for field_val, label in ((photo, "사진"), (care_label_photo, "케어라벨 사진")):
        if field_val is not None and field_val != "":
            if not isinstance(field_val, str):
                return err("%s을 다시 골라 주세요." % label)
            if field_val.startswith("/media/"):
                if not field_val.startswith("/media/%s/" % user_dir(key)):
                    return err("%s을 다시 올려 주세요." % label)
            elif field_val.startswith("data:image/"):
                if len(field_val) > MAX_PHOTO_CHARS:
                    return err("%s이 너무 커요. 한 장만 다시 골라 주세요." % label)
            else:
                return err("%s을 다시 골라 주세요." % label)
    if photo == "":
        photo = None
    if care_label_photo == "":
        care_label_photo = None

    stamp = now_str()
    item_id = "u_" + uuid.uuid4().hex[:10]
    with db() as con:
        ensure_user(con, key)
        brand_id = None
        if brand_slug:
            b = find_brand(con, brand_slug)
            if not b:
                return err("없는 브랜드예요.")
            brand_id = b["id"]
            if not brand_name:
                brand_name = b["name"]
        con.execute(
            """INSERT INTO user_items (id, owner_key, kind, kind_label, name, size, condition,
               from_label, received_at, note, photo, brand_id, brand_name, item_status_type,
               condition_grade, box_tag_status, usage_count_band, laundry_status, care_label_photo,
               ai_recognized, created_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (item_id, key, kind, KINDS[kind], name, size, condition, from_label, received_at, note, photo,
             brand_id, brand_name, item_status_type or None, condition_grade or None, box_tag_status or None,
             usage_count_band or None, laundry_status or None, care_label_photo, ai_recognized, stamp, stamp),
        )
        # 다음 사이즈 자동 알림: 이 옷을 기다리던 다른 이용자에게 바로 알림을 만든다.
        match_size_alerts(con, item_id, {
            "kind": kind, "kindLabel": KINDS[kind], "name": name, "size": size, "brand": brand_name,
            "brandSlug": brand_slug, "note": note, "conditionGrade": condition_grade or None,
            "itemStatusType": item_status_type or None, "laundryStatus": laundry_status or None,
        }, key)
        notify(con, key, "item", "‘%s’을(를) 옷장에 등록했어요" % name,
               "받는 날 ‘받았습니다’ 인증을 남기면 기록이 시작돼요.")
        con.commit()
        out = me_payload(con, key)
        out["createdId"] = item_id
        return jsonify(out)


# ── 다음 사이즈 자동 알림 ("곧 80호 필요해요") ───────────────────────────────
def _size_key(v):
    m = re.search(r"(\d{2,3})", str(v or ""))
    return m.group(1) if m else _norm_text(v)


def _josa_ga(word):
    w = str(word or "").strip()
    if not w:
        return "가"
    ch = w[-1]
    if "가" <= ch <= "힣":
        return "이" if (ord(ch) - 0xAC00) % 28 else "가"
    return "가"


def _item_categories(kind, name, brand=""):
    text = "%s %s" % (name or "", brand or "")
    tags = set()
    for cat, words in SIZE_ALERT_CATEGORY_WORDS.items():
        if any(w in text for w in words):
            tags.add(cat)
    if kind == "toy":
        tags.add("장난감")
    if kind == "supply":
        tags.add("용품")
    if kind == "clothes" and not tags:
        tags.add("기타")
    return tags


def _item_season(name, note=""):
    text = "%s %s" % (name or "", note or "")
    for season in ("겨울", "여름", "봄/가을"):
        if any(w in text for w in SEASON_WORDS[season]):
            return season
    return "사계절"


def match_size_alerts(con, item_id, item, owner_key):
    """새로 등록된 옷·용품이 다른 이용자의 '다음 사이즈 알림' 조건과 맞으면 인앱 알림을 만든다."""
    size_key = _size_key(item.get("size", ""))
    if not size_key:
        return 0
    item_brand = str(item.get("brand", "") or "")
    if not item_brand and item.get("brandSlug"):
        b = find_brand(con, item.get("brandSlug"))
        if b:
            item_brand = b["name"]
    item_cats = _item_categories(item.get("kind", ""), item.get("name", ""), item_brand)
    item_season = _item_season(item.get("name", ""), item.get("note", ""))
    made = 0
    for a in con.execute("SELECT * FROM size_alerts WHERE user_key != ?", (owner_key,)).fetchall():
        try:
            sizes = json.loads(a["sizes_json"] or "[]")
            cats = json.loads(a["categories_json"] or "[]")
            seasons = json.loads(a["seasons_json"] or "[]")
        except Exception:
            continue
        if not any(_size_key(s) == size_key for s in sizes):
            continue
        if cats and "전체" not in cats and not (set(cats) & item_cats):
            continue
        if seasons and "사계절" not in seasons and item_season != "사계절" and item_season not in seasons:
            continue
        want_brand = _norm_text(a["brand"])
        if want_brand and want_brand not in _norm_text(item_brand):
            continue
        if con.execute("SELECT 1 FROM size_alert_matches WHERE alert_id=? AND item_id=?", (a["id"], item_id)).fetchone():
            continue
        con.execute("INSERT INTO size_alert_matches (alert_id, user_key, item_id, created_at) VALUES (?,?,?,?)",
                    (a["id"], a["user_key"], item_id, now_str()))
        cat_label = next((c for c in cats if c != "전체" and c in item_cats), "")
        what = ("%s %s" % (item.get("size", ""), cat_label or item.get("name", ""))).strip()
        bits = [x for x in (item_brand, item.get("name", ""), item.get("size", ""),
                            item.get("conditionGrade") or "", item.get("itemStatusType") or "") if x]
        body = ("%s — 눌러서 확인해 보세요." % " · ".join(bits)) if bits else "눌러서 확인해 보세요."
        notify(con, a["user_key"], "size_alert",
               "방금 딱 맞는 %s%s 올라왔어요!" % (what, _josa_ga(what)), body, ref_item_id=item_id)
        made += 1
    return made


def _size_alert_payload(con, key):
    alerts = []
    for r in con.execute("SELECT * FROM size_alerts WHERE user_key=? ORDER BY id DESC", (key,)):
        try:
            sizes = json.loads(r["sizes_json"] or "[]")
            cats = json.loads(r["categories_json"] or "[]")
            seasons = json.loads(r["seasons_json"] or "[]")
        except Exception:
            sizes, cats, seasons = [], [], []
        alerts.append({"id": r["id"], "sizes": sizes, "categories": cats, "seasons": seasons,
                       "brand": r["brand"] or "", "createdAt": r["created_at"]})
    matches = []
    for r in con.execute(
        "SELECT m.id, m.item_id, m.alert_id, m.created_at, ui.name, ui.size, ui.brand_name, "
        "ui.condition_grade, ui.item_status_type, ui.photo "
        "FROM size_alert_matches m JOIN user_items ui ON ui.id = m.item_id "
        "WHERE m.user_key=? ORDER BY m.id DESC LIMIT 20", (key,)):
        matches.append({
            "id": r["id"], "itemId": r["item_id"], "alertId": r["alert_id"], "createdAt": r["created_at"],
            "name": r["name"], "size": r["size"], "brand": r["brand_name"] or "",
            "conditionGrade": r["condition_grade"], "itemStatusType": r["item_status_type"],
            "photoUrl": ("/api/items/%s/photo" % r["item_id"]) if r["photo"] else None,
        })
    return {"ok": True, "alerts": alerts, "matches": matches,
            "options": {"sizes": list(SIZE_ALERT_SIZES), "categories": list(SIZE_ALERT_CATEGORIES),
                        "seasons": list(SIZE_ALERT_SEASONS)}}


@app.get("/api/size-alerts")
def api_size_alerts():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        return jsonify(_size_alert_payload(con, key))


@app.post("/api/size-alerts")
def api_size_alert_add():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}

    def _list(v):
        if isinstance(v, str):
            v = [x.strip() for x in v.split(",") if x.strip()]
        if not isinstance(v, list):
            return []
        out = []
        for x in v:
            s = str(x).strip()
            if s and s not in out:
                out.append(s)
        return out

    sizes = _list(body.get("sizes"))
    if not sizes:
        return err("희망 사이즈를 하나 이상 골라 주세요.")
    for s in sizes:
        if s not in SIZE_ALERT_SIZES:
            return err("희망 사이즈를 목록에서 골라 주세요.")
    cats = _list(body.get("categories")) or ["전체"]
    for c in cats:
        if c not in SIZE_ALERT_CATEGORIES:
            return err("희망 카테고리를 목록에서 골라 주세요.")
    seasons = _list(body.get("seasons"))
    for s in seasons:
        if s not in SIZE_ALERT_SEASONS:
            return err("희망 계절을 목록에서 골라 주세요.")
    brand = str(body.get("brand", "")).strip()[:30]
    stamp = now_str()
    with db() as con:
        ensure_user(con, key)
        cur = con.execute(
            "INSERT INTO size_alerts (user_key, sizes_json, categories_json, seasons_json, brand, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?)",
            (key, json.dumps(sizes, ensure_ascii=False), json.dumps(cats, ensure_ascii=False),
             json.dumps(seasons, ensure_ascii=False), brand, stamp, stamp))
        alert_id = cur.lastrowid
        con.commit()
        out = _size_alert_payload(con, key)
        out["createdId"] = alert_id
        return jsonify(out)


@app.delete("/api/size-alerts/<int:alert_id>")
def api_size_alert_delete(alert_id):
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        r = con.execute("DELETE FROM size_alerts WHERE id=? AND user_key=?", (alert_id, key))
        if not r.rowcount:
            return err("없는 사이즈 알림이에요.", 404)
        con.commit()
        return jsonify(_size_alert_payload(con, key))


@app.get("/api/notifications")
def api_notifications():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        notes = notif_list(con, key)
        return jsonify({"ok": True, "notifications": notes, "unread": sum(1 for n in notes if not n["read"])})


@app.post("/api/notifications/read")
def api_notifications_read():
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    with db() as con:
        if body.get("id") not in (None, ""):
            try:
                nid = int(body.get("id"))
            except (TypeError, ValueError):
                return err("알림 번호가 올바르지 않아요.")
            con.execute("UPDATE notifications SET read_at=? WHERE user_key=? AND id=? AND read_at IS NULL",
                        (now_str(), key, nid))
        else:
            con.execute("UPDATE notifications SET read_at=? WHERE user_key=? AND read_at IS NULL", (now_str(), key))
        con.commit()
        return jsonify(me_payload(con, key))


def _can_view_item(con, key, item_id):
    if is_admin_request():
        return True
    row = con.execute("SELECT owner_key FROM user_items WHERE id=?", (item_id,)).fetchone()
    if not row:
        return False
    if row["owner_key"] == key:
        return True
    return bool(con.execute("SELECT 1 FROM size_alert_matches WHERE user_key=? AND item_id=?", (key, item_id)).fetchone())


@app.get("/api/items/<item_id>/preview")
def api_item_preview(item_id):
    """사이즈 알림으로 매칭된 옷을 알림에서 바로 확인할 때 쓰는 미리보기(비밀번호·연락처 없음)."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        row = con.execute("SELECT * FROM user_items WHERE id=?", (item_id,)).fetchone()
        if not row:
            return err("없는 항목이에요.", 404)
        if not _can_view_item(con, key, item_id):
            return err("볼 수 없는 항목이에요.", 404)
        item = shape_user_item(row)
        brand = item.get("brand") or ""
        if not brand and row["brand_id"]:
            b = con.execute("SELECT name FROM brands WHERE id=?", (row["brand_id"],)).fetchone()
            if b:
                brand = b["name"]
        p = con.execute("SELECT guardian_nick, baby_nick FROM profiles WHERE user_key=?",
                        (row["owner_key"],)).fetchone()
        interested = bool(con.execute("SELECT 1 FROM item_interests WHERE item_id=? AND user_key=?",
                                      (item_id, key)).fetchone())
        interests = con.execute("SELECT COUNT(*) FROM item_interests WHERE item_id=?", (item_id,)).fetchone()[0]
        is_owner = row["owner_key"] == key
        my_app = con.execute(
            "SELECT id, points, status, created_at, updated_at FROM item_applications WHERE item_id=? AND applicant_key=?",
            (item_id, key),
        ).fetchone()
        apps = []
        if is_owner:
            for a in con.execute(
                "SELECT a.*, p.baby_nick, p.guardian_nick FROM item_applications a "
                "LEFT JOIN profiles p ON p.user_key=a.applicant_key WHERE a.item_id=? "
                "ORDER BY a.points DESC, a.id ASC", (item_id,),
            ):
                apps.append({"id": a["id"], "points": a["points"], "status": a["status"],
                             "applicantBaby": a["baby_nick"] or "", "applicantGuardian": a["guardian_nick"] or "",
                             "createdAt": a["created_at"], "updatedAt": a["updated_at"]})
        return jsonify({
            "ok": True, "id": item_id, "name": item["name"], "brand": brand, "size": item["size"],
            "kind": item["kind"], "kindLabel": item["kindLabel"],
            "conditionGrade": item.get("conditionGrade"), "itemStatusType": item.get("itemStatusType"),
            "boxTagStatus": item.get("boxTagStatus"), "usageCountBand": item.get("usageCountBand"),
            "laundryStatus": item.get("laundryStatus"), "aiRecognized": bool(item.get("aiRecognized")),
            "season": _item_season(item["name"], item.get("note", "")),
            "categories": sorted(_item_categories(item["kind"], item["name"], brand)),
            "photoUrl": ("/api/items/%s/photo" % item_id) if item.get("photo") else None,
            "carePhotoUrl": ("/api/items/%s/photo?which=care" % item_id) if item.get("careLabelPhoto") else None,
            "ownerGuardian": p["guardian_nick"] if p else "", "ownerBaby": p["baby_nick"] if p else "",
            "isMine": is_owner, "interested": interested, "interests": interests,
            "myPoints": points_balance(con, key), "verified": is_verified(con, key),
            "applyMin": APPLY_MIN_POINTS, "applyMax": APPLY_MAX_POINTS,
            "myApplication": ({"id": my_app["id"], "points": my_app["points"], "status": my_app["status"],
                               "createdAt": my_app["created_at"], "updatedAt": my_app["updated_at"]} if my_app else None),
            "applications": apps,
        })


@app.get("/api/items/<item_id>/photo")
def api_item_photo(item_id):
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    which = request.args.get("which", "photo")
    with db() as con:
        if not _can_view_item(con, key, item_id):
            return err("볼 수 없는 사진이에요.", 404)
        row = con.execute("SELECT photo, care_label_photo FROM user_items WHERE id=?", (item_id,)).fetchone()
    if not row:
        return err("없는 항목이에요.", 404)
    val = row["care_label_photo"] if which == "care" else row["photo"]
    if not val:
        return err("사진이 없어요.", 404)
    if val.startswith("/media/"):
        safe = os.path.normpath(val[len("/media/"):])
        if safe.startswith("..") or os.path.isabs(safe):
            abort(404)
        return send_from_directory(UPLOAD_DIR, safe, max_age=3600)
    if val.startswith("data:image/"):
        header, _, payload = val.partition(",")
        mime = header[5:].split(";")[0] or "image/png"
        if ";base64" in header:
            try:
                data = base64.b64decode(payload)
            except Exception:
                abort(404)
        else:
            data = unquote(payload).encode("utf-8")
        return Response(data, mimetype=mime)
    abort(404)


@app.post("/api/items/<item_id>/interest")
def api_item_interest(item_id):
    """사이즈 알림으로 본 옷에 '받고 싶어요' — 주인에게 알림만 보낸다(연락처 교환 없음)."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        row = con.execute("SELECT * FROM user_items WHERE id=?", (item_id,)).fetchone()
        if not row:
            return err("없는 항목이에요.", 404)
        if row["owner_key"] == key:
            return err("내가 올린 옷이에요.")
        if not _can_view_item(con, key, item_id):
            return err("볼 수 없는 항목이에요.", 404)
        if con.execute("SELECT 1 FROM item_interests WHERE item_id=? AND user_key=?", (item_id, key)).fetchone():
            return jsonify({"ok": True, "interested": True, "notified": False})
        con.execute("INSERT INTO item_interests (item_id, user_key, created_at) VALUES (?,?,?)",
                    (item_id, key, now_str()))
        p = con.execute("SELECT guardian_nick, baby_nick FROM profiles WHERE user_key=?", (key,)).fetchone()
        who = ("%s(%s)" % (p["baby_nick"], p["guardian_nick"])) if p else "이웃 엄마"
        item = shape_user_item(row)
        notify(con, row["owner_key"], "interest", "‘%s’에 관심을 보였어요" % item["name"],
               "%s · %s — 연락은 두 분이 직접 주고받아요." % (who, " ".join(x for x in (item.get("size", ""), item.get("brand", "")) if x)),
               ref_item_id=item_id)
        con.commit()
        return jsonify({"ok": True, "interested": True, "notified": True})


# ── 본인 인증 · 포인트 응모 (스키마 v7) ───────────────────────────────────
@app.post("/api/account/verify")
def api_account_verify():
    """본인 인증 — 첫 응모 전에 한 번 확인한다. 파일럿에서는 보호자 확인 체크로 대신한다."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    if not body.get("confirm"):
        return err("본인 확인에 체크해 주세요.")
    with db() as con:
        prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
        if not prof:
            return err("먼저 가입을 마쳐 주세요.")
        if not prof["verified_at"]:
            con.execute("UPDATE profiles SET verified_at=?, updated_at=? WHERE user_key=?", (now_str(), now_str(), key))
        con.commit()
        return jsonify(me_payload(con, key))


@app.post("/api/items/<item_id>/apply")
def api_item_apply(item_id):
    """포인트로 응모 — 낙찰 때만 차감한다(응모 시점에는 차감하지 않음). 첫 응모는 본인 인증 후."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    try:
        points = int(body.get("points"))
    except (TypeError, ValueError):
        return err("응모할 포인트를 골라 주세요.")
    if points < APPLY_MIN_POINTS or points > APPLY_MAX_POINTS:
        return err("응모 포인트는 %d~%d P로 골라 주세요." % (APPLY_MIN_POINTS, APPLY_MAX_POINTS))
    stamp = now_str()
    with db() as con:
        row = con.execute("SELECT * FROM user_items WHERE id=?", (item_id,)).fetchone()
        if not row:
            return err("없는 항목이에요.", 404)
        if row["owner_key"] == key:
            return err("내가 올린 옷에는 응모할 수 없어요.")
        if not _can_view_item(con, key, item_id):
            return err("볼 수 없는 항목이에요.", 404)
        if con.execute("SELECT 1 FROM item_applications WHERE item_id=? AND status='won'", (item_id,)).fetchone():
            return err("이미 낙찰된 옷이에요.")
        prof = con.execute("SELECT * FROM profiles WHERE user_key=?", (key,)).fetchone()
        if not prof:
            return err("먼저 가입을 마쳐 주세요.")
        if not prof["verified_at"]:
            return err("본인 인증 후에 응모할 수 있어요.", 403)
        bal = points_balance(con, key)
        if bal < points:
            return err("포인트가 부족해요. (내 포인트 %dP)" % bal)
        old = con.execute("SELECT * FROM item_applications WHERE item_id=? AND applicant_key=?", (item_id, key)).fetchone()
        if old and old["status"] == "won":
            return err("이미 낙찰된 응모예요.")
        if old:
            con.execute("UPDATE item_applications SET points=?, status='applied', updated_at=? WHERE id=?",
                        (points, stamp, old["id"]))
            app_id = old["id"]
        else:
            cur = con.execute(
                "INSERT INTO item_applications (item_id, applicant_key, points, status, created_at, updated_at) VALUES (?,?,?,?,?,?)",
                (item_id, key, points, "applied", stamp, stamp),
            )
            app_id = cur.lastrowid
        who = "%s(%s)" % (prof["baby_nick"], prof["guardian_nick"])
        notify(con, row["owner_key"], "apply", "‘%s’에 새 응모가 왔어요" % row["name"],
               "%s · %d P — 마음에 드는 응모를 낙찰하면 그때 포인트가 차감돼요." % (who, points), ref_item_id=item_id)
        con.commit()
        out = me_payload(con, key)
        out["application"] = {"id": app_id, "itemId": item_id, "points": points, "status": "applied"}
        return jsonify(out)


@app.post("/api/items/<item_id>/applications/<int:app_id>/accept")
def api_item_application_accept(item_id, app_id):
    """선배가 응모 하나를 낙찰 — 낙찰된 응모자의 포인트를 그때 차감한다."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    stamp = now_str()
    with db() as con:
        row = con.execute("SELECT * FROM user_items WHERE id=?", (item_id,)).fetchone()
        if not row:
            return err("없는 항목이에요.", 404)
        if row["owner_key"] != key:
            return err("내가 올린 옷의 응모만 낙찰할 수 있어요.", 403)
        app = con.execute("SELECT * FROM item_applications WHERE id=? AND item_id=?", (app_id, item_id)).fetchone()
        if not app:
            return err("없는 응모예요.", 404)
        if app["status"] == "won":
            return err("이미 낙찰된 응모예요.")
        if app["status"] != "applied":
            return err("취소된 응모는 낙찰할 수 없어요.")
        bal = points_balance(con, app["applicant_key"])
        if bal < app["points"]:
            return err("응모자의 포인트가 부족해요. (남은 포인트 %dP)" % bal)
        con.execute(
            "INSERT INTO points_ledger (user_key, delta, reason, note, ref_item_id, created_at) VALUES (?,?,?,?,?,?)",
            (app["applicant_key"], -app["points"], "apply_win", "‘%s’ 응모 낙찰 차감" % row["name"], item_id, stamp),
        )
        con.execute("UPDATE item_applications SET status='won', updated_at=? WHERE id=?", (stamp, app_id))
        con.execute("UPDATE item_applications SET status='lost', updated_at=? WHERE item_id=? AND id<>? AND status='applied'",
                    (stamp, item_id, app_id))
        notify(con, app["applicant_key"], "win", "‘%s’ 응모에 낙찰됐어요!" % row["name"],
               "%d P가 차감됐어요. 남은 포인트 %d P · 연락은 앱 알림으로 이어 가요." % (app["points"], bal - app["points"]),
               ref_item_id=item_id)
        con.commit()
        out = me_payload(con, key)
        out["won"] = {"applicationId": app_id, "points": app["points"]}
        return jsonify(out)


@app.post("/api/items/<item_id>/applications/<int:app_id>/cancel")
def api_item_application_cancel(item_id, app_id):
    """응모 취소 — 아직 낙찰되지 않은 응모만(응모 시점에 차감하지 않으므로 돌려줄 포인트는 없음)."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    with db() as con:
        app = con.execute("SELECT * FROM item_applications WHERE id=? AND item_id=?", (app_id, item_id)).fetchone()
        if not app:
            return err("없는 응모예요.", 404)
        if app["applicant_key"] != key:
            return err("내 응모만 취소할 수 있어요.", 403)
        if app["status"] != "applied":
            return err("이미 결과가 나온 응모는 취소할 수 없어요.")
        con.execute("UPDATE item_applications SET status='cancelled', updated_at=? WHERE id=?", (now_str(), app_id))
        con.commit()
        return jsonify(me_payload(con, key))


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
        sha = photo_sha(photo)
        if sha and photo_used_elsewhere(con, key, sha, item_id):
            return err("이미 다른 옷 인증에 쓴 사진이에요. 새 사진으로 인증해 주세요.")
        stamp = now_str()
        row = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        had_cert = bool(row and row["cert_json"])
        old_cert = _json_or_none(row["cert_json"]) if row else None
        cert = {"at": stamp, "photo": photo}
        if photo:
            # 후기 사진의 브랜드 사용 동의(검정 v7 규칙를 JSON 필드로) — 기본은 막힘.
            # 같은 사진을 다시 인증하면 기존 동의 이력(동의 시각·철회 시각)을 이어 간다.
            same_photo = bool(old_cert and old_cert.get("photo") == photo)
            if same_photo:
                cert["faceHidden"] = bool(old_cert.get("faceHidden"))
                cert["brandUseConsent"] = bool(old_cert.get("brandUseConsent"))
                cert["consentAt"] = old_cert.get("consentAt")
                cert["revokedAt"] = old_cert.get("revokedAt")
            if "faceHidden" in body or "brandUseConsent" in body or not same_photo:
                apply_photo_consent(cert, body.get("faceHidden", cert.get("faceHidden", False)),
                                    body.get("brandUseConsent", cert.get("brandUseConsent", False)), stamp)
        if row:
            con.execute("UPDATE item_records SET cert_json=?, updated_at=? WHERE user_key=? AND item_id=?",
                        (json.dumps(cert, ensure_ascii=False), stamp, key, item_id))
        else:
            con.execute("INSERT INTO item_records (user_key, item_id, cert_json, pass_json, updated_at) VALUES (?,?,?,?,?)",
                        (key, item_id, json.dumps(cert, ensure_ascii=False), None, stamp))
        # 받음 인증 +10P (실제 등록된 옷에만 · 처음 인증할 때 한 번) + 같은 사진 재사용 방지 기록
        db_item = con.execute("SELECT 1 FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone()
        if db_item:
            if not had_cert:
                award_points(con, key, "cert", ref_item_id=item_id, note="받음 인증")
            if sha:
                con.execute("INSERT OR IGNORE INTO photo_fingerprints (user_key, sha256, ref_item_id, created_at) VALUES (?,?,?,?)",
                            (key, sha, item_id, stamp))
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
        # 넘김 후기 시트에서 고른 사진 동의(얼굴 가려짐·선택 동의)는 그 옷의 받음 인증 사진에 반영한다.
        cert_obj = _json_or_none(cert_json)
        if cert_obj and cert_obj.get("photo") and ("faceHidden" in body or "brandUseConsent" in body):
            apply_photo_consent(cert_obj, body.get("faceHidden", cert_obj.get("faceHidden", False)),
                                body.get("brandUseConsent", cert_obj.get("brandUseConsent", False)), stamp)
            cert_json = json.dumps(cert_obj, ensure_ascii=False)
        photo_state = photo_consent_state(cert_obj or {})
        had_pass = bool(row and row["pass_json"])
        pass_obj = {"at": stamp, "months": months, "condition": condition, "comment": comment,
                    "faceHidden": photo_state["faceHidden"], "brandUseConsent": photo_state["brandUseConsent"],
                    "consentAt": photo_state["consentAt"], "revokedAt": photo_state["revokedAt"]}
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
        # 넘김 완료 +30P — 단일 항목 최대(공급 쪽). 받음 인증 뒤에만 넘길 수 있고, 처음 넘길 때 한 번.
        db_item = con.execute("SELECT 1 FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone()
        if db_item and not had_pass:
            award_points(con, key, "pass", ref_item_id=item_id, note="넘김 완료")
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
                # 넘겨받은 복사본에도 브랜드 연결을 그대로 이어 준다(브랜드 데이터 지표가 후배 집까지 이어지도록).
                orig = con.execute("SELECT brand_id FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone()
                copy_brand_id = orig["brand_id"] if orig else None
                con.execute(
                    """INSERT INTO user_items (id, owner_key, kind, kind_label, name, size, condition,
                       from_label, received_at, note, photo, giver_item_id, giver_key, brand_id, created_at, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (gid, m["to_key"], item.get("kind", "clothes"), item.get("kindLabel", KINDS.get(item.get("kind", "clothes"), "옷")),
                     item.get("name", ""), item.get("size", ""), condition,
                     (prof["guardian_nick"] if prof else "선배 엄마"), today_str(), comment, None, item_id, key, copy_brand_id, stamp, stamp),
                )
        con.commit()
        return jsonify(me_payload(con, key))


# ── 후기 사진 브랜드 사용 동의 — 설정·철회 (스키마 v7 유지 · JSON 필드) ─────
@app.post("/api/items/<item_id>/photo-consent")
def api_item_photo_consent(item_id):
    """내 옷의 받음 인증 사진(후기 사진) — 얼굴 가려짐 여부·브랜드 사용 동의를 바꿈다.
    동의는 선택(기본 막힘) · 얼굴 가려짐은 기본 허용 · 언제든 철회 가능."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    stamp = now_str()
    with db() as con:
        row = con.execute("SELECT * FROM user_items WHERE id=?", (item_id,)).fetchone()
        if not row or row["owner_key"] != key:
            return err("내가 등록한 옷만 사진 동의를 바꿀 수 있어요.", 404)
        rec = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        cert = _json_or_none(rec["cert_json"]) if rec else None
        if not cert or not cert.get("photo"):
            return err("받음 인증 사진이 있는 옷만 사진 동의를 바꿀 수 있어요.")
        apply_photo_consent(cert, body.get("faceHidden", cert.get("faceHidden", False)),
                            body.get("brandUseConsent", cert.get("brandUseConsent", False)), stamp)
        con.execute("UPDATE item_records SET cert_json=? WHERE user_key=? AND item_id=?",
                    (json.dumps(cert, ensure_ascii=False), key, item_id))
        ps = _mirror_consent_to_pass(_json_or_none(rec["pass_json"]), cert)
        if ps is not None:
            con.execute("UPDATE item_records SET pass_json=? WHERE user_key=? AND item_id=?",
                        (json.dumps(ps, ensure_ascii=False), key, item_id))
        con.commit()
        out = me_payload(con, key)
        out["photoConsent"] = next((x for x in out.get("photoConsents", []) if x["itemId"] == item_id), None)
        return jsonify(out)


@app.post("/api/items/<item_id>/photo-consent/revoke")
def api_item_photo_consent_revoke(item_id):
    """마이페이지 — 이 후기 사진의 브랜드 사용을 철회한다(이후 브랜드 사용이 멈춤)."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    stamp = now_str()
    with db() as con:
        row = con.execute("SELECT * FROM user_items WHERE id=?", (item_id,)).fetchone()
        if not row or row["owner_key"] != key:
            return err("내가 등록한 옷만 사진 동의를 철회할 수 있어요.", 404)
        rec = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        cert = _json_or_none(rec["cert_json"]) if rec else None
        if not cert or not cert.get("photo"):
            return err("받음 인증 사진이 있는 옷만 사진 동의를 철회할 수 있어요.")
        if not cert.get("revokedAt"):
            cert["revokedAt"] = stamp
        con.execute("UPDATE item_records SET cert_json=? WHERE user_key=? AND item_id=?",
                    (json.dumps(cert, ensure_ascii=False), key, item_id))
        ps = _mirror_consent_to_pass(_json_or_none(rec["pass_json"]), cert)
        if ps is not None:
            con.execute("UPDATE item_records SET pass_json=? WHERE user_key=? AND item_id=?",
                        (json.dumps(ps, ensure_ascii=False), key, item_id))
        con.commit()
        out = me_payload(con, key)
        out["photoConsent"] = next((x for x in out.get("photoConsents", []) if x["itemId"] == item_id), None)
        out["revoked"] = True
        return jsonify(out)


@app.post("/api/photo-consents/revoke")
def api_photo_consents_revoke_all():
    """마이페이지 ‘전체 철회’ — 내 후기 사진의 브랜드 사용을 모두 멈춘다."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    stamp = now_str()
    revoked = 0
    with db() as con:
        for rec in con.execute(
                "SELECT item_id, cert_json, pass_json FROM item_records WHERE user_key=? AND cert_json IS NOT NULL",
                (key,)).fetchall():
            cert = _json_or_none(rec["cert_json"]) or {}
            st = photo_consent_state(cert)
            if not st["hasPhoto"] or cert.get("revokedAt") or not st["brandUsable"]:
                continue
            cert["revokedAt"] = stamp
            con.execute("UPDATE item_records SET cert_json=? WHERE user_key=? AND item_id=?",
                        (json.dumps(cert, ensure_ascii=False), key, rec["item_id"]))
            ps = _mirror_consent_to_pass(_json_or_none(rec["pass_json"]), cert)
            if ps is not None:
                con.execute("UPDATE item_records SET pass_json=? WHERE user_key=? AND item_id=?",
                            (json.dumps(ps, ensure_ascii=False), key, rec["item_id"]))
            revoked += 1
        con.commit()
        out = me_payload(con, key)
        out["revokedCount"] = revoked
        return jsonify(out)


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
    rating_given = "rating" in body
    rating = None
    if rating_given and body.get("rating") not in (None, ""):
        try:
            rating = int(body.get("rating"))
        except (TypeError, ValueError):
            return err("별점은 1~5점으로 골라 주세요.")
        if rating < 1 or rating > 5:
            return err("별점은 1~5점으로 골라 주세요.")
    stamp = now_str()
    with db() as con:
        item = lookup_item(con, key, item_id)
        if not item:
            return err("없는 항목이에요.", 404)
        row = con.execute("SELECT * FROM item_records WHERE user_key=? AND item_id=?", (key, item_id)).fetchone()
        if not (row and row["cert_json"]):
            return err("받았습니다 인증을 먼저 남겨 주세요.")
        urow = con.execute("SELECT giver_item_id, giver_key, brand_id FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone()
        giver_item_id = urow["giver_item_id"] if urow else None
        giver_key = urow["giver_key"] if urow else None
        brand_id = urow["brand_id"] if urow else None
        if not brand_id and giver_item_id:
            g = con.execute("SELECT brand_id FROM user_items WHERE id=? AND owner_key=?", (giver_item_id, giver_key)).fetchone()
            brand_id = g["brand_id"] if g else None
        old = con.execute("SELECT id, rating FROM reviews WHERE item_id=?", (item_id,)).fetchone()
        if old:
            new_rating = rating if rating_given else old["rating"]
            con.execute("UPDATE reviews SET comment=?, condition=?, rating=?, brand_id=?, created_at=? WHERE item_id=?",
                        (comment, condition, new_rating, brand_id, stamp, item_id))
        else:
            con.execute(
                "INSERT INTO reviews (item_id, giver_item_id, giver_key, reviewer_key, comment, condition, rating, brand_id, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                (item_id, giver_item_id, giver_key, key, comment, condition, rating, brand_id, stamp),
            )
            # 후기 +10P — 받음 인증 뒤에만 쓸 수 있고(위 검사), 처음 쓸 때 한 번.
            if con.execute("SELECT 1 FROM user_items WHERE id=? AND owner_key=?", (item_id, key)).fetchone():
                award_points(con, key, "review", ref_item_id=item_id, note="후기")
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


# ── 브랜드관 ───────────────────────────────────────────────────────────────
# brands 테이블(실제 브랜드 + is_seed=1 예시 브랜드)과, 브랜드에 연결된
# 샘플(시드 samples·brand_campaigns) · 옷(user_items.brand_id) · 후기(reviews.brand_id)를
# 한곳에서 모아 목록·상세·데이터 지표를 만든다.
AGE_BUCKETS = [(0, 3, "0~3개월"), (3, 6, "3~6개월"), (6, 9, "6~9개월"),
               (9, 12, "9~12개월"), (12, 15, "12~15개월"), (15, 18, "15~18개월")]


def _age_months(birth_ym, day_str):
    """생년월(YYYY-MM)과 기준 날짜(YYYY-MM-DD…)의 개월 차이. 잘못된 값이면 None."""
    try:
        y, m = int(str(birth_ym)[:4]), int(str(birth_ym)[5:7])
        d = str(day_str or "")[:10]
        yy, mm = int(d[:4]), int(d[5:7])
        return (yy - y) * 12 + (mm - m)
    except Exception:
        return None


def _age_band(months):
    if months is None:
        return None
    if months < 0:
        return AGE_BUCKETS[0][2]
    for lo, hi, label in AGE_BUCKETS:
        if lo <= months < hi:
            return label
    return "18개월+"


def _json_list(raw):
    try:
        val = json.loads(raw or "[]")
    except Exception:
        return []
    return [str(x) for x in val] if isinstance(val, list) else []


def _brand_db_row(row):
    items = _json_list(row["items_json"])
    keys = set(row.keys())
    accent = row["accent"] or ""
    return {
        "id": row["id"], "slug": row["slug"], "name": row["name"],
        "nameEn": (row["name_en"] if "name_en" in keys else "") or "",
        "tagline": row["tagline"] or "", "intro": row["intro"] or "",
        "items": items, "link": row["link"] or "",
        "logo": row["logo"] or "", "accent": accent,
        # 스키마 v9 — 브랜드관 쇼케이스
        "heroColor": ((row["hero_color"] if "hero_color" in keys else "") or accent or ""),
        "heroImage": (row["hero_image"] if "hero_image" in keys else "") or "",
        "storyTitle": (row["story_title"] if "story_title" in keys else "") or "",
        "storyBody": (row["story_body"] if "story_body" in keys else "") or "",
        "materials": _json_list(row["materials_json"] if "materials_json" in keys else "[]"),
        "likesBase": int((row["likes_base"] if "likes_base" in keys else 0) or 0),
        "websiteUrl": row["link"] or "",
        "example": bool(row["is_seed"]), "source": "seed" if row["is_seed"] else "db",
    }


def _brand_likes_count(con, brand):
    """찜 수 = 기본(예시) 수 + brand_likes 에 쌓인 실제 토글 수."""
    got = con.execute("SELECT COUNT(*) FROM brand_likes WHERE brand_id=?", (brand["id"],)).fetchone()[0]
    return int(brand.get("likesBase") or 0) + int(got)


def liker_key(create=False):
    """찜 토글 주체 — 로그인 사용자(u:<user_key>) 또는 기기별 익명 토큰(a:<세션 토큰>).
    익명 토큰은 서명된 세션 쿠키에만 두고 DB·화면에 개인 정보를 남기지 않는다."""
    key = current_user_key()
    if key:
        return "u:" + key
    tok = session.get("liker")
    if not tok and create:
        tok = secrets.token_hex(8)
        session["liker"] = tok
    return ("a:" + tok) if tok else None


def brand_liked(con, brand):
    lk = liker_key(create=False)
    if not lk:
        return False
    return con.execute("SELECT 1 FROM brand_likes WHERE brand_id=? AND liker_key=?", (brand["id"], lk)).fetchone() is not None


SAMPLE_TRACK_LABELS = {"b-grade": "B급·촬영 샘플 나눔", "testbed": "신제품 테스트베드"}


def _dday(close_at, today=None):
    """마감일까지 남은 날(정수). 이미 지났으면 음수, 날짜가 없으면 None."""
    if not close_at:
        return None
    try:
        d = datetime.strptime(str(close_at)[:10], "%Y-%m-%d").date()
        t = datetime.strptime((today or today_str())[:10], "%Y-%m-%d").date()
        return (d - t).days
    except Exception:
        return None


def list_brands(con):
    """공개 목록 — 운영 브랜드(먼저) + 예시 브랜드(시드 켜졌을 때만)."""
    out = []
    for r in con.execute("SELECT * FROM brands ORDER BY is_seed ASC, id ASC").fetchall():
        if r["is_seed"] and not SEED_EXAMPLES:
            continue
        out.append(_brand_db_row(r))
    return out


def find_brand(con, slug):
    row = con.execute("SELECT * FROM brands WHERE slug=?", (slug,)).fetchone()
    if not row:
        return None
    if row["is_seed"] and not SEED_EXAMPLES:
        return None
    return _brand_db_row(row)


def _brand_campaigns(con, brand):
    """브랜드의 샘플 캠페인 — 예시 샘플(시드) + brand_campaigns(brand_id)."""
    today = today_str()
    out = []
    if brand.get("example") and SEED_EXAMPLES:
        for s in SEED["samples"]:
            if s.get("brandSlug") != brand["slug"]:
                continue
            close = s.get("closeAt") or ""
            out.append({
                "id": "seed:" + s["id"], "sampleId": s["id"], "title": s["name"],
                "band": s["band"], "targetCount": int(s.get("targetCount") or 0),
                "closeAt": close or None, "open": (not close) or close >= today,
                "grade": "any", "questions": [], "sent": 0,
                "typeLabel": s.get("typeLabel", ""), "example": True,
                "track": s.get("track") or "testbed",
                "trackLabel": SAMPLE_TRACK_LABELS.get(s.get("track") or "testbed", "트랙 2"),
                "note": s.get("note", ""), "type": s.get("type", ""),
            })
    for r in con.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM brand_campaign_targets t WHERE t.campaign_id=c.id) AS sent "
        "FROM brand_campaigns c WHERE c.brand_id=? ORDER BY c.id", (brand["id"],)
    ).fetchall():
        close = r["close_at"] or ""
        try:
            qs = json.loads(r["questions_json"] or "[]")
        except Exception:
            qs = []
        out.append({
            "id": r["id"], "sampleId": None, "title": r["title"], "band": r["band"],
            "targetCount": r["target_count"], "closeAt": close or None,
            "open": (not close) or close >= today, "grade": r["grade"], "questions": qs,
            "sent": r["sent"], "typeLabel": "", "example": False,
            # brand_campaigns 는 모두 트랙 2 · 기업 샘플/테스트 공간이다
            "track": "testbed", "trackLabel": SAMPLE_TRACK_LABELS["testbed"],
            "note": "", "type": "",
        })
    return out


def _brand_samples(con, brand):
    """브랜드관 '샘플 · 릴레이 제품 그리드'용 — 이 브랜드의 트랙 2 샘플 목록(마감 임박 순)."""
    today = today_str()
    out = []
    for c in _brand_campaigns(con, brand):
        dday = _dday(c.get("closeAt"), today)
        out.append({
            "id": c["id"], "sampleId": c.get("sampleId"), "title": c["title"],
            "band": c.get("band", ""), "track": c.get("track", "testbed"),
            "trackLabel": c.get("trackLabel", SAMPLE_TRACK_LABELS["testbed"]),
            "typeLabel": c.get("typeLabel", ""), "targetCount": c.get("targetCount", 0),
            "closeAt": c.get("closeAt"), "open": c.get("open", True), "dday": dday,
            "note": c.get("note", ""), "example": c.get("example", False),
        })
    out.sort(key=lambda s: (0 if s["open"] else 1, s.get("closeAt") or "9999-12-31"))
    return out


def _brand_relay_items(con, brand):
    """릴레이에서 만나는 이 브랜드 아이템 — 예시 시드 아이템 + 실제 등록 건수(집계만)."""
    items = []
    if SEED_EXAMPLES:
        for it in SEED["items"]:
            if it.get("brandSlug") == brand["slug"]:
                items.append({"name": it.get("name", ""), "kindLabel": it.get("kindLabel", ""),
                              "size": it.get("size", ""), "example": True})
    live = con.execute("SELECT COUNT(*) FROM user_items WHERE brand_id=?", (brand["id"],)).fetchone()[0]
    return {"relayItems": items, "relayItemCount": len(items) + int(live), "relayLiveCount": int(live)}


def _seed_photo_for(brand, i):
    bgs = ["#F4ECE1", "#E7F1E3", "#FBEADF", "#FBEFD8"]
    return _seed_photo(bgs[i % len(bgs)], brand.get("accent") or "#B4522A", "인증 사진 · 예시")


def _brand_records(con, brand):
    """브랜드에 연결된 기록을 하나의 모양으로 모은다.
    - 예시 브랜드: SEED['brands'][..]['records'] (시드 켜졌을 때)
    - 모든 브랜드: user_items.brand_id 로 연결된 실제 가정의 인증·넘김·후기
    """
    recs = []
    if brand.get("example") and SEED_EXAMPLES:
        seed_brand = BRAND_BY_SLUG.get(brand["slug"])
        for i, r in enumerate((seed_brand or {}).get("records") or []):
            recs.append({
                "key": "seed:%s:%d" % (brand["slug"], i),
                "guardian": r.get("guardian", ""), "baby": r.get("baby", ""),
                "sex": r.get("sex", ""), "birthYm": r.get("birthYm", ""),
                "receivedAt": r.get("certAt", ""), "certAt": r.get("certAt", ""),
                "hasCert": True, "hasPass": r.get("months") is not None,
                "months": r.get("months"), "condition": r.get("condition", ""),
                "rating": r.get("rating"), "comment": r.get("comment", ""),
                "createdAt": r.get("certAt", ""),
                "photo": _seed_photo_for(brand, i) if r.get("photo") else None,
                "photoStatus": "example" if r.get("photo") else "none",
                "photoBrandUsable": bool(r.get("photo")), "consentAt": None,
                "itemName": "",
                "conditionGrade": r.get("conditionGrade", ""), "itemStatusType": r.get("itemStatusType", ""),
                "boxTagStatus": r.get("boxTagStatus", ""), "usageCountBand": r.get("usageCountBand", ""),
                "laundryStatus": r.get("laundryStatus", ""), "brand": r.get("brand", ""),
                "example": True,
            })
    rows = con.execute(
        """SELECT ui.id AS item_id, ui.name AS item_name, ui.received_at, ir.cert_json, ir.pass_json,
                  rv.comment, rv.condition AS r_condition, rv.rating, rv.created_at AS review_at,
                  p.sex, p.birth_ym, p.guardian_nick, p.baby_nick,
                  ui.brand_name, ui.condition_grade, ui.item_status_type, ui.box_tag_status,
                  ui.usage_count_band, ui.laundry_status
           FROM user_items ui
           JOIN item_records ir ON ir.user_key = ui.owner_key AND ir.item_id = ui.id
           LEFT JOIN reviews rv ON rv.item_id = ui.id
           LEFT JOIN profiles p ON p.user_key = ui.owner_key
           WHERE ui.brand_id=? ORDER BY ui.created_at""", (brand["id"],)
    ).fetchall()
    for r in rows:
        try:
            cert = json.loads(r["cert_json"]) if r["cert_json"] else None
        except Exception:
            cert = None
        try:
            ps = json.loads(r["pass_json"]) if r["pass_json"] else None
        except Exception:
            ps = None
        if not cert and not ps:
            continue
        cert_at = (cert or {}).get("at") or r["received_at"] or ""
        # 후기 사진 브랜드 사용 동의 — 브랜드에 나가는 사진은 동의된 것(또는 얼굴 가려짐)만.
        pst = photo_consent_state(cert or {})
        photo = (cert or {}).get("photo") or None
        recs.append({
            "key": "db:" + r["item_id"],
            "guardian": r["guardian_nick"] or "", "baby": r["baby_nick"] or "",
            "sex": r["sex"] or "", "birthYm": r["birth_ym"] or "",
            "receivedAt": r["received_at"] or cert_at, "certAt": cert_at,
            "hasCert": bool(cert), "hasPass": bool(ps),
            "months": (ps or {}).get("months"), "condition": (ps or {}).get("condition") or "",
            "rating": r["rating"], "comment": r["comment"] or "",
            "createdAt": r["review_at"] or cert_at,
            "photo": photo, "photoStatus": pst["status"],
            "photoBrandUsable": bool(photo) and pst["brandUsable"], "consentAt": pst["consentAt"],
            "itemName": r["item_name"] or "", "example": False,
            "conditionGrade": r["condition_grade"] or "", "itemStatusType": r["item_status_type"] or "",
            "boxTagStatus": r["box_tag_status"] or "", "usageCountBand": r["usage_count_band"] or "",
            "laundryStatus": r["laundry_status"] or "", "brand": r["brand_name"] or "",
        })
    return recs


def _pct(n, d):
    return int(round(n * 100.0 / d)) if d else 0


def brand_stats(con, brand):
    """데이터 지표 — 브랜드에 연결된 기록에서 매번 집계한다(하드코딩 숫자 없음)."""
    recs = _brand_records(con, brand)
    total = len(recs)
    # 예시(가정치) 기록과 실제 기록을 구분해 내려준다 — 화면에서 '가정치' 표시에 쓴다.
    example_count = sum(1 for r in recs if r.get("example"))
    sex_n = {"남아": 0, "여아": 0}
    band_n = {label: 0 for _, _, label in AGE_BUCKETS}
    band_extra = 0
    months_list, ratings = [], []
    cond_n = {c: 0 for c in CONDITIONS}
    grade_n = {g: 0 for g in CONDITION_GRADES}
    status_n = {x: 0 for x in ITEM_STATUS_TYPES}
    box_n = {x: 0 for x in BOX_TAG_STATUSES}
    usage_n = {x: 0 for x in USAGE_COUNT_BANDS}
    laundry_n = {x: 0 for x in LAUNDRY_STATUSES}
    cert_count = pass_count = review_count = 0
    for r in recs:
        if r["hasCert"]:
            cert_count += 1
        if r["hasPass"]:
            pass_count += 1
        if r["sex"] in sex_n:
            sex_n[r["sex"]] += 1
        band = _age_band(_age_months(r["birthYm"], r["receivedAt"] or r["certAt"]))
        if band == "18개월+":
            band_extra += 1
        elif band in band_n:
            band_n[band] += 1
        if r["hasPass"] and isinstance(r["months"], (int, float)) and 0 <= r["months"] <= 36:
            months_list.append(float(r["months"]))
        if isinstance(r["rating"], (int, float)) and 1 <= r["rating"] <= 5:
            ratings.append(float(r["rating"]))
        if r["hasPass"] and r["condition"] in cond_n:
            cond_n[r["condition"]] += 1
        if r["comment"]:
            review_count += 1
        if r.get("conditionGrade") in grade_n:
            grade_n[r["conditionGrade"]] += 1
        if r.get("itemStatusType") in status_n:
            status_n[r["itemStatusType"]] += 1
        if r.get("boxTagStatus") in box_n:
            box_n[r["boxTagStatus"]] += 1
        if r.get("usageCountBand") in usage_n:
            usage_n[r["usageCountBand"]] += 1
        if r.get("laundryStatus") in laundry_n:
            laundry_n[r["laundryStatus"]] += 1

    gender_total = sex_n["남아"] + sex_n["여아"]
    bands = [{"label": label, "count": band_n[label], "pct": _pct(band_n[label], total)} for _, _, label in AGE_BUCKETS]
    if band_extra:
        bands.append({"label": "18개월+", "count": band_extra, "pct": _pct(band_extra, total)})
    cond_total = sum(cond_n.values())
    conditions = [{"label": c, "count": cond_n[c], "pct": _pct(cond_n[c], cond_total)} for c in CONDITIONS]
    grade_total = sum(grade_n.values())
    status_total = sum(status_n.values())
    box_total = sum(box_n.values())
    usage_total = sum(usage_n.values())
    laundry_total = sum(laundry_n.values())
    condition_grades = [{"label": c, "count": grade_n[c], "pct": _pct(grade_n[c], grade_total)} for c in CONDITION_GRADES]
    item_status_types = [{"label": c, "count": status_n[c], "pct": _pct(status_n[c], status_total)} for c in ITEM_STATUS_TYPES]
    box_tag_statuses = [{"label": c, "count": box_n[c], "pct": _pct(box_n[c], box_total)} for c in BOX_TAG_STATUSES]
    usage_bands = [{"label": c, "count": usage_n[c], "pct": _pct(usage_n[c], usage_total)} for c in USAGE_COUNT_BANDS]
    laundry_statuses = [{"label": c, "count": laundry_n[c], "pct": _pct(laundry_n[c], laundry_total)} for c in LAUNDRY_STATUSES]
    top_grade = max(condition_grades, key=lambda x: x["count"])["label"] if grade_total else None
    avg_months = round(sum(months_list) / len(months_list), 1) if months_list else None
    avg_rating = round(sum(ratings) / len(ratings), 1) if ratings else None
    top_band = None
    if any(b["count"] for b in bands):
        top_band = max(bands, key=lambda b: b["count"])["label"]
    top_cond = None
    if cond_total:
        top_cond = max(conditions, key=lambda c: c["count"])["label"]
        top_cond_pct = _pct(cond_n[top_cond], cond_total)
    else:
        top_cond_pct = 0

    if total == 0:
        summary = "아직 기록이 0건이에요. 이 브랜드 옷으로 인증이 쌓이면 여기에 지표가 보여요."
    else:
        parts = []
        if top_band:
            parts.append("이 브랜드 옷은 %s에 가장 많이 입었어요." % top_band)
        if avg_months is not None:
            parts.append("평균 %.1f개월 사용했어요." % avg_months)
        if top_cond:
            parts.append("%d%%가 ‘%s’ 상태로 다음 아기에게 갔어요." % (top_cond_pct, top_cond))
        if top_grade:
            grade_pct = _pct(grade_n[top_grade], grade_total)
            parts.append("상태 등급은 %d%%가 ‘%s’이에요." % (grade_pct, top_grade))
        summary = " ".join(parts) if parts else "아직 기록이 적어 요약할 수 없어요."

    return {
        "slug": brand["slug"], "totalRecords": total,
        # 셋톡 피드백(가정치 표기): 예시 브랜드 기록은 화면용 가정치 — 실제 데이터와 구분한다.
        "exampleRecords": example_count, "realRecords": total - example_count,
        "hasExampleData": example_count > 0,
        "certCount": cert_count, "passCount": pass_count, "reviewCount": review_count,
        "gender": {"male": sex_n["남아"], "female": sex_n["여아"], "total": gender_total,
                   "malePct": _pct(sex_n["남아"], gender_total), "femalePct": _pct(sex_n["여아"], gender_total)},
        "ageBands": bands,
        "avgMonths": avg_months, "monthsSample": len(months_list),
        "avgRating": avg_rating, "ratingSample": len(ratings), "ratingScale": 5,
        "conditions": conditions, "conditionSample": cond_total,
        # 스키마 v6: 10초 등록 원터치 칩 지표(입력된 기록 기준으로 집계)
        "conditionGrades": condition_grades, "conditionGradeSample": grade_total,
        "itemStatusTypes": item_status_types, "itemStatusSample": status_total,
        "boxTagStatuses": box_tag_statuses, "boxTagSample": box_total,
        "usageCountBands": usage_bands, "usageSample": usage_total,
        "laundryStatuses": laundry_statuses, "laundrySample": laundry_total,
        "topGrade": top_grade,
        "topBand": top_band, "topCondition": top_cond,
        "lowData": total < 3, "summary": summary,
    }


def brand_public(con, brand):
    """목록 카드·상세 머리말·브랜드관 페이지에 쓰는 공개 모양(개인 식별 정보 없음)."""
    camps = _brand_campaigns(con, brand)
    recs = _brand_records(con, brand)
    open_camps = [c for c in camps if c["open"]]
    close_dates = sorted([c["closeAt"] for c in open_camps if c.get("closeAt")])
    next_close = close_dates[0] if close_dates else None
    out = {
        "id": brand["id"], "slug": brand["slug"], "name": brand["name"],
        "nameEn": brand.get("nameEn", ""),
        "tagline": brand["tagline"], "intro": brand["intro"], "items": brand["items"],
        "link": brand["link"], "logo": brand["logo"], "accent": brand["accent"],
        "initial": (brand["name"] or "?")[:1], "example": brand["example"],
        "campaignCount": len(camps), "openCampaignCount": len(open_camps),
        "reviewCount": sum(1 for r in recs if r["comment"]), "recordCount": len(recs),
        # 스키마 v9 — 브랜드관 쇼케이스 (29CM 스타일 룩북)
        "heroColor": brand.get("heroColor") or brand.get("accent") or "",
        "heroImage": brand.get("heroImage") or "",
        "storyTitle": brand.get("storyTitle") or "",
        "storyBody": brand.get("storyBody") or "",
        "materials": brand.get("materials") or [],
        "websiteUrl": brand.get("websiteUrl") or brand.get("link") or "",
        "likesCount": _brand_likes_count(con, brand), "liked": brand_liked(con, brand),
        "sampleCount": len(camps), "openSampleCount": len(open_camps),
        "nextCloseAt": next_close, "nextCloseDday": _dday(next_close) if next_close else None,
    }
    return out


def brand_reviews(con, brand):
    """브랜드관 후기 — 사진은 브랜드 사용이 허용된 것(예시·얼굴 가려짐·동의·미철회)만 내보낸다.
    동의 없음·철회된 사진은 photo=null, photoStatus 로만 상태를 알린다."""
    recs = [r for r in _brand_records(con, brand) if r["comment"] or r["hasCert"]]
    out = []
    for r in recs:
        age = _age_months(r["birthYm"], r["receivedAt"] or r["certAt"])
        allowed = bool(r["photo"]) and (bool(r.get("example")) or bool(r.get("photoBrandUsable")))
        out.append({
            "author": r["guardian"], "baby": r["baby"], "sex": r["sex"],
            "ageBand": _age_band(age), "ageMonths": age,
            "months": r["months"], "condition": r["condition"], "rating": r["rating"],
            "comment": r["comment"], "createdAt": r["createdAt"],
            "itemName": r.get("itemName", ""),
            "photo": r["photo"] if allowed else None, "photoAllowed": allowed,
            "photoStatus": r.get("photoStatus") or "none", "example": r["example"],
            "brand": r.get("brand", ""), "conditionGrade": r.get("conditionGrade", ""),
            "itemStatusType": r.get("itemStatusType", ""), "boxTagStatus": r.get("boxTagStatus", ""),
            "usageCountBand": r.get("usageCountBand", ""), "laundryStatus": r.get("laundryStatus", ""),
        })
    out.sort(key=lambda x: x.get("createdAt") or "", reverse=True)
    return out


# ── 아기방 집들이 API (스키마 v10) ─────────────────────────────────────────
def _room_tag_rows(con, room_id, lk=None):
    """방의 + 제품 태그 — 브랜드 이름 매칭·궁금해요 누적 수·내가 눌렀는지 여부."""
    out = []
    for t in con.execute("SELECT * FROM room_tags WHERE room_id=? ORDER BY id", (room_id,)).fetchall():
        brand_name = ""
        if t["brand_slug"]:
            br = con.execute("SELECT name FROM brands WHERE slug=?", (t["brand_slug"],)).fetchone()
            brand_name = br["name"] if br else ""
        extra = con.execute("SELECT COUNT(*) FROM room_tag_curious WHERE tag_id=?", (t["id"],)).fetchone()[0]
        curioused = False
        if lk:
            curioused = con.execute("SELECT 1 FROM room_tag_curious WHERE tag_id=? AND liker_key=?",
                                    (t["id"], lk)).fetchone() is not None
        out.append({
            "id": t["id"], "roomId": t["room_id"], "label": t["label"],
            "brandSlug": t["brand_slug"] or "", "brandName": brand_name,
            "sampleId": t["sample_id"], "relayItemId": t["relay_item_id"],
            "isRelayed": bool(t["is_relayed"]), "posX": t["pos_x"], "posY": t["pos_y"],
            "curiousCount": int(t["curious_count"] or 0) + int(extra),
            "curioused": bool(curioused),
        })
    return out


def _room_public(con, row, lk=None):
    tags = _room_tag_rows(con, row["id"], lk)
    return {
        "id": row["id"], "authorName": row["author_name"], "title": row["title"], "zone": row["zone"],
        "babyMonths": row["baby_months"], "areaText": row["area_text"], "body": row["body"],
        "imageUrl": row["image_url"] or _room_cover_svg(row["zone"]),
        "isSeed": bool(row["is_seed"]), "createdAt": row["created_at"],
        "tags": tags, "tagCount": len(tags),
        "relayedCount": sum(1 for t in tags if t["isRelayed"]),
        "curiousTotal": int(row["curious_count_base"] or 0) + sum(t["curiousCount"] for t in tags),
    }


def _room_visible(row):
    return bool(row) and (not row["is_seed"] or SEED_EXAMPLES)


def list_rooms(con, zone="", brand=""):
    """아기방 집들이 목록 — 최신순, zone·brand(태그된 브랜드 slug) 필터."""
    lk = liker_key(create=False)
    out = []
    for r in con.execute("SELECT * FROM rooms ORDER BY created_at DESC, id DESC").fetchall():
        if not _room_visible(r):
            continue
        if zone and zone != "전체" and r["zone"] != zone:
            continue
        pub = _room_public(con, r, lk)
        if brand and not any((t["brandSlug"] or "").lower() == brand.lower() for t in pub["tags"]):
            continue
        out.append(pub)
    return out


def _num_or_none(v):
    if v in (None, ""):
        return None
    try:
        return int(round(float(v)))
    except Exception:
        return None


@app.get("/api/rooms")
def api_rooms():
    zone = str(request.args.get("zone", "")).strip()
    brand = str(request.args.get("brand", "")).strip()
    if zone and zone not in ROOM_ZONES and zone != "전체":
        return err("없는 공간이에요.")
    with db() as con:
        rooms = list_rooms(con, zone=zone, brand=brand)
    return jsonify({"ok": True, "rooms": rooms, "count": len(rooms), "zones": list(ROOM_ZONES),
                    "covers": {z: _room_cover_svg(z) for z in ROOM_ZONES}})


@app.get("/api/rooms/<int:room_id>")
def api_room_detail(room_id):
    with db() as con:
        row = con.execute("SELECT * FROM rooms WHERE id=?", (room_id,)).fetchone()
        if not _room_visible(row):
            return err("없는 아기방 집들이예요.", 404)
        room = _room_public(con, row, liker_key(create=False))
    return jsonify({"ok": True, "room": room})


@app.post("/api/rooms")
def api_room_create():
    """아기방 집들이 등록 — 로그인 필수. 첫 집들이 1회만 +20P."""
    key = current_user_key()
    if not key:
        return err("로그인이 필요해요.", 401)
    body = request.get_json(silent=True) or {}
    title = str(body.get("title", "")).strip()[:60]
    zone = str(body.get("zone", "")).strip()
    if not title:
        return err("아기방 제목을 적어 주세요.")
    if zone not in ROOM_ZONES:
        return err("공간을 골라 주세요: " + " / ".join(ROOM_ZONES))
    area_text = str(body.get("areaText", "") or "").strip()[:30]
    text_body = str(body.get("body", "") or "").strip()[:500]
    baby_months = _num_or_none(body.get("babyMonths"))
    if baby_months is not None and (baby_months < 0 or baby_months > 60):
        return err("개월 수는 0~60 사이로 적어 주세요.")
    raw_tags = body.get("tags") or []
    if not isinstance(raw_tags, list):
        return err("태그 목록이 올바르지 않아요.")
    if len(raw_tags) > ROOM_MAX_TAGS:
        return err("태그는 최대 %d개까지 붙일 수 있어요." % ROOM_MAX_TAGS)
    with db() as con:
        tags = []
        for t in raw_tags:
            if not isinstance(t, dict):
                continue
            label = str(t.get("label", "")).strip()[:40]
            if not label:
                continue
            slug = str(t.get("brandSlug", "") or "").strip().lower()[:30]
            if slug and not con.execute("SELECT 1 FROM brands WHERE slug=?", (slug,)).fetchone():
                return err("없는 브랜드예요: " + slug)
            try:
                px = max(0.0, min(100.0, float(t.get("posX", 50))))
                py = max(0.0, min(100.0, float(t.get("posY", 50))))
            except Exception:
                px, py = 50.0, 50.0
            tags.append({"label": label, "brandSlug": slug, "sampleId": str(t.get("sampleId") or "") or None,
                         "relayItemId": str(t.get("relayItemId") or "") or None,
                         "isRelayed": 1 if t.get("isRelayed") else 0,
                         "posX": round(px, 1), "posY": round(py, 1)})
        image = str(body.get("imageUrl", "") or "").strip()
        if not image:
            cover = str(body.get("coverZone") or zone).strip()
            if cover not in ROOM_ZONES:
                cover = zone
            image = _room_cover_svg(cover)
        elif image.startswith("data:image/"):
            if len(image) > 200000:
                return err("사진이 너무 커요. 2MB 이하로 다시 골라 주세요.")
        elif image.startswith("https://"):
            if len(image) > 500:
                return err("사진 주소가 너무 길어요.")
        elif image.startswith("/media/"):
            if not _own_media_url(key, image):
                return err("본인이 올린 사진만 쓸 수 있어요.")
        else:
            return err("사진은 data:image/… 또는 https:// 주소만 쓸 수 있어요.")
        ensure_user(con, key)
        prof = con.execute("SELECT guardian_nick FROM profiles WHERE user_key=?", (key,)).fetchone()
        author = ((prof["guardian_nick"] if prof else "") or str(body.get("authorName", "") or "").strip()[:20]
                  or "우리 아기방")
        prior = con.execute("SELECT COUNT(*) FROM rooms WHERE user_key=? AND is_seed=0", (key,)).fetchone()[0]
        stamp = now_str()
        cur = con.execute(
            "INSERT INTO rooms (user_key, author_name, title, zone, baby_months, area_text, body, image_url, "
            "is_seed, curious_count_base, created_at) VALUES (?,?,?,?,?,?,?,?,0,0,?)",
            (key, author, title, zone, baby_months, area_text, text_body, image, stamp),
        )
        rid = cur.lastrowid
        for t in tags:
            con.execute(
                "INSERT INTO room_tags (room_id, label, brand_slug, sample_id, relay_item_id, is_relayed, pos_x, pos_y, curious_count) "
                "VALUES (?,?,?,?,?,?,?,?,0)",
                (rid, t["label"], t["brandSlug"], t["sampleId"], t["relayItemId"], t["isRelayed"], t["posX"], t["posY"]),
            )
        points_awarded = 0
        if int(prior) == 0:
            points_awarded = award_points(con, key, "room", ref_item_id="first-room", note="첫 아기방 집들이")
        con.commit()
        row = con.execute("SELECT * FROM rooms WHERE id=?", (rid,)).fetchone()
        room = _room_public(con, row, liker_key(create=False))
        bal = points_balance(con, key)
    return jsonify({"ok": True, "room": room, "pointsAwarded": points_awarded, "pointsBalance": bal})


@app.post("/api/room-tags/<int:tag_id>/curious")
def api_room_tag_curious(tag_id):
    """궁금해요 토글 — 로그인 u:<user_key> 또는 비로그인 서명 세션 a:<토큰>으로 1회."""
    with db() as con:
        t = con.execute("SELECT * FROM room_tags WHERE id=?", (tag_id,)).fetchone()
        if not t:
            return err("없는 태그예요.", 404)
        r = con.execute("SELECT * FROM rooms WHERE id=?", (t["room_id"],)).fetchone()
        if not _room_visible(r):
            return err("없는 태그예요.", 404)
        lk = liker_key(create=True)
        old = con.execute("SELECT 1 FROM room_tag_curious WHERE tag_id=? AND liker_key=?", (tag_id, lk)).fetchone()
        if old:
            con.execute("DELETE FROM room_tag_curious WHERE tag_id=? AND liker_key=?", (tag_id, lk))
            curioused = False
        else:
            con.execute("INSERT INTO room_tag_curious (tag_id, liker_key, created_at) VALUES (?,?,?)",
                        (tag_id, lk, now_str()))
            curioused = True
        con.commit()
        extra = con.execute("SELECT COUNT(*) FROM room_tag_curious WHERE tag_id=?", (tag_id,)).fetchone()[0]
        count = int(t["curious_count"] or 0) + int(extra)
    return jsonify({"ok": True, "tagId": tag_id, "curiousCount": count, "curioused": curioused})


@app.get("/api/brands")
def api_brands():
    with db() as con:
        brands = [brand_public(con, b) for b in list_brands(con)]
    return jsonify({"ok": True, "seedEnabled": SEED_EXAMPLES, "brands": brands})


@app.get("/api/brands/<slug>")
def api_brand_detail(slug):
    with db() as con:
        brand = find_brand(con, slug)
        if not brand:
            return err("없는 브랜드예요.", 404)
        pub = brand_public(con, brand)
        pub["campaigns"] = _brand_campaigns(con, brand)
        pub["samples"] = _brand_samples(con, brand)
        pub["reviews"] = brand_reviews(con, brand)
        pub["stats"] = brand_stats(con, brand)
        relay = _brand_relay_items(con, brand)
        pub["relayItems"] = relay["relayItems"]
        pub["relayItemCount"] = relay["relayItemCount"]
        pub["relayLiveCount"] = relay["relayLiveCount"]
        # 스키마 v10: 이 브랜드가 태그된 아기방 집들이
        pub["rooms"] = list_rooms(con, brand=slug)
    return jsonify({"ok": True, "brand": pub, "campaigns": pub["campaigns"], "samples": pub["samples"],
                    "relayItems": pub["relayItems"], "reviews": pub["reviews"], "stats": pub["stats"],
                    "rooms": pub["rooms"]})


@app.post("/api/brands/<slug>/like")
def api_brand_like(slug):
    """찜(하트) 토글 — 로그인 사용자 또는 기기(세션)별 1회. 서버 카운트에 바로 반영."""
    with db() as con:
        brand = find_brand(con, slug)
        if not brand:
            return err("없는 브랜드예요.", 404)
        lk = liker_key(create=True)
        old = con.execute("SELECT 1 FROM brand_likes WHERE brand_id=? AND liker_key=?", (brand["id"], lk)).fetchone()
        if old:
            con.execute("DELETE FROM brand_likes WHERE brand_id=? AND liker_key=?", (brand["id"], lk))
            liked = False
        else:
            con.execute("INSERT INTO brand_likes (brand_id, liker_key, created_at) VALUES (?,?,?)",
                        (brand["id"], lk, now_str()))
            liked = True
        con.commit()
        count = _brand_likes_count(con, brand)
    return jsonify({"ok": True, "slug": slug, "liked": liked, "likesCount": count})


@app.get("/api/brands/<slug>/stats")
def api_brand_stats(slug):
    """브랜드 데이터 지표 — 성별·월령 분포, 평균 사용 기간, 후기 만족도, 상태 등급, 인증·넘김 건수."""
    with db() as con:
        brand = find_brand(con, slug)
        if not brand:
            return err("없는 브랜드예요.", 404)
        st = brand_stats(con, brand)
    st = dict(st)
    st["ok"] = True
    return jsonify(st)


@app.get("/api/brand/photos")
def api_brand_photos():
    """브랜드 화면 — 브랜드가 쓸 수 있는 사진만 내려쩽다.
    얼굴 가려짐(기본 허용) 또는 얼굴 노출+선택 동의(미철회)만. 동의 없음·철회 사진은 개수만 알려 준다."""
    if not session.get("brand"):
        return err("브랜드 인증이 필요해요.", 403)
    name = session.get("brand")
    counts = {"usable": 0, "faceHidden": 0, "consented": 0, "revoked": 0, "blocked": 0, "example": 0}
    photos = []
    with db() as con:
        row = con.execute("SELECT * FROM brands WHERE name=? ORDER BY is_seed ASC, id ASC LIMIT 1", (name,)).fetchone()
        if not row or (row["is_seed"] and not SEED_EXAMPLES):
            return jsonify({"ok": True, "brand": name, "brandSlug": None, "photos": [], "usable": 0,
                            "faceHidden": 0, "consented": 0, "revoked": 0, "blocked": 0, "example": 0,
                            "note": PHOTO_CONSENT_BRAND_NOTE})
        brand = _brand_db_row(row)
        recs = _brand_records(con, brand)
    for r in recs:
        if not r.get("photo"):
            continue
        age = _age_months(r["birthYm"], r["receivedAt"] or r["certAt"])
        if r.get("example"):
            counts["usable"] += 1
            counts["example"] += 1
            photos.append({"photo": r["photo"], "status": "example", "consentAt": None, "example": True,
                           "ageBand": _age_band(age), "itemName": r.get("itemName", "")})
        elif r.get("photoBrandUsable"):
            counts["usable"] += 1
            if r.get("photoStatus") == "face_hidden":
                counts["faceHidden"] += 1
            else:
                counts["consented"] += 1
            photos.append({"photo": r["photo"], "status": r.get("photoStatus"), "consentAt": r.get("consentAt"),
                           "example": False, "ageBand": _age_band(age), "itemName": r.get("itemName", "")})
        else:
            counts["blocked"] += 1
            if r.get("photoStatus") == "revoked":
                counts["revoked"] += 1
    return jsonify({"ok": True, "brand": name, "brandSlug": brand["slug"], "note": PHOTO_CONSENT_BRAND_NOTE,
                    "photos": photos, **counts})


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
        # 샘플 배송 동의(필수, 신청 화면 별도 체크): 그 캠페인 배송 목적으로만 성함·주소·연락처를
        # 발송 브랜드에 전달하고 배송 완료 후 파기한다. 주소는 회원 정보(DB)에 저장하지 않는다.
        if not body.get("shippingConsent"):
            return err("샘플 배송 동의(필수)를 체크해 주세요. 받는 분 성함·주소·연락처는 이 캠페인 배송에만 쓰고, 배송 완료 후 파기해요.")
        # B급·촬영 샘플 나눔(트랙 1): 브랜드 보호를 위해 신청 화면에서 '재판매 금지 동의'를 별도 체크해야 한다.
        sample_row = SAMPLE_BY_ID[sample_id]
        if sample_row.get("track") == "b-grade" and not body.get("noResaleConsent"):
            return err("B급·샘플 나눔은 재판매 금지 동의를 체크해야 신청할 수 있어요. 라벨 컷·표시가 되어 있어도 당근 등 다른 곳에 되팔지 않는 데 동의해 주세요.")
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
            s = SAMPLE_BY_ID[sample_id]
            sb = con.execute("SELECT id FROM brands WHERE slug=?", (s.get("brandSlug") or "",)).fetchone()
            con.execute("INSERT INTO sample_requests (user_key, sample_id, applied_at, received_at, brand_id) VALUES (?,?,?,?,?)",
                        (key, sample_id, stamp, None, sb["id"] if sb else None))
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
            "brands": one("SELECT COUNT(*) FROM brands WHERE is_seed=0"),
            "pointsIssued": one("SELECT COALESCE(SUM(delta),0) FROM points_ledger WHERE delta>0"),
            "pointsSpent": one("SELECT COALESCE(-SUM(delta),0) FROM points_ledger WHERE delta<0"),
            "pointsBalance": one("SELECT COALESCE(SUM(delta),0) FROM points_ledger"),
            "applications": one("SELECT COUNT(*) FROM item_applications"),
            "applicationsWon": one("SELECT COUNT(*) FROM item_applications WHERE status='won'"),
            "verifiedProfiles": one("SELECT COUNT(*) FROM profiles WHERE verified_at IS NOT NULL"),
            "byMonthSex": [{"birthYm": r["birth_ym"], "sex": r["sex"], "count": r["c"]} for r in profiles],
            "seedEnabled": SEED_EXAMPLES,
            "kakaoEnabled": KAKAO_ENABLED,
            "schemaVersion": SCHEMA_VERSION,
        }
        # 후기 사진 브랜드 사용 동의 현황 — 동의·얼굴 가려짐·철회 카운트
        summary.update(photo_consent_counts(con))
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
                      (SELECT COUNT(*) FROM item_records r WHERE r.user_key=p.user_key AND r.pass_json IS NOT NULL) AS passes,
                      (SELECT COALESCE(SUM(l.delta),0) FROM points_ledger l WHERE l.user_key=p.user_key) AS points,
                      p.verified_at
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
            "points": r["points"], "verified": bool(r["verified_at"]),
        } for r in rows]
        outbox = [{"id": r["id"], "keyPrefix": r["user_key"][:6] + "…", "subject": r["subject"],
                   "body": r["body"], "createdAt": r["created_at"]}
                  for r in con.execute("SELECT * FROM email_outbox ORDER BY id DESC LIMIT 30")]
        return jsonify({"ok": True, "users": users, "outbox": outbox})


# ── 관리자: 브랜드관 추가·수정 ─────────────────────────────────────────────
BRAND_BANDS = [f["label"] for f in SEED["floors"]]


def _admin_brand_payload(con, row):
    b = _brand_db_row(row)
    b["campaigns"] = _brand_campaigns(con, b)
    recs = _brand_records(con, b)
    b["recordCount"] = len(recs)
    b["reviewCount"] = sum(1 for r in recs if r["comment"])
    b["createdAt"] = row["created_at"]
    b["updatedAt"] = row["updated_at"]
    return b


def _clean_items(val):
    if isinstance(val, str):
        raw = val.split(",")
    elif isinstance(val, list):
        raw = val
    else:
        raw = []
    out = []
    for x in raw:
        s = str(x).strip()[:14]
        if s and s not in out:
            out.append(s)
    return out[:8]


@app.get("/api/admin/brands")
def admin_brands_list():
    if not is_admin_request():
        return err("관리자 권한이 필요해요.", 403)
    with db() as con:
        rows = con.execute("SELECT * FROM brands ORDER BY is_seed ASC, id ASC").fetchall()
        brands = [_admin_brand_payload(con, r) for r in rows]
    return jsonify({"ok": True, "brands": brands, "bands": BRAND_BANDS})


@app.post("/api/admin/brands")
def admin_brand_save():
    """브랜드 추가(id 없음) · 수정(id 있음). 이름·한 줄 소개·소개·품목·링크·진행 캠페인."""
    if not is_admin_request():
        return err("관리자 권한이 필요해요.", 403)
    body = request.get_json(silent=True) or {}
    name = str(body.get("name", "")).strip()[:30]
    tagline = str(body.get("tagline", "")).strip()[:60]
    intro = str(body.get("intro", "")).strip()[:800]
    items = _clean_items(body.get("items"))
    link = str(body.get("link", "")).strip()[:300]
    accent = str(body.get("accent", "")).strip()[:7]
    logo = str(body.get("logo", "") or "").strip()
    slug = str(body.get("slug", "")).strip().lower()[:30]
    if not name:
        return err("브랜드 이름을 적어 주세요.")
    if link and not re.match(r"^https?://", link):
        return err("링크는 http:// 또는 https:// 로 시작해 주세요.")
    if accent and not re.fullmatch(r"#[0-9a-fA-F]{6}", accent):
        return err("대표 색은 #RRGGBB 형식으로 적어 주세요.")
    if logo and not logo.startswith("data:image/"):
        return err("로고는 data:image/… 형식만 넣을 수 있어요.")
    if len(logo) > 200000:
        return err("로고가 너무 커요.")
    if slug and not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,29}", slug):
        return err("주소(slug)는 영문 소문자·숫자·하이픈 2~30자로 적어 주세요.")

    stamp = now_str()
    with db() as con:
        bid = body.get("id")
        old = None
        if bid not in (None, ""):
            try:
                bid = int(bid)
            except Exception:
                return err("없는 브랜드예요.", 404)
            old = con.execute("SELECT * FROM brands WHERE id=?", (bid,)).fetchone()
            if not old:
                return err("없는 브랜드예요.", 404)
            if old["is_seed"]:
                return err("예시 브랜드는 고칠 수 없어요. 새 브랜드로 추가해 주세요.")
        if not slug:
            slug = old["slug"] if old else "brand-" + secrets.token_hex(3)
        dup = con.execute("SELECT id FROM brands WHERE slug=? AND id!=?", (slug, bid or 0)).fetchone()
        if dup:
            return err("이미 쓰고 있는 주소(slug)예요.")
        if old:
            con.execute(
                "UPDATE brands SET slug=?, name=?, tagline=?, intro=?, items_json=?, link=?, logo=?, accent=?, updated_at=? WHERE id=?",
                (slug, name, tagline, intro, json.dumps(items, ensure_ascii=False), link, logo, accent, stamp, bid),
            )
        else:
            cur = con.execute(
                "INSERT INTO brands (slug, name, tagline, intro, items_json, link, logo, accent, is_seed, created_at, updated_at) VALUES (?,?,?,?,?,?,?,?,0,?,?)",
                (slug, name, tagline, intro, json.dumps(items, ensure_ascii=False), link, logo, accent, stamp, stamp),
            )
            bid = cur.lastrowid
        if "campaigns" in body:
            camps = body.get("campaigns") or []
            if not isinstance(camps, list):
                return err("캠페인 목록이 올바르지 않아요.")
            keep = []
            for c in camps:
                c = c or {}
                title = str(c.get("title", "")).strip()[:40]
                band = str(c.get("band", "")).strip()
                close_at = str(c.get("closeAt", "") or "").strip()[:10]
                if not title and not c.get("id"):
                    continue  # 빈 새 행은 무시
                if not title:
                    return err("캠페인 제목을 적어 주세요.")
                if band not in BRAND_BANDS:
                    return err("캠페인 월령 구간을 골라 주세요.")
                try:
                    tc = int(c.get("targetCount") or 0)
                except Exception:
                    tc = 0
                if tc < 1 or tc > 200:
                    return err("모집 인원은 1~200명으로 정해 주세요.")
                if close_at and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", close_at):
                    return err("마감일은 YYYY-MM-DD 형식으로 적어 주세요.")
                cid = c.get("id")
                if cid not in (None, ""):
                    try:
                        cid = int(cid)
                    except Exception:
                        cid = None
                else:
                    cid = None
                if cid:
                    crow = con.execute("SELECT * FROM brand_campaigns WHERE id=? AND brand_id=?", (cid, bid)).fetchone()
                    if crow:
                        con.execute("UPDATE brand_campaigns SET brand_name=?, title=?, band=?, target_count=?, close_at=? WHERE id=?",
                                    (name, title, band, tc, close_at or None, cid))
                        keep.append(cid)
                        continue
                cur2 = con.execute(
                    "INSERT INTO brand_campaigns (brand_name, brand_id, title, band, grade, target_count, questions_json, close_at, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
                    (name, bid, title, band, "any", tc, "[]", close_at or None, stamp),
                )
                keep.append(cur2.lastrowid)
            # 목록에서 뺀 기존 캠페인은 지운다(대상 알림 기록도 함께)
            for r in con.execute("SELECT id FROM brand_campaigns WHERE brand_id=?", (bid,)).fetchall():
                if r["id"] not in keep:
                    con.execute("DELETE FROM brand_campaign_targets WHERE campaign_id=?", (r["id"],))
                    con.execute("DELETE FROM brand_campaigns WHERE id=?", (r["id"],))
        con.commit()
        row = con.execute("SELECT * FROM brands WHERE id=?", (bid,)).fetchone()
        out = _admin_brand_payload(con, row)
    return jsonify({"ok": True, "brand": out})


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


@app.get("/api/brand/profile")
def api_brand_profile():
    """브랜드 로그인 화면에 보여 줄 자기 브랜드 정보 — 운영자가 브랜드관에 등록한 소개·캠페인·지표."""
    if not session.get("brand"):
        return err("브랜드 인증이 필요해요.", 403)
    name = session.get("brand")
    with db() as con:
        row = con.execute("SELECT * FROM brands WHERE name=? ORDER BY is_seed ASC, id ASC LIMIT 1", (name,)).fetchone()
        if row and not (row["is_seed"] and not SEED_EXAMPLES):
            brand = _brand_db_row(row)
        else:
            brand = None
        if not brand:
            return jsonify({"ok": True, "brand": None, "name": name})
        pub = brand_public(con, brand)
        pub["campaigns"] = _brand_campaigns(con, brand)
        pub["samples"] = _brand_samples(con, brand)
        pub["stats"] = brand_stats(con, brand)
    return jsonify({"ok": True, "brand": pub, "name": name})


def _clean_materials(val):
    """소재/인증 키워드 태그 — 콤마·줄바꿈·가운뎃점으로 나눈 목록, 최대 10개·16자."""
    if isinstance(val, str):
        raw = re.split(r"[,\n/·]+", val)
    elif isinstance(val, list):
        raw = val
    else:
        raw = []
    out = []
    for x in raw:
        s = str(x).strip()[:16]
        if s and s not in out:
            out.append(s)
    return out[:10]


@app.put("/api/brand-portal/profile")
def api_brand_portal_profile():
    """브랜드 포털 「내 브랜드관 꾸미기」 저장 — 국/영문명·슬러그·2줄 소개·룩북 제목/본문·소재 키워드·히어로 컬러/이미지·웹사이트.
    아직 brands 행이 없는 브랜드명이면 새 브랜드관(운영 브랜드)을 만든다."""
    if not session.get("brand"):
        return err("브랜드 인증이 필요해요.", 403)
    body = request.get_json(silent=True) or {}
    who = session.get("brand")
    stamp = now_str()
    with db() as con:
        row = con.execute("SELECT * FROM brands WHERE name=? ORDER BY is_seed ASC, id ASC LIMIT 1", (who,)).fetchone()
        if row and row["is_seed"] and not SEED_EXAMPLES:
            row = None
        bid = row["id"] if row else None

        def pick(key, cur):
            return body[key] if key in body else cur

        name = str(pick("name", row["name"] if row else who)).strip()[:30]
        name_en = str(pick("nameEn", (row["name_en"] if row else "") or "")).strip()[:40]
        tag_raw = str(pick("tagline", row["tagline"] if row else "")).replace("\r\n", "\n").replace("\r", "\n")
        tagline = "\n".join([ln.strip() for ln in tag_raw.split("\n") if ln.strip()][:2])[:140]
        intro = str(pick("intro", row["intro"] if row else "")).strip()[:800]
        story_title = str(pick("storyTitle", (row["story_title"] if row else "") or "")).strip()[:60]
        story_body = str(pick("storyBody", (row["story_body"] if row else "") or "")) \
            .replace("\r\n", "\n").replace("\r", "\n").strip()[:3000]
        hero_color = str(pick("heroColor", (row["hero_color"] if row else "") or "")).strip()[:7]
        hero_image = str(pick("heroImage", (row["hero_image"] if row else "") or "")).strip()
        website = str(pick("websiteUrl", row["link"] if row else "")).strip()[:300]
        old_mats = _json_list(row["materials_json"] if row else "[]")
        materials = _clean_materials(pick("materials", old_mats))
        slug_in = str(pick("slug", row["slug"] if row else "")).strip().lower()[:30]
        old_items = row["items_json"] if row else "[]"
        items = _clean_items(body["items"]) if "items" in body else old_items

        if not name:
            return err("브랜드 이름을 적어 주세요.")
        if hero_color and not re.fullmatch(r"#[0-9a-fA-F]{6}", hero_color):
            return err("히어로 컬러는 #RRGGBB 형식으로 적어 주세요.")
        if website and not re.match(r"^https?://", website):
            return err("웹사이트 주소는 http:// 또는 https:// 로 시작해 주세요.")
        if hero_image and not (hero_image.startswith("data:image/") or re.match(r"^https?://", hero_image)):
            return err("히어로 이미지는 data:image/… 또는 https 주소만 넣을 수 있어요.")
        if len(hero_image) > 300000:
            return err("히어로 이미지가 너무 커요.")
        if slug_in and not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,29}", slug_in):
            return err("주소(slug)는 영문 소문자·숫자·하이픈 2~30자로 적어 주세요.")
        if row and row["is_seed"] and slug_in and slug_in != row["slug"]:
            return err("예시 브랜드는 주소(slug)를 바꿀 수 없어요.")
        slug = slug_in or (row["slug"] if row else "brand-" + secrets.token_hex(3))
        if con.execute("SELECT id FROM brands WHERE slug=? AND id!=?", (slug, bid or 0)).fetchone():
            return err("이미 쓰고 있는 주소(slug)에요.")
        mats_json = json.dumps(materials, ensure_ascii=False)
        if row:
            accent = row["accent"] or hero_color or "#3B57D9"
            con.execute(
                "UPDATE brands SET slug=?, name=?, name_en=?, tagline=?, intro=?, items_json=?, link=?, accent=?, "
                "hero_color=?, hero_image=?, story_title=?, story_body=?, materials_json=?, updated_at=? WHERE id=?",
                (slug, name, name_en, tagline, intro, items, website, accent,
                 hero_color, hero_image, story_title, story_body, mats_json, stamp, bid),
            )
            con.execute("UPDATE brand_campaigns SET brand_name=? WHERE brand_id=?", (name, bid))
        else:
            cur = con.execute(
                "INSERT INTO brands (slug, name, name_en, tagline, intro, items_json, link, logo, accent, is_seed, "
                "hero_color, hero_image, story_title, story_body, materials_json, likes_base, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,0,?,?,?,?,?,0,?,?)",
                (slug, name, name_en, tagline, intro, items, website, "", hero_color or "#3B57D9",
                 hero_color, hero_image, story_title, story_body, mats_json, stamp, stamp),
            )
            bid = cur.lastrowid
        con.commit()
        session["brand"] = name
        dbrow = _brand_db_row(con.execute("SELECT * FROM brands WHERE id=?", (bid,)).fetchone())
        out = brand_public(con, dbrow)
        out["campaigns"] = _brand_campaigns(con, dbrow)
        out["samples"] = _brand_samples(con, dbrow)
        out["stats"] = brand_stats(con, dbrow)
    return jsonify({"ok": True, "brand": out, "previewUrl": "/brands/" + slug,
                    "slug": slug, "name": name})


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
    track = str(body.get("track", "")).strip()
    if track not in ("b-grade", "testbed"):
        track = "testbed"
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
        brow = con.execute("SELECT id FROM brands WHERE name=? ORDER BY is_seed ASC, id ASC LIMIT 1", (session.get("brand"),)).fetchone()
        brand_id = brow["id"] if brow else None
        cur = con.execute(
            "INSERT INTO brand_campaigns (brand_name, brand_id, title, band, grade, target_count, questions_json, close_at, created_at) VALUES (?,?,?,?,?,?,?,?,?)",
            (session.get("brand"), brand_id, title, band, grade, count, json.dumps(questions, ensure_ascii=False), close_at or None, stamp),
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
                        "track": track,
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
