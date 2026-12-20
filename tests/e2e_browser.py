#!/usr/bin/env python3
"""relay-web 헤드리스 브라우저 E2E — 가입→옷 추가→인증→후기→등급→샘플→알림→로그아웃→재로그인→탈퇴.

    cd relay-web && python3 tests/e2e_browser.py

필요: playwright (pip) + Chromium. 이 환경에는 /workspace/.pw-browsers 와
/workspace/.tmp/chromelibs 가 있어 아래처럼 실행하면 된다:

    PLAYWRIGHT_BROWSERS_PATH=/workspace/.pw-browsers \
    LD_LIBRARY_PATH=/workspace/.tmp/chromelibs/usr/lib/x86_64-linux-gnu:/workspace/.tmp/chromelibs/lib/x86_64-linux-gnu \
    python3 tests/e2e_browser.py

검증: 화면 흐름이 실제로 눌러지고, 콘솔 오류 0, 페이지 오류 0. 스크린샷은 tests/screenshots/ 에 남긴다.
"""
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e2e_api import Server, tiny_jpeg  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = os.path.join(HERE, "screenshots")
passed = 0


def check(cond, msg):
    global passed
    if not cond:
        raise AssertionError("FAIL: " + msg)
    passed += 1
    print("  ok  " + msg)


def main():
    os.makedirs(SHOTS, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="relay-web-browser-")
    data_dir = os.path.join(tmp, "data")
    photo_path = os.path.join(tmp, "photo.jpg")
    with open(photo_path, "wb") as f:
        f.write(tiny_jpeg())
    srv = Server(data_dir)
    console_errors = []
    page_errors = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--no-sandbox"])
            ctx = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR")
            page = ctx.new_page()
            page.on("console", lambda m: console_errors.append(m.text) if m.type == "error" else None)
            page.on("pageerror", lambda e: page_errors.append(str(e)))

            B = srv.base
            print("─ 1. 로그인 화면")
            page.goto(B + "/", wait_until="networkidle")
            page.wait_for_selector(".su-hero")
            check("같은 달에 태어난 아기끼리" in page.inner_text("body"), "로그인 화면 표시")
            check(page.is_visible("text=로컬 테스트로 시작하기"), "로컬 테스트 버튼 표시")
            page.screenshot(path=os.path.join(SHOTS, "01-login.png"))
            page.click('[data-act="kakao"]')
            page.wait_for_selector("#sheetTitle")
            check("카카오 로그인 준비 중" in page.inner_text("#sheetTitle"), "카카오 키 없음 → 준비 중 안내 시트")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")

            print("─ 2. 로컬 로그인 → 가입(미리 채워진 알콩이 확인)")
            page.click('[data-act="dev-login"]')
            page.wait_for_selector("#suGuardian")
            check(page.input_value("#suGuardian") == "티애" and page.input_value("#suBaby") == "알콩이", "가입 화면 미리 채우기")
            check(page.input_value("#suYear") == "2026" and page.input_value("#suMonth") == "10", "생년월 연·월만")
            check(page.locator("input[type=password]").count() == 0, "비밀번호 칸 없음")
            check(page.is_disabled("#suSubmit"), "필수 동의 전에는 시작 버튼 비활성")
            page.check("#suPrivacy")
            check(page.is_disabled("#suSubmit"), "필수 동의 1개만으로는 비활성 (두 번째 필수 동의 필요)")
            page.check("#suGuardianConsent")
            check(not page.is_disabled("#suSubmit"), "필수 동의 두 개 체크 후 버튼 활성")
            page.click("#suSubmit")
            page.wait_for_selector(".hero")
            check("알콩이" in page.inner_text(".hero"), "홈 히어로에 아이 태명")
            check("0~3개월층" in page.inner_text(".hero"), "월령 층 표시")
            ht = page.inner_text("#view")
            check("함께하는 브랜드" in ht and "샘플 캠페인" in ht, "홈: 함께하는 브랜드 · 샘플 캠페인 섹션")
            check("레벨 · 등급" in ht and "등급 높은 선배 먼저" in ht, "홈: 레벨·등급 · 등급 높은 선배 먼저")
            page.screenshot(path=os.path.join(SHOTS, "02-home.png"))

            print("─ 3. 옷장: 옷 추가 등록 → 사진 업로드 → 받았습니다 인증")
            page.click('[data-tab="wardrobe"]')
            page.wait_for_selector("text=+ 옷·용품 추가 등록")
            page.click('[data-act="item-new"]')
            page.wait_for_selector("#itemName")
            page.fill("#itemName", "테스트 기모 우주복")
            page.fill("#itemSize", "60")
            page.fill("#itemFrom", "복숭아 엄마")
            page.fill("#itemNote", "겨울 내내 따뜻했어요")
            page.set_input_files("#photoInput", photo_path)
            page.wait_for_function("() => { var im = document.querySelector('#sheet .photo-drop img'); return im && im.src.indexOf('/media/') !== -1; }")
            check(True, "사진이 /media/ 로 업로드되어 미리보기 표시")
            page.screenshot(path=os.path.join(SHOTS, "03-item-new.png"))
            page.click('[data-act="submit-item"]')
            page.wait_for_selector("text=테스트 기모 우주복")
            new_card = page.locator("article.item", has_text="테스트 기모 우주복")
            check(new_card.count() == 1 and "인증 전" in new_card.inner_text(), "새 옷이 옷장에 '인증 전'으로 등록")
            new_card.locator('[data-act="cert-open"]').click()
            page.wait_for_selector('[data-act="submit-cert"]')
            page.wait_for_selector("#sheet .photo-drop img[src^='/media/']")
            check(True, "인증 시트에 업로드한 사진 표시")
            page.screenshot(path=os.path.join(SHOTS, "04-cert.png"))
            page.click('[data-act="submit-cert"]')
            page.wait_for_function("() => { var els = [].slice.call(document.querySelectorAll('article.item')).filter(function (e) { return e.innerText.indexOf('테스트 기모 우주복') !== -1; }); return els.length > 0 && els[0].innerText.indexOf('인증 완료') !== -1; }")
            new_card = page.locator("article.item", has_text="테스트 기모 우주복")
            check("인증 완료" in new_card.inner_text(), "받았습니다 인증 저장")

            print("─ 4. 넘기기 + 후기 → 선배 등급")
            new_card.locator('[data-act="pass-open"]').click()
            page.wait_for_selector('[data-act="submit-pass"]')
            page.fill("#passComment", "가볍고 따뜻해서 좋았어요")
            page.check("#passPhotoConsent")
            page.screenshot(path=os.path.join(SHOTS, "05-pass.png"))
            page.click('[data-act="submit-pass"]')
            page.wait_for_function("() => { var els = [].slice.call(document.querySelectorAll('article.item')).filter(function (e) { return e.innerText.indexOf('테스트 기모 우주복') !== -1; }); return els.length > 0 && els[0].innerText.indexOf('보냄 완료') !== -1; }")
            new_card = page.locator("article.item", has_text="테스트 기모 우주복")
            check("보냄 완료" in new_card.inner_text(), "넘김 후기 저장")
            page.click('[data-tab="grade"]')
            page.wait_for_selector(".grade-hero")
            gt = page.inner_text("#view")
            check("씨앗 선배" in gt and "1" in gt, "등급: 씨앗 선배")
            page.screenshot(path=os.path.join(SHOTS, "06-grade.png"))

            print("─ 5. 옷 여정 · 층 지도")
            page.click('[data-tab="journey"]')
            page.wait_for_selector(".timeline")
            check("테스트 기모 우주복" in page.inner_text("#view"), "옷 여정에 새 옷 표시")
            page.click('[data-tab="floors"]')
            page.wait_for_selector("text=층 지도")
            check("짝 현황" in page.inner_text("#view"), "층 지도 렌더")
            page.screenshot(path=os.path.join(SHOTS, "07-floors.png"))

            print("─ 6. 샘플 신청 → 수령")
            page.click('[data-tab="samples"]')
            page.wait_for_selector("text=브랜드 샘플")
            card = page.locator("article.sample", has_text="실리콘 손목 딸랑이")
            card.locator('[data-act="sample-apply"]').click()
            page.wait_for_selector("#sampleBrandConsent")
            check(page.is_disabled("#sampleSubmit"), "동의 전 샘플 신청 비활성")
            page.check("#sampleBrandConsent")
            page.click("#sampleSubmit")
            page.wait_for_selector("text=신청 완료")
            card = page.locator("article.sample", has_text="실리콘 손목 딸랑이")
            card.locator('[data-act="sample-receive"]').click()
            page.wait_for_selector("text=수령 완료")
            check("수령 완료" in page.inner_text("#view"), "샘플 신청·수령 완료")
            page.screenshot(path=os.path.join(SHOTS, "08-samples.png"))

            print("─ 7. 알림 → 모두 읽음")
            check(page.is_visible("#notifBtn"), "알림 버튼 표시")
            unread_before = page.inner_text("#notifN")
            page.click("#notifBtn")
            page.wait_for_selector("#sheetTitle")
            check("알림" in page.inner_text("#sheetTitle"), "알림 시트 열림")
            check(page.locator("#sheet .notif").count() >= 2, "알림 목록 (옷 등록·샘플)")
            page.click('[data-act="notif-read"]')
            page.wait_for_function("() => document.getElementById('notifN').textContent === '0'")
            check(page.inner_text("#notifN") == "0" and unread_before != "0", "모두 읽음 처리 → 배지 0")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")

            print("─ 7-2. 마이페이지: 받은 상품·준 상품·후기 쓰기·후기 요청·검색")
            page.click('[data-tab="me"]')
            page.wait_for_selector("text=마이페이지")
            mt = page.inner_text("#view")
            check("받은 상품" in mt and "준 상품" in mt and "내가 남긴 기록" in mt, "마이페이지 섹션 구성")
            check("보호자 닉네임" in mt and "티애" in mt and "알콩이" in mt, "내 프로필 표시")
            check("동의 현황" in mt and mt.count("동의 ✓") >= 2, "동의 현황 (필수 2개)")
            check("로그아웃" in mt and "회원 탈퇴" in mt and "즉시 파기" in mt, "로그아웃 · 회원 탈퇴(즉시 파기 안내)")
            row = page.locator("#meReceived .me-row", has_text="테스트 기모 우주복").first
            check("아직 안 씀" in row.inner_text() and row.locator('[data-act="review-open"]').count() == 1, "받은 상품: 후기 안 씀 + 후기 쓰기 버튼")
            shop = row.locator('[data-act="shop-new"]')
            href = shop.get_attribute("href")
            check("ref=" in href and "utm_source=relay" in href, "새 상품 사러 가기 버튼에 추적 코드(?ref=·utm_)")
            row.locator('[data-act="review-open"]').click()
            page.wait_for_selector("#revComment")
            page.fill("#revComment", "가볍고 따뜻해요")
            page.screenshot(path=os.path.join(SHOTS, "11-my-review.png"))
            page.click('[data-act="submit-review"]')
            page.wait_for_function("() => document.getElementById('view').innerText.indexOf('씨앗 후기') !== -1")
            mt = page.inner_text("#view")
            check("가볍고 따뜻해요" in mt and page.locator("#meReceived .me-row", has_text="가볍고 따뜻해요").count() >= 1, "받은 상품 후기 저장 → 받은 상품에 후기 표시")
            check("씨앗 후기" in mt and "후기 1개" in mt, "후기 등급·후기 수 표시")
            grow = page.locator("#meGiven .me-row", has_text="테스트 기모 우주복").first
            check("후기 없음" in grow.inner_text() and grow.locator('[data-act="review-request"]').count() == 1, "준 상품: 후배 후기 없음 + 후기 좀 달아주세요 버튼")
            grow.locator('[data-act="review-request"]').click()
            page.wait_for_function("() => document.getElementById('view').innerText.indexOf('요청 보냄') !== -1")
            check("요청 보냄" in page.inner_text("#view"), "후기 좀 달아주세요 → 요청 보냄")
            page.fill("#meSearch", "알콩")
            page.click('[data-act="search-run"]')
            page.wait_for_selector(".sres")
            st = page.inner_text(".sres")
            check("알콩이" in st and "후기 1개" in st, "검색 결과에 후기 등급·후기 수")
            page.screenshot(path=os.path.join(SHOTS, "12-my-page.png"))

            print("─ 8. 로그아웃 → 다시 로컬 로그인 → 새 가입 → 탈퇴")
            page.click('[data-tab="me"]')
            page.wait_for_selector('[data-act="logout"]')
            page.click('[data-act="logout"]')
            page.wait_for_selector(".su-hero")
            check("로컬 테스트로 시작하기" in page.inner_text("body"), "로그아웃 → 로그인 화면")
            page.click('[data-act="dev-login"]')
            page.wait_for_selector("#suGuardian")
            page.fill("#suGuardian", "새싹 엄마")
            page.fill("#suBaby", "새싹이")
            page.check("#suPrivacy")
            page.check("#suGuardianConsent")
            page.click("#suSubmit")
            page.wait_for_selector(".hero")
            check("새싹이" in page.inner_text(".hero"), "새 계정 가입 완료")
            page.click('[data-tab="me"]')
            page.wait_for_selector("text=마이페이지")
            page.click('[data-act="withdraw-open"]')
            page.wait_for_selector("#wdConfirm")
            check(page.is_disabled('[data-act="submit-withdraw"]'), "탈퇴 확인 전 버튼 비활성")
            page.screenshot(path=os.path.join(SHOTS, "09-withdraw.png"))
            page.check("#wdConfirm")
            page.click('[data-act="submit-withdraw"]')
            page.wait_for_selector(".su-hero")
            check("로컬 테스트로 시작하기" in page.inner_text("body"), "탈퇴 → 로그인 화면으로")
            page.screenshot(path=os.path.join(SHOTS, "10-after-withdraw.png"))

            print("─ 9. 콘솔·페이지 오류")
            check(len(page_errors) == 0, "페이지 오류 0 (실제 %d)" % len(page_errors))
            check(len(console_errors) == 0, "콘솔 오류 0 (실제 %d)" % len(console_errors))
            if console_errors:
                print("   console:", console_errors[:5])
            if page_errors:
                print("   pageerror:", page_errors[:5])
            browser.close()
    finally:
        srv.stop()
    print("\n브라우저 E2E 통과: %d개 확인 · 스크린샷 %s" % (passed, SHOTS))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except AssertionError as e:
        print("\n" + str(e))
        sys.exit(1)
