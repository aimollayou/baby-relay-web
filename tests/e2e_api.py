#!/usr/bin/env python3
"""relay-web API 통합 테스트 — 실제 서버를 띄워 requests 로 전체 흐름을 검증한다.

    cd relay-web && python3 tests/e2e_api.py

검증: 로그인(로컬) → 가입 동의 검증 → 프로필 → 옷 추가 → 사진 업로드 → 인증 → 후기(넘김)
      → 샘플 신청·수령 → 알림 → 두 번째 사용자와 자동 매칭 → 후배 인증 알림 → 로그아웃
      → 탈퇴(즉시 파기·사진 삭제) → 관리자 화면 API → 예시 데이터 끄기 → 구 DB 마이그레이션.
"""
import io
import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
ADMIN_KEY = "test-admin-key"
DEV_LOGIN = "1"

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


def tiny_jpeg():
    try:
        from PIL import Image
        buf = io.BytesIO()
        Image.new("RGB", (32, 32), (196, 120, 80)).save(buf, format="JPEG", quality=70)
        return buf.getvalue()
    except Exception:
        return b"\xff\xd8\xff\xe0" + b"\x00" * 64 + b"\xff\xd9"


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
        check(cfg["prefill"]["baby"] == "알콩이", "로컬 시연용 미리 채우기 제공")
        html = requests.get(B + "/").text
        check("아기 릴레이" in html and 'id="view"' in html and 'src="http' not in html, "첫 화면 HTML 제공 (외부 리소스 없음)")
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
        check(me["consents"]["privacy"] is True and me["consents"]["guardian"] is True and me["consents"]["brand"] is False, "동의 기록 (필수 2 + 선택)")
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
        r = a.post(B + "/api/items/%s/pass" % item_id, json={"months": 6, "condition": "깨끗", "comment": "따뜻해요", "photoConsent": True})
        me = r.json()
        check(r.status_code == 200 and me["items"][item_id]["pass"]["months"] == 6, "넘김 후기 저장")
        r = a.post(B + "/api/items/%s/pass" % item_id, json={"months": 99, "condition": "깨끗"})
        check(r.status_code == 400, "입힌 기간 범위 밖 → 400")

        print("─ 4. A: 샘플 신청·수령, 알림")
        r = a.post(B + "/api/samples/s2/apply", json={"brandConsent": False})
        check(r.status_code == 400, "브랜드 동의 없이 샘플 신청 → 400")
        r = a.post(B + "/api/samples/s2/apply", json={"brandConsent": True})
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
        r = b.post(B + "/api/items/%s/review" % gifts[0]["id"], json={"comment": "포근하고 좋아요", "condition": "깨끗"})
        check(r.status_code == 200 and r.json()["reviewStats"]["count"] == 1 and r.json()["reviewStats"]["grade"]["name"] == "씨앗 후기", "후배가 받은 상품 후기 작성 → 씨앗 후기 등급")
        r2 = b.post(B + "/api/items/%s/review" % gifts[0]["id"], json={"comment": "재작성", "condition": "깨끗"})
        check(r2.status_code == 200 and r2.json()["reviewStats"]["count"] == 1, "후기 다시 쓰면 덮어쓰기(중복 카운트 없음)")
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
        check(s["userItems"] == 4 and s["passes"] == 2 and s["certs"] == 4, "관리자 요약: 등록·인증·후기 수")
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

        print("─ 11. 예시 데이터 끄기 (RELAY_SEED_EXAMPLES=0)")
        srv2_dir = os.path.join(tmp, "data2")
        srv2 = Server(srv2_dir, {"RELAY_SEED_EXAMPLES": "0", "RELAY_PREFILL": "0"})
        try:
            B2 = srv2.base
            load = requests.get(B2 + "/api/load").json()
            check(load["items"] == [] and load["samples"] == [] and load["people"] == [], "예시 데이터 꺼짐")
            check(len(load["floors"]) == 6 and len(load["grades"]) == 3, "층·등급 구조는 남음")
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
    con.close()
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
