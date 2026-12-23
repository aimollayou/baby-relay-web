#!/usr/bin/env python3
"""relay-web API 통합 테스트 — 실제 서버를 띄워 requests 로 전체 흐름을 검증한다.

    cd relay-web && python3 tests/e2e_api.py

검증: 로그인(로컬) → 가입 동의 검증 → 프로필 → 옷 추가 → 사진 업로드 → 인증 → 후기(넘김)
      → 샘플 신청·수령 → 알림 → 두 번째 사용자와 자동 매칭 → 후배 인증 알림 → 로그아웃
      → 탈퇴(즉시 파기·사진 삭제) → 관리자 화면 API → 예시 데이터 끄기 → 구 DB 마이그레이션.
"""
import io
import os
import re
import shutil
from html.parser import HTMLParser
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from urllib.parse import quote

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ADMIN_KEY = "test-admin-key"
DEV_LOGIN = "1"

# 2026-12-23 확정 브랜드 스토리 (문구 그대로 보존 — 응답과 글자 단위로 비교한다)
# 2026-12-23 저녁: 홈·랜딩 요약 카드와 /story·/story/en 히어로 부제를 새 훅 카피로 교체(확정 전문 10문단은 그대로)
BRAND_STORY_SUB = "마흔여섯에 만난 귀한 아이, 우리 아이부터 실천하고 싶었어요."
BRAND_STORY_PEEK = [
    "아이가 살아갈 세상이 조금 더 깨끗했으면 하는 마음으로, 지금 실제로 할 수 있는 것부터 만들어 보려 했어요.",
    "그 마음을 담아, 베베 릴레이를 시작합니다.",
]
BRAND_STORY_EN_SUB = "A precious child at forty-six — I wanted to start with what we can actually do."
OLD_STORY_SUB = "예전에 본 기사 하나에서 시작했습니다."
BRAND_STORY_BODY = """예전에 이런 기사를 본 적이 있습니다.
한 사람이 평생 남기는 가장 큰 환경 부담은 비행기를 타는 것도, 일회용품을 쓰는 것도 아닌, ‘아이를 낳는 일’이라고요.

그 말을 누군가의 탓으로 듣고 싶지는 않았습니다.
대신 이런 생각이 들었습니다.
그렇다면 우리 아이들이 살아갈 세상만큼은,
아이 때문에 쓰레기가 쌓이고 망가지는 흐름을 조금이라도 바꿔 봐야 하지 않을까.

저는 마흔여섯이라는 적지 않은 나이에,
3년이라는 긴 난임 기간을 거쳐 소중한 아이를 만났습니다.
환경·그린 디자인을 전공하고, 직접 환경 관련 소셜 벤처를 운영해 온 저에게도
아이를 키우는 일은 전혀 다른 질문이었습니다.

예전에는 저도 당당하게 말했습니다.
“아이를 낳아도 천기저귀를 쓰면서 환경을 지키며 키울 거야.”
그런데 막상 현실에서 육아를 해 보니, 그게 얼마나 힘든 일인지 알게 됐습니다.
그 길을 꾸준히 실천하시는 분들을 진심으로 존경합니다.
다만 저는 솔직히 그렇게까지는 못하겠더라고요.

그래서 고민했습니다.
완벽하게 참는 대신, **지금의 내가 실제로 할 수 있는 일**은 무엇일까.

요즘은 아이를 많이 낳지 않고, 늦게 만나 형제·자매를 만들어 주기 어려운 집도 많습니다.
귀하게 만나 아낌없이 건네준 물건들이
어느새 자라난 뒤 갈 곳을 잃고 버려지는 모습은 늘 아까웠습니다.
단순히 싸게 사고파는 중고 거래가 아니라,
다음 아이와 다음 가정으로 마음까지 이어지는 곳이었으면 좋겠다고 생각했습니다.

기업을 직접 운영해 보며 알게 된 사실도 하나 더 있습니다.
소비자가 아껴 쓰고 나눠 쓰는 것도 중요하지만,
사실은 제품을 개발하고 만드는 과정에서
유통되지 못해 버려지는 좋은 물건들이 훨씬 더 많다는 것입니다.

촬영을 마친 샘플, 작은 라벨 실수, 출시 문턱을 넘지 못한 시제품들.
그 물건들이 폐기되는 대신,
먼저 실제 월령의 아이들에게 닿아 쓰이고 솔직한 이야기를 들려줄 수 있다면—
기업에게는 더 좋은 제품을 만드는 테스트 시장이 되고,
가정에게는 부담 없는 나눔과 연결이 됩니다.

완벽하진 않지만,
아이를 사랑하는 마음으로 세상에 남길 쓰레기를 조금씩 줄여 가는 흐름.
그리고 귀한 물건들이 버려지지 않고 다음 아이에게 닿는 이어짐.

그 마음을 담아, 베베 릴레이를 시작합니다."""
FORBIDDEN_WORDS = ["친환경", "파주", "헤이리", "탄현", "리와인드", "그리너오브젝트"]

# 전용 영문 브랜드 스토리 (/story/en) — 확정 10문단을 자연스러운 영문으로 옮긴 본문 (글자 단위 비교용)
EN_STORY_BODY = """I once read an article that said something like this:
the greatest environmental burden a person leaves over a lifetime isn’t flying or using disposable products — it’s ‘having a child.’

I didn’t want to take those words as blame aimed at anyone.
Instead, another thought came to me.
If that’s true, then for the world our children will grow up in,
shouldn’t we try to change — even a little — the way waste piles up and wears the world down because of our children?

I met my precious child at forty-six,
after three long years of infertility.
Even for me — someone who studied environmental and green design and has run an environmental social venture myself —
raising a child was a completely different question.

I used to say it with confidence, too.
“When I have a child, I’ll use cloth diapers and raise them while caring for the planet.”
But once I was actually in it, I learned how hard that really is.
I sincerely admire the people who keep walking that path.
Honestly, though? I couldn’t quite go that far myself.

So I asked myself.
Instead of giving everything up perfectly, **what can I actually do, right now**?

These days, many families have fewer children, or meet their little one later in life and can’t easily give them brothers and sisters.
It always pained me to see the things we welcomed so lovingly and gave so generously
outgrown in what felt like no time, left with nowhere to go, and thrown away.
I wanted a place that isn’t just a secondhand bargain,
but one where care itself passes on to the next child and the next family.

Running a company myself taught me one more thing.
It matters that consumers use things longer and share them,
but the truth is that in the process of developing and making products,
far more good things are thrown away without ever reaching a home.

Samples left over after a photo shoot, small label mistakes, prototypes that never crossed the launch line.
If, instead of being discarded,
those things could first reach real children of the right age, be used, and tell their honest stories —
they become a test market for companies to make better products,
and a burden-free sharing and connection for families.

It isn’t perfect,
but it is a movement that, out of love for our children, leaves a little less waste in the world, step by step.
And a chain that keeps precious things from being thrown away, carrying them on to the next child.

With that heart, we begin Bebe Relay."""
EN_FORBIDDEN_WORDS = ["eco-friendly", "greenwashing", "Paju", "Heyri", "Tanhyeon", "Rewind", "Greener Object"]


class PhilTextParser(HTMLParser):
    """스토리 HTML 에서 <p class="phil-p"> 문단의 텍스트만 순서대로 뽑는다. <br>은 줄바꿈으로 본다."""

    def __init__(self):
        super().__init__()
        self.in_p = False
        self.buf = []
        self.paras = []

    def handle_starttag(self, tag, attrs):
        d = dict(attrs)
        if tag == "p" and "phil-p" in (d.get("class") or "").split():
            self.in_p = True
            self.buf = []
        elif tag == "br" and self.in_p:
            self.buf.append("\n")

    def handle_endtag(self, tag):
        if tag == "p" and self.in_p:
            self.paras.append("".join(self.buf))
            self.in_p = False

    def handle_data(self, data):
        if self.in_p:
            self.buf.append(data)


def phil_paragraphs(html_text):
    p = PhilTextParser()
    p.feed(html_text)
    return p.paras


def squash_ws(s):
    return re.sub(r"\s+", "", s)


passed = 0


def check(cond, msg):
    global passed
    if not cond:
        raise AssertionError("FAIL: " + msg)
    passed += 1
    print("  ok  " + msg)


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


class Server:
    def __init__(self, data_dir, extra_env=None):
        self.port = free_port()
        self.base = "http://127.0.0.1:%d" % self.port
        env = os.environ.copy()
        env.update({
            "DATA_DIR": data_dir,
            "PORT": str(self.port),
            "FLASK_SECRET_KEY": "test-secret-key",
            "RELAY_ADMIN_KEY": ADMIN_KEY,
            "RELAY_BRAND_KEY": "test-brand-key",
            "RELAY_BRAND_NAME": "예시 브랜드 A",
            "RELAY_ALLOW_DEV_LOGIN": DEV_LOGIN,
            "RELAY_SEED_EXAMPLES": "1",
            "RELAY_PREFILL": "1",
            "KAKAO_REST_API_KEY": "",
        })
        if extra_env:
            env.update(extra_env)
        self.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "app.py")],
                                     cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(80):
            try:
                r = requests.get(self.base + "/api/config", timeout=1)
                if r.status_code == 200:
                    return
            except Exception:
                time.sleep(0.1)
        raise RuntimeError("server did not start")

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=5)
        except Exception:
            self.proc.kill()


def tiny_jpeg(rgb=(196, 120, 80)):
    """테스트용 작은 JPEG — rgb 를 바꾸면 다른 사진(다른 해시)이 된다."""
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), rgb).save(buf, format="JPEG", quality=70)
        return buf.getvalue()
    except Exception:
        return b"\xff\xd8\xff\xe0" + bytes([int(rgb[0]) % 256]) + b"\x00" * 63 + b"\xff\xd9"


def main():
    tmp = tempfile.mkdtemp(prefix="relay-web-test-")
    data_dir = os.path.join(tmp, "data")
    srv = Server(data_dir)
    try:
        B = srv.base
        print("─ 1. 설정·첫 화면")
        cfg = requests.get(B + "/api/config").json()
        check(cfg["kakaoEnabled"] is False, "카카오 키 없음 → kakaoEnabled false (준비 중 화면)")
        check(cfg["devLogin"] is True, "로컬 개발 로그인 허용")
        check(cfg["seedEnabled"] is True, "예시 데이터 기본 켜짐")
        check(cfg["schemaVersion"] == 10, "스키마 버전 10")
        check(cfg["prefill"]["baby"] == "알콩이", "로컬 시연용 미리 채우기 제공")
        html = requests.get(B + "/").text
        check("베베 릴레이" in html and 'id="view"' in html and 'src="http' not in html, "첫 화면 HTML 제공 (외부 리소스 없음)")
        me = requests.get(B + "/api/me").json()
        check(me["auth"]["loggedIn"] is False, "로그인 전 /api/me → loggedIn false")
        r = requests.post(B + "/api/profile", json={"guardian": "x"})
        check(r.status_code == 401, "로그인 없이 프로필 저장 → 401")
        r = requests.get(B + "/api/auth/kakao/start", allow_redirects=False)
        check(r.status_code == 302 and r.headers["Location"].startswith("/?login=unavailable"),
              "카카오 키 없을 때 로그인 시작 → 준비 중 안내로 보냄")

        print("─ 2. 사용자 A: 로컬 로그인 → 가입")
        a = requests.Session()
        res = a.post(B + "/api/auth/dev", json={}).json()
        check(res["auth"]["loggedIn"] is True and res["profile"] is None, "A 로컬 로그인")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthYm": "2025-10", "sex": "남아", "privacyConsent": False})
        check(r.status_code == 400, "필수 동의 없으면 400")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthYm": "2025-10-08", "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        check(r.status_code == 400, "생년월에 '일'이 들어가면 400")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthYm": "2025-10", "sex": "남아", "privacyConsent": True, "guardianConsent": True, "brandConsent": False})
        me = r.json()
        check(r.status_code == 200 and me["profile"]["birthYm"] == "2025-10", "A 프로필 저장")
        check(me["profile"]["birthDate"] is None, "연·월만 보낸 기존 프로필은 birthDate null")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthDate": "2027-02-30", "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        check(r.status_code == 400, "달력에 없는 날짜 birthDate → 400")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthDate": "2027-03-15", "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        me = r.json()
        check(r.status_code == 200 and me["profile"]["birthDate"] == "2027-03-15" and me["profile"]["birthYm"] == "2027-03",
              "임신 중: 출생 예정일(birthDate) 저장 → birthYm 도 그 달로")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthDate": "2025-10-08", "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        me = r.json()
        check(r.status_code == 200 and me["profile"]["birthDate"] == "2025-10-08" and me["profile"]["birthYm"] == "2025-10",
              "태어난 뒤: 생년월일로 바꾸면 birthYm 도 갱신")
        r = a.post(B + "/api/profile", json={"guardian": "복숭아 엄마", "baby": "복숭아",
                                             "birthYm": "2025-10", "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        me = r.json()
        check(r.status_code == 200 and me["profile"]["birthDate"] is None, "birthDate 없이 저장하면 날짜 비움(연·월 폴백)")
        check(me["consents"]["privacy"] is True and me["consents"]["guardian"] is True and me["consents"]["brand"] is False, "동의 기록 (필수 2 + 선택)")
        check(me["points"]["balance"] == 100 and me["points"]["verified"] is False and me["profile"]["verified"] is False,
              "가입 보너스 100P 적립 · 본인 인증 전(응모 잠김)")
        check(me["points"]["rules"]["pass"] == 30 and me["points"]["rules"]["cert"] == 10
              and me["points"]["rules"]["review"] == 10 and me["points"]["rules"]["register"] == 0
              and me["points"]["rules"]["signup"] == 100 and me["points"]["rules"]["deductOn"] == "win",
              "포인트 규칙 상수: 넘김 완료 30 > 받음 인증 10 = 후기 10 · 등록 0 · 낙찰 시 차감")
        a2 = requests.Session()
        a2.post(B + "/api/auth/dev", json={})
        r = a2.post(B + "/api/profile", json={"guardian": "보호자", "baby": "아기", "birthYm": "2026-10", "sex": "남아", "privacyConsent": True, "guardianConsent": False})
        check(r.status_code == 400, "보호자 동의(두 번째 필수) 없으면 400")
        a2.post(B + "/api/account/withdraw", json={})
        check(len(me["auth"]["refToken"]) == 8, "제휴 추적용 회원 토큰(refToken) 발급")

        print("─ 3. A: 옷 추가 등록 → 사진 업로드 → 받음 인증 → 넘김 후기")
        r = a.post(B + "/api/items", json={"kind": "clothes", "name": "기모 우주복", "size": "60", "condition": "깨끗",
                                           "fromLabel": "직접 샀어요", "receivedAt": "2026-11-08", "note": "겨울 내내 입혔어요."})
        me = r.json()
        check(r.status_code == 200 and len(me["myItems"]) == 1, "옷 추가 등록")
        item_id = me["createdId"]
        check(me["myItems"][0]["fromLabel"] == "직접 샀어요", "내가 등록한 옷 fromLabel")
        r = a.post(B + "/api/items", json={"kind": "rocket", "name": "x"})
        check(r.status_code == 400, "없는 종류 → 400")
        r = a.post(B + "/api/items", json={"kind": "clothes", "name": ""})
        check(r.status_code == 400, "이름 없음 → 400")
        r = a.post(B + "/api/items/%s/pass" % item_id, json={"months": 6, "condition": "깨끗"})
        check(r.status_code == 400, "인증 전 넘기기 → 400")
        r = a.post(B + "/api/photos", files={"photo": ("p.jpg", io.BytesIO(tiny_jpeg()), "image/jpeg")})
        photo_url = r.json().get("url", "")
        check(r.status_code == 200 and photo_url.startswith("/media/"), "사진 업로드 → /media/ URL")
        check(a.get(B + photo_url).status_code == 200, "본인은 사진 조회 가능")
        r = a.post(B + "/api/photos", files={"photo": ("x.txt", io.BytesIO(b"not image"), "text/plain")})
        check(r.status_code == 400, "이미지 아닌 파일 → 400")
        r = a.post(B + "/api/items/%s/cert" % item_id, json={"photo": photo_url})
        me = r.json()
        check(r.status_code == 200 and me["items"][item_id]["cert"]["photo"] == photo_url, "받았습니다 인증 저장")
        check(me["points"]["balance"] == 110 and me["points"]["ledger"][0]["reason"] == "cert" and me["points"]["ledger"][0]["delta"] == 10,
              "받음 인증 → +10P 적립")
        r = a.post(B + "/api/items/%s/pass" % item_id, json={"months": 6, "condition": "깨끗", "comment": "따뜻해요", "photoConsent": True})
        me = r.json()
        check(r.status_code == 200 and me["items"][item_id]["pass"]["months"] == 6, "넘김 후기 저장")
        check(me["points"]["balance"] == 140 and me["points"]["ledger"][0]["reason"] == "pass" and me["points"]["ledger"][0]["delta"] == 30,
              "넘김 완료 → +30P 적립(단일 항목 최대)")
        # 같은 사진을 다른 옷 인증에 다시 쓰면 막힘
        r = a.post(B + "/api/items", json={"kind": "clothes", "name": "겉싸개", "size": "60", "condition": "깨끗"})
        reuse_item = r.json()["createdId"]
        r = a.post(B + "/api/items/%s/cert" % reuse_item, json={"photo": photo_url})
        check(r.status_code == 400 and "사진" in r.json().get("error", ""), "같은 사진을 다른 옷 인증에 재사용 → 400")
        check(a.get(B + "/api/me").json()["points"]["balance"] == 140, "사진 재사용 거부 시 포인트는 그대로")
        r = a.post(B + "/api/items/%s/cert" % reuse_item, json={"photo": None})
        check(r.status_code == 200 and r.json()["points"]["balance"] == 150, "새 사진(또는 사진 없음) 인증은 +10P")
        r = a.post(B + "/api/items/%s/cert" % reuse_item, json={"photo": None})
        check(r.status_code == 200 and r.json()["points"]["balance"] == 150, "같은 옷 다시 인증해도 보상은 한 번만")
        r = a.post(B + "/api/items", json={"kind": "clothes", "name": "등록만 한 옷", "size": "60"})
        check(r.status_code == 200 and r.json()["points"]["balance"] == 150, "등록만으로는 포인트 0P")
        r = a.post(B + "/api/items/%s/pass" % item_id, json={"months": 99, "condition": "깨끗"})
        check(r.status_code == 400, "입힌 기간 범위 밖 → 400")

        print("─ 4. A: 샘플 신청·수령, 알림")
        r = a.post(B + "/api/samples/s2/apply", json={"brandConsent": True})
        check(r.status_code == 400, "샘플 배송 동의(필수) 없이 샘플 신청 → 400")
        r = a.post(B + "/api/samples/s2/apply", json={"brandConsent": False, "shippingConsent": True})
        check(r.status_code == 400, "브랜드 동의 없이 샘플 신청 → 400")
        r = a.post(B + "/api/samples/s2/apply", json={"brandConsent": True, "shippingConsent": True})
        me = r.json()
        check(r.status_code == 200 and me["samples"]["s2"]["appliedAt"], "샘플 신청")
        check(me["consents"]["brand"] is True, "샘플 신청으로 선택 동의 켜짐")
        r = a.post(B + "/api/samples/s2/receive", json={})
        me = r.json()
        check(r.status_code == 200 and me["samples"]["s2"]["receivedAt"], "샘플 수령")
        check(len(me["notifications"]) >= 2 and me["unread"] >= 2, "알림 쌓임")
        r = a.post(B + "/api/notifications/read", json={})
        check(r.json()["unread"] == 0, "모두 읽음 처리")

        print("─ 5. 사용자 B(같은 달 1년 후배)와 자동 매칭")
        b = requests.Session()
        b.post(B + "/api/auth/dev", json={})
        r = b.post(B + "/api/profile", json={"guardian": "티애", "baby": "알콩이", "birthYm": "2026-10",
                                             "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        check(r.status_code == 200, "B 가입 (2026-10 남아)")
        m_a = a.get(B + "/api/me").json()
        check(len(m_a["matches"]) == 1 and m_a["matches"][0]["role"] == "senior", "A에게 1년 후배 매칭 제안")
        check(any("후배 엄마가 들어왔어요" in n["title"] for n in m_a["notifications"]), "A에게 매칭 알림")
        m_b = b.get(B + "/api/me").json()
        check(len(m_b["matches"]) == 1 and m_b["matches"][0]["role"] == "junior", "B에게 1년 선배 매칭 제안")
        check(m_b["matches"][0]["detail"].startswith("같은 10월 출생"), "매칭 상세: 같은 10월 출생")
        check(any("1년 선배 엄마가 계십니다" in n["title"] for n in m_b["notifications"]), "B에게 매칭 알림")

        print("─ 6. B: 옷 등록·인증 → A에게 '인증 받음' 알림")
        r = b.post(B + "/api/items", json={"kind": "clothes", "name": "누빔 패딩 점퍼", "size": "70", "condition": "깨끗",
                                           "fromLabel": "복숭아 엄마", "receivedAt": "2026-11-10"})
        b_item = r.json()["createdId"]
        b.post(B + "/api/items/%s/cert" % b_item, json={"photo": None})
        m_a = a.get(B + "/api/me").json()
        check(any("인증을 남겼어요" in n["title"] for n in m_a["notifications"]), "후배 인증 → 선배에게 알림")
        check(any(m["status"] == "certified" for m in m_a["matches"]), "매칭 상태 certified")
        r = a.get(B + photo_url)
        check(r.status_code == 200, "A 사진 여전히 조회 가능")

        print("─ 6-2. 선배가 새 옷을 넘김 → 후배 후기 요청 → 후배 후기 → 선배에게 '후기 달렸어요'")
        r = a.post(B + "/api/items", json={"kind": "clothes", "name": "겨울 내복", "size": "70", "condition": "깨끗"})
        a_item2 = r.json()["createdId"]
        a.post(B + "/api/items/%s/cert" % a_item2, json={"photo": None})
        r = a.post(B + "/api/items/%s/pass" % a_item2, json={"months": 5, "condition": "깨끗", "comment": "따뜻해요"})
        check(r.status_code == 200 and any(x["itemId"] == a_item2 for x in r.json()["given"]), "A 준 상품 목록에 새 옷")
        m_b = b.get(B + "/api/me").json()
        gifts = [it for it in m_b["myItems"] if it.get("giverItemId") == a_item2]
        check(len(gifts) == 1 and gifts[0]["name"] == "겨울 내복", "B 받은 상품에 선배가 넘긴 복사본 생성")
        b.post(B + "/api/items/%s/cert" % gifts[0]["id"], json={"photo": None})
        r = a.post(B + "/api/review-requests/" + a_item2, json={})
        g0 = [x for x in r.json()["given"] if x["itemId"] == a_item2][0]
        check(r.status_code == 200 and g0["requestedAt"] and g0["review"] is None, "[후기 좀 달아주세요] → 요청 보냄 상태")
        m_b = b.get(B + "/api/me").json()
        check(any("후기를 부탁해요" in n["title"] for n in m_b["notifications"]), "후배에게 사이트 안 알림 ‘후기를 부탁해요’")
        check(gifts[0]["giverItemId"] in m_b["incomingRequests"], "후배 받은 상품에 선배 요청 표시")
        b_before_review = b.get(B + "/api/me").json()["points"]["balance"]
        r = b.post(B + "/api/items/%s/review" % gifts[0]["id"], json={"comment": "포근하고 좋아요", "condition": "깨끗"})
        check(r.status_code == 200 and r.json()["reviewStats"]["count"] == 1 and r.json()["reviewStats"]["grade"]["name"] == "씨앗 후기", "후배가 받은 상품 후기 작성 → 씨앗 후기 등급")
        check(r.json()["points"]["balance"] == b_before_review + 10 and r.json()["points"]["ledger"][0]["reason"] == "review",
              "후기 +10P 적립 (받음 인증 뒤에 쓰는 후기)")
        r2 = b.post(B + "/api/items/%s/review" % gifts[0]["id"], json={"comment": "재작성", "condition": "깨끗"})
        check(r2.status_code == 200 and r2.json()["reviewStats"]["count"] == 1, "후기 다시 쓰면 덮어쓰기(중복 카운트 없음)")
        check(r2.json()["points"]["balance"] == b_before_review + 10, "후기 다시 써도 포인트는 한 번만")
        b.post(B + "/api/items/%s/review" % gifts[0]["id"], json={"comment": "포근하고 좋아요", "condition": "깨끗"})
        m_a = a.get(B + "/api/me").json()
        g0 = [x for x in m_a["given"] if x["itemId"] == a_item2][0]
        check(g0["review"] and g0["review"]["comment"] == "포근하고 좋아요", "A 준 상품: 후배 후기 달림")
        check(any("후기를 남겼어요" in n["title"] for n in m_a["notifications"]), "A에게 ‘후기 남겼어요’ 알림")
        r = a.post(B + "/api/review-requests/" + a_item2, json={})
        check(r.status_code == 400, "이미 후기가 달린 상품에는 재요청 400")

        print("─ 6-3. 검색 — 후기 등급·후기 수만, 실명·지역·연락처 없음")
        r = a.get(B + "/api/search", params={"q": "알콩"})
        sr = r.json()["results"]
        check(r.status_code == 200 and len(sr) == 1 and sr[0]["baby"] == "알콩이", "아이 태명으로 검색")
        check(sr[0]["reviewCount"] == 1 and sr[0]["reviewGrade"]["name"] == "씨앗 후기", "검색 결과에 후기 등급·후기 수")
        check(set(sr[0].keys()) == {"guardian", "baby", "birthYm", "sex", "reviewCount", "reviewGrade", "passedClothes"}, "검색 결과 필드에 식별키·연락처 없음")
        check(requests.get(B + "/api/search", params={"q": "알콩"}).status_code == 401, "로그인 없이 검색 401")

        print("─ 7. 사진 접근 경계")
        b2 = requests.Session()
        b2.post(B + "/api/auth/dev", json={})
        b2.post(B + "/api/profile", json={"guardian": "단감 엄마", "baby": "단감", "birthYm": "2026-04",
                                          "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        check(b2.get(B + photo_url).status_code == 404, "다른 사용자는 남의 사진 404")
        check(requests.get(B + photo_url).status_code == 404, "로그인 없이 사진 404")
        check(b2.get(B + "/media/../relay-web.sqlite3").status_code == 404, "경로 이탈 차단")

        print("─ 8. 로그아웃 → 로컬 다시 로그인")
        r = b.post(B + "/api/auth/logout", json={})
        check(r.json()["ok"] is True, "B 로그아웃")
        check(b.get(B + "/api/me").json()["auth"]["loggedIn"] is False, "로그아웃 후 loggedIn false")
        r = b.get(B + "/api/items/%s/pass" % b_item)  # 존재하지 않는 라우트지만 세션 없는 상태 확인용
        r = b.post(B + "/api/items/%s/cert" % b_item, json={})
        check(r.status_code == 401, "로그아웃 후 쓰기 → 401")

        print("─ 9. 회원 탈퇴 — 즉시 파기")
        c = requests.Session()
        c.post(B + "/api/auth/dev", json={})
        c.post(B + "/api/profile", json={"guardian": "호두 엄마", "baby": "호두", "birthYm": "2024-10",
                                         "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        c_item = c.post(B + "/api/items", json={"kind": "toy", "name": "실리콘 치발기", "size": "3개월+"}).json()["createdId"]
        c_url = c.post(B + "/api/photos", files={"photo": ("p.jpg", io.BytesIO(tiny_jpeg()), "image/jpeg")}).json()["url"]
        c.post(B + "/api/items/%s/cert" % c_item, json={"photo": c_url})
        c_photo_file = os.path.join(data_dir, "uploads", c_url[len("/media/"):])
        check(os.path.isfile(c_photo_file), "탈퇴 전 사진 파일 존재")
        r = c.post(B + "/api/account/withdraw", json={})
        d = r.json().get("deleted", {})
        check(r.status_code == 200 and d.get("profile") == 1 and d.get("items") == 1, "탈퇴 응답에 삭제 행 수")
        check(not os.path.isfile(c_photo_file), "탈퇴 시 사진 파일 즉시 삭제")
        check(c.get(B + "/api/me").json()["auth"]["loggedIn"] is False, "탈퇴 후 세션 해제")
        con = sqlite3.connect(os.path.join(data_dir, "relay-web.sqlite3"))
        left = con.execute("SELECT COUNT(*) FROM profiles WHERE guardian_nick='호두 엄마'").fetchone()[0]
        left_items = con.execute("SELECT COUNT(*) FROM user_items WHERE name='실리콘 치발기'").fetchone()[0]
        check(left == 0 and left_items == 0, "DB에서 즉시 삭제 확인")
        con.close()

        print("─ 10. 관리자 화면·API")
        check(requests.get(B + "/api/admin/summary").status_code == 403, "관리자 키 없이 403")
        check(requests.get(B + "/api/admin/summary", headers={"X-Admin-Key": "wrong"}).status_code == 403, "틀린 키 403")
        s = requests.get(B + "/api/admin/summary", headers={"X-Admin-Key": ADMIN_KEY}).json()
        check(s["ok"] and s["profiles"] == 3, "관리자 요약: 프로필 3명 (A·B·b2)")
        check(s["userItems"] == 6 and s["passes"] == 2 and s["certs"] == 5, "관리자 요약: 등록·인증·후기 수")
        check(s["matches"] == 1 and s["samplesApplied"] == 1, "관리자 요약: 매칭·샘플")
        users = requests.get(B + "/api/admin/users", headers={"X-Admin-Key": ADMIN_KEY}).json()["users"]
        check(len(users) == 3 and "keyPrefix" in users[0] and "user_key" not in users[0], "관리자 목록은 닉네임·키 앞 6자만")
        adm = requests.Session()
        r = adm.get(B + "/admin?key=" + ADMIN_KEY)
        check(r.status_code == 200 and "운영 관리자" in r.text, "/admin?key= 페이지 열림")
        adm.post(B + "/api/auth/logout", json={})
        r = adm.get(B + "/admin")
        check(r.status_code == 403, "관리자 로그아웃 후 /admin 403")

        print("─ 10-2. 브랜드 로그인·캠페인(월령·등급 지정)")
        check(requests.get(B + "/api/brand/members").status_code == 403, "브랜드 인증 없이 403")
        check(requests.get(B + "/brand?key=wrong").status_code == 403, "틀린 브랜드 키 403")
        brand = requests.Session()
        r = brand.get(B + "/brand?key=test-brand-key")
        check(r.status_code == 200 and "브랜드 캠페인" in r.text, "브랜드 키로 /brand 열림")
        d = brand.get(B + "/api/brand/members", params={"band": "12~15개월", "grade": "any"}).json()
        check(d["brand"] == "예시 브랜드 A" and d["total"] == 1 and d["members"][0]["baby"] == "복숭아", "월령 12~15개월 대상 1명(복숭아)")
        check(set(d["members"][0].keys()) == {"guardian", "baby", "birthYm", "sex", "months", "band", "seniorGrade", "seniorGradeName", "passedClothes", "reviewCount", "reviewGrade"}, "브랜드 화면엔 닉네임·태명·월령·등급·후기 수만(식별키·연락처 없음)")
        d = brand.get(B + "/api/brand/members", params={"band": "12~15개월", "grade": "gold"}).json()
        check(d["total"] == 0, "골드만 지정 → 대상 0명")
        d = brand.get(B + "/api/brand/members", params={"band": "12~15개월", "grade": "seed"}).json()
        check(d["total"] == 1, "씨앗 등급 지정 → 결과 1명")
        r = brand.post(B + "/api/brand/campaign", json={"title": "보습워시 체험", "band": "6~9개월", "grade": "any", "count": 5,
                                                         "questions": ["거품이 어땠나요?", "첫날 밤 사용감은?"], "closeAt": "2027-01-10"})
        cr = r.json()
        check(r.status_code == 200 and cr["sent"] == 1 and cr["shortfall"] == 4, "캠페인 보냄(6~9개월 1명, 요청 5명)")
        b2_s = requests.Session()
        b2_s.post(B + "/api/auth/dev", json={})
        b2_s.post(B + "/api/profile", json={"guardian": "단감 엄마", "baby": "단감", "birthYm": "2026-04", "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        # 위 새 세션은 새 회원 — 알림은 기존 b2(단감 엄마)에게 갔다. DB 확인 대신 브랜드 목록·캠페인 목록 확인
        cs = brand.get(B + "/api/brand/campaigns").json()["campaigns"]
        check(len(cs) == 1 and cs[0]["sent"] == 1 and cs[0]["questions"] == ["거품이 어땠나요?", "첫날 밤 사용감은?"], "보낸 캠페인 목록·추가 질문 저장")
        check(brand.post(B + "/api/brand/campaign", json={"title": "", "band": "6~9개월", "grade": "any", "count": 1}).status_code == 400, "제목 없으면 400")

        print("─ 10-3. 브랜드관 — 목록·상세")
        br = requests.get(B + "/api/brands")
        bl = br.json()["brands"]
        check(br.status_code == 200 and len(bl) == 4 and {b["name"] for b in bl} == {"코코리", "마더스", "아뜰리에 봄", "하루베이비"},
              "브랜드 목록: 예시 브랜드 4곳")
        c0 = [b for b in bl if b["slug"] == "cocori"][0]
        check(bool(c0["tagline"]) and len(c0["items"]) >= 3 and c0["campaignCount"] >= 2 and c0["reviewCount"] >= 2,
              "브랜드 카드: 한 줄 소개·품목·캠페인 수·옷 후기 수")
        det = requests.get(B + "/api/brands/cocori").json()
        bd = det["brand"]
        check(det["ok"] and bool(bd["intro"]) and len(det["campaigns"]) == 3 and len(det["reviews"]) >= 2,
              "브랜드 상세: 소개 문단·캠페인·후기")
        check(all((c["band"] and c["targetCount"] >= 1 and c["closeAt"]) for c in det["campaigns"]),
              "상세 캠페인에 대상 월령·모집 인원·마감일")
        check(all((r["photo"] or r["comment"]) and r["comment"] for r in det["reviews"] if r["comment"]),
              "상세 후기에 인증 사진·사용 기간·한마디")
        check(requests.get(B + "/api/brands/nope").status_code == 404, "없는 브랜드 상세 404")

        print("─ 10-4. 브랜드 데이터 지표 — 기록에서 집계")
        st = requests.get(B + "/api/brands/cocori/stats").json()
        check(st["ok"] and st["totalRecords"] == 6 and st["certCount"] == 6 and st["passCount"] == 6,
              "지표: 기록 6건 · 받은 인증 6 · 넘김 6")
        g = st["gender"]
        check(g["male"] + g["female"] == g["total"] == st["totalRecords"] and g["malePct"] + g["femalePct"] == 100,
              "지표: 성별 분포 합계·비율")
        check(sum(b["count"] for b in st["ageBands"]) == st["totalRecords"] and st["topBand"] == "0~3개월",
              "지표: 월령 구간 분포 합계와 최다 구간")
        check(st["avgMonths"] == 4.0 and st["avgRating"] == 4.3 and st["conditions"][0]["label"] == "깨끗" and st["conditions"][0]["pct"] == 67,
              "지표: 평균 사용 기간·후기 만족도·상태 분포")
        check("평균 4.0개월" in st["summary"] and "가장 많이 입었어요" in st["summary"], "지표: 문장형 요약")
        check(st["exampleRecords"] == 6 and st["realRecords"] == 0 and st["hasExampleData"] is True,
              "지표: 예시 브랜드 기록 6건은 가정치 플래그")
        st_cmp = {k: v for k, v in st.items() if k != "ok"}
        check(det["stats"] == st_cmp, "상세 응답의 지표 = /stats 응답")

        print("─ 10-5. 관리자 브랜드 추가·수정 + 실제 기록이 지표에 반영")
        check(requests.get(B + "/api/admin/brands", headers={"X-Admin-Key": "wrong"}).status_code == 403, "관리자 브랜드 API 권한")
        r = requests.post(B + "/api/admin/brands", headers={"X-Admin-Key": ADMIN_KEY}, json={
            "name": "테스트 브랜드", "slug": "test-brand", "tagline": "테스트용 한 줄 소개",
            "intro": "테스트 브랜드 소개 문단입니다.", "items": "아동복, 모자", "link": "https://example.com/test",
            "campaigns": [{"title": "테스트 캠페인", "band": "3~6개월", "targetCount": 5, "closeAt": "2027-03-01"}]})
        nb = r.json().get("brand", {})
        check(r.status_code == 200 and nb.get("slug") == "test-brand" and nb.get("example") is False and len(nb.get("campaigns") or []) == 1,
              "관리자: 브랜드 추가 + 진행 캠페인")
        check(any(b["slug"] == "test-brand" for b in requests.get(B + "/api/brands").json()["brands"]), "목록에 운영 브랜드 표시")
        dt = requests.Session()
        dt.post(B + "/api/auth/dev", json={})
        dt.post(B + "/api/profile", json={"guardian": "브랜드 테스터", "baby": "테스터", "birthYm": "2026-06",
                                           "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        r = dt.post(B + "/api/items", json={"kind": "clothes", "name": "테스트 옷", "brandSlug": "test-brand", "receivedAt": "2026-11-01"})
        test_item = r.json()["createdId"]
        dt.post(B + "/api/items/%s/cert" % test_item, json={})
        r = dt.post(B + "/api/items/%s/pass" % test_item, json={"months": 3, "condition": "깨끗"})
        check(r.status_code == 200, "브랜드 옷 넘김")
        r = dt.post(B + "/api/items/%s/review" % test_item, json={"comment": "좋아요", "condition": "깨끗", "rating": 5})
        check(r.status_code == 200, "별점 후기 저장")
        check(dt.post(B + "/api/items/%s/review" % test_item, json={"comment": "x", "rating": 9}).status_code == 400, "별점 1~5 밖 → 400")
        st0 = requests.get(B + "/api/brands/test-brand/stats").json()
        check(st0["totalRecords"] == 1 and st0["certCount"] == 1 and st0["passCount"] == 1 and st0["avgMonths"] == 3.0 and st0["avgRating"] == 5.0,
              "운영 브랜드 지표: 실제 기록 1건에서 집계")
        check(st0["gender"]["female"] == 1 and st0["gender"]["femalePct"] == 100, "지표: 여아 100%")
        check(st0["exampleRecords"] == 0 and st0["realRecords"] == 1 and st0["hasExampleData"] is False,
              "지표: 운영 브랜드 실제 기록은 가정치 아님")
        check(st0["conditions"][0]["label"] == "깨끗" and st0["conditions"][0]["pct"] == 100, "지표: 깨끗 100%")
        r = requests.post(B + "/api/admin/brands", headers={"X-Admin-Key": ADMIN_KEY}, json={"name": "빈 브랜드", "slug": "empty-brand"})
        st1 = requests.get(B + "/api/brands/empty-brand/stats").json()
        check(st1["ok"] and st1["totalRecords"] == 0 and st1["avgMonths"] is None and st1["avgRating"] is None and "0건" in st1["summary"],
              "기록 0건 브랜드: 0으로 나누지 않고 정직하게 표시")
        r = requests.post(B + "/api/admin/brands", headers={"X-Admin-Key": ADMIN_KEY}, json={
            "id": nb["id"], "name": "테스트 브랜드 수정", "slug": "test-brand", "tagline": "수정된 소개",
            "intro": "수정된 소개 문단.", "items": ["아동복", "양말"], "link": "",
            "campaigns": [{"id": nb["campaigns"][0]["id"], "title": "수정된 캠페인", "band": "6~9개월", "targetCount": 7, "closeAt": "2027-04-01"}]})
        ub = r.json().get("brand", {})
        check(r.status_code == 200 and ub.get("name") == "테스트 브랜드 수정" and ub["campaigns"][0]["title"] == "수정된 캠페인" and ub["campaigns"][0]["band"] == "6~9개월",
              "관리자: 브랜드·캠페인 수정")
        det2 = requests.get(B + "/api/brands/test-brand").json()
        check(det2["brand"]["name"] == "테스트 브랜드 수정" and len(det2["reviews"]) == 1 and det2["reviews"][0]["rating"] == 5,
              "상세에 수정 내용과 별점 후기 반영")
        check(requests.post(B + "/api/admin/brands", headers={"X-Admin-Key": ADMIN_KEY}, json={"name": ""}).status_code == 400, "이름 없으면 400")
        check(requests.post(B + "/api/admin/brands", headers={"X-Admin-Key": ADMIN_KEY}, json={"name": "x", "link": "javascript:alert(1)"}).status_code == 400, "링크 형식 검사")
        # 브랜드 로그인 화면 — 자기 브랜드 정보
        bs = requests.Session()
        bs.get(B + "/brand?key=test-brand-key&name=" + quote("테스트 브랜드 수정"))
        bp = bs.get(B + "/api/brand/profile").json()
        check(bp["ok"] and bp["brand"] and bp["brand"]["name"] == "테스트 브랜드 수정" and bp["brand"]["stats"]["totalRecords"] == 1,
              "브랜드 화면: 자기 브랜드 소개·지표")

        print("─ 10-6. 10초 등록 — 사진·케어라벨 AI 인식 + 원터치 칩 옵션")
        cfg2 = requests.get(B + "/api/config").json()
        opts = cfg2.get("itemOptions") or {}
        check(opts.get("conditionGrades") == ["최상", "상", "중"] and opts.get("statusTypes") == ["새상품", "중고"]
              and opts.get("boxTagStatuses") == ["있음", "택만 있음", "없음"]
              and opts.get("usageCountBands") == ["미사용", "1~3회", "4~10회", "10회 이상"]
              and opts.get("laundryStatuses") == ["세탁 완료", "세탁 미완료", "사용 전 세탁 권장"],
              "설정: 원터치 칩 옵션 5종")
        presets = cfg2.get("photoPresets") or []
        check(any(p["label"] == "블루독 75호 바디슈트" for p in presets) and any(p["label"] == "코코리 80호 오가닉 우주복" for p in presets),
              "설정: 샘플 사진 프리셋 (블루독 75호 바디슈트·코코리 80호 오가닉 우주복)")
        check(requests.post(B + "/api/items/analyze-photo", json={"preset": "blue-dog-75-bodysuit"}).status_code == 401,
              "로그인 없이 AI 사진 인식 → 401")
        pr = a.post(B + "/api/items/analyze-photo", json={"preset": "blue-dog-75-bodysuit"})
        pj = pr.json()
        check(pr.status_code == 200 and pj["brand"] == "블루독" and pj["name"] == "바디슈트" and pj["size"] == "75호"
              and pj["recommendedAge"] == "6~9개월" and pj["aiRecognized"] is True and pj["source"] == "preset"
              and pj["photoUrl"].startswith("data:image/svg+xml"),
              "프리셋: 블루독 75호 바디슈트 → 브랜드·제품명·사이즈·추천 월령 자동 채움")
        pr2 = a.post(B + "/api/items/analyze-photo", json={"preset": "cocori-80-onesie"}).json()
        check(pr2["brand"] == "코코리" and pr2["name"] == "오가닉 우주복" and pr2["size"] == "80호"
              and pr2["recommendedAge"] == "6~9개월" and pr2["brandSlug"] == "cocori",
              "프리셋: 코코리 80호 오가닉 우주복 → 브랜드관 연결(brandSlug)까지")
        check(a.post(B + "/api/items/analyze-photo", json={"preset": "nope"}).status_code == 400, "없는 프리셋 → 400")
        r = a.post(B + "/api/items/analyze-photo", files={
            "photo": ("블루독_바디슈트.jpg", io.BytesIO(tiny_jpeg()), "image/jpeg"),
            "carePhoto": ("케어라벨_75호.jpg", io.BytesIO(tiny_jpeg()), "image/jpeg")})
        aj = r.json()
        check(r.status_code == 200 and aj["brand"] == "블루독" and aj["name"] == "바디슈트" and aj["size"] == "75호"
              and aj["recommendedAge"] == "6~9개월" and aj["source"] == "filename" and aj["aiRecognized"] is True,
              "사진 업로드(파일 이름) + 케어라벨 사진에서 사이즈 75호 자동 반영")
        check(aj["photoUrl"].startswith("/media/") and aj["carePhotoUrl"].startswith("/media/")
              and os.path.isfile(os.path.join(data_dir, "uploads", aj["photoUrl"][len("/media/"):]))
              and os.path.isfile(os.path.join(data_dir, "uploads", aj["carePhotoUrl"][len("/media/"):])),
              "AI 인식 사진·케어라벨 사진이 서버에 안전하게 저장됨")
        check(bool(aj["color"]) and len(aj["notes"]) >= 2, "업로드 이미지 분석(대표 색) + 인식 근거 notes")
        r = a.post(B + "/api/items/analyze-photo", files={"photo": ("x.txt", io.BytesIO(b"not image"), "text/plain")})
        check(r.status_code == 400, "이미지 아닌 파일 → 400")
        check(a.post(B + "/api/items/analyze-photo", json={}).status_code == 400, "사진·프리셋 없이 요청 → 400")
        check(requests.get(B + "/api/items/analyze-presets").json()["presets"][0]["id"] == "blue-dog-75-bodysuit",
              "샘플 프리셋 목록 API")
        # 원터치 옵션 + AI 인식 저장
        r = a.post(B + "/api/items", json={
            "kind": "clothes", "name": "바디슈트", "brand": "블루독", "size": "75호",
            "conditionGrade": "최상", "itemStatusType": "새상품", "boxTagStatus": "택만 있음",
            "usageCountBand": "미사용", "laundryStatus": "세탁 완료", "aiRecognized": True,
            "photo": aj["photoUrl"], "careLabelPhoto": aj["carePhotoUrl"], "brandSlug": "test-brand",
            "receivedAt": "2026-12-21", "note": "겨울 바디슈트"})
        ai_item = r.json().get("createdId")
        my_ai = [x for x in r.json().get("myItems", []) if x["id"] == ai_item][0]
        check(r.status_code == 200 and my_ai["brand"] == "블루독" and my_ai["conditionGrade"] == "최상"
              and my_ai["itemStatusType"] == "새상품" and my_ai["boxTagStatus"] == "택만 있음"
              and my_ai["usageCountBand"] == "미사용" and my_ai["laundryStatus"] == "세탁 완료"
              and my_ai["aiRecognized"] is True and my_ai["careLabelPhoto"] == aj["carePhotoUrl"]
              and my_ai["condition"] == "깨끗",
              "10초 등록: 원터치 칩 옵션·브랜드·케어라벨 사진·AI 인식 여부 저장")
        for bad_field, bad_val, label in (
                ("conditionGrade", "S", "상태 등급"), ("itemStatusType", "신품", "구분"),
                ("boxTagStatus", "박스만", "박스·택"), ("usageCountBand", "50회", "사용 횟수"),
                ("laundryStatus", "그냥", "세탁 상태")):
            rr = a.post(B + "/api/items", json={"kind": "clothes", "name": "x", "size": "75호", bad_field: bad_val})
            check(rr.status_code == 400, "허용되지 않은 %s 값 → 400" % label)
        rr = a.post(B + "/api/items", json={"kind": "clothes", "name": "x", "size": "75호", "careLabelPhoto": "/media/other/x.jpg"})
        check(rr.status_code == 400, "남의 폴더 케어라벨 사진 경로 → 400")
        # 브랜드 지표 반영
        check(a.post(B + "/api/items/%s/cert" % ai_item, json={}).status_code == 200, "10초 등록 옷 받았습니다 인증")
        check(a.post(B + "/api/items/%s/pass" % ai_item, json={"months": 2, "condition": "깨끗"}).status_code == 200, "10초 등록 옷 넘김")
        stb = requests.get(B + "/api/brands/test-brand/stats").json()
        cg = {x["label"]: x for x in stb["conditionGrades"]}
        uu = {x["label"]: x for x in stb["usageCountBands"]}
        ll = {x["label"]: x for x in stb["laundryStatuses"]}
        check(stb["conditionGradeSample"] == 1 and cg["최상"]["count"] == 1 and cg["최상"]["pct"] == 100
              and uu["미사용"]["count"] == 1 and ll["세탁 완료"]["count"] == 1 and stb["topGrade"] == "최상",
              "브랜드 지표: 상태 등급·사용 횟수·세탁 상태 분포 집계")
        stc = requests.get(B + "/api/brands/cocori/stats").json()
        check(stc["conditionGradeSample"] == 6 and sum(x["count"] for x in stc["conditionGrades"]) == 6
              and sum(x["count"] for x in stc["usageCountBands"]) == 6
              and sum(x["count"] for x in stc["laundryStatuses"]) == 6 and stc["topGrade"] == "최상",
              "브랜드 지표: 예시 브랜드 기록에도 상태 등급·사용 횟수·세탁 상태 분포")
        det3 = requests.get(B + "/api/brands/test-brand").json()
        rv0 = [x for x in det3["reviews"] if x["conditionGrade"] == "최상"]
        check(len(rv0) >= 1 and rv0[0]["laundryStatus"] == "세탁 완료" and rv0[0]["usageCountBand"] == "미사용",
              "브랜드 후기 카드에 칩 정보(등급·세탁·사용 횟수) 포함")

        print("─ 10-7. 다음 사이즈 자동 알림 ('곧 80호 필요해요')")
        al = requests.Session()
        al.post(B + "/api/auth/dev", json={})
        al.post(B + "/api/profile", json={"guardian": "알림 엄마", "baby": "알림이", "birthYm": "2026-07",
                                          "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        check(al.get(B + "/api/size-alerts").json()["alerts"] == [], "사이즈 알림 처음엔 비어 있음")
        check(requests.get(B + "/api/size-alerts").status_code == 401, "로그인 없이 사이즈 알림 조회 → 401")
        check(al.post(B + "/api/size-alerts", json={"sizes": []}).status_code == 400, "희망 사이즈 없이 등록 → 400")
        check(al.post(B + "/api/size-alerts", json={"sizes": ["999호"]}).status_code == 400, "없는 사이즈 → 400")
        check(al.post(B + "/api/size-alerts", json={"sizes": ["80호"], "categories": ["없는옷"]}).status_code == 400, "없는 카테고리 → 400")
        r = al.post(B + "/api/size-alerts", json={"sizes": ["80호"], "categories": ["바디슈트"], "seasons": ["봄/가을"], "brand": "블루독"})
        sa = r.json()
        aid = sa["createdId"]
        check(r.status_code == 200 and aid and sa["alerts"][0]["sizes"] == ["80호"] and sa["alerts"][0]["categories"] == ["바디슈트"]
              and sa["alerts"][0]["seasons"] == ["봄/가을"] and sa["alerts"][0]["brand"] == "블루독",
              "사이즈 알림 등록: 80호 · 바디슈트 · 봄/가을 · 블루독")
        seller = requests.Session()
        seller.post(B + "/api/auth/dev", json={})
        seller.post(B + "/api/profile", json={"guardian": "판매 엄마", "baby": "판매아", "birthYm": "2025-07",
                                              "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        r = seller.post(B + "/api/items", json={"kind": "clothes", "name": "바디슈트", "brand": "블루독", "size": "70호",
                                                "conditionGrade": "상", "itemStatusType": "중고", "receivedAt": "2026-12-21"})
        check(r.status_code == 200, "조건과 다른 사이즈(70호) 옷 등록")
        n0 = al.get(B + "/api/notifications").json()
        check(not any(n["kind"] == "size_alert" for n in n0["notifications"]), "사이즈가 다르면 알림 없음")
        r = seller.post(B + "/api/items", json={"kind": "clothes", "name": "바디슈트", "brand": "블루독", "size": "80호",
                                                "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음",
                                                "usageCountBand": "1~3회", "laundryStatus": "세탁 완료",
                                                "receivedAt": "2026-12-21", "note": "긴팔"})
        match_item = r.json()["createdId"]
        n1 = al.get(B + "/api/notifications").json()
        hits = [n for n in n1["notifications"] if n["kind"] == "size_alert"]
        check(len(hits) == 1 and "방금 딱 맞는 80호 바디슈트가 올라왔어요!" in hits[0]["title"] and hits[0]["refItemId"] == match_item,
              "새 옷 등록 → '방금 딱 맞는 80호 바디슈트가 올라왔어요!' 인앱 알림 생성")
        check(n1["unread"] >= 1, "알림 배지(unread) 올라감")
        sa2 = al.get(B + "/api/size-alerts").json()
        check(any(m["itemId"] == match_item for m in sa2["matches"]), "알림함에 매칭된 새 옷 목록")
        pv = al.get(B + "/api/items/%s/preview" % match_item)
        pj2 = pv.json()
        check(pv.status_code == 200 and pj2["name"] == "바디슈트" and pj2["brand"] == "블루독" and pj2["size"] == "80호"
              and pj2["conditionGrade"] == "최상" and pj2["ownerBaby"] == "판매아",
              "알림에서 매칭된 옷 미리보기(브랜드·이름·사이즈·상태 칩)")
        intr = requests.Session()
        intr.post(B + "/api/auth/dev", json={})
        intr.post(B + "/api/profile", json={"guardian": "남의 엄마", "baby": "남의아", "birthYm": "2026-02",
                                            "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        check(intr.get(B + "/api/items/%s/preview" % match_item).status_code == 404, "알림과 무관한 사람은 미리보기 404")
        check(intr.post(B + "/api/items/%s/interest" % match_item, json={}).status_code == 404, "알림과 무관한 사람은 관심 보내기 404")
        rr = al.post(B + "/api/items/%s/interest" % match_item, json={})
        check(rr.status_code == 200 and rr.json()["interested"] is True and rr.json()["notified"] is True,
              "매칭된 옷에 '받고 싶어요' → 주인에게 관심 알림")
        check(any(n["kind"] == "interest" and "관심을 보였어요" in n["title"]
                  for n in seller.get(B + "/api/notifications").json()["notifications"]),
              "주인에게 '관심을 보였어요' 알림")
        r = al.post(B + "/api/notifications/read", json={"id": hits[0]["id"]})
        check(r.status_code == 200 and any(n["id"] == hits[0]["id"] and n["read"] for n in r.json()["notifications"]),
              "알림 단건 읽음 처리")
        check(al.delete(B + "/api/size-alerts/%d" % aid).status_code == 200, "사이즈 알림 삭제")
        check(al.get(B + "/api/size-alerts").json()["alerts"] == [], "삭제 후 알림 목록 빔")
        check(al.delete(B + "/api/size-alerts/%d" % aid).status_code == 404, "이미 지운 알림 다시 삭제 → 404")

        print("─ 10-8. 포인트 응모 — 본인 인증 후 · 낙찰 때 차감")
        me_al = al.get(B + "/api/me").json()
        check(me_al["points"]["balance"] == 100 and me_al["points"]["verified"] is False, "알림 엄마: 가입 100P · 인증 전")
        r = al.post(B + "/api/items/%s/apply" % match_item, json={"points": 5})
        check(r.status_code == 403 and "인증" in r.json().get("error", ""), "본인 인증 전 응모 → 403 · 안내 문구")
        check(al.post(B + "/api/account/verify", json={}).status_code == 400, "본인 인증 확인 체크 없음 → 400")
        r = al.post(B + "/api/account/verify", json={"confirm": True})
        me_al = r.json()
        check(r.status_code == 200 and me_al["profile"]["verified"] is True and me_al["profile"]["verifiedAt"], "본인 인증 완료")
        v_at = me_al["profile"]["verifiedAt"]
        r = al.post(B + "/api/account/verify", json={"confirm": True})
        check(r.status_code == 200 and r.json()["profile"]["verifiedAt"] == v_at, "본인 인증은 한 번만 기록")
        check(al.post(B + "/api/items/%s/apply" % match_item, json={"points": 0}).status_code == 400, "응모 0P → 400")
        check(al.post(B + "/api/items/%s/apply" % match_item, json={"points": 21}).status_code == 400, "응모 상한(20P) 밖 → 400")
        check(al.post(B + "/api/items/%s/apply" % match_item, json={"points": 500}).status_code == 400, "가진 포인트보다 많이 → 400")
        check(al.post(B + "/api/items/%s/apply" % match_item, json={}).status_code == 400, "응모 포인트 없음 → 400")
        check(seller.post(B + "/api/items/%s/apply" % match_item, json={"points": 5}).status_code == 400, "내가 올린 옷에는 응모 → 400")
        r = al.post(B + "/api/items/%s/apply" % match_item, json={"points": 10})
        aj = r.json()
        check(r.status_code == 200 and aj["application"]["points"] == 10 and aj["application"]["status"] == "applied", "포인트 응모 저장")
        check(aj["points"]["balance"] == 100, "응모 시점에는 차감하지 않음")
        pv_al = al.get(B + "/api/items/%s/preview" % match_item).json()
        check(pv_al["myApplication"]["points"] == 10 and pv_al["myPoints"] == 100 and pv_al["verified"] is True,
              "미리보기에 내 응모·내 포인트·본인 인증 여부")
        pv_seller = seller.get(B + "/api/items/%s/preview" % match_item).json()
        check(len(pv_seller["applications"]) == 1 and pv_seller["applications"][0]["points"] == 10
              and pv_seller["applications"][0]["status"] == "applied", "주인 미리보기에 받은 응모 목록")
        check(any(n["kind"] == "apply" and "새 응모" in n["title"] for n in seller.get(B + "/api/notifications").json()["notifications"]),
              "주인에게 새 응모 알림")
        # 두 번째 응모자
        al.post(B + "/api/size-alerts", json={"sizes": ["80호"], "categories": ["바디슈트"], "brand": "블루독"})
        al2 = requests.Session()
        al2.post(B + "/api/auth/dev", json={})
        al2.post(B + "/api/profile", json={"guardian": "둘째 엄마", "baby": "알림이2", "birthYm": "2026-07",
                                              "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        check(al2.post(B + "/api/size-alerts", json={"sizes": ["80호"], "categories": ["바디슈트"], "brand": "블루독"}).status_code == 200,
              "두 번째 응모자 사이즈 알림 등록")
        r = seller.post(B + "/api/items", json={"kind": "clothes", "name": "바디슈트", "brand": "블루독", "size": "80호",
                                                  "conditionGrade": "상", "itemStatusType": "중고", "receivedAt": "2026-12-22"})
        item2 = r.json()["createdId"]
        al2.post(B + "/api/account/verify", json={"confirm": True})
        r = al2.post(B + "/api/items/%s/apply" % item2, json={"points": 15})
        check(r.status_code == 200 and r.json()["points"]["balance"] == 100, "두 번째 응모자 15P 응모(아직 차감 없음)")
        r = al.post(B + "/api/items/%s/apply" % item2, json={"points": 7})
        check(r.status_code == 200 and r.json()["points"]["balance"] == 100, "첫 번째 응모자도 같은 옷에 7P 응모(차감 없음)")
        pv_s2 = seller.get(B + "/api/items/%s/preview" % item2).json()
        check(len(pv_s2["applications"]) == 2 and pv_s2["applications"][0]["points"] == 15
              and pv_s2["applications"][1]["points"] == 7, "받은 응모는 높은 포인트 순")
        app2_id = pv_s2["applications"][0]["id"]
        check(al.post(B + "/api/items/%s/applications/%d/accept" % (item2, app2_id)).status_code == 403, "주인이 아니면 낙찰 → 403")
        r = seller.post(B + "/api/items/%s/applications/%d/accept" % (item2, app2_id))
        check(r.status_code == 200 and r.json()["won"]["points"] == 15, "주인이 한 응모를 낙찰")
        al2_me = al2.get(B + "/api/me").json()
        check(al2_me["points"]["balance"] == 85 and al2_me["points"]["ledger"][0]["reason"] == "apply_win"
              and al2_me["points"]["ledger"][0]["delta"] == -15, "낙찰 시 응모 포인트 차감(100 → 85)")
        check(any(a["status"] == "won" for a in al2_me["points"]["applications"]), "낙찰된 응모는 won")
        al_me = al.get(B + "/api/me").json()
        check(al_me["points"]["balance"] == 100 and any(a["status"] == "lost" for a in al_me["points"]["applications"]),
              "다른 응모는 미낙첨 · 포인트는 그대로")
        check(seller.post(B + "/api/items/%s/applications/%d/accept" % (item2, app2_id)).status_code == 400, "이미 낙찰된 응모 다시 낙찰 → 400")
        check(any(n["kind"] == "win" and "낙찰" in n["title"] for n in al2.get(B + "/api/notifications").json()["notifications"]), "낙찰 알림")
        check(al.post(B + "/api/items/%s/apply" % item2, json={"points": 5}).status_code == 400, "이미 낙찰된 옷에 다시 응모 → 400")
        check(al2.post(B + "/api/items/%s/applications/%d/cancel" % (item2, app2_id)).status_code == 400, "이미 낙찰된 응모 취소 → 400")
        # 낙찰 전 응모 취소 — 새 옷 하나 더
        r = seller.post(B + "/api/items", json={"kind": "clothes", "name": "바디슈트", "brand": "블루독", "size": "80호",
                                                  "conditionGrade": "상", "itemStatusType": "중고", "receivedAt": "2026-12-22"})
        item3 = r.json()["createdId"]
        r = al.post(B + "/api/items/%s/apply" % item3, json={"points": 7})
        app3_id = r.json()["application"]["id"]
        r = al.post(B + "/api/items/%s/applications/%d/cancel" % (item3, app3_id))
        check(r.status_code == 200 and any(a["status"] == "cancelled" for a in r.json()["points"]["applications"])
              and r.json()["points"]["balance"] == 100, "낙찰 전 응모 취소 → 차감 없음")
        # 관리자 요약에 포인트 통계
        adm = requests.get(B + "/api/admin/summary", headers={"X-Admin-Key": ADMIN_KEY}).json()
        check(adm["applications"] >= 4 and adm["applicationsWon"] == 1 and adm["pointsSpent"] == 15
              and adm["verifiedProfiles"] >= 2 and adm["pointsIssued"] >= 100, "관리자 요약에 발행·차감·응모·인증 통계")

        print("─ 10-9. 후기 사진 브랜드 사용 동의 — 기본 막음 · 얼굴 가려짐 기본 허용 · 선택 동의 · 철회")
        photo0 = requests.get(B + "/api/admin/summary", headers={"X-Admin-Key": ADMIN_KEY}).json()
        cfgp = requests.get(B + "/api/config").json().get("photoRules") or {}
        check(cfgp.get("defaultBlocked") is True and cfgp.get("faceHiddenDefaultAllowed") is True
              and cfgp.get("consentOptional") is True and cfgp.get("revocable") is True
              and "협찬 브랜드" in (cfgp.get("consentText") or ""),
              "설정: 사진 동의 규칙 (기본 막힘 · 얼굴 가려짐 기본 허용 · 선택 동의 · 철회 가능)")
        pcu = requests.Session()
        pcu.post(B + "/api/auth/dev", json={})
        pcu.post(B + "/api/profile", json={"guardian": "사진 엄마", "baby": "사진아", "birthYm": "2026-03",
                                            "sex": "여아", "privacyConsent": True, "guardianConsent": True})
        r = pcu.post(B + "/api/items", json={"kind": "clothes", "name": "사진 인증 옷", "brandSlug": "test-brand",
                                            "size": "80호", "receivedAt": "2026-12-22"})
        pitem = r.json()["createdId"]
        r = pcu.post(B + "/api/photos", files={"photo": ("baby1.jpg", io.BytesIO(tiny_jpeg((196, 120, 80))), "image/jpeg")})
        pphoto = r.json()["url"]
        r = pcu.post(B + "/api/items/%s/cert" % pitem, json={"photo": pphoto})
        pme = r.json()
        check(r.status_code == 200 and pme["photoConsents"][0]["itemId"] == pitem
              and pme["photoConsents"][0]["status"] == "blocked" and pme["photoConsents"][0]["brandUsable"] is False,
              "기본은 막힘: 사진 인증(얼굴 나옴·동의 없음) → blocked · 브랜드 사용 불가")
        check(pme["photoConsentSummary"]["photoTotal"] == 1 and pme["photoConsentSummary"]["photoBlocked"] == 1
              and pme["photoConsentSummary"]["photoBrandUsable"] == 0, "마이페이지 사진 동의 요약 카운트")

        def brand_review(name):
            det = requests.get(B + "/api/brands/test-brand").json()
            hits = [x for x in det["reviews"] if (not x.get("example")) and x.get("itemName") == name]
            return hits[0] if hits else None

        def brand_photos_page(brand_name="테스트 브랜드 수정"):
            s = requests.Session()
            s.get(B + "/brand?key=test-brand-key&name=" + quote(brand_name))
            return s.get(B + "/api/brand/photos")

        check(requests.get(B + "/api/brand/photos").status_code == 403, "브랜드 인증 없이 /api/brand/photos → 403")
        rv = brand_review("사진 인증 옷")
        check(rv is not None and rv["photo"] is None and rv["photoAllowed"] is False and rv["photoStatus"] == "blocked",
              "동의 없이는 브랜드 쪽에 사진이 안 보임 (브랜드관 후기 photo=null · blocked)")
        bp = brand_photos_page().json()
        check(bp["ok"] and bp["usable"] == 0 and bp["blocked"] == 1 and bp["photos"] == []
              and "동의된 사진만" in (bp.get("note") or ""), "브랜드 화면 사진 목록에 동의 없는 사진 없음 (개수·안내만)")

        r = pcu.post(B + "/api/items/%s/photo-consent" % pitem, json={"faceHidden": True, "brandUseConsent": False})
        pcj = r.json().get("photoConsent") or {}
        check(r.status_code == 200 and pcj.get("status") == "face_hidden" and pcj.get("brandUsable") is True,
              "얼굴 가려진 사진은 기본 허용 (faceHidden → face_hidden · brandUsable)")
        rv = brand_review("사진 인증 옷")
        check(rv["photo"] == pphoto and rv["photoAllowed"] is True and rv["photoStatus"] == "face_hidden",
              "얼굴 가려진 사진은 브랜드 쪽에 보임")
        bp = brand_photos_page().json()
        check(bp["usable"] == 1 and bp["faceHidden"] == 1 and len(bp["photos"]) == 1
              and bp["photos"][0]["photo"] == pphoto and bp["photos"][0]["status"] == "face_hidden",
              "브랜드 화면 사진 목록: 얼굴 가려짐 1장")

        r = pcu.post(B + "/api/items/%s/photo-consent" % pitem, json={"faceHidden": False, "brandUseConsent": True})
        pcj = r.json().get("photoConsent") or {}
        check(r.status_code == 200 and pcj.get("status") == "consented" and pcj.get("brandUsable") is True
              and pcj.get("consentAt"), "얼굴 노출 사진 + 선택 동의 체크 → consented · 동의 시각 기록")
        rv = brand_review("사진 인증 옷")
        check(rv["photo"] == pphoto and rv["photoStatus"] == "consented", "동의한 얼굴 노출 사진은 브랜드 쪽에 보임")
        bp = brand_photos_page().json()
        check(bp["usable"] == 1 and bp["consented"] == 1 and bp["photos"][0]["status"] == "consented",
              "브랜드 화면 사진 목록: 동의 1장")

        check(requests.post(B + "/api/items/%s/photo-consent" % pitem, json={"faceHidden": True}).status_code == 401,
              "로그인 없이 사진 동의 변경 → 401")
        check(a.post(B + "/api/items/%s/photo-consent" % pitem, json={"faceHidden": True}).status_code == 404,
              "남의 옷 사진 동의 변경 → 404")
        check(a.post(B + "/api/items/%s/photo-consent/revoke" % pitem).status_code == 404, "남의 옷 사진 동의 철회 → 404")

        r = pcu.post(B + "/api/items/%s/photo-consent/revoke" % pitem)
        pcj = r.json().get("photoConsent") or {}
        check(r.status_code == 200 and r.json().get("revoked") is True and pcj.get("status") == "revoked"
              and pcj.get("brandUsable") is False and pcj.get("revokedAt"),
              "동의 철회 → revoked · 철회 시각 기록 · 브랜드 사용 불가")
        rv = brand_review("사진 인증 옷")
        check(rv["photo"] is None and rv["photoAllowed"] is False and rv["photoStatus"] == "revoked",
              "철회 후 브랜드 쪽 사진이 바로 막힘")
        bp = brand_photos_page().json()
        check(bp["usable"] == 0 and bp["blocked"] == 1 and bp["revoked"] == 1 and bp["photos"] == [],
              "철회 후 브랜드 화면 사진 목록에서 빠짐 (revoked 카운트)")

        # 넘김 후기 저장만으로는 철회가 풀리지 않는다 · 넘김 시트에서 얼굴 가려짐을 고르면 기본 허용으로 돌아온다
        r = pcu.post(B + "/api/items/%s/pass" % pitem, json={"months": 2, "condition": "깨끗", "comment": "폭신해요",
                                                            "faceHidden": False, "brandUseConsent": False})
        check(r.status_code == 200 and r.json()["photoConsents"][0]["status"] == "revoked",
              "넘김 후기 저장만으로는 철회가 풀리지 않음")
        r = pcu.post(B + "/api/items/%s/pass" % pitem, json={"months": 2, "condition": "깨끗", "comment": "폭신해요",
                                                            "faceHidden": True, "brandUseConsent": False})
        check(r.status_code == 200 and r.json()["photoConsents"][0]["status"] == "face_hidden",
              "넘김 후기 시트에서 얼굴 가려짐 선택 → 기본 허용")
        rv = brand_review("사진 인증 옷")
        check(rv["photo"] == pphoto and rv["photoStatus"] == "face_hidden", "넘김 후기 시트 설정도 인증 사진 동의에 반영")

        # 두 번째 사진: 인증할 때 바로 선택 동의 체크
        r = pcu.post(B + "/api/items", json={"kind": "clothes", "name": "동의 인증 옷", "brandSlug": "test-brand",
                                             "size": "80호", "receivedAt": "2026-12-22"})
        pitem2 = r.json()["createdId"]
        r = pcu.post(B + "/api/photos", files={"photo": ("baby2.jpg", io.BytesIO(tiny_jpeg((80, 160, 120))), "image/jpeg")})
        pphoto2 = r.json()["url"]
        r = pcu.post(B + "/api/items/%s/cert" % pitem2,
                     json={"photo": pphoto2, "faceHidden": False, "brandUseConsent": True})
        pc2 = [x for x in r.json()["photoConsents"] if x["itemId"] == pitem2][0]
        check(r.status_code == 200 and pc2["status"] == "consented" and pc2["brandUsable"] is True and pc2["consentAt"],
              "받음 인증 시트에서 선택 동의 체크 → consented")
        r = pcu.post(B + "/api/items", json={"kind": "clothes", "name": "사진 없는 옷", "brandSlug": "test-brand", "size": "80호"})
        pitem3 = r.json()["createdId"]
        pcu.post(B + "/api/items/%s/cert" % pitem3, json={})
        check(pcu.post(B + "/api/items/%s/photo-consent" % pitem3, json={"faceHidden": True}).status_code == 400,
              "받음 인증 사진이 없는 옷은 사진 동의 변경 → 400")
        check(pcu.post(B + "/api/items/%s/photo-consent/revoke" % pitem3).status_code == 400,
              "받음 인증 사진이 없는 옷은 사진 동의 철회 → 400")

        adm_sum = requests.get(B + "/api/admin/summary", headers={"X-Admin-Key": ADMIN_KEY}).json()
        check(adm_sum["photoTotal"] - photo0["photoTotal"] == 2
              and adm_sum["photoFaceHidden"] - photo0["photoFaceHidden"] == 1
              and adm_sum["photoConsented"] - photo0["photoConsented"] == 1
              and adm_sum["photoBrandUsable"] - photo0["photoBrandUsable"] == 2
              and adm_sum["photoRevoked"] == photo0["photoRevoked"],
              "관리자 요약: 사진 동의 현황 (얼굴 가려짐 1 · 동의 1 · 사용 가능 2)")

        r = pcu.post(B + "/api/photo-consents/revoke")
        check(r.status_code == 200 and r.json().get("revokedCount") == 2
              and all(x["status"] == "revoked" for x in r.json()["photoConsents"]),
              "마이페이지 전체 철회 → 2장 모두 revoked")
        det = requests.get(B + "/api/brands/test-brand").json()
        real_photos = [x for x in det["reviews"] if not x.get("example") and x.get("itemName") in ("사진 인증 옷", "동의 인증 옷")]
        check(len(real_photos) == 2 and all(x["photo"] is None and x["photoStatus"] == "revoked" for x in real_photos),
              "전체 철회 후 브랜드관 후기 사진 모두 막힘")
        bp = brand_photos_page().json()
        check(bp["usable"] == 0 and bp["revoked"] == 2 and bp["photos"] == [], "전체 철회 후 브랜드 화면 사진 목록 비어 있음")
        adm_sum = requests.get(B + "/api/admin/summary", headers={"X-Admin-Key": ADMIN_KEY}).json()
        check(adm_sum["photoRevoked"] - photo0["photoRevoked"] == 2
              and adm_sum["photoBrandUsable"] == photo0["photoBrandUsable"]
              and adm_sum["photoTotal"] - photo0["photoTotal"] == 2,
              "관리자 요약: 철회 카운트 반영")

        r = pcu.post(B + "/api/items/%s/photo-consent" % pitem2, json={"faceHidden": False, "brandUseConsent": True})
        pcj = r.json().get("photoConsent") or {}
        check(r.status_code == 200 and pcj.get("status") == "consented" and pcj.get("revokedAt") is None,
              "다시 동의 체크 → 철회 해제 · consented")
        check(len(r.json().get("photoConsents") or []) == 2, "마이페이지 사진 동의 목록은 사진 있는 옷만 (2장)")
        bp_ex = brand_photos_page("코코리").json()
        check(bp_ex["usable"] == bp_ex["example"] and bp_ex["usable"] > 0
              and all(p["example"] for p in bp_ex["photos"]), "예시 브랜드 사진은 예시 표시로 기본 허용")

        print("─ 10-10. 2트랙 샘플 — B급·샘플 나눔 / 신제품 테스트 + 재판매 금지 동의")
        ld = requests.get(B + "/api/load").json()
        trk = {s["id"]: s.get("track") for s in ld["samples"]}
        check(sum(1 for v in trk.values() if v == "b-grade") == 4 and sum(1 for v in trk.values() if v == "testbed") == 12,
              "샘플 트랙 태그: B급·샘플 나눔 4 · 신제품 테스트 12")
        bg = [s for s in ld["samples"] if s.get("track") == "b-grade"]
        check(all(("KC 인증" in s["note"]) and ("라벨 컷" in s["note"]) and ("되팔기 금지" in s["note"]) for s in bg),
              "B급 샘플 안내: KC 인증 완료 · 라벨 컷 허용 · 되팔기 금지")
        check(any("촬영" in s["name"] for s in bg) and any("이월" in s["name"] for s in bg)
              and any("미세 오염" in s["name"] for s in bg) and any("실밥" in s["name"] for s in bg),
              "B급 샘플 유형: 촬영용 · 미세 오염 · 실밥 · 라벨 미스 · 이월 재고")
        check(all("친환경" not in (s.get("note", "") + s.get("name", "")) for s in ld["samples"]),
              "샘플 문구에 '친환경' 과장 표현 없음")
        u = requests.Session()
        u.post(B + "/api/auth/dev", json={})
        u.post(B + "/api/profile", json={"guardian": "트랙 엄마", "baby": "트랙이", "birthYm": "2026-10", "sex": "남아",
                                        "privacyConsent": True, "guardianConsent": True, "brandConsent": True})
        r = u.post(B + "/api/samples/s13/apply", json={"brandConsent": True, "shippingConsent": True})
        check(r.status_code == 400 and "재판매" in r.json().get("error", ""), "B급·샘플 나눔: 재판매 금지 동의 없으면 400")
        r = u.post(B + "/api/samples/s13/apply", json={"brandConsent": True, "noResaleConsent": True})
        check(r.status_code == 400, "B급·샘플 나눔도 샘플 배송 동의 없으면 400")
        r = u.post(B + "/api/samples/s13/apply", json={"brandConsent": True, "shippingConsent": True, "noResaleConsent": True})
        check(r.status_code == 200 and r.json()["samples"]["s13"]["appliedAt"], "B급·샘플 나눔: 재판매 금지 동의 체크 후 신청")
        r = u.post(B + "/api/samples/s2/apply", json={"brandConsent": True, "shippingConsent": True})
        check(r.status_code == 200 and r.json()["samples"]["s2"]["appliedAt"], "신제품 테스트 신청은 재판매 동의 없이 기존대로")
        r = u.post(B + "/api/items", json={"kind": "clothes", "name": "간편 기부 테스트 옷", "size": "70호",
                                           "note": "[간편 기부] 당근 대신 나눔", "listingMode": "donate"})
        check(r.status_code == 200 and any(it["name"] == "간편 기부 테스트 옷" and it["note"].startswith("[간편 기부]")
                                           for it in r.json()["myItems"]), "간편 기부 등록: 기존 등록 API와 호환(메모 접두 태그)")
        brs = requests.Session()
        brs.get(B + "/brand?key=test-brand-key")
        r = brs.post(B + "/api/brand/campaign", json={"title": "B급 나눔 캠페인", "band": "0~3개월", "grade": "any", "count": 1,
                                                    "track": "b-grade", "safetyConfirmed": True, "closeAt": "2027-02-01"})
        check(r.status_code == 200 and r.json().get("track") == "b-grade", "브랜드 캠페인: 2트랙(track) 지정 보내기")
        check("B급·촬영 샘플 나눔" in brs.get(B + "/brand?key=test-brand-key").text
              and "신제품 출시 전 테스트베드" in brs.get(B + "/brand?key=test-brand-key").text,
              "브랜드 페이지 HTML: 2트랙 안내 반영")

        print("─ 10-11. 브랜드 스토리 — /story · /story/en 전용 페이지 · 확정 전문 · 금지어 0건")
        home = requests.get(B + "/").text
        check("브랜드 스토리" in home and BRAND_STORY_SUB in home, "홈페이지에 브랜드 스토리 요약 카드 제목·부제")
        check(BRAND_STORY_BODY not in home, "확정 전문은 홈이 아닌 전용 /story 페이지에만 싣는다")
        check(all(line in home for line in BRAND_STORY_PEEK), "요약 카드 핵심 2줄 — 새 카피 그대로")
        check(BRAND_STORY_PEEK[1].replace(" ", "") in BRAND_STORY_BODY.replace("\n", "").replace(" ", "")
              and BRAND_STORY_PEEK[0] not in BRAND_STORY_BODY,
              "요약 카드 맺음은 확정 전문 그대로 · 본문 문장은 새 요약 카피")
        check(OLD_STORY_SUB not in home, "홈: 예전 부제('예전에 본 기사 하나에서 시작했습니다.') 제거")
        check('id="storyOpenBtn" data-act="story-open" href="/story"' in home,
              "홈·랜딩 요약 카드 '전체 이야기 읽기' → /story 링크")
        check(home.count('class="pivot-card ') == 2 and all(x in home for x in ("트랙 1 · 엄마 → 후배 엄마", "간편 기부 · 릴레이", "트랙 2 · 기업 → 엄마", "기업 샘플 · 테스트")),
              "홈 #pivotSec: 3장 → 2트랙 카드 2장 (트랙 1 엄마→후배 엄마 · 트랙 2 기업→엄마)")
        check("입구 · 간편 기부" not in home and "트랙 1 · B급·샘플 나눔" not in home and "트랙 2 · 신제품 테스트" not in home,
              "홈: 예전 3장 트랙 문구 제거")
        check("function storyCardHtml()" in home and "return heroHtml + pivotHtml + storyCardHtml() +" in home,
              "홈: 요약 카드를 #pivotSec 바로 아래·탐색 피드(#feedSec) 위에 배치")
        check("'</ul></div>' +\n      storyCardHtml() +" in home, "랜딩(viewLogin): 같은 요약 카드가 /story 로 이어짐")
        check('<a class="set-guide-row" data-act="story-open" href="/story">' in home, "설정 › 안내: 브랜드 스토리 행 → /story")
        check("function sheetStory()" not in home and 'id="storyFull"' not in home, "기존 스토리 바텀시트 제거 — 전용 /story 페이지로 통일")

        st = requests.get(B + "/story")
        check(st.status_code == 200 and st.headers.get("Content-Type", "").startswith("text/html"), "/story → 200 HTML (로그인 없이 열람)")
        sh = st.text
        for sec_id, label in (("secHero", "히어로"), ("secPhilosophy", "Philosophy"), ("secIdentity", "Brand Identity"), ("secVision", "Vision")):
            check(('id="%s"' % sec_id) in sh, "/story 4단 섹션 존재 — %s (#%s)" % (label, sec_id))
        check('id="heroTitle"' in sh and "버릴 것 없는" in sh and BRAND_STORY_SUB in sh and OLD_STORY_SUB not in sh,
              "/story 히어로: 슬로건 '버릴 것 없는 육아' · 새 부제 (예전 부제 제거)")
        check("CANDIDATE" not in sh and "가칭" not in sh and "최종 슬로건" not in sh, "/story 히어로: 내부 메모(가칭·후보·최종 슬로건 확정 전) 없음")
        check("아이를 사랑하는 마음으로" in sh and "다음 아이에게 닿는 이어짐" in sh, "/story 히어로: 2줄 요약")
        paras = phil_paragraphs(sh)
        check(len(paras) == 10, "/story Philosophy: <p> 문단 10개 그대로")
        check(squash_ws("\n\n".join(paras)) == squash_ws(BRAND_STORY_BODY.replace("**", "")),
              "/story Philosophy: 확정 전문 10문단 글자 단위 일치 (%d자)" % len(BRAND_STORY_BODY))
        check("<strong>지금의 내가 실제로 할 수 있는 일</strong>" in sh and "**" not in sh,
              "/story: **지금의 내가 실제로 할 수 있는 일** → <strong> 굵게 (별표 없음)")
        check(sh.count("<strong>") == 1, "/story: 굵게 표시는 한 곳만")
        for tag in ("시작", "현실의 질문", "우리가 찾은 답"):
            check((">" + tag + "<") in sh, "/story Philosophy 카드 소제목 — %s" % tag)
        check('id="philStart"' in sh and 'id="philQuestion"' in sh and 'id="philAnswer"' in sh,
              "/story Philosophy 3카드 (시작 · 현실의 질문 · 우리가 찾은 답)")
        check("이름에 담은 뜻" in sh and "베베 릴레이" in sh and "<svg" in sh and sh.count('class="id-mini') == 2,
              "/story Brand Identity: 이름의 의미 + 인라인 SVG 심볼 + 베베·릴레이 두 카드")
        check("로고 최종안 준비 중" not in sh and "임시 프리뷰" not in sh and "id-note" not in sh,
              "/story Brand Identity: 미완성 문구(로고 최종안 준비 중 · 임시 프리뷰) 삭제")
        for flow in ("트랙 1 · 엄마 → 후배 엄마", "간편 기부 · 릴레이", "트랙 2 · 기업 → 엄마", "기업 샘플 · 테스트"):
            check(flow in sh, "/story Vision 플로우 카드 — %s" % flow)
        check(sh.count('class="flow-card') == 2 and 'id="flowEntry"' not in sh and sh.count('id="flowTrack') == 2,
              "/story Vision: 플로우 카드 2장으로 재정리 (트랙 1 · 트랙 2)")
        check('id="ctaStart" href="/"' in sh and 'id="ctaBrand" href="/"' in sh
              and "베베 릴레이 시작하기" in sh and "브랜드·협찬 문의" in sh, "/story CTA 2개: 시작하기 · 브랜드·협찬 문의 → /")
        check('id="langSwitch" href="/story/en"' in sh and 'id="backHome" href="/"' in sh
              and "← 홈으로" in sh and 'class="top-brand" href="/"' in sh,
              "/story 헤더: ← 홈으로 · 로고(/ 링크) · EN 전환 버튼(/story/en)")
        check(all(t in sh for t in ("#FAF7EE", "#1E2028", "#3B57D9", "#9BE0D3", "#C3BCF7", "#F5E453", "Pretendard Variable")),
              "/story: 팝 스티커 디자인 가이드 토큰 유지 (크림·차콜·코발트·스티커·Pretendard)")
        check("Playfair" not in sh and "Georgia" not in sh and "serif" not in sh.lower().replace("sans-serif", ""),
              "/story: 다크·세리프 신규 도입 없음")
        bad = [w for w in FORBIDDEN_WORDS if w in sh]
        check(not bad, "/story: 금지어 0건 (%s)" % ", ".join(FORBIDDEN_WORDS))

        en = requests.get(B + "/story/en")
        check(en.status_code == 200 and en.headers.get("Content-Type", "").startswith("text/html"),
              "/story/en → 200 HTML (로그인 없이 열람)")
        eh = en.text
        for sec_id in ("secHero", "secPhilosophy", "secIdentity", "secVision"):
            check(('id="%s"' % sec_id) in eh, "/story/en 4단 섹션 존재 (#%s)" % sec_id)
        check('lang="en"' in eh and "Waste Nothing." in eh and "Pass It On." in eh,
              "/story/en 히어로: 슬로건 'Waste Nothing. Pass It On.'")
        check(BRAND_STORY_EN_SUB in eh and "It all began with one article" not in eh,
              "/story/en 히어로: 새 부제 (A precious child at forty-six …) · 예전 문장 제거")
        eparas = phil_paragraphs(eh)
        check(len(eparas) == 10, "/story/en Philosophy: 문단 10개 그대로")
        check(squash_ws("\n\n".join(eparas)) == squash_ws(EN_STORY_BODY.replace("**", "")),
              "/story/en Philosophy: 확정 10문단 영문 글자 단위 일치 (%d자)" % len(EN_STORY_BODY))
        check("<strong>what can I actually do, right now</strong>" in eh and eh.count("<strong>") == 1,
              "/story/en: 강조 문구 굵게 (한 곳)")
        for kw in ("forty-six", "three long years", "cloth diapers", "test market", "pre-launch".title()):
            check(kw.lower() in eh.lower(), "/story/en 핵심 서사 포함 — %s" % kw)
        check("Final logo coming soon" not in eh and "temporary preview" not in eh.lower() and "id-note" not in eh,
              "/story/en Brand Identity: 미완성/임시 로고 문구 삭제")
        for flow in ("Track 1 · Parent → Next Parent", "Parent-to-Parent Relay &amp; Easy Giving",
                     "Track 2 · Brand → Parent", "Brand Samples &amp; Pre-Launch Testbed"):
            check(flow in eh, "/story/en Vision 플로우 카드 — %s" % flow)
        check(eh.count('class="flow-card') == 2 and eh.count('class="id-mini') == 2,
              "/story/en: 플로우 카드 2장 · 베베/릴레이 두 카드")
        check('id="ctaStart" href="/"' in eh and 'id="ctaBrand" href="/"' in eh
              and "Start with Bebe Relay" in eh and "Brand &amp; Sponsorship Inquiries" in eh, "/story/en CTA 2개")
        check('id="langSwitch" href="/story"' in eh and 'id="backHome" href="/"' in eh and "← Home" in eh
              and 'class="top-brand" href="/"' in eh, "/story/en 헤더: ← Home · 로고(/ 링크) · KR 전환 버튼(/story)")
        check(all(t in eh for t in ("#FAF7EE", "#1E2028", "#3B57D9", "#9BE0D3", "#C3BCF7", "#F5E453", "Pretendard Variable")),
              "/story/en: 팝 스티커 디자인 가이드 토큰 유지")
        bad = [w for w in FORBIDDEN_WORDS if w in eh]
        check(not bad, "/story/en: 한국어 금지어 0건")
        bad = [w for w in EN_FORBIDDEN_WORDS if w.lower() in eh.lower()]
        check(not bad, "/story/en: 영문 금지어 0건 (%s)" % ", ".join(EN_FORBIDDEN_WORDS))
        check("eco-friendly" not in eh.lower() and "greenwash" not in eh.lower(),
              "/story/en: 과장 환경 표현(eco-friendly·greenwashing) 없음")

        brand_html = requests.get(B + "/brand?key=test-brand-key").text
        for label, html in (("홈페이지", home), ("스토리 페이지", sh), ("영문 스토리", eh), ("브랜드 포털", brand_html)):
            bad = [w for w in FORBIDDEN_WORDS if w in html]
            check(not bad, "%s: 금지어 0건 (%s)" % (label, ", ".join(FORBIDDEN_WORDS)))
        check("트랙 2 · 유형 A · 기업 샘플 나눔" in brand_html and "트랙 2 · 유형 B · 신제품 테스트베드" in brand_html
              and "트랙 1 · 엄마 → 후배 엄마" in brand_html and "두 유형 모두" in brand_html,
              "브랜드 포털: 두 유형 모두 트랙 2 · 기업 → 엄마 안에서 운영됨을 안내")
        check('value="b-grade"' in brand_html and 'value="testbed"' in brand_html and "track: el('track').value" in brand_html,
              "브랜드 캠페인 폼: 트랙 값 계약(b-grade / testbed) 유지")
        check("베베 릴레이 브랜드 스토리 읽기" in brand_html and 'href="/story"' in brand_html,
              "브랜드 포털 하단: 브랜드 스토리 링크 → /story")
        check('href="/story/en"' in brand_html, "브랜드 포털 하단: English story 링크 → /story/en")

        print("─ 10-12. 29CM 스타일 브랜드관 — 쇼케이스 데이터·찜 토글·포털 꾸미기·금지어")
        bl = requests.get(B + "/api/brands").json()["brands"]
        coc = [b for b in bl if b["slug"] == "cocori"][0]
        check(coc["nameEn"] == "COCORI" and "\n" in coc["tagline"] and len(coc["tagline"].split("\n")) == 2,
              "브랜드 목록: 영문명·2줄 철학 소개")
        check(coc["heroColor"].startswith("#") and len(coc["heroColor"]) == 7 and isinstance(coc["heroImage"], str)
              and bool(coc["storyTitle"]) and bool(coc["storyBody"]) and len(coc["materials"]) >= 3,
              "브랜드 목록: 히어로 컬러·룩북 제목/본문·소재 키워드")
        check(isinstance(coc["likesCount"], int) and coc["likesCount"] >= 1 and coc["liked"] is False
              and coc["sampleCount"] == 3 and coc["openSampleCount"] == 3 and bool(coc["nextCloseAt"]),
              "브랜드 목록: 찜 수·진행 샘플 수·가장 가까운 마감일")
        det2 = requests.get(B + "/api/brands/cocori").json()
        sm = det2["samples"]
        check(len(sm) == 3 and all(s["track"] == "testbed" and s["trackLabel"] == "신제품 테스트베드" for s in sm)
              and sm[0]["closeAt"] == "2027-01-18" and sm[0]["dday"] >= 0 and sm[0]["sampleId"] == "s5",
              "브랜드 상세: 트랙 2 샘플 목록 — 마감 임박 순·D-day")
        check(any(i["name"] == "기모 우주복" for i in det2["relayItems"]) and det2["brand"]["relayItemCount"] >= 2,
              "브랜드 상세: 관련 릴레이 아이템 모아보기")
        check(det2["brand"]["storyTitle"].startswith("2026 WINTER") and len(det2["brand"]["storyBody"]) > 100
              and det2["brand"]["materials"] and "websiteUrl" in det2["brand"],
              "브랜드 상세: 룩북 제목·스토리 본문·소재 키워드·웹사이트 필드")

        anon = requests.Session()
        base_likes = coc["likesCount"]
        r = anon.post(B + "/api/brands/cocori/like")
        check(r.status_code == 200 and r.json()["liked"] is True and r.json()["likesCount"] == base_likes + 1,
              "찜 토글: 익명 세션 → liked true · 카운트 +1")
        check(requests.get(B + "/api/brands/cocori").json()["brand"]["likesCount"] == base_likes + 1
              and requests.Session().get(B + "/api/brands/cocori").json()["brand"]["liked"] is False,
              "찜 카운트는 모두에게 반영 · 다른 기기는 liked false")
        r = anon.post(B + "/api/brands/cocori/like")
        check(r.json()["liked"] is False and r.json()["likesCount"] == base_likes, "찜 토글 다시 누르면 취소·원복")
        check(requests.post(B + "/api/brands/nope/like").status_code == 404, "없는 브랜드 찜 → 404")
        r = a.post(B + "/api/brands/cocori/like")
        check(r.status_code == 200 and r.json()["liked"] is True and r.json()["likesCount"] == base_likes + 1,
              "찜 토글: 로그인 사용자 → 사용자 키로 따로 반영")
        a.post(B + "/api/brands/cocori/like")

        pg = requests.get(B + "/brands/cocori")
        check(pg.status_code == 200 and 'id="brandPage"' in pg.text and 'id="bHero"' in pg.text
              and 'id="bCampaign"' in pg.text and 'id="bLookbook"' in pg.text and 'id="bSamples"' in pg.text,
              "GET /brands/cocori → 브랜드관 페이지 200 (히어로·캠페인·룩북·샘플 4단)")
        check("#FAF7EE" in pg.text and "#1E2028" in pg.text and "#3B57D9" in pg.text
              and "Pretendard Variable" in pg.text and "min-height: 42px" in pg.text,
              "브랜드관: 디자인 토큰 (크림·차콜·코발트·Pretendard·버튼 42px)")
        check('class="hero-en"' in pg.text and 'class="lb-kicker"' in pg.text
              and 'id="bNameEn"' in pg.text and 'id="bpLike"' in pg.text and 'id="bRelayItems"' in pg.text,
              "브랜드관: 히어로 영문명·찜 버튼·LOOKBOOK·릴레이 아이템 마크업")
        check(requests.get(B + "/brands/nope").status_code == 404, "없는 브랜드관 → 404")
        dr = requests.get(B + "/brands")
        check(dr.status_code == 200 and 'id="brandDir"' in dr.text and "입점 브랜드" in dr.text
              and 'class="portal-card" href="/brand"' in dr.text,
              "GET /brands → 입점 브랜드 디렉터리 200 + 브랜드 포털 링크")
        for label, html in (("브랜드관", pg.text), ("브랜드 디렉터리", dr.text)):
            bad = [w for w in FORBIDDEN_WORDS if w in html]
            check(not bad, "%s HTML: 금지어 0건 (%s)" % (label, ", ".join(FORBIDDEN_WORDS)))
        api_txt = requests.get(B + "/api/brands/cocori").text + requests.get(B + "/api/brands").text
        bad = [w for w in FORBIDDEN_WORDS if w in api_txt]
        check(not bad, "브랜드관 API 응답: 금지어 0건")

        check(requests.put(B + "/api/brand-portal/profile", json={"name": "x"}).status_code == 403,
              "브랜드 인증 없이 꾸미기 저장 → 403")
        seedp = requests.Session()
        seedp.get(B + "/brand?key=test-brand-key&name=" + quote("코코리"))
        sp = seedp.get(B + "/api/brand/profile").json()["brand"]
        check(sp["slug"] == "cocori" and sp["nameEn"] == "COCORI" and sp["storyTitle"].startswith("2026 WINTER")
              and len(sp["materials"]) >= 3 and sp["likesCount"] >= 1 and len(sp["samples"]) >= 3,
              "브랜드 포털 프로필: 브랜드관 쇼케이스 필드(영문명·룩북·소재·찜·샘플) 내려줌")
        ps = requests.Session()
        r = ps.get(B + "/brand?key=test-brand-key&name=" + quote("포털 신규 브랜드"))
        check(r.status_code == 200 and 'id="brandPortalEdit"' in r.text and 'id="bpSave"' in r.text
              and 'id="bpPreview"' in r.text and "api/brand-portal/profile" in r.text and "method: 'PUT'" in r.text,
              "브랜드 포털: 「내 브랜드관 꾸미기」 폼 (#brandPortalEdit · 저장 · 미리보기 · PUT 호출)")
        body = {"name": "포털 신규 브랜드", "nameEn": "PORTAL NEW", "slug": "portal-new",
                "tagline": "첫째 줄 소개\n둘째 줄 소개\n셋째 줄은 잘려요", "storyTitle": "2026 WINTER — 포털 룩북",
                "storyBody": "첫 문단이에요.\n\n둘째 문단이에요. 소재와 제작 이야기.",
                "materials": "오가닉 코튼, KC 인증 완료 , 오가닉 코튼", "heroColor": "#3B57D9",
                "websiteUrl": "https://example.com/portal-new"}
        r = ps.put(B + "/api/brand-portal/profile", json=body)
        pb = r.json().get("brand", {}) if r.status_code == 200 else {}
        check(r.status_code == 200 and pb.get("slug") == "portal-new" and pb.get("nameEn") == "PORTAL NEW"
              and pb.get("tagline") == "첫째 줄 소개\n둘째 줄 소개" and pb.get("storyTitle") == "2026 WINTER — 포털 룩북"
              and pb.get("materials") == ["오가닉 코튼", "KC 인증 완료"] and pb.get("heroColor") == "#3B57D9"
              and pb.get("websiteUrl") == "https://example.com/portal-new" and pb.get("example") is False
              and r.json().get("previewUrl") == "/brands/portal-new",
              "포털 꾸미기 저장 → 새 브랜드관 생성 · 2줄 소개(셋째 줄 잘림)·소재 중복 제거·미리보기 URL")
        check(requests.get(B + "/brands/portal-new").status_code == 200 and any(
              b["slug"] == "portal-new" for b in requests.get(B + "/api/brands").json()["brands"]),
              "저장한 브랜드관 페이지·목록에 바로 반영")
        r = ps.put(B + "/api/brand-portal/profile", json={"storyTitle": "2026 WINTER — 고친 룩북"})
        check(r.status_code == 200 and r.json()["brand"]["storyTitle"] == "2026 WINTER — 고친 룩북"
              and r.json()["brand"]["name"] == "포털 신규 브랜드" and r.json()["brand"]["heroColor"] == "#3B57D9",
              "부분 저장: 보낸 필드만 바꾸고 나머지는 유지")
        check(ps.put(B + "/api/brand-portal/profile", json={"heroColor": "red"}).status_code == 400,
              "히어로 컬러 형식 검사")
        check(ps.put(B + "/api/brand-portal/profile", json={"slug": "cocori"}).status_code == 400,
              "이미 쓰는 슬러그 → 400")
        check(ps.put(B + "/api/brand-portal/profile", json={"slug": "BAD SLUG"}).status_code == 400, "슬러그 형식 검사")
        check(ps.put(B + "/api/brand-portal/profile", json={"websiteUrl": "javascript:alert(1)"}).status_code == 400,
              "웹사이트 링크 형식 검사")
        check(ps.put(B + "/api/brand-portal/profile", json={"name": ""}).status_code == 400, "국문명 없으면 400")
        r = ps.post(B + "/api/brand/campaign", json={"title": "포털 브랜드 테스트 캠페인", "band": "0~3개월", "grade": "any",
                                                      "count": 3, "track": "testbed", "safetyConfirmed": True})
        check(r.status_code == 200 and r.json().get("track") == "testbed", "포털: 기존 캠페인 API 계약 유지 (track=testbed)")
        pdet = requests.get(B + "/api/brands/portal-new").json()
        check(len(pdet["samples"]) == 1 and pdet["samples"][0]["title"] == "포털 브랜드 테스트 캠페인"
              and pdet["samples"][0]["track"] == "testbed",
              "브랜드관 샘플 목록에 포털에서 보낸 트랙 2 캠페인도 표시")

        print("─ 10-13. 아기방 집들이 (스키마 v10) — 방 등록·+ 제품 태그·궁금해요 토글·첫 집들이 +20P·브랜드관 연결")
        rl = requests.get(B + "/api/rooms")
        rl_j = rl.json()
        check(rl.status_code == 200 and rl_j["count"] == 4 and len(rl_j["rooms"]) == 4,
              "집들이 목록: 예시 집들이 4곳")
        check(all(x["isSeed"] is True for x in rl_j["rooms"])
              and all("tags" in x and "relayedCount" in x and "curiousTotal" in x and x["imageUrl"].startswith("data:image/svg+xml")
                      for x in rl_j["rooms"]), "집들이 목록: isSeed·tags·relayedCount·curiousTotal·공간 일러스트")
        check(rl_j["zones"] == ["침대존", "수유존", "이유식존", "놀이방", "전체방"]
              and sorted(rl_j["covers"].keys()) == sorted(rl_j["zones"])
              and all(c.startswith("data:image/svg+xml") and len(c) > 1000 for c in rl_j["covers"].values()),
              "집들이 목록: 공간 5종 + 기본 공간 커버 일러스트")
        check(sorted(x["zone"] for x in rl_j["rooms"]) == sorted(["침대존", "수유존", "이유식존", "놀이방"]),
              "예시 집들이: 침대·수유·이유식·놀이방 공간")
        seed_bed = [x for x in rl_j["rooms"] if x["zone"] == "침대존"][0]
        seed_detail = requests.get(B + "/api/rooms/%d" % seed_bed["id"]).json()["room"]
        check(len(seed_detail["tags"]) == 4 and all("brandName" in t and "brandSlug" in t and "curiousCount" in t
              and "curioused" in t for t in seed_detail["tags"]),
              "집들이 상세: 태그에 brandName·brandSlug·curiousCount·curioused")
        check(any(t["label"] == "기모 우주복" and t["brandSlug"] == "cocori" and t["brandName"] == "코코리"
                  and t["isRelayed"] is True and t["curiousCount"] == 12 for t in seed_detail["tags"]),
              "예시 집들이 태그: 브랜드 매칭·릴레이로 받았어요·기본 궁금해요 수")
        check(seed_detail["curiousTotal"] == 4 + sum(t["curiousCount"] for t in seed_detail["tags"])
              and seed_detail["relayedCount"] == 3, "집들이: curiousTotal·relayedCount 합산")
        check(requests.get(B + "/api/rooms/99999").status_code == 404, "없는 아기방 집들이 → 404")
        zf = requests.get(B + "/api/rooms?zone=" + quote("놀이방")).json()
        check(zf["count"] == 1 and zf["rooms"][0]["zone"] == "놀이방", "공간 필터 ?zone=놀이방")
        bf = requests.get(B + "/api/rooms?brand=cocori").json()
        check(bf["count"] >= 1 and all(any(t["brandSlug"] == "cocori" for t in r["tags"]) for r in bf["rooms"]),
              "브랜드 필터 ?brand=cocori")
        check(requests.post(B + "/api/rooms", json={"title": "로그인 전", "zone": "전체방"}).status_code == 401,
              "로그인 없이 아기방 등록 → 401")

        rm = requests.Session()
        rm.post(B + "/api/auth/dev", json={})
        rm.post(B + "/api/profile", json={"guardian": "집들이 엄마", "baby": "집돌이", "birthYm": "2026-06",
                                          "sex": "남아", "privacyConsent": True, "guardianConsent": True})
        check(rm.get(B + "/api/me").json()["points"]["balance"] == 100, "집들이 테스트 계정: 가입 보너스 100P")
        check(rm.post(B + "/api/rooms", json={"title": "", "zone": "침대존"}).status_code == 400, "제목 없음 → 400")
        check(rm.post(B + "/api/rooms", json={"title": "공간 오류", "zone": "주방"}).status_code == 400, "없는 공간 → 400")
        check(rm.post(B + "/api/rooms", json={"title": "브랜드 오류", "zone": "전체방",
                                              "tags": [{"label": "x", "brandSlug": "nope"}]}).status_code == 400, "없는 브랜드 태그 → 400")
        check(rm.post(B + "/api/rooms", json={"title": "사진 오류", "zone": "전체방",
                                              "imageUrl": "javascript:alert(1)"}).status_code == 400, "사진 주소 형식 오류 → 400")
        r = rm.post(B + "/api/rooms", json={
            "title": "첫 집들이 침대존", "zone": "침대존", "babyMonths": 7, "areaText": "2평",
            "body": "낮잠 잘 자는 비결은 암막 커튼.",
            "imageUrl": "data:image/svg+xml;charset=utf-8,%3Csvg%20xmlns='http://www.w3.org/2000/svg'%3E%3C/svg%3E",
            "tags": [{"label": "기모 우주복", "brandSlug": "cocori", "isRelayed": True, "posX": 30, "posY": 40},
                     {"label": "우드 모빌", "brandSlug": "", "isRelayed": False, "posX": 70.5, "posY": 20.5}]})
        cr = r.json()
        new_room = cr.get("room", {})
        check(r.status_code == 200 and cr.get("pointsAwarded") == 20 and cr.get("pointsBalance") == 120,
              "첫 아기방 집들이 +20P")
        check(new_room.get("authorName") == "집들이 엄마" and new_room.get("babyMonths") == 7
              and new_room.get("areaText") == "2평" and new_room.get("isSeed") is False
              and len(new_room.get("tags", [])) == 2 and new_room["tags"][0]["brandName"] == "코코리"
              and new_room["tags"][0]["isRelayed"] is True and new_room["tags"][1]["posX"] == 70.5,
              "아기방 등록: 닉네임·개월 수·평수·태그·위치 저장")
        new_id = new_room["id"]
        r = rm.post(B + "/api/rooms", json={"title": "두 번째 집들이 전체방", "zone": "전체방", "coverZone": "전체방",
                                              "tags": [{"label": "터미타임 거울", "brandSlug": "mothers", "posX": 50, "posY": 50}]})
        check(r.status_code == 200 and r.json().get("pointsAwarded") == 0 and r.json().get("pointsBalance") == 120,
              "두 번째 집들이는 포인트 중복 지급 안 함")
        check(r.json()["room"]["imageUrl"].startswith("data:image/svg+xml"), "사진 없이 등록 → 기본 공간 커버 적용")
        me_rm = rm.get(B + "/api/me").json()
        room_awards = [x for x in me_rm["points"]["ledger"] if x["reason"] == "room"]
        check(len(room_awards) == 1 and room_awards[0]["delta"] == 20, "포인트 원장에 아기방 집들이 +20P 1건만")
        check(rm.post(B + "/api/rooms", json={"title": "사진 없음", "zone": "전체방", "babyMonths": 99}).status_code == 400,
              "개월 수 범위 밖 → 400")
        latest = requests.get(B + "/api/rooms").json()["rooms"]
        check(latest[0]["id"] >= new_id and not latest[0]["isSeed"], "목록은 최신순 — 새 집들이가 위로")
        bdet_r = requests.get(B + "/api/brands/cocori").json()
        check(any(rm_id["id"] == new_id for rm_id in bdet_r["rooms"])
              and any(rm_id["id"] == new_id for rm_id in bdet_r["brand"]["rooms"]),
              "브랜드관 API rooms: 새 집들이(brand_slug=cocori) 포함")
        tag_id = new_room["tags"][0]["id"]
        tag_id2 = new_room["tags"][1]["id"]
        anon_r = requests.Session()
        r = anon_r.post(B + "/api/room-tags/%d/curious" % tag_id)
        c1 = r.json()
        check(r.status_code == 200 and c1["curioused"] is True and c1["curiousCount"] == 1 and c1["tagId"] == tag_id,
              "궁금해요 토글: 비로그인 세션으로 1회 → +1")
        r = anon_r.post(B + "/api/room-tags/%d/curious" % tag_id)
        check(r.json()["curioused"] is False and r.json()["curiousCount"] == 0, "궁금해요 다시 누르면 취소·원복")
        anon_r.post(B + "/api/room-tags/%d/curious" % tag_id)
        anon_r2 = requests.Session()
        r = anon_r2.post(B + "/api/room-tags/%d/curious" % tag_id)
        check(r.json()["curiousCount"] == 2 and r.json()["curioused"] is True, "다른 기기 세션은 따로 +1")
        r = rm.post(B + "/api/room-tags/%d/curious" % tag_id)
        check(r.json()["curiousCount"] == 3 and r.json()["curioused"] is True, "로그인 사용자도 따로 +1")
        det_rm = rm.get(B + "/api/rooms/%d" % new_id).json()["room"]
        check(det_rm["tags"][0]["curiousCount"] == 3 and det_rm["tags"][0]["curioused"] is True
              and det_rm["tags"][1]["curioused"] is False, "상세: 내가 누른 태그만 curioused true")
        check(requests.get(B + "/api/rooms/%d" % new_id).json()["room"]["tags"][0]["curioused"] is False,
              "다른 사람 상세에는 curioused false")
        check(requests.post(B + "/api/room-tags/999999/curious").status_code == 404, "없는 태그 궁금해요 → 404")
        check(rm.post(B + "/api/room-tags/%d/curious" % tag_id2).json()["curiousCount"] == 1, "두 번째 태그는 별도 카운트")

        rooms_html = requests.get(B + "/rooms").text
        check(requests.get(B + "/rooms").status_code == 200 and "아기방 집들이" in rooms_html
              and "아기 얼굴 없이 공간·용품 사진만 올려도 좋아요" in rooms_html
              and "+ 우리 아기방 올리기" in rooms_html and "침대존" in rooms_html and "이유식존" in rooms_html,
              "GET /rooms → 아기방 집들이 목록 페이지 200 (헤더·프라이버시 안내·공간 필터·글쓰기 버튼)")
        check(requests.get(B + "/rooms/%d" % new_id).status_code == 200
              and requests.get(B + "/rooms/%d" % seed_bed["id"]).status_code == 200,
              "GET /rooms/<id> → 상세 페이지 200")
        check(requests.get(B + "/rooms/99999").status_code == 404, "없는 /rooms/<id> → 404")
        check("#FAF7EE" in rooms_html and "#1E2028" in rooms_html and "#3B57D9" in rooms_html
              and "Pretendard Variable" in rooms_html and "min-height: 42px" in rooms_html
              and "border-radius: 20px" in rooms_html and "border: 1px solid var(--hair)" in rooms_html,
              "아기방 집들이: 디자인 토큰 (크림·차콜·코발트·Pretendard·42px 버튼·20px 라운드 헤어라인 카드)")
        det_new_txt = requests.get(B + "/api/rooms/%d" % new_id).text
        check('"posX"' in det_new_txt and '"posY"' in det_new_txt and "posX" in rooms_html,
              "태그 위치 posX/posY 필드 (API·화면)")
        api_rooms_txt = requests.get(B + "/api/rooms").text + requests.get(B + "/api/rooms/%d" % new_id).text + rooms_html
        bad = [w for w in FORBIDDEN_WORDS if w in api_rooms_txt]
        check(not bad, "아기방 집들이 HTML·API: 금지어 0건 (%s)" % ", ".join(FORBIDDEN_WORDS))
        bp_html = requests.get(B + "/brands/cocori").text
        check('id="bRooms"' in bp_html and "이 브랜드가 놓인 아기방" in bp_html,
              "브랜드관 HTML: 「이 브랜드가 놓인 아기방」 섹션")
        check('class="hero-nav"' not in bp_html and 'class="nav-btn"' not in bp_html
              and bp_html.count("← 베베 릴레이</a>") == 1 and bp_html.count("브랜드 목록</a>") == 1,
              "브랜드관: 히어로 안쪽 중복 버튼 제거 (상단 스티키 헤더 1곳만)")
        check("roomsPreview" in requests.get(B + "/").text or "아기방 집들이" in requests.get(B + "/").text,
              "홈 HTML: 아기방 집들이 미리보기 코드 포함")

        print("─ 11. 예시 데이터 끄기 (RELAY_SEED_EXAMPLES=0)")
        srv2_dir = os.path.join(tmp, "data2")
        srv2 = Server(srv2_dir, {"RELAY_SEED_EXAMPLES": "0", "RELAY_PREFILL": "0"})
        try:
            B2 = srv2.base
            load = requests.get(B2 + "/api/load").json()
            check(load["items"] == [] and load["samples"] == [] and load["people"] == [], "예시 데이터 꺼짐")
            check(len(load["floors"]) == 6 and len(load["grades"]) == 3, "층·등급 구조는 남음")
            check(requests.get(B2 + "/api/brands").json()["brands"] == [], "예시 데이터 꺼짐: 브랜드 목록 빔")
            check(requests.get(B2 + "/api/brands/cocori").status_code == 404, "예시 데이터 꺼짐: 예시 브랜드 상세 404")
            check(requests.get(B2 + "/brands/cocori").status_code == 404, "예시 데이터 꺼짐: 예시 브랜드관 페이지 404")
            check(requests.get(B2 + "/api/rooms").json()["rooms"] == [], "예시 데이터 꺼짐: 예시 아기방 집들이 목록 빔")
            check(requests.get(B2 + "/rooms").status_code == 200, "예시 데이터 꺼짐: /rooms 빈 목록 페이지 200")
            check(requests.get(B2 + "/brands").status_code == 200, "예시 데이터 꺼짐: 빈 브랜드 디렉터리는 200")
            check(requests.post(B2 + "/api/brands/cocori/like").status_code == 404, "예시 데이터 꺼짐: 예시 브랜드 찜 404")
            d = requests.Session()
            d.post(B2 + "/api/auth/dev", json={})
            check(d.post(B2 + "/api/samples/s1/apply", json={"brandConsent": True}).status_code == 404, "예시 샘플 신청 404")
            check(requests.get(B2 + "/api/config").json()["prefill"] is None, "미리 채우기 꺼짐")
        finally:
            srv2.stop()
    finally:
        srv.stop()

    print("─ 12. 구 미니앱 DB 마이그레이션")
    legacy = os.path.join(tmp, "legacy.sqlite3")
    con = sqlite3.connect(legacy)
    con.executescript("""
        CREATE TABLE users (user_key TEXT PRIMARY KEY, created_at TEXT NOT NULL);
        CREATE TABLE profiles (user_key TEXT PRIMARY KEY, guardian_nick TEXT NOT NULL, baby_nick TEXT NOT NULL,
            birth_ym TEXT NOT NULL, sex TEXT NOT NULL, privacy_consent INTEGER NOT NULL DEFAULT 0, privacy_at TEXT,
            brand_consent INTEGER NOT NULL DEFAULT 0, brand_at TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE item_records (user_key TEXT NOT NULL, item_id TEXT NOT NULL, cert_json TEXT, pass_json TEXT,
            updated_at TEXT NOT NULL, PRIMARY KEY (user_key, item_id));
        CREATE TABLE sample_requests (user_key TEXT NOT NULL, sample_id TEXT NOT NULL, applied_at TEXT, received_at TEXT,
            PRIMARY KEY (user_key, sample_id));
    """)
    con.execute("INSERT INTO users VALUES ('p_abc', '2026-12-20 10:00')")
    con.execute("INSERT INTO profiles VALUES ('p_abc','티애','알콩이','2026-10','남아',1,'2026-12-20 10:00',0,NULL,'2026-12-20 10:00','2026-12-20 10:00')")
    con.execute("INSERT INTO item_records VALUES ('p_abc','c1','{\"at\":\"2026-12-20 10:01\"}','{\"at\":\"2026-12-20 10:02\",\"months\":3}', '2026-12-20 10:02')")
    con.execute("INSERT INTO sample_requests VALUES ('p_abc','s2','2026-12-20 10:03',NULL)")
    con.commit()
    con.close()
    migrated = os.path.join(tmp, "migrated.sqlite3")
    got = subprocess.run([sys.executable, os.path.join(ROOT, "migrate.py"), "--from", legacy, "--to", migrated],
                         capture_output=True, text=True)
    check(got.returncode == 0, "migrate.py 실행 성공")
    con = sqlite3.connect(migrated)
    con.row_factory = sqlite3.Row
    check(con.execute("SELECT COUNT(*) FROM users WHERE auth_provider='pickle'").fetchone()[0] == 1, "구 사용자 → auth_provider pickle")
    check(con.execute("SELECT guardian_nick FROM profiles WHERE user_key='p_abc'").fetchone()[0] == "티애", "프로필 이전")
    check(con.execute("SELECT COUNT(*) FROM item_records").fetchone()[0] == 1, "기록 이전")
    check(con.execute("SELECT COUNT(*) FROM sample_requests").fetchone()[0] == 1, "샘플 신청 이전")
    cols = [r["name"] for r in con.execute("PRAGMA table_info(profiles)")]
    check(not any(c in cols for c in ("real_name", "email", "phone", "address", "birth_day", "password")), "프로필에 금지 컬럼 없음")
    check(con.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0] == "10", "마이그레이션 DB 스키마 버전 10")
    check(con.execute("SELECT COUNT(*) FROM brands").fetchone()[0] == 4, "마이그레이션 DB 에 예시 브랜드 4곳")
    bcols = [r["name"] for r in con.execute("PRAGMA table_info(brands)")]
    check(all(c in bcols for c in ("name_en", "hero_color", "hero_image", "story_title", "story_body", "materials_json", "likes_base")),
          "마이그레이션 DB brands v9 쇼케이스 컬럼 7종")
    check(con.execute("SELECT COUNT(*) FROM brand_likes").fetchone()[0] == 0, "마이그레이션 DB brand_likes 테이블")
    check({"rooms", "room_tags", "room_tag_curious"} <= {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")},
          "마이그레이션 DB 아기방 집들이 테이블 3종 (v10)")
    check(con.execute("SELECT COUNT(*) FROM rooms WHERE is_seed=1").fetchone()[0] == 4
          and con.execute("SELECT COUNT(*) FROM room_tags").fetchone()[0] >= 10, "마이그레이션 DB 예시 아기방 집들이 4곳·태그")
    check(con.execute("SELECT COUNT(*) FROM rooms WHERE is_seed=1 AND image_url LIKE 'data:image/svg+xml%'").fetchone()[0] == 4,
          "마이그레이션 DB 예시 집들이 공간 일러스트")
    check(all(c in [r["name"] for r in con.execute("PRAGMA table_info(room_tags)")]
              for c in ("room_id", "label", "brand_slug", "sample_id", "relay_item_id", "is_relayed", "pos_x", "pos_y", "curious_count")),
          "마이그레이션 DB room_tags 컬럼")
    check(con.execute("SELECT name_en FROM brands WHERE slug='cocori'").fetchone()[0] == "COCORI", "예시 브랜드 쇼케이스 시드 채움")
    mig_cols = [r["name"] for r in con.execute("PRAGMA table_info(user_items)")]
    check("brand_id" in mig_cols, "마이그레이션 DB user_items.brand_id 컬럼")
    check(all(c in mig_cols for c in ("item_status_type", "condition_grade", "box_tag_status", "usage_count_band",
                                      "laundry_status", "care_label_photo", "ai_recognized")),
          "마이그레이션 DB user_items v6 컬럼 7종")
    mig_tables = {r["name"] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    check({"size_alerts", "size_alert_matches", "item_interests", "points_ledger", "item_applications", "photo_fingerprints"} <= mig_tables, "마이그레이션 DB 사이즈 알림·포인트 테이블")
    check("verified_at" in cols, "마이그레이션 DB profiles.verified_at 컬럼")
    check("birth_date" in cols, "마이그레이션 DB profiles.birth_date 컬럼")
    con.close()
    # 스키마 v5 파일(v6 컬럼 없음)에 ALTER TABLE 로 올라가는지
    old_db = os.path.join(tmp, "v5.sqlite3")
    oc = sqlite3.connect(old_db)
    oc.executescript("""
        CREATE TABLE user_items (id TEXT PRIMARY KEY, owner_key TEXT NOT NULL, kind TEXT NOT NULL, kind_label TEXT NOT NULL,
            name TEXT NOT NULL, size TEXT NOT NULL DEFAULT '', condition TEXT NOT NULL DEFAULT '깨끗', from_label TEXT NOT NULL DEFAULT '',
            received_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', photo TEXT, giver_item_id TEXT, giver_key TEXT,
            brand_id INTEGER, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
        CREATE TABLE notifications (id INTEGER PRIMARY KEY AUTOINCREMENT, user_key TEXT NOT NULL, kind TEXT NOT NULL,
            title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL, read_at TEXT);
        INSERT INTO user_items (id, owner_key, kind, kind_label, name, received_at, created_at, updated_at)
            VALUES ('old1', 'dev:x', 'clothes', '옷', '예전 옷', '2026-12-01', '2026-12-01', '2026-12-01');
    """)
    oc.close()
    env_old = os.environ.copy()
    env_old.update({"DATA_DIR": tmp, "RELAY_DB_PATH": old_db, "RELAY_SEED_EXAMPLES": "0"})
    got_old = subprocess.run([sys.executable, "-c", "import app"], cwd=ROOT, env=env_old, capture_output=True, text=True)
    check(got_old.returncode == 0, "스키마 v5 DB 파일에 v6 마이그레이션 실행")
    oc = sqlite3.connect(old_db)
    ocols = [r[1] for r in oc.execute("PRAGMA table_info(user_items)")]
    check(all(c in ocols for c in ("item_status_type", "condition_grade", "box_tag_status", "usage_count_band",
                                   "laundry_status", "care_label_photo", "ai_recognized")),
          "v5 → v6: user_items 새 컬럼 7종 자동 추가")
    check(oc.execute("SELECT name FROM user_items WHERE id='old1'").fetchone()[0] == "예전 옷", "v5 → v6: 기존 데이터 보존")
    check("ref_item_id" in [r[1] for r in oc.execute("PRAGMA table_info(notifications)")], "v5 → v6: notifications.ref_item_id 컬럼")
    otables = {r[0] for r in oc.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    check({"size_alerts", "size_alert_matches", "item_interests", "points_ledger", "item_applications", "photo_fingerprints"} <= otables, "v5 → v7: 사이즈 알림·포인트 테이블 생성")
    check("verified_at" in [r[1] for r in oc.execute("PRAGMA table_info(profiles)")], "v5 → v7: profiles.verified_at 컬럼 추가")
    check("birth_date" in [r[1] for r in oc.execute("PRAGMA table_info(profiles)")], "v5 → v8: profiles.birth_date 컬럼 추가")
    check(oc.execute("SELECT value FROM schema_meta WHERE key='version'").fetchone()[0] == "10", "v5 → v10: 스키마 버전 10")
    check({"brand_likes"} <= otables, "v5 → v9: brand_likes 테이블 생성")
    check({"rooms", "room_tags", "room_tag_curious"} <= otables, "v5 → v10: 아기방 집들이 테이블 3종 생성")
    check(oc.execute("SELECT COUNT(*) FROM rooms WHERE is_seed=1").fetchone()[0] == 4, "v5 → v10: 예시 아기방 집들이 4곳 시드")
    check(all(c in [r[1] for r in oc.execute("PRAGMA table_info(brands)")]
              for c in ("name_en", "hero_color", "hero_image", "story_title", "story_body", "materials_json", "likes_base")),
          "v5 → v9: brands 쇼케이스 컬럼 7종 자동 추가")
    oc.close()
    # 마이그레이션 DB 로 서버가 그대로 뜨는지
    srv3 = Server(os.path.join(tmp, "data3"), {"RELAY_DB_PATH": migrated})
    try:
        em = requests.get(srv3.base + "/api/me", headers={"X-User": "anything"}).json()
        check(em["auth"]["loggedIn"] is True, "마이그레이션 DB 로 서버 기동")
    finally:
        srv3.stop()

    shutil.rmtree(tmp, ignore_errors=True)
    print("\n모두 통과: %d개 확인" % passed)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as e:
        print("\n" + str(e))
        sys.exit(1)
