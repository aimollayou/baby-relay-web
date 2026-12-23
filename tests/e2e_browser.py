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
import io
import os
import re
import sys
import tempfile
from urllib.parse import quote

import requests

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from e2e_api import Server, tiny_jpeg, EN_STORY_BODY, EN_FORBIDDEN_WORDS  # noqa: E402

from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = os.path.join(HERE, "screenshots")
DOWNLOADS = "/workspace/downloads"
passed = 0

# 2026-12-23 확정 브랜드 스토리 (문구 그대로 보존 — 화면 문구와 글자 단위로 비교한다)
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


def squash(s):
    return re.sub(r"\s+", "", s)


def bad_words_in(html):
    return [w for w in FORBIDDEN_WORDS if w in html]


def check(cond, msg):
    global passed
    if not cond:
        raise AssertionError("FAIL: " + msg)
    passed += 1
    print("  ok  " + msg)


def main():
    os.makedirs(SHOTS, exist_ok=True)
    os.makedirs(DOWNLOADS, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix="relay-web-browser-")
    data_dir = os.path.join(tmp, "data")
    photo_path = os.path.join(tmp, "photo.jpg")
    with open(photo_path, "wb") as f:
        f.write(tiny_jpeg())
    photo2_path = os.path.join(tmp, "photo2.jpg")
    with open(photo2_path, "wb") as f:
        f.write(tiny_jpeg((80, 160, 120)))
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
            # 1-2. 랜딩(viewLogin) 브랜드 스토리 요약 카드 → /story 전용 페이지
            page.wait_for_selector("#storySec")
            land_story = page.inner_text("#storySec")
            check("브랜드 스토리" in land_story and BRAND_STORY_SUB in land_story and "전체 이야기 읽기" in land_story,
                  "랜딩: 브랜드 스토리 요약 카드 (제목 · 부제 · 전체 이야기 읽기 버튼)")
            check(all(line in land_story for line in BRAND_STORY_PEEK), "랜딩: 요약 카드 핵심 2줄")
            check(page.locator("#storyOpenBtn").get_attribute("href") == "/story", "랜딩: 전체 이야기 읽기 → /story 링크")
            check(page.evaluate("() => { var b = document.querySelector('#storyOpenBtn'); var cs = getComputedStyle(b); var r = b.getBoundingClientRect(); return cs.borderTopLeftRadius === '12px' && r.height >= 40 && r.height <= 46; }"),
                  "랜딩: '전체 이야기 읽기' 버튼 슬림 (상하 패딩 축소 · 12px 라운드)")
            page.evaluate("() => { var s = document.getElementById('storySec'); s.scrollIntoView({ block: 'start' }); window.scrollBy(0, -24); }")
            page.wait_for_timeout(250)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-hook-card.png"))
            page.click("#storyOpenBtn")
            page.wait_for_url("**/story")
            page.wait_for_selector("#secHero")
            print("─ 1-3. /story 전용 브랜드 스토리 페이지 · 4단 구성 · EN 전환")
            check(all(page.locator(s).count() == 1 for s in ("#secHero", "#secPhilosophy", "#secIdentity", "#secVision")),
                  "/story: 4단 섹션 렌더링 (히어로 · Philosophy · Brand Identity · Vision)")
            check(page.locator("#secHero h1").inner_text().replace("\n", " ").strip() == "버릴 것 없는 육아",
                  "/story 히어로: 슬로건 '버릴 것 없는 육아'")
            check(BRAND_STORY_SUB in page.inner_text("#secHero"), "/story 히어로: 새 부제")
            check(OLD_STORY_SUB not in page.content(), "/story: 예전 부제('예전에 본 기사 하나에서 시작했습니다.') 제거")
            check(page.evaluate("() => { var b = document.querySelector('#ctaStart'); var cs = getComputedStyle(b); return cs.borderTopLeftRadius === '12px' && b.getBoundingClientRect().height >= 42 && b.getBoundingClientRect().height <= 48; }"),
                  "/story: CTA 버튼 슬림·12px 라운드")
            check("아이를 사랑하는 마음으로" in page.inner_text("#secHero") and "다음 아이에게 닿는 이어짐" in page.inner_text("#secHero"),
                  "/story 히어로: 2줄 요약")
            phil = page.locator("#secPhilosophy")
            check(phil.locator("p.phil-p").count() == 10, "/story Philosophy: 10문단 그대로")
            phil_text = page.evaluate("() => Array.from(document.querySelectorAll('#secPhilosophy p.phil-p')).map(p => p.innerText).join('\\n\\n')")
            check(squash(phil_text) == squash(BRAND_STORY_BODY.replace("**", "")),
                  "/story Philosophy: 확정 전문 글자 단위 일치 (%d자)" % len(BRAND_STORY_BODY))
            check(phil.locator("strong").count() == 1 and phil.locator("strong").inner_text() == "지금의 내가 실제로 할 수 있는 일",
                  "/story: **지금의 내가 실제로 할 수 있는 일** → 굵게 (문구 그대로)")
            for tag in ("시작", "현실의 질문", "우리가 찾은 답"):
                check(tag in phil.inner_text(), "/story Philosophy 카드 소제목 — %s" % tag)
            check("마흔여섯" in phil_text and "3년이라는 긴 난임 기간" in phil_text and "천기저귀" in phil_text and "완벽하진 않지만" in phil_text,
                  "/story: 개인 서사 문단 포함 (마흔여섯 · 3년 난임 · 천기저귀 · 완벽하진 않지만)")
            ident = page.inner_text("#secIdentity")
            check("이름에 담은 뜻" in ident and "로고 최종안 준비 중" not in ident and "임시 프리뷰" not in ident
                  and "로고 최종안" not in ident and page.locator("#secIdentity svg").count() >= 1,
                  "/story Brand Identity: 이름의 의미 + SVG 심볼 + 미완성 문구 없음")
            check(page.locator("#secIdentity .id-mini").count() == 2 and "베베" in ident and "릴레이" in ident,
                  "/story Brand Identity: 베베 · 릴레이 두 카드")
            vis = page.inner_text("#secVision")
            check(all(t in vis for t in ("트랙 1 · 엄마 → 후배 엄마", "간편 기부 · 릴레이", "트랙 2 · 기업 → 엄마", "기업 샘플 · 테스트"))
                  and page.locator("#flowCards .flow-card").count() == 2 and page.locator("#flowEntry").count() == 0,
                  "/story Vision: 플로우 카드 2장 (트랙 1 엄마→후배 엄마 · 트랙 2 기업→엄마)")
            check(page.locator("#ctaStart").get_attribute("href") == "/" and page.locator("#ctaBrand").get_attribute("href") == "/"
                  and "베베 릴레이 시작하기" in page.inner_text("#ctaStart") and "브랜드·협찬 문의" in page.inner_text("#ctaBrand"),
                  "/story CTA 2개 → /")
            check(page.locator("#backHome").get_attribute("href") == "/" and "홈으로" in page.inner_text("#backHome")
                  and page.locator("header .top-brand").get_attribute("href") == "/",
                  "/story 헤더: ← 홈으로 · 로고 클릭 → /")
            check(page.locator("#langSwitch").inner_text().strip() == "EN" and page.locator("#langSwitch").get_attribute("href") == "/story/en",
                  "/story 헤더: EN 전환 버튼 → /story/en")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth && document.body.scrollWidth <= window.innerWidth"),
                  "/story: 390px 가로 스크롤 없음")
            check(page.evaluate("() => { var cs = getComputedStyle(document.querySelector('.phil-card')); return getComputedStyle(document.body).backgroundColor === 'rgb(250, 247, 238)' && cs.borderTopColor === 'rgba(30, 32, 40, 0.08)' && cs.borderTopWidth === '1px' && cs.boxShadow === 'none'; }"),
                  "/story: 가벼운 카드 톤 (크림 캔버스 · 헤어라인 · 그림자 없음)")
            check(page.evaluate("() => { var k = getComputedStyle(document.querySelector('.sec-kicker')); var f = getComputedStyle(document.querySelector('.flow-k')); var c = getComputedStyle(document.querySelector('.flow-card')); return k.borderTopColor === 'rgb(30, 32, 40)' && f.borderTopColor === 'rgb(30, 32, 40)' && c.borderTopWidth === '0px' && c.boxShadow === 'none'; }"),
                  "/story: 스티커 배지(섹션 키커 · 트랙 라벨)만 검은 테두리 유지 · 플로우 카드는 무테두리")
            check(bad_words_in(page.content()) == [], "/story: 금지어 0건 ('친환경'·파주·헤이리·탄현·리와인드·그리너오브젝트)")
            page.set_viewport_size({"width": 390, "height": 1100})
            page.wait_for_timeout(350)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-story-page-top.png"))
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-story-page-full.png"), full_page=True)
            # 1-4. EN 전환 → /story/en
            page.click("#langSwitch")
            page.wait_for_url("**/story/en")
            page.wait_for_selector("#secHero")
            check(all(page.locator(s).count() == 1 for s in ("#secHero", "#secPhilosophy", "#secIdentity", "#secVision")),
                  "/story/en: 4단 섹션 렌더링")
            check("Waste Nothing." in page.inner_text("#secHero") and "Pass It On." in page.inner_text("#secHero"),
                  "/story/en 히어로: 'Waste Nothing. Pass It On.'")
            check(BRAND_STORY_EN_SUB in page.inner_text("#secHero") and "It began with one article" not in page.inner_text("#secHero") and "one article I once read" not in page.inner_text("#secHero"),
                  "/story/en 히어로: 새 부제 (A precious child at forty-six …) · 예전 문장 제거")
            en_phil = page.evaluate("() => Array.from(document.querySelectorAll('#secPhilosophy p.phil-p')).map(p => p.innerText).join('\\n\\n')")
            check(page.locator("#secPhilosophy p.phil-p").count() == 10 and squash(en_phil) == squash(EN_STORY_BODY.replace("**", "")),
                  "/story/en Philosophy: 확정 10문단 영문 글자 단위 일치")
            check(page.locator("#secPhilosophy strong").count() == 1 and page.locator("#secPhilosophy strong").inner_text() == "what can I actually do, right now",
                  "/story/en: 강조 문구 굵게")
            check(page.locator("#langSwitch").inner_text().strip() == "KR" and page.locator("#langSwitch").get_attribute("href") == "/story",
                  "/story/en 헤더: KR 전환 버튼 → /story")
            check(page.locator("#backHome").get_attribute("href") == "/" and page.locator("header .top-brand").get_attribute("href") == "/",
                  "/story/en 헤더: ← Home · 로고 클릭 → /")
            check(bad_words_in(page.content()) == [], "/story/en: 한국어 금지어 0건")
            en_html_lower = page.content().lower()
            check(not any(w.lower() in en_html_lower for w in EN_FORBIDDEN_WORDS),
                  "/story/en: 영문 금지어 0건 (eco-friendly·greenwashing·지역·회사명)")
            check("Final logo" not in page.content() and "temporary" not in en_html_lower,
                  "/story/en: 미완성/임시 로고 문구 없음")
            en_vis = page.inner_text("#secVision")
            check(all(t in en_vis for t in ("Track 1 · Parent → Next Parent", "Parent-to-Parent Relay & Easy Giving",
                                             "Track 2 · Brand → Parent", "Brand Samples & Pre-Launch Testbed"))
                  and page.locator("#flowCards .flow-card").count() == 2,
                  "/story/en Vision: 플로우 카드 2장 (Track 1 · Track 2)")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth && document.body.scrollWidth <= window.innerWidth"),
                  "/story/en: 390px 가로 스크롤 없음")
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-story-en-top.png"))
            page.click("#langSwitch")
            page.wait_for_url("**/story")
            page.wait_for_selector("#secHero")
            check(page.locator("#langSwitch").inner_text().strip() == "EN", "/story/en → KR → /story 전환")
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            page.click("#backHome")
            page.wait_for_selector(".su-hero")
            check(page.locator("#storySec").count() == 1, "/story ← 홈으로 → 랜딩 복귀")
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
            page.evaluate("() => { var g = document.querySelector('.su-opts'); if (g) g.scrollIntoView({ block: 'center' }); }")
            page.wait_for_timeout(250)
            check(page.evaluate("() => { var b = document.querySelector('.su-opts button'); var cs = getComputedStyle(b); var r = b.getBoundingClientRect(); return cs.borderTopLeftRadius === '12px' && r.height >= 38 && r.height <= 46; }"),
                  "가입 화면: 남아/여아 선택 버튼 슬림 (상하 패딩 축소 · 12px 라운드)")
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-buttons-slim.png"))
            page.evaluate("() => window.scrollTo(0, 0)")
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
            check("릴레이 탐색" in ht and "어디서부터 볼까요?" in ht and "인기 넘김템" in ht,
                  "홈: 탐색 피드 · 테마 4컷 · 랭킹 섹션")
            all_cards = page.locator("#feedWrap .fcard").count()
            check(all_cards >= 8, "홈: 탐색 피드 카드 표시 (실제 %d)" % all_cards)
            page.fill("#homeSearch", "패딩")
            page.wait_for_function("() => document.querySelectorAll('#feedWrap .fcard').length > 0 && document.querySelectorAll('#feedWrap .fcard').length < 33 && document.getElementById('feedWrap').innerText.indexOf('결과') !== -1")
            check("초기화" in page.inner_text("#feedWrap"), "홈: 실시간 검색 → 결과 건수 · 초기화 버튼")
            page.click("#homeSearchClear")
            page.wait_for_function("() => document.getElementById('homeSearch').value === '' && document.getElementById('feedWrap').innerText.indexOf('전체 릴레이') !== -1")
            check(page.locator("#feedWrap .fcard").count() == all_cards, "홈: 검색어 초기화 → 전체 목록 복귀")
            import re as _re
            total_cards = int(_re.search(r"전체 릴레이 (\d+)건", page.inner_text("#feedWrap")).group(1))
            page.click('[data-act="feed-band"][data-band="0~3개월"]')
            page.wait_for_function("() => document.getElementById('feedWrap').innerText.indexOf('0~3개월') !== -1 && document.getElementById('feedWrap').innerText.indexOf('결과') !== -1")
            b0 = page.locator("#feedWrap .fcard").count()
            check(0 < b0 < total_cards, "홈: 월령 칩 필터 (0~3개월 %d개)" % b0)
            page.click('[data-act="feed-band"][data-band="전체"]')
            page.wait_for_function("() => document.getElementById('feedWrap').innerText.indexOf('전체 릴레이') !== -1")
            page.locator("#feedWrap .fcard-save").first.click()
            page.wait_for_function("() => document.querySelectorAll('#feedWrap .fcard-save[aria-pressed=\"true\"]').length === 1")
            check("cu-book" in page.evaluate("() => localStorage.getItem('relay.saved')"), "홈: 북마크 토글 → localStorage 유지")
            page.screenshot(path=os.path.join(SHOTS, "02-home.png"))
            # 테마 4컷 → 필터 적용
            page.click('[data-act="theme-apply"][data-theme="winter"]')
            page.wait_for_function("() => document.getElementById('feedWrap').innerText.indexOf('12개월 터울 겨울옷') !== -1")
            tw = page.locator("#feedWrap .fcard").count()
            check(0 < tw < total_cards, "홈: 테마 4컷 → 해당 테마만 필터 (%d개)" % tw)
            page.click('[data-act="feed-reset"]')
            page.wait_for_function("() => document.getElementById('feedWrap').innerText.indexOf('전체 릴레이') !== -1")
            # 카드 상세 시트
            page.locator("#feedWrap .fcard-main").first.click()
            page.wait_for_selector("#sheetTitle")
            check(page.locator("#sheet .fsheet-art").count() == 1, "홈: 카드 → 상세 시트(일러스트·배지)")
            page.keyboard.press("Escape")
            page.wait_for_selector("#sheetWrap", state="hidden")
            # 마이 = 개인 대시보드
            page.click('[data-tab="me"]')
            page.wait_for_selector("text=레벨 · 등급")
            mt0 = page.inner_text("#view")
            check("레벨 · 등급" in mt0 and "등급 높은 선배 먼저" in mt0, "마이: 레벨·등급 · 등급 높은 선배 먼저")
            check("받은 옷" in mt0 and "내 포인트" in mt0 and "다음 사이즈 알림" in mt0, "마이: 개인 대시보드 (받은 옷·내 포인트·다음 사이즈 알림)")
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")

            print("─ 2-2. 상단 설정 버튼 교체 · 사이트 설정 화면(기존 디자인 통일) · 글씨 크기")
            check(page.locator("#fontQuick").count() == 0, "상단 加+ 버튼 없음 (#fontQuick)")
            check("가+" not in page.inner_text(".topbar"), "상단에 '가+' 글씨 없음")
            check(page.locator("#settingsBtn").is_visible() and page.get_attribute("#settingsBtn", "aria-label") == "설정",
                  "상단 우측에 기어 설정 버튼 (aria-label 설정)")
            page.click('[data-tab="me"]')
            page.wait_for_selector("#meSettingsOpen")
            check(page.locator("#meSettingsOpen").count() == 1, "마이 화면에 사이트 설정 진입 행")
            check(page.locator("#view #fontSetting").count() == 0, "마이 화면에는 글씨 크기 섹션이 없다 (설정으로 이동)")
            page.click("#meSettingsOpen")
            page.wait_for_selector("#settingsPage")
            check(page.evaluate("() => document.body.classList.contains('settings-mode')"), "설정 화면 진입")
            bg = page.evaluate("() => getComputedStyle(document.body).backgroundColor")
            check(bg == "rgb(250, 247, 238)", "설정 화면 배경이 다른 화면과 같은 크림 (실제 %s)" % bg)
            topbar_bg = page.evaluate("() => getComputedStyle(document.querySelector('.topbar')).backgroundColor")
            check("250, 247, 238" in topbar_bg, "상단바도 밝은 크림 그대로 (실제 %s)" % topbar_bg)
            tab_bg = page.evaluate("() => getComputedStyle(document.querySelector('.tabbar')).backgroundColor")
            check(tab_bg == "rgb(255, 255, 255)", "하단 캡슐 탭바도 화이트 그대로 (실제 %s)" % tab_bg)
            st = page.inner_text("#view")
            check("Settings" in st and "사이트 설정" in st, "영문 대제목 Settings + 스티커 한글 라벨 사이트 설정")
            ff = page.evaluate("() => getComputedStyle(document.querySelector('.dhead-en')).fontFamily")
            check("Pretendard" in ff and "Playfair" not in ff and "serif" not in ff.lower().replace("sans-serif", ""),
                  "제목 글꼴은 다른 화면과 같은 Pretendard (실제 %s)" % ff)
            check(page.evaluate("() => !Array.from(document.querySelectorAll('link[rel=stylesheet]')).some(l => /Playfair|fonts\\.googleapis/.test(l.href))"),
                  "Playfair Display 웹폰트 import 없음")
            card = page.evaluate("() => { var c = document.querySelector('#settingsPage .card'); var s = getComputedStyle(c); return s.backgroundColor + '|' + s.borderTopColor + '|' + s.borderTopLeftRadius + '|' + s.boxShadow; }")
            check(card == "rgb(255, 255, 255)|rgba(30, 32, 40, 0.08)|20px|none",
                  "설정 카드도 화이트·헤어라인·20px 라운드·그림자 없음 (실제 %s)" % card)
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"), "모바일 390px 가로 스크롤 없음")
            for label in ("글씨 크기", "알림", "우리 아기", "사진·동의", "계정", "안내"):
                check(label in st, "설정 섹션: " + label)
            check(page.locator('#fontSetting [data-act="font-set"]').count() == 3, "글씨 크기 선택 버튼 3개 (작게·보통·크게)")
            flabels = page.inner_text("#fontSetting")
            check("작게" in flabels and "보통" in flabels and "크게" in flabels and "아주 크게" not in flabels,
                  "글씨 크기 라벨: 작게·보통·크게 (아주 크게 없음)")
            page.screenshot(path=os.path.join(SHOTS, "26-settings.png"))

            page.click('#fontSetting [data-act="font-set"][data-size="sm"]')
            page.wait_for_function("() => document.documentElement.getAttribute('data-font') === 'sm'")
            fs_sm = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fs').trim()")
            check(fs_sm == "0.88", "작게 → html[data-font=sm] · --fs 0.88 (실제 %s)" % fs_sm)
            page.click('#fontSetting [data-act="font-set"][data-size="lg"]')
            page.wait_for_function("() => document.documentElement.getAttribute('data-font') === 'lg'")
            fs_lg = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fs').trim()")
            check(fs_lg == "1.16", "크게 → html[data-font=lg] · --fs 1.16 (실제 %s)" % fs_lg)
            check(page.get_attribute('#fontSetting [data-act="font-set"][data-size="lg"]', "aria-pressed") == "true",
                  "고른 라디오 aria-pressed=true")
            page.reload(wait_until="networkidle")
            page.wait_for_selector("#settingsPage")
            check(page.evaluate("() => document.documentElement.getAttribute('data-font')") == "lg"
                  and page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fs').trim()") == "1.16",
                  "새로 열어도 크게(lg) 유지 + #settings 해시로 설정 화면 유지")
            check(page.get_attribute('#fontSetting [data-act="font-set"][data-size="lg"]', "aria-pressed") == "true",
                  "새로 열어도 고른 라디오 표시 유지")
            page.click('#fontSetting [data-act="font-set"][data-size="md"]')
            page.wait_for_function("() => !document.documentElement.hasAttribute('data-font')")
            check(page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--fs').trim()") == "1",
                  "보통 → data-font 제거 · --fs 1")
            page.evaluate("() => localStorage.setItem('relay.font', 'xl')")
            page.reload(wait_until="networkidle")
            page.wait_for_selector("#settingsPage")
            check(page.evaluate("() => !document.documentElement.hasAttribute('data-font') && localStorage.getItem('relay.font') === 'md'"),
                  "예전 xl 저장값은 보통(md)으로 떨어짐")
            check(page.locator('#fontSetting [data-size="xl"]').count() == 0, "xl(아주 크게) 선택지는 없음")

            page.click('[data-act="settings-back"]')
            page.wait_for_selector("#meSettingsOpen")
            check(page.evaluate("() => !document.body.classList.contains('settings-mode')"), "설정 뒤로가기 → 마이 화면 (설정 모드 해제)")
            check(page.evaluate("() => location.hash") == '', "설정 나가면 해시 제거")
            page.go_forward()
            page.wait_for_selector("#settingsPage")
            check(True, "브라우저 앞으로가기 → 설정 화면")
            page.go_back()
            page.wait_for_selector("#meSettingsOpen")
            check(page.evaluate("() => !document.body.classList.contains('settings-mode')"), "브라우저 뒤로가기 → 이전 화면(마이)")
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")
            page.click("#settingsBtn")
            page.wait_for_selector("#settingsPage")
            check(page.evaluate("() => location.hash") == "#settings", "기어 버튼 → #settings 해시로 설정 진입")
            page.go_back()
            page.wait_for_selector("#homeSearch")
            check(page.locator("#settingsPage").count() == 0, "홈에서 연 설정에서 브라우저 뒤로가기 → 홈 복귀")

            print("─ 2-3. 설정: 알림 토글 (이 기기 localStorage)")
            page.click("#settingsBtn")
            page.wait_for_selector("#settingAlerts")
            check(page.locator('#settingAlerts [data-act="notif-pref-toggle"]').count() == 3,
                  "알림 토글 3개 (알림 받기·다음 사이즈 알림·샘플 마감 알림)")
            check(page.get_attribute('#settingAlerts [data-pref="all"]', "aria-checked") == "true", "알림 받기 기본 켬")
            check(page.locator("#notifBtn").is_visible(), "기본: 상단 알림 버튼 표시")
            page.click('#settingAlerts [data-pref="all"]')
            page.wait_for_function("() => document.querySelector('#settingAlerts [data-pref=\"all\"]').getAttribute('aria-checked') === 'false'")
            check(page.locator("#notifBtn").is_hidden(), "알림 받기 끔 → 상단 알림 버튼 숨김")
            check(page.evaluate("() => JSON.parse(localStorage.getItem('relay.notif')).all") is False, "알림 설정 localStorage 저장")
            page.click('#settingAlerts [data-pref="size"]')
            page.wait_for_function("() => document.querySelector('#settingAlerts [data-pref=\"size\"]').getAttribute('aria-checked') === 'false'")
            page.click('#settingAlerts [data-pref="samples"]')
            page.wait_for_function("() => document.querySelector('#settingAlerts [data-pref=\"samples\"]').getAttribute('aria-checked') === 'false'")
            page.reload(wait_until="networkidle")
            page.wait_for_selector("#settingAlerts")
            check(page.get_attribute('#settingAlerts [data-pref="all"]', "aria-checked") == "false"
                  and page.get_attribute('#settingAlerts [data-pref="size"]', "aria-checked") == "false"
                  and page.get_attribute('#settingAlerts [data-pref="samples"]', "aria-checked") == "false",
                  "새로 열어도 알림 토글 상태 유지")
            page.click('#settingAlerts [data-pref="all"]')
            page.wait_for_function("() => document.querySelector('#settingAlerts [data-pref=\"all\"]').getAttribute('aria-checked') === 'true'")
            page.click('#settingAlerts [data-pref="size"]')
            page.wait_for_function("() => document.querySelector('#settingAlerts [data-pref=\"size\"]').getAttribute('aria-checked') === 'true'")
            page.click('#settingAlerts [data-pref="samples"]')
            page.wait_for_function("() => document.querySelector('#settingAlerts [data-pref=\"samples\"]').getAttribute('aria-checked') === 'true'")
            check(page.locator("#notifBtn").is_visible(), "알림 받기 다시 켬 → 상단 알림 버튼 표시")

            print("─ 2-4. 설정: 사진·동의 요약 → 마이 동의 섹션 이동")
            photo_txt = page.inner_text("#settingPhoto")
            check("브랜드 사용 가능한 사진" in photo_txt and "장 / 사진" in photo_txt, "사진·동의 요약 (브랜드 사용 가능한 사진 장수)")
            check(page.locator('#settingPhoto [data-act="settings-goto"]').count() == 1, "동의 바꾸기·철회 링크")
            page.click('#settingPhoto [data-act="settings-goto"]')
            page.wait_for_selector("#mePhotoConsent")
            check(page.evaluate("() => !document.body.classList.contains('settings-mode') && location.hash !== '#settings'"),
                  "링크 → 설정 나와서 마이 화면 사진 동의 섹션 표시")
            check(page.evaluate("() => { var r = document.getElementById('mePhotoConsent').getBoundingClientRect(); return r.top < window.innerHeight; }"),
                  "사진 동의 섹션으로 스크롤 이동")

            print("─ 2-5. 설정: 우리 아기 — 임신 중(출생 예정일) → 태어났어요(생년월일)")
            page.click("#settingsBtn")
            page.wait_for_selector("#settingBaby")
            check(page.input_value("#setBabyGuardian") == "티애" and page.input_value("#setBabyName") == "알콩이",
                  "우리 아기: 보호자·아이 닉네임 표시")
            check(page.get_attribute('#settingBaby [data-act="set-baby-status"][data-status="born"]', "aria-pressed") == "true",
                  "현재 태어났어요 상태 (생년월일 기준)")
            page.click('#settingBaby [data-act="set-baby-status"][data-status="pregnant"]')
            page.wait_for_function("() => document.querySelector('#settingBaby [data-status=\"pregnant\"]').getAttribute('aria-pressed') === 'true'")
            check("출생 예정일" in page.inner_text("#settingBaby"), "임신 중 전환 → 날짜 칸이 '출생 예정일'")
            page.fill("#setBabyDate", "2027-04-20")
            check("태어나기 전" in page.inner_text("#setBabyAge"), "예정일 입력 → 아직 태어나기 전 안내")
            page.click("#setBabySave")
            page.wait_for_function("() => document.getElementById('setBabyAge') && document.getElementById('setBabyAge').innerText.indexOf('태어나기 전') !== -1 && document.getElementById('toast').innerText.indexOf('출생 예정일') !== -1")
            me1 = page.evaluate("async () => (await (await fetch('/api/me')).json()).profile")
            check(me1["birthDate"] == "2027-04-20" and me1["birthYm"] == "2027-04", "API: birthDate 2027-04-20 · birthYm 2027-04 저장")
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")
            check("태어나기 전" in page.inner_text(".hero"), "임신 중 저장 → 홈 히어로 '태어나기 전' 표시")
            page.click("#settingsBtn")
            page.wait_for_selector("#settingBaby")
            page.click('#settingBaby [data-act="set-baby-status"][data-status="born"]')
            page.wait_for_function("() => document.querySelector('#settingBaby [data-status=\"born\"]').getAttribute('aria-pressed') === 'true'")
            check("생년월일" in page.inner_text("#settingBaby"), "태어났어요 전환 → 날짜 칸이 '생년월일'")
            page.fill("#setBabyDate", "2026-10-08")
            check("만 2개월" in page.inner_text("#setBabyAge"), "생년월일 입력 → 만 2개월 미리보기")
            page.screenshot(path=os.path.join(SHOTS, "27-settings-baby.png"))
            page.click("#setBabySave")
            page.wait_for_function("() => document.getElementById('toast').innerText.indexOf('생년월일을 저장') !== -1")
            me2 = page.evaluate("async () => (await (await fetch('/api/me')).json()).profile")
            check(me2["birthDate"] == "2026-10-08" and me2["birthYm"] == "2026-10", "API: 생년월일 2026-10-08 저장 → birthYm 2026-10")
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")
            check("0~3개월층" in page.inner_text(".hero") and "만 2개월" in page.inner_text(".hero"),
                  "생년월일 저장 → 홈 개월 수 2개월 · 월령 층 0~3개월층 갱신")

            print("─ 2-6. 설정: 계정 · 안내 (이용약관·개인정보 처리방침·앱 버전)")
            page.click("#settingsBtn")
            page.wait_for_selector("#settingGuide")
            guide = page.inner_text("#settingGuide")
            check("이용약관" in guide and "개인정보 처리방침" in guide and "앱 버전" in guide and "v0.9.0" in guide,
                  "안내: 이용약관 · 개인정보 처리방침 · 앱 버전")
            acct = page.inner_text("#settingAccount")
            check("티애" in acct and "로그아웃" in acct and "회원 탈퇴" in acct, "계정: 내 정보 · 로그아웃 · 회원 탈퇴")
            page.click('#settingGuide [data-act="terms-open"]')
            page.wait_for_selector("#sheetTitle")
            check("이용약관" in page.inner_text("#sheetTitle") and "베베 릴레이" in page.inner_text("#sheet"), "이용약관 시트 열림")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")
            page.click('#settingGuide [data-act="policy-open"]')
            page.wait_for_selector("#sheetTitle")
            check("개인정보 처리방침" in page.inner_text("#sheetTitle"), "개인정보 처리방침 시트 열림")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")
            page.click('#settingAccount [data-act="withdraw-open"]')
            page.wait_for_selector("#wdConfirm")
            check("회원 탈퇴" in page.inner_text("#sheetTitle"), "설정의 회원 탈퇴 → 기존 탈퇴 확인 시트")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")
            page.screenshot(path=os.path.join(SHOTS, "28-settings-lower.png"))
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")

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
            check(page.is_visible("#certBrandConsent") and page.locator('#sheet [data-act="face-choice"]').count() == 2,
                  "받음 인증 시트: 얼굴 여부 선택 + 브랜드 사용 선택 동의 체크박스")
            check(page.get_attribute('#sheet [data-act="face-choice"][data-face="shown"]', "aria-pressed") == "true"
                  and not page.is_checked("#certBrandConsent"),
                  "사진 동의 기본값: 얼굴 나옴 · 동의 안 함 (기본 막힘)")
            page.screenshot(path=os.path.join(SHOTS, "04-cert.png"))
            page.click('[data-act="submit-cert"]')
            page.wait_for_function("() => { var els = [].slice.call(document.querySelectorAll('article.item')).filter(function (e) { return e.innerText.indexOf('테스트 기모 우주복') !== -1; }); return els.length > 0 && els[0].innerText.indexOf('인증 완료') !== -1; }")
            new_card = page.locator("article.item", has_text="테스트 기모 우주복")
            check("인증 완료" in new_card.inner_text(), "받았습니다 인증 저장")

            print("─ 4. 넘기기 + 후기 → 선배 등급")
            new_card.locator('[data-act="pass-open"]').click()
            page.wait_for_selector('[data-act="submit-pass"]')
            page.fill("#passComment", "가볍고 따뜻해서 좋았어요")
            check(page.locator('#sheet [data-act="face-choice"]').count() == 2 and page.is_visible("#passBrandConsent"),
                  "넘김 후기 시트: 받음 인증 사진의 얼굴 여부·선택 동의")
            page.check("#passBrandConsent")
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
            check(page.is_visible("#sampleShipConsent"), "샘플 배송 별도 동의 체크 있음")
            page.check("#sampleShipConsent")
            check(page.is_disabled("#sampleSubmit"), "배송 동의만으로는 비활성 (선택 동의도 필요)")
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
            page.wait_for_function("() => { var el = document.getElementById('meReceived'); return !!el && el.innerText.indexOf('가볍고 따뜻해요') !== -1; }")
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

            print("─ 7-3. 10초 등록 — 사진 AI 인식 + 원터치 칩")
            page.click('[data-tab="wardrobe"]')
            page.wait_for_selector('[data-act="item-new"]')
            page.click('[data-act="item-new"]')
            page.wait_for_selector("#itemName")
            check("10초 물려주기 등록" in page.inner_text("#sheetTitle"), "10초 등록 시트 열림")
            check(page.locator("#aiProductPhoto").count() == 1 and page.locator("#aiCarePhoto").count() == 1,
                  "제품 사진 + 케어라벨·사이즈 택 사진 업로드 영역")
            preset_txt = page.inner_text(".preset-row")
            check("샘플 사진으로 AI 인식 체험" in preset_txt and "블루독 75호 바디슈트" in preset_txt and "코코리 80호 오가닉 우주복" in preset_txt,
                  "샘플 사진 프리셋 버튼 (블루독·코코리)")
            for grp, n in (("itemStatusType", 2), ("conditionGrade", 3), ("boxTagStatus", 3), ("usageCountBand", 4), ("laundryStatus", 3)):
                check(page.locator('[data-act="item-chip"][data-group="%s"]' % grp).count() == n, "원터치 칩 그룹 %s (%d개)" % (grp, n))
            page.click('[data-act="ai-preset"][data-preset="blue-dog-75-bodysuit"]')
            page.wait_for_function("() => document.querySelector('#itemSize') && document.querySelector('#itemSize').value === '75호'")
            check(page.input_value("#itemBrand") == "블루독" and page.input_value("#itemName") == "바디슈트",
                  "프리셋 → 브랜드·제품명 자동 채움")
            check(page.input_value("#itemSize") == "75호" and "6~9개월" in page.inner_text(".age-badge"),
                  "프리셋 → 사이즈·추천 월령 자동 표시")
            check("AI 인식" in page.inner_text(".ai-banner") and page.locator("#aiProductPhoto img").count() == 1,
                  "AI 인식 배너 + 샘플 사진 미리보기")
            page.fill("#itemSize", "80호")
            check(page.input_value("#itemSize") == "80호", "AI가 채운 뒤에도 사이즈를 직접 수정 가능")
            page.fill("#itemSize", "75호")
            # 원터치 칩: 한 번 탭으로 토글·변경
            page.click('[data-act="item-chip"][data-group="conditionGrade"][data-value="최상"]')
            check(page.get_attribute('[data-act="item-chip"][data-group="conditionGrade"][data-value="최상"]', "aria-pressed") == "true",
                  "원터치 칩 선택 → 선택 상태 표시")
            page.click('[data-act="item-chip"][data-group="conditionGrade"][data-value="상"]')
            pressed = page.locator('[data-act="item-chip"][data-group="conditionGrade"][aria-pressed="true"]')
            check(pressed.count() == 1 and pressed.first.get_attribute("data-value") == "상", "같은 그룹 다른 칩 탭 → 선택 변경")
            page.click('[data-act="item-chip"][data-group="conditionGrade"][data-value="최상"]')
            page.click('[data-act="item-chip"][data-group="boxTagStatus"][data-value="있음"]')
            page.click('[data-act="item-chip"][data-group="usageCountBand"][data-value="1~3회"]')
            page.click('[data-act="item-chip"][data-group="laundryStatus"][data-value="세탁 완료"]')
            check(page.get_attribute('[data-act="item-chip"][data-group="usageCountBand"][data-value="1~3회"]', "aria-pressed") == "true"
                  and page.get_attribute('[data-act="item-chip"][data-group="laundryStatus"][data-value="세탁 완료"]', "aria-pressed") == "true",
                  "구분·상태·박스·택·사용 횟수·세탁 여부 칩 선택")
            # 실제 사진 업로드 → 파일 이름 인식 + 서버 저장
            page.set_input_files("#photoInput", {"name": "블루독_75호_바디슈트.jpg", "mimeType": "image/jpeg", "buffer": open(photo_path, "rb").read()})
            page.wait_for_function("() => { var im = document.querySelector('#aiProductPhoto img'); return im && im.src.indexOf('/media/') !== -1 && document.querySelector('.ai-banner') && document.querySelector('.ai-banner').innerText.indexOf('파일 이름') !== -1; }")
            check(page.input_value("#itemName") == "바디슈트" and page.input_value("#itemSize") == "75호",
                  "업로드한 제품 사진(파일 이름) → 브랜드·제품명·사이즈 자동 인식")
            page.wait_for_function("() => { var c = document.querySelector('[data-act=\"item-chip\"][data-group=\"conditionGrade\"][data-value=\"최상\"]'); return c && c.getAttribute('aria-pressed') === 'true'; }")
            # 케어라벨 사진 업로드
            with page.expect_file_chooser() as fc:
                page.click("#aiCarePhoto")
            fc.value.set_files({"name": "케어라벨_75호.jpg", "mimeType": "image/jpeg", "buffer": open(photo_path, "rb").read()})
            page.wait_for_function("() => { var im = document.querySelector('#aiCarePhoto img'); return im && im.src.indexOf('/media/') !== -1; }")
            check(page.locator("#aiCarePhoto img").count() == 1, "케어라벨·사이즈 택 사진 업로드 → 미리보기")
            page.evaluate("() => { document.getElementById('sheet').scrollTop = 0; }")
            page.screenshot(path=os.path.join(SHOTS, "13-ai-register.png"))
            page.evaluate("() => { var c = document.querySelector('.pick-group'); if (c) c.scrollIntoView({ block: 'start' }); }")
            page.wait_for_timeout(150)
            page.screenshot(path=os.path.join(SHOTS, "14-ai-register-chips.png"))
            page.click('[data-act="submit-item"]')
            page.wait_for_function("() => document.getElementById('view').innerText.indexOf('바디슈트') !== -1 && !document.getElementById('sheetWrap').offsetParent")
            ai_card = page.locator("article.item", has_text="바디슈트").first
            ct = ai_card.inner_text()
            check("블루독" in ct and "75호" in ct and "상태 최상" in ct and "박스·택 있음" in ct
                  and "사용 1~3회" in ct and "세탁 완료" in ct and "AI 인식" in ct,
                  "등록 완료: 아이템 카드에 브랜드·상태 등급·원터치 칩 배지 표시")
            check(ai_card.locator("img.item-photo").count() == 1 and ai_card.locator("img.care-thumb").count() == 1,
                  "아이템 카드에 제품 사진·케어라벨 사진 표시")
            ai_card.scroll_into_view_if_needed()
            page.screenshot(path=os.path.join(SHOTS, "15-ai-item-card.png"))

            print("─ 7-4. 다음 사이즈 알림 — 칩으로 찜 → 새 옷 등록 시 자동 매칭 알림")
            page.click('[data-tab="me"]')
            page.wait_for_selector("text=다음 사이즈 알림")
            page.click('[data-act="size-alert-quick"][data-size="80호"]')
            page.wait_for_selector("#sheetTitle")
            check("다음 사이즈 알림 받기" in page.inner_text("#sheetTitle"), "사이즈 알림 시트 열림(빠른 찜 80호)")
            check(page.get_attribute('[data-act="size-alert-chip"][data-group="sizes"][data-value="80호"]', "aria-pressed") == "true",
                  "빠른 찜 → 희망 사이즈 80호 선택 상태")
            page.click('[data-act="size-alert-chip"][data-group="categories"][data-value="전체"]')
            page.click('[data-act="size-alert-chip"][data-group="categories"][data-value="바디슈트"]')
            page.fill("#sizeAlertBrand", "블루독")
            page.screenshot(path=os.path.join(SHOTS, "16-size-alert-sheet.png"))
            page.click('[data-act="submit-size-alert"]')
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden && document.getElementById('view').innerText.indexOf('바디슈트') !== -1")
            check("80호" in page.inner_text("#view") and "블루독" in page.inner_text("#view"), "사이즈 알림 저장 → 홈 카드에 조건 칩 표시")
            # 다른 이용자가 딱 맞는 새 옷을 등록 (API)
            other = requests.Session()
            other.post(B + "/api/auth/dev", json={})
            other.post(B + "/api/profile", json={"guardian": "선배 엄마", "baby": "선배아", "birthYm": "2025-10",
                                                 "sex": "남아", "privacyConsent": True, "guardianConsent": True})
            ar = other.post(B + "/api/items/analyze-photo", files={"photo": ("블루독_80호_바디슈트.jpg", io.BytesIO(tiny_jpeg()), "image/jpeg")})
            p_url = ar.json().get("photoUrl")
            ar = other.post(B + "/api/items", json={"kind": "clothes", "name": "바디슈트", "brand": "블루독", "size": "80호",
                                                    "conditionGrade": "최상", "itemStatusType": "중고", "boxTagStatus": "있음",
                                                    "usageCountBand": "1~3회", "laundryStatus": "세탁 완료", "aiRecognized": True,
                                                    "photo": p_url, "receivedAt": "2026-12-21"})
            check(ar.status_code == 200, "다른 이용자가 80호 바디슈트 등록 (API)")
            page.reload(wait_until="networkidle")
            page.wait_for_selector(".hero")
            check(page.inner_text("#notifN") != "0", "새 옷 매칭 → 상단 알림 배지 올라감")
            check("딱 맞는 새 옷이 올라왔어요" in page.inner_text("#view"), "마이 다음 사이즈 알림 카드에 매칭된 새 옷 표시")
            page.click("#notifBtn")
            page.wait_for_selector("#sheetTitle")
            stxt = page.inner_text("#sheet")
            check("방금 딱 맞는 80호 바디슈트가 올라왔어요!" in stxt and page.locator('#sheet .notif[data-act="notif-item"]').count() >= 1,
                  "알림 목록에 '방금 딱 맞는 80호 바디슈트가 올라왔어요!' + 확인 버튼")
            page.screenshot(path=os.path.join(SHOTS, "17-size-alert-notif.png"))
            page.click('#sheet .notif[data-act="notif-item"]')
            page.wait_for_selector('[data-act="item-interest"]')
            page.wait_for_selector("#sheet img.alert-photo")
            ptxt = page.inner_text("#sheet")
            check("블루독 바디슈트" in ptxt and "80호" in ptxt and "상태 최상" in ptxt and "세탁 완료" in ptxt,
                  "알림에서 매칭된 옷 미리보기(브랜드·사이즈·상태 칩)")
            page.screenshot(path=os.path.join(SHOTS, "18-size-alert-preview.png"))
            page.click('[data-act="item-interest"]')
            page.wait_for_function("() => { var b = document.querySelector('[data-act=\"item-interest\"]'); return b && b.disabled && b.innerText.indexOf('관심 보냄') !== -1; }")
            check("관심 보냄" in page.inner_text('[data-act="item-interest"]'), "매칭된 옷에 '받고 싶어요' → 관심 보냄")
            other_notes = other.get(B + "/api/notifications").json()["notifications"]
            check(any(n["kind"] == "interest" and "관심을 보였어요" in n["title"] for n in other_notes), "주인에게 관심 알림 도착")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")

            print("─ 7-5. 포인트 · 본인 인증 · 응모")
            home_txt = page.inner_text("#view")
            check("내 포인트" in home_txt and "150P" in home_txt, "마이에 내 포인트 카드 (가입 100 + 인증 10 + 넘김 30 + 후기 10 = 150P)")
            check("베팅" not in page.content(), "화면에 '베팅' 표현 없음 ('응모'로 통일)")
            page.locator(".alert-match").first.click()
            page.wait_for_selector('[data-act="submit-apply"]')
            page.wait_for_selector("#sheet img.alert-photo")
            sheet_txt = page.inner_text("#sheet")
            check("포인트로 응모하기" in sheet_txt and "본인 인증 후에 응모할 수 있어요" in sheet_txt, "미리보기: 응모 안내 + 인증 전 잠금")
            check(page.is_disabled('[data-act="submit-apply"]'), "본인 인증 전 응모 버튼 비활성")
            page.screenshot(path=os.path.join(SHOTS, "19-apply-locked.png"))
            page.click('#sheet [data-act="verify-open"]')
            page.wait_for_selector("#verifyConfirm")
            check("본인 인증" in page.inner_text("#sheetTitle") and page.is_disabled("#verifySubmit"), "본인 인증 시트 · 확인 체크 전 버튼 비활성")
            page.check("#verifyConfirm")
            check(not page.is_disabled("#verifySubmit"), "본인 확인 체크 → 인증 버튼 활성")
            page.click("#verifySubmit")
            page.wait_for_selector("#sheetWrap", state="hidden")
            page.wait_for_function("() => document.getElementById('view').innerText.indexOf('인증 ✓') !== -1")
            check("인증 ✓" in page.inner_text("#view"), "본인 인증 완료 → 홈 표시")
            page.locator(".alert-match").first.click()
            page.wait_for_selector('[data-act="submit-apply"]')
            page.wait_for_selector("#sheet img.alert-photo")
            check(not page.is_disabled('[data-act="submit-apply"]'), "본인 인증 후 응모 버튼 활성")
            check("10 P" in page.inner_text("#applyPointsOut"), "기본 응모 포인트 10P")
            page.click('[data-act="apply-plus"]')
            page.click('[data-act="apply-plus"]')
            check("12 P" in page.inner_text("#applyPointsOut"), "응모 포인트 ＋ → 12P")
            page.screenshot(path=os.path.join(SHOTS, "20-apply-sheet.png"))
            page.click('[data-act="submit-apply"]')
            page.wait_for_function("() => { var el = document.getElementById('sheet'); return el && el.innerText.indexOf('지금 응모 중') !== -1 && el.innerText.indexOf('12P') !== -1; }")
            check("응모 바꾸기" in page.inner_text('[data-act="submit-apply"]'), "응모 저장 → '지금 응모 중 · 응모 바꾸기'")
            check("150P" in page.inner_text("#sheet"), "응모 시점에는 차감 없음(내 포인트 150P 그대로)")
            page.click('#sheet [data-act="close-sheet"]')
            page.wait_for_selector("#sheetWrap", state="hidden")
            page.click('[data-tab="me"]')
            page.wait_for_selector("text=내 포인트")
            mt2 = page.inner_text("#view")
            check("내 응모" in mt2 and "응모 중" in mt2 and "12P" in mt2, "마이페이지 내 응모에 '응모 중 12P'")
            check("넘김 완료 +30P" in mt2, "마이페이지 보상 규칙")
            page.screenshot(path=os.path.join(SHOTS, "21-my-points.png"))

            print("─ 7-6. 후기 사진 브랜드 사용 동의 — 기본 막음 · 얼굴 가려짐 · 선택 동의 · 철회")
            page.click('[data-tab="me"]')
            page.wait_for_selector("#mePhotoConsent")
            mc = page.inner_text("#mePhotoConsent")
            check("후기 사진 브랜드 사용 동의" in mc and "테스트 기모 우주복" in mc
                  and "얼굴 노출 · 동의함 · 브랜드 사용 가능" in mc, "마이페이지: 넘김 후기에서 동의한 사진 상태·철회 버튼")
            check(page.locator('#mePhotoConsent [data-act="photo-consent-revoke"]').count() >= 1, "마이페이지: 동의 철회 버튼")

            def brand_review_of(page_, name):
                return page_.evaluate(
                    "async (nm) => { const r = await fetch('/api/brands/cocori'); const d = await r.json(); "
                    "const x = (d.reviews || []).find(function (v) { return (!v.example) && v.itemName === nm; }); "
                    "return x ? {photo: x.photo, photoStatus: x.photoStatus, photoAllowed: x.photoAllowed} : null; }", name)

            page.click('[data-tab="brands"]')
            page.wait_for_selector('.bcard[data-slug="cocori"]')
            page.click('.bcard[data-slug="cocori"]')
            page.wait_for_selector('[data-act="brand-item-new"]')
            page.click('[data-act="brand-item-new"]')
            page.wait_for_selector("#itemName")
            page.fill("#itemName", "코코리 사진 테스트")
            page.fill("#itemSize", "80호")
            page.click('[data-act="submit-item"]')
            page.wait_for_selector("article.item:has-text('코코리 사진 테스트')")
            bcard = page.locator("article.item", has_text="코코리 사진 테스트").first
            bcard.locator('[data-act="cert-open"]').click()
            page.wait_for_selector('[data-act="submit-cert"]')
            page.set_input_files("#photoInput", photo2_path)
            page.wait_for_selector("#sheet .photo-drop img[src^='/media/']")
            page.wait_for_selector("#certBrandConsent")
            check(not page.is_checked("#certBrandConsent"), "새 사진 인증: 선택 동의는 기본 체크 안 됨")
            page.screenshot(path=os.path.join(SHOTS, "22-cert-photo-consent.png"))
            page.click('[data-act="submit-cert"]')
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden")
            page.wait_for_function("() => { var els = [].slice.call(document.querySelectorAll('article.item')).filter(function (e) { return e.innerText.indexOf('코코리 사진 테스트') !== -1; }); return els.length > 0 && els[0].innerText.indexOf('인증 완료') !== -1; }")
            br = brand_review_of(page, "코코리 사진 테스트")
            check(br is not None and br["photo"] is None and br["photoStatus"] == "blocked" and br["photoAllowed"] is False,
                  "동의 없이 인증한 사진은 브랜드 쪽에 안 보임 (photo=null · blocked)")

            page.click('[data-tab="me"]')
            page.wait_for_selector("#mePhotoConsent")
            row = page.locator('#mePhotoConsent .me-row', has_text="코코리 사진 테스트").first
            check("얼굴 노출 · 동의 안 함 · 브랜드 사용 불가" in row.inner_text(), "마이페이지: 기본 막힘 상태 표시")
            row.locator('[data-act="cert-open"]').click()
            page.wait_for_selector('#sheet [data-act="face-choice"][data-face="hidden"]')
            page.click('#sheet [data-act="face-choice"][data-face="hidden"]')
            check(page.locator("#certBrandConsent").count() == 0 and "기본 허용" in page.inner_text("#sheet"),
                  "얼굴 안 나옴 선택 → 동의 체크 없이 기본 허용 안내")
            page.click('[data-act="submit-cert"]')
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden")
            br = brand_review_of(page, "코코리 사진 테스트")
            check(br is not None and (br["photo"] or "").startswith("/media/") and br["photoStatus"] == "face_hidden" and br["photoAllowed"] is True,
                  "얼굴 가려진 사진은 브랜드 쪽에 보임 (face_hidden)")
            page.click('[data-tab="me"]')
            page.wait_for_selector("#mePhotoConsent")
            row = page.locator('#mePhotoConsent .me-row', has_text="코코리 사진 테스트").first
            check("얼굴 가려짐 · 브랜드 사용 허용(기본)" in row.inner_text() and row.locator('[data-act="photo-consent-revoke"]').count() == 1,
                  "마이페이지: 얼굴 가려짐(기본 허용) 상태 + 동의 철회 버튼")
            page.screenshot(path=os.path.join(SHOTS, "23-my-photo-consent.png"))
            row.locator('[data-act="photo-consent-revoke"]').click()
            page.wait_for_function("() => { var r = [].slice.call(document.querySelectorAll('#mePhotoConsent .me-row')).filter(function (e) { return e.innerText.indexOf('코코리 사진 테스트') !== -1; })[0]; return r && r.innerText.indexOf('동의 철회됨') !== -1; }")
            check("동의 철회됨 · 브랜드 사용 불가" in row.inner_text(), "마이페이지: 철회 후 상태 표시")
            br = brand_review_of(page, "코코리 사진 테스트")
            check(br is not None and br["photo"] is None and br["photoStatus"] == "revoked", "철회 후 브랜드 쪽 사진이 바로 막힘 (revoked)")

            row.locator('[data-act="cert-open"]').click()
            page.wait_for_selector('#sheet [data-act="face-choice"][data-face="shown"]')
            page.click('#sheet [data-act="face-choice"][data-face="shown"]')
            page.wait_for_selector("#certBrandConsent")
            page.check("#certBrandConsent")
            page.click('[data-act="submit-cert"]')
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden")
            br = brand_review_of(page, "코코리 사진 테스트")
            check(br is not None and (br["photo"] or "").startswith("/media/") and br["photoStatus"] == "consented",
                  "얼굴 나옴 + 선택 동의 체크 → 브랜드 쪽에 다시 보임 (consented)")
            page.click('[data-tab="me"]')
            page.wait_for_selector("#mePhotoConsent")
            row = page.locator('#mePhotoConsent .me-row', has_text="코코리 사진 테스트").first
            check("얼굴 노출 · 동의함 · 브랜드 사용 가능" in row.inner_text(), "마이페이지: 동의함 상태 표시 (동의 시각)")
            row.locator('[data-act="photo-consent-revoke"]').click()
            page.wait_for_function("() => { var r = [].slice.call(document.querySelectorAll('#mePhotoConsent .me-row')).filter(function (e) { return e.innerText.indexOf('코코리 사진 테스트') !== -1; })[0]; return r && r.innerText.indexOf('동의 철회됨') !== -1; }")
            check("동의 철회됨 · 브랜드 사용 불가" in row.inner_text(), "선택 동의 철회 → 다시 브랜드 사용 불가")
            br = brand_review_of(page, "코코리 사진 테스트")
            check(br is not None and br["photo"] is None and br["photoStatus"] == "revoked", "다시 철회 → 브랜드 쪽 사진 다시 막힘")

            row_all = page.locator('#mePhotoConsent [data-act="photo-consent-revoke-all"]')
            check(row_all.count() == 1, "마이페이지: 브랜드 사진 사용 전체 철회 버튼")
            row_all.click()
            page.wait_for_function("() => document.getElementById('mePhotoConsent').innerText.indexOf('0장 / 사진 2장') !== -1")
            check("0장 / 사진 2장" in page.inner_text("#mePhotoConsent"), "전체 철회 → 브랜드 사용 가능 사진 0장")

            bp_ctx = ctx.new_page()
            bp_ctx.on("console", lambda m: console_errors.append("brand:" + m.text) if m.type == "error" else None)
            bp_ctx.on("pageerror", lambda e: page_errors.append("brand:" + str(e)))
            bp_ctx.goto(B + "/brand?key=test-brand-key&name=%EC%BD%94%EC%BD%94%EB%A6%AC", wait_until="networkidle")
            bp_ctx.wait_for_selector("#photoRuleNote")
            note = bp_ctx.inner_text("#photoRuleNote")
            check("동의된 사진만" in note and "얼굴이 노출된 사진은 별도 동의" in note and "얼굴이 가려진 사진" in note,
                  "브랜드 화면: 동의된 사진만 · 얼굴 노출 사진 별도 동의 한 줄 안내")
            bphotos = bp_ctx.evaluate(
                "async () => { const r = await fetch('/api/brand/photos'); const d = await r.json(); "
                "return {usable: d.usable, example: d.example, blocked: d.blocked, revoked: d.revoked, photos: (d.photos || []).map(function (p) { return p.status; })}; }")
            check(bphotos["usable"] == bphotos["example"] and bphotos["blocked"] >= 1 and bphotos["revoked"] >= 1
                  and all(s == "example" for s in bphotos["photos"]),
                  "브랜드 화면 API: 동의·철회된 사진은 안 내려오고 개수만 (예시 사진만 보임)")
            bp_ctx.screenshot(path=os.path.join(SHOTS, "24-brand-photo-rule.png"))
            bp_ctx.close()

            page.click('[data-tab="brands"]')
            page.wait_for_selector('.bcard[data-slug="cocori"]')
            page.click('.bcard[data-slug="cocori"]')
            page.wait_for_selector("text=이 브랜드 옷 후기")
            brev_text = page.evaluate(
                "() => { const cs = [].slice.call(document.querySelectorAll('.brev'))"
                ".filter(function (c) { return c.innerText.indexOf('알콩이') !== -1 && !c.querySelector('.tag-ex'); }); "
                "return cs.length ? cs[0].innerText : ''; }")
            check("사진 비공개" in brev_text, "브랜드관 후기: 사진 비공개 표시")
            page.screenshot(path=os.path.join(SHOTS, "25-brand-detail-photo-blocked.png"))

            print("─ 7-7. 2트랙 재정리 — 엄마→후배 엄마 · 기업→엄마 + 가벼운 카드")
            page.goto(B + "/?tab=home")
            page.wait_for_selector("#homeSearch")
            hero_txt = page.inner_text(".home-hero")
            check("간편 기부" in hero_txt and "B급" in hero_txt and "샘플" in hero_txt and "테스트" in hero_txt,
                  "홈 히어로: 간편 기부 · 브랜드 B급·샘플 · 신제품 테스트 문구")
            pv_txt = page.inner_text("#pivotSec")
            check(page.locator("#pivotSec .pivot-card").count() == 2
                  and all(t in pv_txt for t in ("트랙 1 · 엄마 → 후배 엄마", "간편 기부 · 릴레이", "트랙 2 · 기업 → 엄마", "기업 샘플 · 테스트",
                                                 "기부금영수증 없는 물품 나눔", "수거·검수 없이 직송/직거래 연결",
                                                 "KC 인증 완료", "라벨 컷 허용", "재판매 금지 동의", "핏·소재·세탁 후 상태·재구매 의향 리뷰")),
                  "홈: 2트랙 카드 2장 (트랙 1 엄마→후배 엄마 · 트랙 2 기업→엄마)")
            check(page.evaluate("() => { var c = getComputedStyle(document.querySelector('#pivotSec .pivot-card')); return c.borderTopWidth === '0px' && c.boxShadow === 'none'; }"),
                  "홈: 피벗 카드 가벼운 스타일 (무테두리 · 그림자 없음)")
            check(page.evaluate("() => { var k = getComputedStyle(document.querySelector('#pivotSec .pivot-k')); return k.borderTopColor === 'rgb(30, 32, 40)' && k.boxShadow.indexOf('1.5px 1.5px') !== -1; }"),
                  "홈: 트랙 1·2 라벨은 포인트 스티커 유지")
            check("친환경" not in page.content(), "홈: '친환경' 과장 표현 없음")
            check(all(w not in page.content() for w in ("파주", "헤이리", "탄현")), "홈: 지역 단서(파주·헤이리·탄현) 없음")
            page.set_viewport_size({"width": 390, "height": 1250})
            page.wait_for_timeout(3000)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-pivot-home.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            # 홈 → 간편 기부 바로가기 → 옷 등록 시트(간편 기부 모드)
            page.click('[data-act="home-donate"]')
            page.wait_for_selector("#itemName")
            check(page.get_attribute('[data-act="item-mode"][data-mode="donate"]', "aria-pressed") == "true"
                  and page.locator('[data-act="item-mode"][data-mode="relay"]').count() == 1,
                  "옷 등록 시트: 릴레이 넘김 / 간편 기부(물품 나눔) 알약 버튼 · 간편 기부 선택 상태")
            mh = page.inner_text("#itemModeHint")
            check("당근 올리기 귀찮은 옷 한 번에 나눔" in mh and "영수증 없음" in mh and "직송/직거래 연결" in mh
                  and "기부금영수증 없는 물품 나눔" in mh, "간편 기부 설명 문구")
            page.fill("#itemName", "간편 기부 아기옷")
            page.fill("#itemSize", "70호")
            page.click('[data-act="submit-item"]')
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden && document.getElementById('view').innerText.indexOf('간편 기부 아기옷') !== -1")
            dcard = page.locator("article.item", has_text="간편 기부 아기옷").first
            dt = dcard.inner_text()
            check("간편 기부 · 물품 나눔" in dt and "간편 기부 · 영수증 없는 물품 나눔" in dt,
                  "간편 기부 등록 → 아이템 카드에 간편 기부 배지")
            # 샘플 탭: 2트랙 필터
            page.click('[data-tab="samples"]')
            page.wait_for_selector("text=브랜드 샘플")
            s_txt = page.inner_text("#view")
            check("트랙 2 · 기업 → 엄마" in s_txt and "기업 샘플 · 테스트" in s_txt
                  and "B급·촬영 샘플 나눔" in s_txt and "신제품 출시 전 테스트베드" in s_txt
                  and "두 유형" in s_txt and "폐기 줄이기" in s_txt and "라벨 컷 허용 · 되팔기 금지" in s_txt
                  and "수거·세탁·검수·재배송 없이" in s_txt and page.locator("#view .track-card").count() == 2,
                  "샘플 탭: 트랙 2 안의 두 유형 안내 카드")
            check(page.evaluate("() => { var c = getComputedStyle(document.querySelector('#view .track-card')); var g = getComputedStyle(document.querySelector('#view .track-guide')); return c.borderTopWidth === '0px' && g.borderTopWidth === '1px' && g.boxShadow === 'none'; }"),
                  "샘플 탭: 안내 카드는 헤어라인, 안쪽 두 유형 박스는 무테두리 틴트")
            check(page.locator('[data-act="sample-track"]').count() == 3,
                  "샘플 트랙 필터 칩 3개 (전체 / B급·샘플 나눔 / 신제품 테스트)")
            all_cards = page.locator("article.sample").count()
            check(all_cards == 16, "샘플 전체 16개 (신제품 테스트 12 + B급·샘플 나눔 4)")
            page.click('[data-act="sample-track"][data-track="b-grade"]')
            page.wait_for_function("() => document.querySelectorAll('article.sample').length === 4")
            bg_txt = page.inner_text("#view")
            check("촬영용 배냇저고리" in bg_txt and "미세 오염" in bg_txt and "이월 모자" in bg_txt
                  and "실리콘 손목 딸랑이" not in bg_txt, "B급·샘플 나눔 필터: 4개만 표시 (촬영·미세 오염·실밥·이월)")
            page.set_viewport_size({"width": 390, "height": 1250})
            page.wait_for_timeout(3000)
            page.evaluate("() => { var c = document.querySelector('[data-act=\"sample-track\"]'); if (c) c.scrollIntoView({ block: 'start' }); window.scrollBy(0, -70); }")
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-pivot-samples.png"))
            page.set_viewport_size({"width": 390, "height": 844})
            bcard = page.locator("article.sample", has_text="촬영용 배냇저고리").first
            bcard.locator('[data-act="sample-apply"]').click()
            page.wait_for_selector("#sampleNoResaleConsent")
            sh_s = page.inner_text("#sheet")
            check("재판매 금지 동의" in sh_s and "KC 인증" in sh_s and "라벨 컷" in sh_s and "당근" in sh_s,
                  "B급 나눔 신청 시트: 재판매 금지 동의·안전 기준 안내")
            check(page.is_disabled("#sampleSubmit"), "B급 나눔: 동의 전 신청 버튼 비활성")
            page.check("#sampleShipConsent")
            if not page.is_checked("#sampleBrandConsent"):
                page.check("#sampleBrandConsent")
            check(page.is_disabled("#sampleSubmit"), "B급 나눔: 배송·브랜드 동의만으로는 비활성 (재판매 금지 동의 필요)")
            page.check("#sampleNoResaleConsent")
            check(not page.is_disabled("#sampleSubmit"), "재판매 금지 동의 체크 → 나눔 신청 버튼 활성")
            page.click("#sampleSubmit")
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden")
            page.wait_for_function("() => document.getElementById('view').innerText.indexOf('신청 완료') !== -1")
            check("신청 완료" in page.locator("article.sample", has_text="촬영용 배냇저고리").first.inner_text(),
                  "B급·샘플 나눔 신청 완료")
            page.click('[data-act="sample-track"][data-track="testbed"]')
            page.wait_for_function("() => document.querySelectorAll('article.sample').length === 12")
            tb_txt = page.inner_text("#view")
            check("실리콘 손목 딸랑이" in tb_txt and "촬영용 배냇저고리" not in tb_txt,
                  "신제품 테스트 필터: 12개 (B급 제외)")
            page.click('[data-act="sample-track"][data-track="all"]')
            page.wait_for_function("() => document.querySelectorAll('article.sample').length === 16")
            # 브랜드 포털 2트랙 개편
            bp2 = ctx.new_page()
            bp2.on("console", lambda m: console_errors.append("brand2:" + m.text) if m.type == "error" else None)
            bp2.on("pageerror", lambda e: page_errors.append("brand2:" + str(e)))
            bp2.set_viewport_size({"width": 430, "height": 1400})
            bp2.goto(B + "/brand?key=test-brand-key&name=%EC%BD%94%EC%BD%94%EB%A6%AC", wait_until="networkidle")
            bp2.wait_for_selector("#photoRuleNote")
            btxt = bp2.inner_text("body")
            check(all(t in btxt for t in ("트랙 1 · 엄마 → 후배 엄마", "트랙 2 · 기업 → 엄마", "트랙 2 · 유형 A · 기업 샘플 나눔", "트랙 2 · 유형 B · 신제품 테스트베드",
                                            "B급·촬영 샘플 나눔", "신제품 출시 전 테스트베드", "두 유형 모두")),
                  "브랜드 포털: 트랙 2 · 기업 → 엄마 안의 두 유형임을 명확히 안내")
            check(bp2.evaluate("() => { var c = getComputedStyle(document.getElementById('brandInfo')); var t = getComputedStyle(document.querySelector('.trk-card')); return c.borderTopWidth === '1px' && c.boxShadow === 'none' && t.borderTopWidth === '0px' && t.boxShadow === 'none'; }"),
                  "브랜드 포털: 가벼운 카드 (헤어라인 · 그림자 없음) · 트랙 카드 무테두리 틴트")
            check("KC 인증 완료" in btxt and "라벨 컷 허용" in btxt and "재판매 금지" in btxt
                  and "폐기 줄이기" in btxt and "재고 순환" in btxt and "안전 · 보호 기준 3가지" in btxt,
                  "브랜드 포털: 안전·보호 기준 3가지 카드")
            check("친환경" not in bp2.content() and all(w not in bp2.content() for w in ("파주", "헤이리", "탄현")),
                  "브랜드 포털: '친환경'·지역 단서 없음")
            check(bp2.locator("#track option").count() == 2 and "트랙 2 · 유형 A" in bp2.inner_text("#track")
                  and "B급·촬영 샘플 나눔" in bp2.inner_text("#track")
                  and "신제품 출시 전 테스트베드" in bp2.inner_text("#track"),
                  "브랜드 캠페인 폼: 트랙 2 유형 선택 2개 (b-grade / testbed 값 유지)")
            check(bp2.locator("#safetyConfirm").count() == 1 and "안전 기준을 확인했어요" in btxt,
                  "브랜드 캠페인 폼: 안전 기준 확인 체크박스·문구")
            bp2.fill("#title", "B급 나눔 테스트")
            bp2.select_option("#track", "b-grade")
            bp2.click("#send")
            bp2.wait_for_function("() => document.getElementById('sendInfo').innerText.indexOf('안전 기준') !== -1")
            check("안전 기준 확인을 체크해 주세요" in bp2.inner_text("#sendInfo"), "안전 기준 미확인 → 전송 막고 안내")
            bp2.check("#safetyConfirm")
            bp2.click("#send")
            bp2.wait_for_function("() => document.getElementById('sendInfo').innerText.indexOf('명에게 보냈어요') !== -1")
            check("명에게 보냈어요" in bp2.inner_text("#sendInfo"), "트랙 지정 + 안전 기준 확인 후 캠페인 전송")
            bp2.evaluate("() => { const h = [].slice.call(document.querySelectorAll('h2')).filter(function (x) { return x.innerText.indexOf('2트랙 구조') !== -1; })[0]; if (h) h.scrollIntoView({ block: 'start' }); window.scrollBy(0, -14); }")
            bp2.wait_for_timeout(150)
            bp2.screenshot(path=os.path.join(DOWNLOADS, "bebe-pivot-brand.png"))
            bp2.close()

            print("─ 7-8. 브랜드 스토리 — 홈 요약 카드 → /story 전용 페이지 · 설정 행")
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")
            page.wait_for_selector("#storySec")
            order = page.evaluate(
                "() => { var p = document.getElementById('pivotSec'), s = document.getElementById('storySec'), f = document.getElementById('feedSec'); "
                "if (!p || !s || !f) return false; "
                "return !!(p.compareDocumentPosition(s) & Node.DOCUMENT_POSITION_FOLLOWING) && !!(s.compareDocumentPosition(f) & Node.DOCUMENT_POSITION_FOLLOWING); }")
            check(order, "홈 배치: #pivotSec → 브랜드 스토리 카드 → #feedSec(탐색 피드)")
            hstory = page.inner_text("#storySec")
            check("브랜드 스토리" in hstory and BRAND_STORY_SUB in hstory and "전체 이야기 읽기" in hstory and "OUR STORY" in hstory,
                  "홈: 브랜드 스토리 요약 카드 (제목 · 부제 · OUR STORY 스티커 · 버튼)")
            check(all(line in hstory for line in BRAND_STORY_PEEK), "홈: 요약 카드 핵심 2줄 (새 카피)")
            check(OLD_STORY_SUB not in hstory, "홈: 예전 부제('예전에 본 기사 하나에서 시작했습니다.') 제거")
            check(page.locator("#storyOpenBtn").evaluate("b => { var cs = getComputedStyle(b); var r = b.getBoundingClientRect(); return cs.borderTopLeftRadius === '12px' && r.height >= 40 && r.height <= 46; }"),
                  "홈: '전체 이야기 읽기' 버튼 슬림·12px 라운드")
            check(page.evaluate("() => { var cs = getComputedStyle(document.querySelector('#storySec .story-card')); var ts = getComputedStyle(document.querySelector('#storySec .story-tag')); return cs.backgroundColor === 'rgb(255, 255, 255)' && cs.borderTopWidth === '1px' && cs.borderTopColor === 'rgba(30, 32, 40, 0.08)' && cs.boxShadow === 'none' && ts.borderTopColor === 'rgb(30, 32, 40)' && ts.boxShadow.indexOf('1.5px 1.5px') !== -1; }"),
                  "홈: 가벼운 스토리 카드 (화이트 · 헤어라인 · 그림자 없음) + OUR STORY 스티커는 유지")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth && document.body.scrollWidth <= window.innerWidth"),
                  "홈: 390px 가로 스크롤 없음")
            check(bad_words_in(page.content()) == [], "홈: 금지어 0건 ('친환경'·파주·헤이리·탄현·리와인드·그리너오브젝트)")
            try:
                page.wait_for_function("() => !document.getElementById('toast').classList.contains('show')", timeout=5000)
            except Exception:
                pass
            page.set_viewport_size({"width": 390, "height": 1250})
            page.wait_for_timeout(300)
            page.evaluate("() => { var s = document.getElementById('storySec'); s.scrollIntoView({ block: 'start' }); window.scrollBy(0, -70); }")
            page.wait_for_timeout(300)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-story-card.png"))
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-hook-card.png"))
            check(page.locator("#storyOpenBtn").get_attribute("href") == "/story", "홈: 전체 이야기 읽기 → /story 링크")
            page.click("#storyOpenBtn")
            page.wait_for_url("**/story")
            page.wait_for_selector("#secPhilosophy")
            check(page.locator("#secPhilosophy p.phil-p").count() == 10
                  and squash(page.evaluate("() => Array.from(document.querySelectorAll('#secPhilosophy p.phil-p')).map(p => p.innerText).join('\\n\\n')")) == squash(BRAND_STORY_BODY.replace("**", "")),
                  "홈: 전체 이야기 읽기 → /story 전용 페이지 · 전문 10문단 일치")
            check("버릴 것 없는" in page.inner_text("#secHero") and page.locator("#langSwitch").get_attribute("href") == "/story/en",
                  "홈 → /story: 히어로 · EN 전환 버튼")
            page.go_back()
            page.wait_for_selector("#homeSearch")
            check(page.locator("#storySec").count() == 1, "홈: /story 에서 뒤로가기 → 홈 복귀")
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            # 설정 › 안내: 브랜드 스토리 행 → /story 전용 페이지
            page.click("#settingsBtn")
            page.wait_for_selector("#settingGuide")
            check(page.locator('#settingGuide a.set-guide-row[data-act="story-open"][href="/story"]').count() == 1,
                  "설정 › 안내: 브랜드 스토리 행 → /story 링크")
            page.click('#settingGuide a[data-act="story-open"]')
            page.wait_for_url("**/story")
            page.wait_for_selector("#secHero")
            check(page.locator("#secHero").count() == 1, "설정 › 안내 → /story 전용 페이지 열림")
            page.go_back()
            page.wait_for_selector("#settingGuide")
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")

            print("─ 7-9. 29CM 스타일 브랜드관 — 브랜드 탭 쇼케이스 · /brands/<slug> 4단 · 찜 토글 · 포털 꾸미기")
            page.click('[data-tab="brands"]')
            page.wait_for_selector('.bcard[data-slug="cocori"]')
            check(page.locator('.bcard.brand-show').count() == 4, "브랜드 탭: 입점 브랜드 쇼케이스 카드 4곳")
            check(page.locator('.bcard.brand-show[data-slug="cocori"]').get_attribute("href") == "/brands/cocori",
                  "브랜드 카드 → /brands/<slug> 브랜드관 링크")
            btxt = page.inner_text("#view")
            check("COCORI" in btxt and "피부가 예민한 아기부터 입는 유기농 면 옷" in btxt and "봉제선은 바깥으로" in btxt,
                  "브랜드 탭 카드: 영문명 + 2줄 철학 소개")
            check(page.locator('a.portal-card[href="/brand"]').count() == 1 and "브랜드 입점·관리 포털" in page.inner_text('a.portal-card'),
                  "브랜드 탭 하단: 브랜드 입점·관리 포털(/brand) 링크")
            check("예시 브랜드" in btxt, "브랜드 탭: 예시 브랜드 표시")
            check(bad_words_in(page.content()) == [], "브랜드 탭: 금지어 0건")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"), "브랜드 탭: 390px 가로 스크롤 없음")
            page.set_viewport_size({"width": 390, "height": 900})
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(250)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-brands-tab.png"))
            check(os.path.getsize(os.path.join(DOWNLOADS, "bebe-brands-tab.png")) > 10000, "브랜드 탭 스크린샷 저장 (390×900)")
            page.set_viewport_size({"width": 390, "height": 1250})
            page.click('.bcard.brand-show[data-slug="cocori"]')
            page.wait_for_url("**/brands/cocori")
            page.wait_for_function("() => { var n = document.getElementById('bName'); return n && n.innerText === '코코리'; }")
            htxt = page.inner_text("#bHero")
            check("COCORI" in htxt and "코코리" in htxt and "피부가 예민한 아기부터 입는 유기농 면 옷" in htxt
                  and "봉제선은 바깥으로, 목둘레는 넉넉하게" in htxt, "브랜드관 히어로: 영문명·국문명·2줄 철학 소개")
            check("예시 브랜드" in htxt and page.locator('#bHero a[href="/"]').count() == 0
                  and page.locator('#bHero a[href="/brands"]').count() == 0
                  and page.locator('#bHero .hero-nav').count() == 0
                  and page.locator('header.topbar a.top-back[href="/"]').count() == 1
                  and page.locator('header.topbar a.top-link[href="/brands"]').count() == 1,
                  "브랜드관 히어로: 예시 브랜드 표시 · 히어로 안쪽 중복 네비 제거(상단 스티키 헤더 1곳만)")
            hero_css = page.evaluate("() => { var h = document.getElementById('bHero'); var cs = getComputedStyle(h); return {bg: cs.backgroundImage, w: h.getBoundingClientRect().width}; }")
            check("linear-gradient" in hero_css["bg"] and hero_css["w"] >= 389, "브랜드관 히어로: 풀와이드 컬러 그라데이션 배너")
            ct = page.inner_text("#bCampaign")
            check("진행 중 샘플 " in ct and "건" in ct and "2027.01.18" in ct and "D-" in ct and "샘플 보러가기" in ct
                  and page.get_attribute("#bCampGo", "href") == "#bSamples",
                  "브랜드관 캠페인 배너: 진행 샘플 건수 · 가장 가까운 마감 D-day · 샘플 보러가기")
            check(page.locator("#bLookbook .lb-kicker").inner_text() == "LOOKBOOK" and "2026 WINTER" in page.inner_text("#bStoryTitle"),
                  "브랜드관 룩북: LOOKBOOK 스티커 · 룩북 제목(2026 WINTER)")
            vis = page.evaluate("() => Array.from(document.querySelectorAll('#bStoryBody p.lb-p')).filter(function (p) { return !p.hidden; }).length")
            tot_paras = page.locator("#bStoryBody p.lb-p").count()
            check(vis == 2 and tot_paras >= 3 and page.locator("#bMaterialPanel").is_hidden()
                  and page.locator("#bStoryMore").is_visible(),
                  "브랜드관 룩북: 스토리 앞 2문단 + 더 읽기 버튼 (스토리 탭 기본)")
            page.click("#bStoryMore")
            check(page.evaluate("() => Array.from(document.querySelectorAll('#bStoryBody p.lb-p')).every(function (p) { return !p.hidden; })")
                  and "접기" in page.inner_text("#bStoryMore"), "브랜드관 룩북: '스토리 더 읽기' → 전문 펼침")
            page.click("#bStoryMore")
            check(page.evaluate("() => Array.from(document.querySelectorAll('#bStoryBody p.lb-p')).filter(function (p) { return !p.hidden; }).length") == 2,
                  "브랜드관 룩북: 다시 누르면 접기 (스크린샷용 접힌 상태)")
            page.click('#tabMaterial')
            check(page.locator("#bStoryPanel").is_hidden() and not page.locator("#bMaterialPanel").is_hidden()
                  and "오가닉 코튼 100%" in page.inner_text("#bMaterialPanel") and "KC 인증 완료" in page.inner_text("#bMaterialPanel"),
                  "브랜드관 룩북 탭: 소재·인증 탭 → 소재 키워드 표시")
            page.click('#tabStory')
            check(not page.locator("#bStoryPanel").is_hidden(), "브랜드관 룩북 탭: 스토리 탭 복귀")
            sc = page.locator("#bSampleGrid .bsample")
            check(sc.count() >= 3 and "순면 배냇저고리 세트" in sc.first.inner_text(),
                  "브랜드관 샘플 그리드: 이 브랜드 트랙 2 샘플 (마감 임박 순)")
            check(sc.first.get_attribute("href").startswith("/?tab=samples&track=testbed&sample=") and "샘플 신청하기" in sc.first.inner_text(),
                  "샘플 카드 → 베베 릴레이 샘플 화면 연동 링크")
            rtxt = page.inner_text("#bRelayItems")
            check("기모 우주복" in rtxt and "누빔 패딩 점퍼" in rtxt and page.get_attribute("#bAddItem", "href") == "/?brand=cocori&newItem=1",
                  "브랜드관 릴레이 아이템: 이 브랜드 아이템 모아보기 · 릴레이 올리기 링크")
            check("이 브랜드 옷 후기" in page.inner_text("#bReviews") and page.locator("#bReviews .brev").count() >= 2, "브랜드관 후기 섹션")
            tok = page.evaluate("""() => {
                var card = document.querySelector('#bCampaign .camp-card');
                var cs = getComputedStyle(card);
                var btn = document.getElementById('bCampGo');
                var bcs = getComputedStyle(btn);
                var like = document.getElementById('bpLike');
                var lcs = getComputedStyle(like);
                var sticker = document.querySelector('.hero-en');
                var scs = getComputedStyle(sticker);
                var sample = document.querySelector('#bSampleGrid .bsample');
                var scs2 = getComputedStyle(sample);
                return {cardBorder: cs.borderTopWidth, cardShadow: cs.boxShadow, cardRadius: cs.borderTopLeftRadius,
                        btnH: btn.getBoundingClientRect().height, btnR: bcs.borderTopLeftRadius,
                        likeH: like.getBoundingClientRect().height, likeR: lcs.borderTopLeftRadius,
                        stkB: scs.borderTopWidth, stkC: scs.borderTopColor, stkS: scs.boxShadow, stkR: scs.borderTopLeftRadius,
                        sBorder: scs2.borderTopWidth, sShadow: scs2.boxShadow};
            }""")
            check(tok["cardBorder"] == "1px" and tok["cardShadow"] == "none" and tok["cardRadius"] == "20px"
                  and 40 <= tok["btnH"] <= 44 and tok["btnR"] == "12px"
                  and 40 <= tok["likeH"] <= 48 and tok["likeR"] == "12px"
                  and tok["stkB"] in ("1px", "1.5px") and tok["stkC"] == "rgb(30, 32, 40)"
                  and "2px 2px" in tok["stkS"] and tok["stkR"] == "8px"
                  and tok["sBorder"] == "1px" and tok["sShadow"] == "none",
                  "브랜드관 디자인: 순백 헤어라인 카드·그림자 없음 · 버튼 40~44px·12px 라운드 · 팝 스티커")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth && document.body.scrollWidth <= window.innerWidth"),
                  "브랜드관: 390px 가로 스크롤 없음")
            check(bad_words_in(page.content()) == [], "브랜드관: 금지어 0건")
            base_like = int(page.inner_text("#bpLikeCount"))
            page.click("#bpLike")
            page.wait_for_function("(n) => Number(document.getElementById('bpLikeCount').innerText) === n + 1", arg=base_like)
            check(page.get_attribute("#bpLike", "aria-pressed") == "true", "브랜드관 찜: 누르면 liked true · 카운트 +1")
            page.reload(wait_until="networkidle")
            page.wait_for_function("() => { var n = document.getElementById('bName'); return n && n.innerText === '코코리'; }")
            check(int(page.inner_text("#bpLikeCount")) == base_like + 1 and page.get_attribute("#bpLike", "aria-pressed") == "true",
                  "브랜드관 찜: 새로고침해도 기기(세션) 기준 유지")
            page.click("#bpLike")
            page.wait_for_function("(n) => Number(document.getElementById('bpLikeCount').innerText) === n", arg=base_like)
            check(page.get_attribute("#bpLike", "aria-pressed") == "false", "브랜드관 찜: 다시 누르면 취소·원복")
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-brand-page.png"))
            check(os.path.getsize(os.path.join(DOWNLOADS, "bebe-brand-page.png")) > 20000, "브랜드관 스크린샷 저장 (390×1250)")
            page.set_viewport_size({"width": 1280, "height": 900})
            page.wait_for_timeout(250)
            dcols = page.evaluate("() => getComputedStyle(document.getElementById('bSampleGrid')).gridTemplateColumns.split(' ').length")
            check(dcols >= 2 and page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"),
                  "브랜드관: 1280px 데스크톱 그리드 다단·가로 스크롤 없음")
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(150)
            page.goto(B + "/brands", wait_until="networkidle")
            page.wait_for_selector("#bDirGrid .bdir-card")
            check(page.locator("#bDirGrid .bdir-card").count() == 4 and page.locator('a.portal-card[href="/brand"]').count() == 1
                  and "브랜드 입점·관리 포털" in page.inner_text(".portal-card"),
                  "브랜드 디렉터리(/brands): 입점 브랜드 4곳 + 포털 링크")
            check("예시 브랜드" in page.inner_text("#brandDir")
                  and page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth")
                  and bad_words_in(page.content()) == [], "브랜드 디렉터리: 예시 브랜드 표시·가로 스크롤 없음·금지어 0건")
            page.click('#bDirGrid .bdir-card[data-slug="mothers"]')
            page.wait_for_url("**/brands/mothers")
            page.wait_for_function("() => { var n = document.getElementById('bName'); return n && n.innerText === '마더스'; }")
            check("MOTHERS" in page.inner_text("#bHero") and "실리콘과 나무를 단순하게" in page.inner_text("#bHero"),
                  "디렉터리 → 마더스 브랜드관 이동")
            page.click('#bSampleGrid .bsample >> nth=0')
            page.wait_for_function("() => window.location.search.indexOf('tab=samples') !== -1")
            page.wait_for_selector("#sheet #sampleSubmit")
            check("샘플" in page.inner_text("#sheet") and page.locator("article.sample").count() >= 1,
                  "브랜드관 샘플 카드 → 홈 샘플 탭·신청 시트 열림")
            page.keyboard.press("Escape")
            page.wait_for_function("() => document.getElementById('sheetWrap').hidden")

            bp_edit = ctx.new_page()
            bp_edit.on("console", lambda m: console_errors.append("portal:" + m.text) if m.type == "error" else None)
            bp_edit.on("pageerror", lambda e: page_errors.append("portal:" + str(e)))
            bp_edit.set_viewport_size({"width": 390, "height": 1100})
            bp_edit.goto(B + "/brand?key=test-brand-key&name=" + quote("포털 테스트 브랜드"), wait_until="networkidle")
            bp_edit.wait_for_selector("#bpName")
            check(bp_edit.locator("#brandPortalEdit #bpSave").count() == 1 and "내 브랜드관 꾸미기" in bp_edit.inner_text("body"),
                  "브랜드 포털: 「내 브랜드관 꾸미기」 폼 표시")
            bp_edit.fill("#bpName", "포털 테스트 브랜드")
            bp_edit.fill("#bpNameEn", "PORTAL TEST")
            bp_edit.fill("#bpSlug", "portal-test")
            bp_edit.fill("#bpTagline", "포털에서 만든 첫째 줄\n둘째 줄 소개")
            bp_edit.fill("#bpStoryTitle", "2026 WINTER — 포털에서 만든 룩북")
            bp_edit.fill("#bpStoryBody", "포털에서 쓴 첫 문단이에요.\n\n소재와 제작 이야기를 두 번째 문단으로 적었어요.")
            bp_edit.fill("#bpMaterials", "오가닉 코튼, KC 인증 완료, 핸드메이드")
            bp_edit.fill("#bpHeroColor", "#3B57D9")
            bp_edit.fill("#bpWebsite", "https://example.com/portal-test")
            bp_edit.click("#bpSave")
            bp_edit.wait_for_function("() => document.getElementById('bpInfo').innerText.indexOf('저장했어요') !== -1")
            check(bp_edit.get_attribute("#bpPreview", "href") == "/brands/portal-test" and bp_edit.input_value("#bpSlug") == "portal-test",
                  "포털 꾸미기 저장 → PUT /api/brand-portal/profile 성공 · 미리보기 /brands/portal-test")
            bp_edit.evaluate("() => { var h = document.getElementById('portfolioEdit'); if (h) h.scrollIntoView({block: 'start'}); window.scrollBy(0, -12); }")
            bp_edit.wait_for_timeout(250)
            bp_edit.screenshot(path=os.path.join(DOWNLOADS, "bebe-brand-portal-edit.png"))
            check(os.path.getsize(os.path.join(DOWNLOADS, "bebe-brand-portal-edit.png")) > 15000, "브랜드 포털 꾸미기 폼 스크린샷 저장 (390×1100)")
            check(bp_edit.locator("#track option").count() == 2
                  and bp_edit.locator("#track option[value='b-grade']").count() == 1
                  and bp_edit.locator("#track option[value='testbed']").count() == 1,
                  "브랜드 포털: 기존 #track(b-grade/testbed) 캠페인 폼 그대로 유지")
            bp_edit.goto(B + "/brands/portal-test", wait_until="networkidle")
            bp_edit.wait_for_function("() => { var n = document.getElementById('bName'); return n && n.innerText === '포털 테스트 브랜드'; }")
            ptxt = bp_edit.inner_text("#brandPage")
            check("PORTAL TEST" in ptxt and "포털에서 만든 첫째 줄" in ptxt and "2026 WINTER — 포털에서 만든 룩북" in ptxt
                  and "포털에서 쓴 첫 문단이에요." in ptxt, "포털에서 꾸민 브랜드관에 국/영문명·2줄 소개·룩북 반영")
            bp_edit.click("#tabMaterial")
            check("오가닉 코튼" in bp_edit.inner_text("#bMaterialPanel") and "KC 인증 완료" in bp_edit.inner_text("#bMaterialPanel"),
                  "포털에서 저장한 소재 키워드가 소재·인증 탭에 표시")
            check(bp_edit.locator("#bExample").is_hidden(), "포털에서 만든 운영 브랜드관은 예시 브랜드 표시 없음")
            bp_edit.close()
            page.click('[data-tab="home"]')
            page.wait_for_selector("#homeSearch")

            print("─ 7-10. 아기방 집들이 — 홈 미리보기 · /rooms 필터 · + 태그 팝오버 · 궁금해요 토글 · 글쓰기 · 브랜드관 연결")
            page.wait_for_timeout(200)
            check(page.locator("#roomsPreview").count() == 1 and page.locator("#roomsPreview .rprev-card").count() == 3
                  and "아기방 집들이" in page.inner_text("#roomsPreview"),
                  "홈: 아기방 집들이 미리보기 카드 3개")
            check(page.locator('#roomsPreview a[href="/rooms"]').count() == 1
                  and "전체 보기" in page.inner_text('#roomsPreview a[href="/rooms"]')
                  and page.locator('#roomsPreview a[href="/rooms?write=1"]').count() == 1
                  and "우리 아기방 올리기" in page.inner_text('#roomsPreview a[href="/rooms?write=1"]'),
                  "홈 미리보기: 전체 보기 → /rooms · 우리 아기방 올리기 → /rooms?write=1")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"),
                  "홈: 아기방 집들이 미리보기 포함 390px 가로 스크롤 없음")
            page.click('#roomsPreview a[href="/rooms"]')
            page.wait_for_url("**/rooms")
            page.wait_for_selector("#roomGrid .room-card")
            check(page.locator("#roomGrid .room-card").count() == 4 and page.locator("#zoneChips .chip-btn").count() == 6,
                  "/rooms: 예시 집들이 4곳 · 공간 필터 칩 6종(전체+5)")
            check("아기 얼굴 없이 공간·용품 사진만 올려도 좋아요" in page.inner_text("#listView")
                  and "+ 우리 아기방 올리기" in page.inner_text("#listView"),
                  "/rooms: 프라이버시 안내 한 줄 · + 우리 아기방 올리기 버튼")
            check(page.locator("#roomGrid .room-card .pin").count() >= 10, "/rooms: 카드 사진 위 + 태그 핀")
            page.click('#zoneChips .chip-btn[data-zone="놀이방"]')
            page.wait_for_function("() => document.querySelectorAll('#roomGrid .room-card').length === 1")
            check("뒤집기 연습하는 놀이방" in page.inner_text("#roomGrid")
                  and page.get_attribute('#zoneChips .chip-btn[data-zone="놀이방"]', "aria-pressed") == "true",
                  "/rooms 필터: 놀이방 → 1곳")
            page.click('#zoneChips .chip-btn[data-zone="전체"]')
            page.wait_for_function("() => document.querySelectorAll('#roomGrid .room-card').length === 4")
            check(page.locator("#roomGrid .room-card").count() == 4, "/rooms 필터: 전체 → 4곳")
            tok_r = page.evaluate("() => { var c = document.querySelector('#roomGrid .room-card'); var cs = getComputedStyle(c); return {border: cs.borderTopWidth, shadow: cs.boxShadow, radius: cs.borderTopLeftRadius, bg: getComputedStyle(document.body).backgroundColor, chip: getComputedStyle(document.querySelector('#zoneChips .chip-btn')).borderTopLeftRadius}; }")
            check(tok_r["border"] == "1px" and tok_r["shadow"] == "none" and tok_r["radius"] == "20px"
                  and tok_r["bg"] == "rgb(250, 247, 238)" and tok_r["chip"] == "12px",
                  "/rooms 카드: 순백 헤어라인 1px · 20px 라운드 · 그림자 없음 · 크림 바탕 · 12px 칩")
            check(page.evaluate("() => document.documentElement.scrollWidth <= window.innerWidth"), "/rooms: 390px 가로 스크롤 없음")
            check(bad_words_in(page.content()) == [], "/rooms: 금지어 0건")
            page.set_viewport_size({"width": 390, "height": 900})
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(250)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-rooms-list.png"))
            check(os.path.getsize(os.path.join(DOWNLOADS, "bebe-rooms-list.png")) > 20000,
                  "아기방 집들이 목록 스크린샷 저장 (390×900)")

            seeds = requests.get(B + "/api/rooms").json()["rooms"]
            bed = [r for r in seeds if r["zone"] == "침대존"][0]
            page.goto(B + "/rooms/%d" % bed["id"], wait_until="networkidle")
            page.wait_for_selector("#detailPins .pin")
            check(page.locator("#detailPins .pin").count() == 4 and "잠투정 줄인 6개월 침대존" in page.inner_text("#detailTitle"),
                  "/rooms/<id>: 상세 사진 위 + 태그 핀 4개 · 제목")
            check(page.locator("#detailTagList .tag-pill").count() == 4 and "예시 집들이" in page.inner_text(".detail-info"),
                  "상세: 제품 태그 목록 · 예시 집들이 표시")
            page.click('#detailPins .pin >> nth=0')
            page.wait_for_selector("#tagPop:not([hidden])")
            check(page.inner_text("#popLabel") == "기모 우주복" and page.locator("#popRelayed").is_visible()
                  and page.get_attribute("#popBrand", "href") == "/brands/cocori" and "코코리" in page.inner_text("#popBrand"),
                  "+ 태그 팝오버: 제품명 · 릴레이로 받았어요 배지 · 브랜드관 보러가기(/brands/cocori)")
            base_c = int(page.inner_text("#popCuriousCount"))
            check(base_c == 12, "팝오버: 궁금해요 기본 카운트 12")
            page.click("#popCurious")
            page.wait_for_function("(n) => Number(document.getElementById('popCuriousCount').innerText) === n + 1", arg=base_c)
            check(page.get_attribute("#popCurious", "aria-pressed") == "true", "궁금해요 토글: 누르면 +1 · 눌림")
            page.click("#popCurious")
            page.wait_for_function("(n) => Number(document.getElementById('popCuriousCount').innerText) === n", arg=base_c)
            check(page.get_attribute("#popCurious", "aria-pressed") == "false", "궁금해요 토글: 다시 누르면 취소·원복")
            page.click("#popCurious")
            page.wait_for_function("(n) => Number(document.getElementById('popCuriousCount').innerText) === n + 1", arg=base_c)
            page.click("#popClose")
            check(page.locator("#tagPop").is_hidden(), "팝오버 닫기")
            page.click('#detailPins .pin >> nth=1')
            page.wait_for_selector("#tagPop:not([hidden])")
            check(page.inner_text("#popLabel") == "터미타임 거울" and page.get_attribute("#popBrand", "href") == "/brands/mothers",
                  "다른 핀: 터미타임 거울 → 마더스 브랜드관")
            page.click('#detailPins .pin >> nth=0')
            page.wait_for_function("() => document.getElementById('popLabel').innerText === '기모 우주복'")
            page.set_viewport_size({"width": 390, "height": 950})
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-rooms-detail.png"))
            check(os.path.getsize(os.path.join(DOWNLOADS, "bebe-rooms-detail.png")) > 20000,
                  "아기방 상세 + 팝오버 스크린샷 저장 (390×950)")
            check(bad_words_in(page.content()) == [], "아기방 상세: 금지어 0건")
            page.set_viewport_size({"width": 390, "height": 844})
            page.click("#popClose")

            page.goto(B + "/rooms?write=1", wait_until="networkidle")
            page.wait_for_selector("#writeWrap:not([hidden])")
            check(page.locator("#rwForm").is_visible() and page.locator("#rwLoginNote").is_hidden(),
                  "글쓰기 시트: 로그인 상태 → 폼 표시")
            page.click('#rwZone [data-wzone="침대존"]')
            page.fill("#rwTitle", "브라우저 집들이 침대존")
            page.fill("#rwMonths", "5")
            page.fill("#rwArea", "2평")
            page.fill("#rwBody", "커튼을 암막으로 바꿨더니 낮잠이 길어졌어요.")
            page.locator("#rwCanvas").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            box = page.locator("#rwCanvas").bounding_box()
            page.mouse.click(box["x"] + box["width"] * 0.3, box["y"] + box["height"] * 0.4)
            page.wait_for_selector("#rwTags .rw-tag-row")
            page.fill("#rwTags .rw-tag-label >> nth=0", "기모 우주복")
            page.select_option("#rwTags .rw-tag-brand >> nth=0", "cocori")
            page.check("#rwTags .rw-tag-relayed >> nth=0")
            page.locator("#rwCanvas").scroll_into_view_if_needed()
            page.wait_for_timeout(150)
            box = page.locator("#rwCanvas").bounding_box()
            page.mouse.click(box["x"] + box["width"] * 0.7, box["y"] + box["height"] * 0.6)
            page.wait_for_function("() => document.querySelectorAll('#rwTags .rw-tag-row').length === 2")
            page.fill("#rwTags .rw-tag-label >> nth=1", "우드 모빌")
            check(page.locator("#rwPins .rw-pin").count() == 2, "글쓰기: 사진 터치로 + 태그 위치 2개 찍기")
            page.click("#rwSubmit")
            page.wait_for_url("**/rooms/*")
            page.wait_for_selector("#detailPins .pin")
            check("브라우저 집들이 침대존" in page.inner_text("#detailTitle") and page.locator("#detailPins .pin").count() == 2
                  and page.locator("#detailTagList .tag-pill").count() == 2,
                  "우리 아기방 올리기 → 새 집들이 상세로 이동 (제목·+ 태그 2개)")
            page.wait_for_selector("#roomNotice")
            check("아기방을 올렸어요" in page.inner_text("#roomNotice") and "+20P" in page.inner_text("#roomNotice"),
                  "첫 아기방 집들이 → +20P 안내")
            page.click('#detailPins .pin >> nth=0')
            page.wait_for_selector("#tagPop:not([hidden])")
            check(page.locator("#popRelayed").is_visible() and page.get_attribute("#popBrand", "href") == "/brands/cocori",
                  "새 집들이 태그: 릴레이로 받았어요 · 코코리 브랜드관 연결 유지")
            page.click("#popClose")
            page.goto(B + "/rooms", wait_until="networkidle")
            page.wait_for_selector("#roomGrid .room-card")
            check(page.locator("#roomGrid .room-card").count() == 5 and "브라우저 집들이 침대존" in page.inner_text("#roomGrid"),
                  "새 집들이가 /rooms 목록에 반영 (5곳)")

            actx = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR")
            anon_page = actx.new_page()
            anon_page.on("console", lambda m: console_errors.append("rooms-anon:" + m.text) if m.type == "error" else None)
            anon_page.on("pageerror", lambda e: page_errors.append("rooms-anon:" + str(e)))
            anon_page.goto(B + "/rooms?write=1", wait_until="networkidle")
            anon_page.wait_for_selector("#writeWrap:not([hidden])")
            check(anon_page.locator("#rwLoginNote").is_visible() and anon_page.locator("#rwForm").is_hidden(),
                  "글쓰기: 비로그인 → 로그인 안내 (폼 숨김)")
            anon_page.goto(B + "/rooms/%d" % bed["id"], wait_until="networkidle")
            anon_page.wait_for_selector("#detailPins .pin")
            anon_page.click('#detailPins .pin >> nth=0')
            anon_page.wait_for_selector("#tagPop:not([hidden])")
            ac = int(anon_page.inner_text("#popCuriousCount"))
            anon_page.click("#popCurious")
            anon_page.wait_for_function("(n) => Number(document.getElementById('popCuriousCount').innerText) === n + 1", arg=ac)
            check(anon_page.get_attribute("#popCurious", "aria-pressed") == "true", "비로그인 세션도 궁금해요 토글 가능 (+1)")
            anon_page.click("#popCurious")
            anon_page.wait_for_function("(n) => Number(document.getElementById('popCuriousCount').innerText) === n", arg=ac)
            actx.close()

            page.set_viewport_size({"width": 390, "height": 1100})
            page.goto(B + "/brands/cocori", wait_until="networkidle")
            page.wait_for_function("() => { var n = document.getElementById('bName'); return n && n.innerText === '코코리'; }")
            check(page.locator("#bRooms").count() == 1 and "이 브랜드가 놓인 아기방" in page.inner_text("#bRooms")
                  and page.locator("#bRoomGrid .broom-card").count() >= 2,
                  "브랜드관: 「이 브랜드가 놓인 아기방」 섹션 — 코코리 태그 집들이 카드")
            check(page.locator("#bRoomGrid .broom-card").first.get_attribute("href").startswith("/rooms/")
                  and "브라우저 집들이 침대존" in page.inner_text("#bRoomGrid"),
                  "브랜드관 아기방 카드: /rooms/<id> 연결 · 새 집들이 포함")
            check(page.locator("#bHero a").count() == 0 and page.locator("#bHero .hero-nav").count() == 0
                  and page.locator("header.topbar a.top-back").count() == 1 and page.locator("header.topbar a.top-link").count() == 1,
                  "브랜드관: 히어로 안쪽 중복 버튼 제거 (상단 스티키 헤더에만 ← 베베 릴레이·브랜드 목록)")
            page.evaluate("() => { var s = document.getElementById('bRooms'); s.scrollIntoView({block: 'start'}); window.scrollBy(0, -64); }")
            page.wait_for_timeout(300)
            page.screenshot(path=os.path.join(DOWNLOADS, "bebe-brand-rooms.png"))
            check(os.path.getsize(os.path.join(DOWNLOADS, "bebe-brand-rooms.png")) > 20000,
                  "브랜드관 아기방 섹션 스크린샷 저장 (390×1100)")
            check(bad_words_in(page.content()) == [], "브랜드관(아기방 섹션): 금지어 0건")
            page.click('#bRoomGrid .broom-card >> nth=0')
            page.wait_for_url("**/rooms/*")
            page.wait_for_selector("#detailPins .pin")
            check("브라우저 집들이 침대존" in page.inner_text("#detailTitle"), "브랜드관 아기방 카드 → /rooms/<id> 이동")
            page.set_viewport_size({"width": 390, "height": 844})
            page.goto(B + "/", wait_until="networkidle")
            page.wait_for_selector("#homeSearch")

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
