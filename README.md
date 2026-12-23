# 베베 릴레이 — 웹사이트 (relay-web)

같은 출생월·같은 성별의 1년 터울 아기를 **의형제·자매**로 엮어 옷·용품을 물려주고, 그 기록을 남기는 매칭 플랫폼의 **실제 웹서비스 코드**입니다.
미니앱 미리보기(`mini-apps/baby-relay-idea/`)를 여러 사람이 함께 쓰는 웹 수준으로 끌어올렸습니다. **배포·결제·도메인 구입은 하지 않았습니다**(아래 "사용자가 직접 해야 할 일" 참고).

- 서비스 이름은 **가칭 베베 릴레이**(2026-12-22 잠정 확정, 최종 확정 아님)이고 화면에는 이 이름이 하드코딩되어 있습니다.
- 회원은 전액 무료, 수익은 브랜드 샘플 캠페인·피드백 리포트 쪽만. 옷은 당사자끼리 직접 주고받고 플랫폼은 기록만 합니다.

---

## 1. 지금 바로 로컬에서 열어 보기

```bash
cd relay-web
pip install -r requirements.txt          # Flask, gunicorn, requests
DATA_DIR=./data FLASK_SECRET_KEY=dev-secret-change-me RELAY_ADMIN_KEY=admin123 python3 app.py
# → 브라우저에서 http://127.0.0.1:8080  (관리자: http://127.0.0.1:8080/admin?key=admin123)
```

- 첫 화면에서 **"로컬 테스트로 시작하기 (로그인 없이)"** → 가입 화면(알콩이로 미리 채워짐) → [필수] 동의 체크 → 시작.
- 카카오 키 없이도 전체 흐름(가입 → 옷 추가 → 사진 → 받음 인증 → 넘김 후기 → 등급 → 샘플 신청·수령 → 알림 → 로그아웃 → 재가입 → 회원 탈퇴)이 그대로 돕니다.
- 카카오 로그인 버튼은 키가 없으면 **"준비 중" 안내 시트**가 뜹니다(graceful fallback). `KAKAO_REST_API_KEY` 를 넣으면 그 버튼이 바로 실제 카카오 로그인 링크가 됩니다.
- 운영 모드(카카오 키 있음)에서는 로컬 로그인이 자동으로 꺼집니다(`RELAY_ALLOW_DEV_LOGIN` 기본 0).

### 환경변수

| 변수 | 기본값 | 설명 |
|---|---|---|
| `FLASK_SECRET_KEY` | dev 문자열 | 세션 쿠키 서명 키. **운영에서는 반드시 임의의 긴 문자열**로. |
| `DATA_DIR` | `./data` | SQLite DB·업로드 사진이 저장되는 폴더(영구 볼륨). |
| `RELAY_DB_PATH` | `$DATA_DIR/relay-web.sqlite3` | DB 파일 경로를 따로 지정. |
| `RELAY_UPLOAD_DIR` | `$DATA_DIR/uploads` | 사진 저장 폴더. |
| `KAKAO_REST_API_KEY` | (없음) | 카카오 디벨로퍼스 **REST API 키**. 있으면 카카오 로그인 ON. |
| `KAKAO_CLIENT_SECRET` | (없음) | 카카오 클라이언트 시크릿을 켰을 때만. |
| `KAKAO_REDIRECT_URI` | 자동(`<요청 도메인>/api/auth/kakao/callback`) | 카카오에 등록한 Redirect URI와 같아야 함. |
| `RELAY_SEED_EXAMPLES` | `1` | 예시 데이터(예시 엄마 4명·옷 4개·짝 5개·브랜드 4곳(캠페인 12개·기록 24건)·후기) **켜기(1)/끄기(0)**. 운영은 `0`. |
| `RELAY_ALLOW_DEV_LOGIN` | 키 없으면 1, 있으면 0 | 로그인 없이 로컬 세션을 만드는 버튼. 운영은 `0`. |
| `RELAY_PREFILL` | 시드와 같음 | 가입 화면에 예시(티애·알콩이)를 미리 채움. 운영은 `0`. |
| `RELAY_ADMIN_KEY` | (없음) | 관리자 페이지 입장 키. `/admin?key=<값>`. 없으면 `/admin` 안 열림. |
| `RELAY_BRAND_KEY` | (없음) | 브랜드 페이지 입장 키. `/brand?key=<값>`. 없으면 `/brand` 안 열림. |
| `RELAY_BRAND_NAME` | `테스트 브랜드` | 브랜드 페이지에 보이는 브랜드 이름(또는 `/brand?key=...&name=브랜드명`). |
| `RELAY_HTTPS` | `0` | `1` 이면 세션 쿠키 `Secure`(HTTPS 전용). |
| `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` | (없음) | 사진·케어라벨 **AI 비전 인식**용 키. 있는 키를 우선순위(OpenAI → Anthropic → Gemini)로 쓴다. 없으면 파일 이름·이미지 색 기반 규칙 인식 + 샘플 프리셋으로 동작. 모델은 `RELAY_VISION_MODEL_OPENAI`(기본 `gpt-4o-mini`)·`RELAY_VISION_MODEL_ANTHROPIC`(기본 `claude-3-5-sonnet-latest`)·`RELAY_VISION_MODEL_GEMINI`(기본 `gemini-2.0-flash`)로 바꿀 수 있다. |
| `PORT` | `8080` | 로컬 실행 포트. |

운영 예:
```bash
DATA_DIR=/data FLASK_SECRET_KEY=<임의 긴 문자열> KAKAO_REST_API_KEY=<REST 키> \
RELAY_SEED_EXAMPLES=0 RELAY_ALLOW_DEV_LOGIN=0 RELAY_PREFILL=0 RELAY_ADMIN_KEY=<관리자 키> RELAY_HTTPS=1 \
gunicorn -w 2 -b 0.0.0.0:8080 app:app
```

---

## 2. 파일 구조

```
relay-web/
├── app.py                 Flask 백엔드 + 스키마(SCHEMA) + 예시 카탈로그(SEED, 예시 브랜드·기록 포함)
├── index.html             화면 전체(표준 HTML/CSS/JS, 외부 리소스 0) — 로그인·가입·홈·옷장·층 지도·옷 여정·선배 등급·샘플·브랜드관(/브랜드 상세·데이터 지표)·알림·탈퇴·옷 추가 등록
├── admin.html             운영 관리자 화면(집계·이용자 목록·알림 발송함·브랜드관 추가/수정)
├── brand.html             브랜드 캠페인 화면(내 브랜드 소개·지표, 내 브랜드관 꾸미기, 월령·등급으로 대상 고르기, 추가 질문, 보낸 캠페인)
├── brand-page.html        입점 브랜드 전용 브랜드관(/brands/<slug> 4단 룩북 + 「이 브랜드가 놓인 아기방」) · 입점 브랜드 디렉터리(/brands) — 로그인 없이 열람
├── rooms.html             아기방 집들이(/rooms 목록 · /rooms/<id> 상세 — 사진 위 + 제품 태그 핀 · 궁금해요 토글 · 글쓰기 시트)
├── story.html / story-en.html   전용 브랜드 스토리(/story · /story/en)
├── migrate.py             구 미니앱 SQLite → relay-web DB 마이그레이션(스키마 v10)
├── requirements.txt       Flask / gunicorn / requests
└── tests/
    ├── e2e_api.py         API 통합 테스트(실제 서버 기동, 180개 확인)
    ├── e2e_browser.py     헤드리스 Chromium E2E(73개 확인 · 콘솔 오류 0)
    └── screenshots/       E2E가 남긴 화면 캡처
```

### DB 테이블 (SQLite, 사용자별 `user_key` 행 분리)

| 테이블 | 내용 |
|---|---|
| `users` | `user_key`(PK), `auth_provider`(kakao/dev/pickle), `kakao_id`(회원번호만), `status`, `is_admin`, `created_at`, `last_login_at` |
| `profiles` | 보호자 닉네임, 아이 태명·닉네임, 출생 연·월, 성별, 필수 동의 2개(수집·이용 / 보호자), 선택 동의 여부·시각 |
| `user_items` | 이용자가 추가 등록한 옷·용품(종류·이름·사이즈·상태·받은 곳·받은 날·메모·사진 경로). 선배가 넘긴 복사본이면 `giver_item_id`·`giver_key`로 원본 연결, 브랜드 옷이면 `brand_id`로 brands 연결(넘김 복사본에도 그대로 이어짐). **v6**: `brand_name`(브랜드 이름), `item_status_type`(새상품/중고), `condition_grade`(최상/상/중), `box_tag_status`(있음/택만 있음/없음), `usage_count_band`(미사용/1~3회/4~10회/10회 이상), `laundry_status`(세탁 완료/세탁 미완료/사용 전 세탁 권장), `care_label_photo`(케어라벨·사이즈 택 사진 경로), `ai_recognized`(AI 자동 인식 사용 여부) |
| `item_records` | 받음 인증(`cert_json`: 시각·사진), 넘김 후기(`pass_json`: 몇 달·상태·한마디·사진 동의) |
| `brands` | 브랜드관 — `slug`(주소 키, UNIQUE), 이름·한 줄/2줄 소개·소개 문단·취급 품목(`items_json`)·링크(브랜드관 `websiteUrl`)·로고(data-URI, 없으면 이니셜 원형)·대표 색·`is_seed`(1=예시 브랜드, `RELAY_SEED_EXAMPLES=0` 이면 숨김). **v9 쇼케이스**: `name_en`(영문명), `hero_color`(히어로 #RRGGBB), `hero_image`(선택), `story_title`(룩북 제목), `story_body`(스토리 본문), `materials_json`(소재/인증 키워드), `likes_base`(예시 기본 찜 수) |
| `brand_likes` | 브랜드 찜 토글 — `brand_id`, `liker_key`(로그인 `u:<user_key>` 또는 기기별 익명 세션 토큰 `a:<토큰>`), `created_at`, PK(brand_id, liker_key) — v9 |
| `rooms` | 아기방 집들이 — `user_key`, `author_name`(보호자 닉네임), `title`, `zone`(`침대존`/`수유존`/`이유식존`/`놀이방`/`전체방`), `baby_months`(선택), `area_text`(선택), `body`(소개·팁), `image_url`(data:image/ · https:// · /media/ · 공간 일러스트), `is_seed`, `curious_count_base`(시드용), `created_at` — v10 |
| `room_tags` | 사진 위 `+` 제품 태그 — `room_id`, `label`(제품명), `brand_slug`(brands.slug 연결, 선택), `sample_id`, `relay_item_id`, `is_relayed`(`릴레이로 받았어요`), `pos_x`·`pos_y`(0~100%), `curious_count`(기본 누적) — v10 |
| `room_tag_curious` | 궁금해요 토글 — `tag_id`, `liker_key`(로그인 `u:<user_key>` 또는 비로그인 서명 세션 `a:<토큰>`), `created_at`, PK(tag_id, liker_key) — v10 |
| `sample_requests` | 샘플 신청·수령 시각, `brand_id`(해당 브랜드) |
| `matches` | 자동 매칭 제안(선배 `from_key` → 후배 `to_key`, 옷=같은 달 12개월 터울 / 장난감=개월 수 차이, 상태 suggested→certified→passed) |
| `notifications` | 웹 알림(매칭·인증 받음·릴레이·샘플·옷 등록·사이즈 알림·관심). `ref_item_id`(v6)는 사이즈 알림·관심 알림에서 연결된 옷·용품 id |
| `email_outbox` | 이메일 발송 자리(주소는 수집하지 않아 지금은 적재만; 실제 발송 워커는 아직 없음) |
| `reviews` | 받은 상품 후기(한마디·상태·별점 `rating` 1~5) — 선배가 넘긴 복사본이면 선배의 ‘준 상품’에 후기로 달림, `brand_id`로 브랜드 연결 |
| `review_requests` | ‘후기 좀 달아주세요’ 요청(준 상품별) — 지금은 사이트 안 알림으로 전달 |
| `brand_campaigns` / `brand_campaign_targets` | 브랜드가 월령·등급으로 보낸 캠페인과 대상(회원별 알림만 발송). `brand_id`로 brands 연결(브랜드 상세의 ‘진행 중인 샘플 캠페인’) |
| `size_alerts` | 다음 사이즈 자동 알림 조건 — `user_key`, `sizes_json`, `categories_json`, `seasons_json`, `brand` |
| `size_alert_matches` | 사이즈 알림 조건과 맞아 알림이 간 기록(`alert_id`, `user_key`, `item_id`, UNIQUE(alert_id,item_id)) — 알림에서 미리보기 접근 권한의 근거 |
| `item_interests` | 사이즈 알림으로 본 옷에 ‘받고 싶어요’를 누른 기록(`item_id`, `user_key`) — 주인에게 관심 알림 1회 |
| `schema_meta` | 스키마 버전(`version=10`) |

> **일부러 없는 컬럼**: 실명, 생일의 ‘일’, 주소·동네, 전화번호, 이메일, 비밀번호. 추가하지 마세요.

### API 요약

- 화면: `GET /` · `GET /admin` · `GET /brand` · **`GET /brands`**(입점 브랜드 디렉터리) · **`GET /brands/<slug>`**(브랜드관 페이지, 없으면 404) · `GET /story` · `GET /story/en` · `GET /media/<경로>`(본인 사진만, 관리자는 전체)
- 설정·카탈로그: `GET /api/config` · `GET /api/load`(예시 데이터는 플래그에 따라 빔)
- 브랜드관(공개): `GET /api/brands`(목록 카드 — 로고·이니셜, 이름·영문명·2줄 소개·품목, 히어로 컬러·룩북·소재 키워드, 진행 샘플 수·찜 수·옷 후기 수) · `GET /api/brands/<slug>`(상세 — 소개·품목·진행 캠페인·`samples`(트랙 2 샘플 목록·D-day)·`relayItems`·옷 후기·지표) · `GET /api/brands/<slug>/stats`(데이터 지표 단독) · **`POST /api/brands/<slug>/like`**(찜 토글 — 로그인 또는 기기(세션)별 1회) · **`PUT /api/brand-portal/profile`**(브랜드 포털 「내 브랜드관 꾸미기」 저장 — 국/영문명·슬러그·2줄 소개·룩북 제목/본문·소재 키워드·히어로 컬러/이미지·웹사이트)
- 로그인: `POST /api/auth/dev` · `GET /api/auth/kakao/start` · `GET /api/auth/kakao/callback` · `POST /api/auth/logout` · `POST /api/account/withdraw`(즉시 파기)
- 내 정보: `GET /api/me` · `POST /api/profile`(저장 시 자동 매칭 제안 + 알림)
- 옷·사진: `POST /api/items`(선택 `brandSlug` — 브랜드관에서 옷을 올리면 브랜드에 연결 · v6 원터치 옵션 5종·`brand`·`careLabelPhoto`·`aiRecognized`) · `POST /api/photos`(multipart, 2MB·JPG/PNG/WebP) · **`POST /api/items/analyze-photo`**(사진·케어라벨 AI 인식: multipart `photo`/`carePhoto` 또는 JSON `{preset}` / `{photoUrl, carePhotoUrl}`) · **`GET /api/items/analyze-presets`** · `POST /api/items/<id>/cert` · `POST /api/items/<id>/pass` · **`GET /api/items/<id>/preview`** · **`GET /api/items/<id>/photo?which=care`** · **`POST /api/items/<id>/interest`**
- 샘플·알림: `POST /api/samples/<id>/apply`(본문에 `brandConsent: true`와 **`shippingConsent: true`(샘플 배송 동의·필수)** — 없으면 400. 받는 분 성함·주소·연락처는 그 캠페인 배송 목적으로만 전달·배송 완료 후 파기, DB에 주소 저장 안 함) · `POST /api/samples/<id>/receive` · **`GET /api/notifications`** · `POST /api/notifications/read`(본문 `{id}` 있으면 단건, 없으면 전체 읽음)
- 다음 사이즈 알림: **`GET /api/size-alerts`** · **`POST /api/size-alerts`** · **`DELETE /api/size-alerts/<id>`** (`sizes` 필수, `categories`·`seasons`·`brand` 선택)
- 후기·검색: `POST /api/items/<id>/review`(선택 `rating` 1~5 별점) · `POST /api/review-requests/<giver_item_id>` · `GET /api/search?q=`(후기 등급·후기 수만)
- 브랜드(키 세션): `GET /brand` · `GET /api/brand/profile`(자기 브랜드 소개·캠페인·지표) · `GET /api/brand/members?band=&grade=` · `POST /api/brand/campaign` · `GET /api/brand/campaigns` — 회원에게는 사이트 안 알림만 가고, 브랜드에 보이는 정보는 닉네임·아이 태명·월령·등급·후기 수뿐(주소·연락처·실명 없음)
- 관리자: `GET /api/admin/summary` · `GET /api/admin/users` · `GET /api/admin/brands` · `POST /api/admin/brands`(브랜드 추가·수정 + 진행 캠페인 동기화) (`X-Admin-Key` 헤더 또는 `/admin?key=` 세션)

---

## 3. 이번에 새로 만든 것 (작업 1 체크리스트)

- [x] **다중 사용자 DB 구조** — 사용자별 `user_key` 행 분리, `users`에 로그인 방식·상태, `user_items`·`matches`·`notifications`·`email_outbox` 추가, `schema_meta` 버전, **`migrate.py`**(구 미니앱 `relay.sqlite3` → 새 DB, 재실행 안전).
- [x] **카카오 로그인 실제 OAuth 흐름** — `KAKAO_REST_API_KEY` 환경변수, `/api/auth/kakao/start`→`callback`, state CSRF 대조, code→token 교환(`kauth.kakao.com`), `/v2/user/me`에서 **회원번호(id)와 닉네임만** 확인(닉네임은 세션에만 두고 가입 화면 ‘보호자 닉네임’ 칸에 미리 채움, 저장 안 함), 토큰은 저장하지 않고 버림. 이메일·전화번호는 요청하지 않음. 키가 없으면 “카카오 로그인 준비 중” 시트 + 로컬 테스트 버튼. 동의항목은 닉네임만 쓰도록 README 4장 안내.
- [x] **필수 동의 2개** — ① 개인정보 수집·이용 동의 ② 아이 정보 수집에 대한 보호자 동의(+선택: 후기·사진 브랜드 마케팅). 서버가 둘 다 검사.
- [x] **마이페이지 탭** — ① 내 프로필(보호자 닉네임·아이 태명·생년월·성별, 수정) ② **받은 상품**(받은 날 인증·후기 쓰기·후기 상태) ③ **준 상품**(후배 후기 달렸는지·‘후기 좀 달아주세요’ 요청·달린 후기 내용)·받은/준/쓴 후기 수 요약 ④ 내가 남긴 기록(인증·후기·넘김) ⑤ 샘플 신청·수령 내역 ⑥ 동의 현황(선택 동의 재선택·철회) ⑦ 로그아웃·회원 탈퇴(즉시 파기 안내) ⑧ 닉네임·아이 태명 검색(결과엔 **후기 등급·후기 수**·월령·성별만, 실명·지역·연락처 미노출) ⑨ 받은/샘플 항목의 **[새 상품 사러 가기]** 버튼(추적 코드 `?ref=회원토큰&utm_...` 자리, `shopLink()`에 제휴 링크 삽입 지점 주석).
- [x] **후기 등급·옷 타임라인·후기 요청** — 받은 상품 후기(`POST /api/items/<id>/review`) → 씨앗·릴레이·골드 후기 등급(1~3 / 4~9 / 10+), 준 상품에 후배 후기 달림 여부, 없으면 `POST /api/review-requests/<id>` → 사이트 안 알림(이메일·알림톡 발송은 다음 단계). 넘길 때 매칭된 후배의 ‘받은 상품’에 복사본이 생겨 후배가 인증·후기를 남긴다.
- [x] **홈(메인) 개편** — 내 등급·내 아이(히어로) → 레벨·등급(내 선배 등급·쓴 후기 수·등급 사다리, ‘등급 높은 선배 먼저’ 안내) → 오늘 할 일 → **함께하는 브랜드**(예시 브랜드 칩, 브랜드 확정 시 밀어 넣는 자리) → 샘플 캠페인 → 층·이웃. 샘플 화면에도 ‘등급 높은 선배 우선’·‘우수 후기 보상(포인트)’ 안내 한 줄.
- [x] **로그아웃·회원 탈퇴(즉시 파기)** — 홈 ‘내 정보’의 [로그아웃]·[회원 탈퇴] 버튼, 탈퇴 확인 시트(확인 체크해야 활성), 서버가 프로필·등록 옷·인증·후기·샘플·알림·매칭·**사진 파일까지 즉시 삭제**, 세션 해제.
- [x] **개인정보 3항목 원칙** — 보호자 닉네임 / 아이 태명·닉네임 / 생년월(연·월)+성별만. 실명·생일 ‘일’·주소·전화·이메일·비밀번호 칸 없음(테스트로 확인).
- [x] **옷·용품 추가 등록 화면** — 옷장 위 [+ 옷·용품 추가 등록] → 종류(옷/장난감/용품)·이름·사이즈·상태·받은 곳(닉네임)·받은 날·한마디·사진 1장. 등록 후 기존 인증/후기/옷 여정/등급 흐름에 그대로 합류.
- [x] **매칭·알림** — 프로필 저장 시 같은 달 12개월 터울 옷 매칭 / ±1~6개월 장난감 매칭을 자동 제안하고 양쪽에 알림. 후배가 ‘받았습니다’ 인증 → 선배에게 알림·매칭 상태 `certified`, 넘김 후기 → `passed` + 후배에게 알림. 상단 [알림 N] 버튼과 알림 시트(모두 읽음). 이메일 발송은 `email_outbox` 자리만(로그 출력).
- [x] **관리자 화면** — `/admin?key=<RELAY_ADMIN_KEY>`: 핵심 집계, 월령·성별 분포, 이용자 목록(닉네임만·키 앞 6자), 알림 발송함, 예시·카카오·스키마 플래그.
- [x] **사진 업로드 → 로컬 디렉토리** — `POST /api/photos` → `DATA_DIR/uploads/<사용자해시>/<uuid>.jpg`. `app.py`의 `# ▼ 배포 시 교체 지점` 주석(오브젝트 스토리지) 표시. 파일 형식은 매직바이트로 검사, 2MB 상한, 본인 폴더만 조회.
- [x] **예시 데이터 플래그** — `RELAY_SEED_EXAMPLES=0` 이면 예시 엄마·옷·짝·샘플이 사라지고 층·등급 구조만 남음(화면도 빈 상태 문구로 대응, 테스트 확인).
- [x] **테스트** — `tests/e2e_api.py` 69개 확인 통과, `tests/e2e_browser.py` 헤드리스 Chromium(390×844) 30개 확인 통과·**콘솔 오류 0·페이지 오류 0**, 스크린샷 `tests/screenshots/`.

### 테스트 실행

```bash
cd relay-web
python3 tests/e2e_api.py                 # 서버를 스스로 띄웠다 내림 (requests만 필요)

# 헤드리스 브라우저 (playwright + Chromium 필요)
PLAYWRIGHT_BROWSERS_PATH=/workspace/.pw-browsers \
LD_LIBRARY_PATH=/workspace/.tmp/chromelibs/usr/lib/x86_64-linux-gnu:/workspace/.tmp/chromelibs/lib/x86_64-linux-gnu \
python3 tests/e2e_browser.py

# 구 미니앱 DB 마이그레이션
python3 migrate.py --from ../mini-apps/baby-relay-idea/data/relay.sqlite3 --to ./data/relay-web.sqlite3
```

---

## 4. 카카오 로그인 켜는 순서 (사용자 본인 카카오 계정)

1. https://developers.kakao.com → 로그인 → **내 애플리케이션 → 애플리케이션 추가하기** (앱 이름: 베베 릴레이, 사업자명: 개인사업자 또는 개인)
2. **앱 키**에서 **REST API 키** 복사 (`KAKAO_REST_API_KEY`). 필요하면 클라이언트 시크릿도 켜서 `KAKAO_CLIENT_SECRET`으로.
3. **카카오 로그인 → 활성화 ON**, **Redirect URI** 등록:
   - `https://<도메인>/api/auth/kakao/callback`
   - 로컬 테스트용 `http://127.0.0.1:8080/api/auth/kakao/callback` 도 추가 가능
4. **동의항목**은 **닉네임만** 필수 동의. 이메일·전화번호·성별·생일·연령대·배송지·계좌 등은 **비활성(받지 않음)** — 우리는 회원번호(id)조차 닉네임 없이도 받을 수 있고, 카카오 닉네임은 저장하지 않습니다.
5. 서버 환경변수에 `KAKAO_REST_API_KEY`(·`KAKAO_CLIENT_SECRET`·`KAKAO_REDIRECT_URI`)를 넣고 재시작 → 첫 화면 버튼이 카카오 로그인으로 바뀜.
6. (선택) 회원 탈퇴 시 카카오 **연결 끊기**(`v1/user/unlink`)까지 호출하려면 탈퇴 시점에 토큰이 필요합니다. 지금은 토큰을 저장하지 않으므로 연결 끊기는 하지 않고, 사용자가 카카오 계정 설정에서 직접 연결을 끊을 수 있다고 안내하는 상태입니다(문서화된 미구현).

> 토큰·시크릿은 서버에만. 브라우저 JS·URL·저장소·깃허브에 넣지 마세요.

---

## 5. 사용자가 직접 해야 할 일 (본인 계정·결제 필요)

1. **서비스 이름 확정 + 도메인 구입** (후보: 아가사이·아가나눔·아가투 — `handoffs/relay-brand-name/report.md`) — 가비아/후이즈 등 본인 계정·결제.
2. **호스팅 가입** — Flask + 영구 볼륨 + HTTPS가 되는 곳(Fly.io, Render, Railway, Lightsail, 국내 호스팅 등). `gunicorn app:app` 한 줄로 뜨고 `DATA_DIR`을 영구 디스크에 연결.
3. **카카오 디벨로퍼스 앱 등록** — 위 4장.
4. **환경변수 설정** — `FLASK_SECRET_KEY`, `KAKAO_REST_API_KEY`, `RELAY_ADMIN_KEY`, `RELAY_SEED_EXAMPLES=0`, `RELAY_ALLOW_DEV_LOGIN=0`, `RELAY_PREFILL=0`, `RELAY_HTTPS=1`.
5. **개인정보 처리방침 보완·공개** — `ideas/릴레이-개인정보-서류-초안.md`의 빈칸(운영 이메일·연락처, 위탁 서비스: 호스팅·DB·스토리지, 국외 이전 여부)을 채워 `index.html`의 `sheetPolicy()` 문구에 반영. 화면 안 문구는 지금 초안 기준.
6. **상표 출원** — 이름 확정 후 35·42류 중심(41류는 아가스튜디오 결합상표와 겹치지 않게) — 변리사/특허로.
7. **첫 유료 캠페인 브랜드 1곳** — `ideas/릴레이-마케팅-전략.md`의 영업안 사용.

### 배포 체크리스트 (코드 쪽 남은 교체 지점)

- [ ] **DB**: 지금은 SQLite 파일 1개. 동시 사용자가 늘면 Postgres 등으로 교체(`app.py`의 `db()` 한 곳과 `?` 플레이스홀더 그대로). 백업 주기 설정.
- [ ] **사진**: `api_photo_upload()`의 `# ▼ 배포 시 교체 지점` — 로컬 저장 → S3/R2/Firebase Storage 업로드 + 서명 URL. 후기 사진은 브랜드 전달 후 30일 파기 작업(스케줄러) 추가.
- [ ] **이메일·알림**: `notify()`의 `email_outbox` 적재 → 실제 발송 워커(또는 카카오 알림톡). 이메일 주소는 받지 않는다는 원칙을 유지하려면 별도 동의·항목을 먼저 정해야 함.
- [ ] HTTPS, `RELAY_HTTPS=1`(Secure 쿠키), `SESSION_COOKIE_SAMESITE=Lax`(코드 기본).
- [ ] 관리자 계정 보호(키 길게, 필요하면 2단계 인증은 호스팅 앞단에서).
- [ ] `RELAY_SEED_EXAMPLES=0`, `RELAY_ALLOW_DEV_LOGIN=0`, `RELAY_PREFILL=0`.
- [ ] 카카오 회원 탈퇴 시 연결 끊기(`unlink`) 옵션.
- [ ] 백업·복구 리허설 1회.

---

## 6. 아직 안 한 것 · 결정 필요

- **다음 단계 기능 제안(이번 범위 밖) — 브랜드 로그인·관리 화면(기본판은 구현됨)**: `/brand?key=RELAY_BRAND_KEY`에서 ① 월령 구간 선택 ② 선배 등급 지정(등급 무관/골드/릴레이/씨앗) ③ 보낼 인원 ④ 추가 후기 질문 1~2개 ⑤ 보낸 캠페인 목록까지 동작. 아직 없는 것: **브랜드 회원가입 양식**(브랜드 이름 / 사업자등록번호 / 담당자 이름·직책 / 이메일 / 인스타 또는 공식 스토어 주소 / 이용약관 동의 — 사업자 정보라 실명·연락처 허용), **상품(샘플) 등록 섹션**(상품명 / 사진 1장 / 카테고리(소모품·내구품) / 대상 월령 / 대상 등급(옵션) / 나눌 수량 / 신청 마감일 / 추가 질문 1~2개 / 정품 구매 링크(추적 코드 자리) + **상품 URL 붙여넣으면 상품명·이미지·가격 자동 추출** — OG태그 `og:title`·`og:image`, 쇼핑몰별 차단 시 직접 입력 경로), 회원 샘플 카드와의 연결(지금은 고정 예시 4개), 캠페인 신청·수령·후기 응답률 집계, 배송 연계(회원 동의 후 별도 연결 지점).
- **다음 단계 기능 제안(이번 범위 밖) — 우수 후기 보상·포인트**: 브랜드가 추가 질문(1~2개)에 답한 회원에게 포인트를 더 주는 구조(기본 후기 + 사진 + 추가 질문 답변 = 포인트, 숫자는 예시). 포인트 적립 테이블·보상 전달은 아직 없고 화면 안내 문구만 있음.
- **다음 단계 기능 제안(이번 범위 밖) — 위시리스트·공유 바이럴**: 맨 아래층(출산 예정) 회원이 ‘선배 후기 좋은 필수템’ 랭킹에서 내 위시리스트를 만들고, 친구에게 공유 URL(`/wish/<토큰>`)·카카오 공유 버튼 한 줄로 보내는 기능. 임산부의 ‘뭐가 필요한지 모르겠다’를 풀고 친구·가족의 자연 방문을 만드는 루프(마케팅 문서 3-4장). 위시리스트 링크에는 추적 코드(`?ref=회원토큰`)를 심는다.
- **이름**: 가칭 ‘베베 릴레이’. 화면 제목·브랜드 문구에 하드코딩 — 최종 확정 시 `index.html`(title/브랜드 h1)·`admin.html`·README 일괄 교체.
- **매칭은 제안까지**: 같은 달 12개월 터울 자동 제안과 알림은 되지만, 관리자가 수동으로 짝을 바꾸거나 그룹(3~5팀)을 묶는 화면은 없음. 연락처 교환은 지금처럼 당사자끼리.
- **카카오 로그인 실서버 검증**: 코드는 완성(키 넣으면 바로 동작)이나, 이번에는 키가 없어 실제 카카오 서버 왕복은 시험하지 못함. 노션 4장 순서대로 키를 넣은 뒤 로그인 1회 확인 필요.
- **이메일·알림톡 발송**: 자리(`email_outbox`)만. 주소를 수집하지 않으므로 어떤 채널로 보낼지(알림톡·푸시·별도 동의 이메일) 결정 필요.
- **사진 모자이크·30일 자동 파기**, 신고·차단, 관리자 수동 매칭 편집, 백업 자동화는 다음 단계.
- **층·등급 이름**(0~3/3~6… 6개 층, 씨앗·릴레이·골드 선배)과 시드 예시 데이터 유지 여부는 이전 결정 그대로.
- **개인정보보호 책임자 연락처·위탁 서비스** 문구 확정 전.

---

## 7. 브랜드관 · 데이터 지표 (2026-12-21 추가 · 스키마 v5)

회원(엄마) 사이트에 **브랜드관**을 추가했습니다. 하단 탭 맨 끝 `마이` 앞에 **브랜드** 탭이 생겼고(홈의 ‘함께하는 브랜드’ 칩으로도 들어감), 회원가입 전 로그인 화면에는 나오지 않습니다.

### 화면 구조
- **목록(브랜드 탭)**: 브랜드 카드 — 로고(없으면 대표 색 원형에 첫 글자 이니셜)·이름·한 줄 소개·**참여 캠페인 수**·**이 브랜드 옷 후기 수**·진행 중 캠페인 수·취급 품목 태그. 예시 브랜드는 `예시` 표시.
- **상세(브랜드 1곳)**: 소개 문단·품목 태그·공식 링크(있을 때) → **[이 브랜드 옷 릴레이에 올리기]** · **[샘플 신청]** → **데이터 지표** → **진행 중인 샘플 캠페인**(대상 월령·모집 인원·마감일, 캠페인별 [샘플 신청]) → **이 브랜드 옷 후기**(인증 사진·아이 월령·사용 기간·상태·별점·한마디).
  - [이 브랜드 옷 릴레이에 올리기]는 옷 추가 등록 시트를 브랜드 연결(`brandSlug`) 상태로 연다. 그 옷이 인증·넘김·후기를 거치면 이 브랜드의 지표와 후기에 합산된다.
  - [샘플 신청]은 진행 중인 캠페인 중 실제 샘플(`sampleId`)이 있는 첫 캠페인의 신청 시트를 연다(없으면 샘플 탭으로).
  - 소비자 문구에는 수익 구조 언급을 넣지 않습니다(브랜드가 돈을 내는 지점은 내부 고려사항).
- **데이터 지표**(소비자: 문장형 요약 + 작은 막대 그래프 / 브랜드 화면: 같은 숫자를 숫자 위주로):
  1. **성별 분포** — 남아/여아 인원·%
  2. **월령 분포** — 0~3·3~6·6~9·9~12·12~15·15~18개월(+18개월+) 구간별 건수와 막대. 기준은 아이가 옷을 **받은 달의 개월 수**(프로필 생년월 ↔ `received_at`)
  3. **평균 사용 기간(개월)** — 넘김 기록(`pass_json.months`) 평균
  4. **후기 만족도** — 후기 별점(`reviews.rating`, 1~5) 평균. 별점은 후기 쓰기 시트에서 선택(기존 후기는 별점 없이도 저장됨)
  5. **상태 등급 분포** — 넘김 기록의 상태(깨끗·조금 낡음·오염) 건수·%
  6. **총 받은 인증 · 넘김 건수** — 연결된 기록의 인증/넘김 건수
  - 값은 **하드코딩하지 않고** 요청 때마다 브랜드에 연결된 기록(예시 브랜드는 `SEED['brands'][..]['records']` + `user_items.brand_id` 로 연결된 실제 기록)에서 집계합니다. 기록이 0건이면 `totalRecords=0`, 평균은 `null`로 돌려주고(0으로 나누지 않음) 화면은 “아직 기록이 0건이에요”로 표시. 1~2건이면 “아직 기록 N건” 안내를 함께 보여 줍니다.
  - 예시 브랜드 4곳(가상): **코코리**(유기농 면 아동복)·**마더스**(이유식·놀이 용품)·**아뜰리에 봄**(핸드메이드 신발·모자)·**하루베이비**(목욕·스킨케어) — 각각 캠페인 3개, 기록 6건(후기 6개). `RELAY_SEED_EXAMPLES=0` 이면 예시 브랜드·예시 샘플·기록이 모두 빠지고 운영 브랜드만 보입니다.

### API
| 메서드·경로 | 설명 |
|---|---|
| `GET /api/brands` | 공개 목록. `{ok, seedEnabled, brands:[{id, slug, name, tagline, intro, items, link, logo, accent, initial, example, campaignCount, openCampaignCount, reviewCount, recordCount}]}` |
| `GET /api/brands/<slug>` | 상세. `{ok, brand:{…+campaigns+reviews+stats}, campaigns, reviews, stats}` · 없으면 404 |
| `GET /api/brands/<slug>/stats` | 데이터 지표 단독. `{ok, slug, totalRecords, certCount, passCount, reviewCount, gender{male,female,total,malePct,femalePct}, ageBands[{label,count,pct}], avgMonths, monthsSample, avgRating, ratingSample, ratingScale, conditions[{label,count,pct}], conditionSample, topBand, topCondition, lowData, summary, exampleRecords, realRecords, hasExampleData}` — `exampleRecords`는 예시(가정치) 기록 수, `hasExampleData`는 화면의 ‘가정치’ 표시용 |
| `GET /api/admin/brands` | 관리자: 브랜드 목록(+캠페인·기록·후기 수, `bands` 월령 구분) — `X-Admin-Key` 또는 `/admin?key=` 세션 |
| `POST /api/admin/brands` | 관리자: 브랜드 추가(`id` 없음)·수정(`id` 있음). 본문 `{id?, name, slug?, tagline, intro, items(문자열 “a, b” 또는 배열), link?, accent?, logo?, campaigns?:[{id?, title, band, targetCount, closeAt}]}` — `campaigns`를 보내면 `brand_campaigns`를 그 목록으로 동기화(수정·추가·빠진 것 삭제). 예시 브랜드(`is_seed=1`)는 수정 불가 |
| `GET /api/brand/profile` | 브랜드 세션: 자기 브랜드 소개·캠페인·지표(운영자가 등록한 이름과 세션 브랜드명이 같을 때) |

- `POST /api/items` 에 `brandSlug` 를 추가로 보내면 `user_items.brand_id` 에 저장됩니다. 넘김 시 후배 복사본에도 `brand_id`가 이어지고, 후기 저장 시 `reviews.brand_id`·`rating`이 함께 저장됩니다(`brand_id`는 아이템에서 자동, `rating`은 선택 1~5, 범위 밖이면 400).
- `POST /api/brand/campaign`(브랜드 화면)으로 보낸 캠페인도 이름이 같은 브랜드가 있으면 `brand_id`가 붙어 브랜드 상세의 ‘진행 중인 샘플 캠페인’에 나타납니다.

### 관리자 화면 (`/admin?key=<RELAY_ADMIN_KEY>`)
하단 **브랜드관 관리**에서 [+ 새 브랜드 추가] → 이름·주소 키(slug, 비우면 `brand-xxxxxx` 자동)·한 줄 소개·취급 품목(쉼표)·공식 링크·대표 색·소개 문단, 그리고 **진행 캠페인**(제목·월령 구간·모집 인원·마감일 행 추가/삭제)을 넣고 [저장]. 운영 브랜드는 [수정]·[보기](`/?brand=<slug>`), 예시 브랜드는 읽기 전용.

### 브랜드 화면 (`/brand?key=<RELAY_BRAND_KEY>&name=<브랜드명>`)
구조는 그대로 두고 맨 위에 **내 브랜드 소개** 카드를 추가했습니다 — 회원 브랜드관에 보이는 이름·한 줄 소개·소개 문단·품목·지표(요약 문장, 기록·인증·넘김·후기 수, 성별·평균 사용·만족도, 월령·상태 분포)를 숫자 위주로 보여 줍니다. 운영자가 브랜드관에 같은 이름으로 등록하기 전에는 “아직 등록된 소개가 없어요” 안내만 나옵니다.

### 마이그레이션 (스키마 v4 → v5)
- `app.py` 의 `SCHEMA_VERSION = 5`. `init_db()` 가 새 DB에는 `brands` 테이블과 새 컬럼을 만들고, 예전 DB 파일에는 `ALTER TABLE` 로 아래를 붙입니다(자동·재실행 안전):
  - 새 테이블 `brands(id, slug UNIQUE, name, tagline, intro, items_json, link, logo, accent, is_seed, created_at, updated_at)` + 인덱스 `idx_items_brand`·`idx_reviews_brand`·`idx_campaigns_brand`
  - 새 컬럼 `user_items.brand_id`, `sample_requests.brand_id`, `reviews.brand_id`, `reviews.rating`, `brand_campaigns.brand_id`
  - 예시 브랜드 4곳을 `brands` 에 `is_seed=1` 로 넣어 둠(같은 slug 의 운영 브랜드가 있으면 건드리지 않음). `RELAY_SEED_EXAMPLES=0` 이면 API·화면에서 숨겨집니다.
- 구 미니앱 DB 이전: `python3 migrate.py --from <구 sqlite> --to <새 sqlite>` — `app.py` 를 import 할 때 `init_db()` 가 대상 DB에 v5 스키마를 적용하므로 별도 SQL 없이 v4 이하 파일도 v5로 올라갑니다. 마이그레이션 후 `schema_meta.version = 5`, `brands` 4행(예시)이 들어가고, `user_items.brand_id` 컬럼이 있는지 확인하면 됩니다.
  ```bash
  python3 migrate.py --from ../mini-apps/baby-relay-idea/data/relay.sqlite3 --to ./data/relay-web.sqlite3
  sqlite3 ./data/relay-web.sqlite3 "SELECT key, value FROM schema_meta; SELECT COUNT(*) FROM brands; PRAGMA table_info(user_items);"
  ```
- 새 테스트: `tests/e2e_api.py` 10-3(브랜드 목록·상세), 10-4(데이터 지표 집계·문장형 요약), 10-5(관리자 브랜드 추가·수정, 실제 기록의 지표 반영, 0건 브랜드, 별점, 브랜드 화면 프로필), 11(시드 끄기 시 브랜드 숨김), 12(마이그레이션 v5) — 전체 **127개 확인 통과**. 브라우저 E2E **44개 확인 통과 · 콘솔 오류 0**.
- 화면 캡처(420px): `/workspace/screens/10-brands.png`(목록) · `11-brand-detail.png`(상세 상단) · `12-brand-detail-stats.png`(데이터 지표) · `13-brand-detail-reviews.png`(후기) · `14-brand-detail-full.png`(전체).

---

## 8. 10초 등록(사진·케어라벨 AI 인식 + 원터치 칩) · 다음 사이즈 자동 알림 (2026-12-21 추가 · 스키마 v6)

### 8-1. 10초 물려주기 등록 (`옷장 → + 옷·용품 추가 등록`)
- 시트 맨 위에 **제품 사진**(권장) + **케어라벨·사이즈 택 사진**(선택) 업로드 타일 2개를 두었습니다. 사진을 고르면 서버 `POST /api/items/analyze-photo` 가 사진을 안전하게(형식·2MB 검사, 본인 폴더 `/media/<해시>/…`) 저장하고 **브랜드·제품명·종류·사이즈·추천 월령**을 돌려주면 폼에 자동으로 채워집니다.
- **API 키가 없어도 바로 동작**합니다: 올린 파일 이름에서 브랜드(DB 브랜드 + 블루독·아가방·압소바 등 자주 보이는 아기 브랜드)·제품 종류(바디슈트·우주복·점퍼… )·사이즈(`75호`·`80`·`3~6개월`…)를 읽고, 케어라벨 사진이 있으면 그 사진의 사이즈를 우선 반영하며, Pillow 가 있으면 이미지 대표 색도 찾습니다. **‘샘플 사진으로 AI 인식 체험’ 프리셋 버튼**(`블루독 75호 바디슈트` · `코코리 80호 오가닉 우주복` · `아가방 90호 누빔 점퍼`)을 누르면 사진 없이도 일러스트 샘플 사진과 함께 폼이 채워집니다.
- 환경변수에 `OPENAI_API_KEY` / `ANTHROPIC_API_KEY` / `GEMINI_API_KEY` 중 하나가 있으면 그 비전 모델을 불러 제품 사진(+케어라벨 사진)에서 같은 값을 읽습니다. 모델 호출이 실패하면 규칙 기반 결과로 자연스럽게 넘어갑니다.
- AI가 채운 뒤에도 **브랜드·제품명·사이즈·종류 등 모든 칸을 그대로 수정**할 수 있고, 사이즈 칸 아래에는 `추천 월령 6~9개월` 배지가 표시됩니다. 추천 월령은 사이즈 호수 기준(60 이하 0~3개월, 70 3~6개월, 75~80 6~9개월, 90 9~12개월, 100 12~18개월, 110 18~24개월, 그 이상 24개월+)입니다.
- **원터치 칩 버튼 5종**(한 번 탭으로 선택/해제, 같은 그룹의 다른 칩을 누르면 변경, 선택된 칩은 주황색 + ✓):
  - 구분: `새상품` / `중고` (기본 `중고`)
  - 상태: `최상` / `상` / `중`
  - 박스·택: `있음` / `택만 있음` / `없음`
  - 사용 횟수: `미사용` / `1~3회` / `4~10회` / `10회 이상`
  - 세탁 여부: `세탁 완료` / `세탁 미완료` / `사용 전 세탁 권장`
- 저장: `POST /api/items` 가 새 컬럼 8개(`brand_name`, `item_status_type`, `condition_grade`, `box_tag_status`, `usage_count_band`, `laundry_status`, `care_label_photo`, `ai_recognized`)를 검증해 저장하고, 옛 `condition`(깨끗·조금 낡음·오염)은 상태 등급에서 자동 매핑(`최상·상→깨끗`, `중→조금 낡음`)합니다. 허용되지 않은 값·남의 폴더 사진 경로는 400.
- 표시: **옷장 아이템 카드**(제품 사진·케어라벨 썸네일·칩 배지·✦ AI 인식), **마이페이지 받은 상품**, **브랜드 상세 후기 카드**에 배지/칩으로 보입니다. 아이템 응답(`myItems`)에 `brand`, `itemStatusType`, `conditionGrade`, `boxTagStatus`, `usageCountBand`, `laundryStatus`, `careLabelPhoto`, `aiRecognized`가 실립니다.
- **브랜드 데이터 지표**(`/api/brands/<slug>/stats`)에 `conditionGrades`(+`conditionGradeSample`), `usageCountBands`(+`usageSample`), `laundryStatuses`(+`laundrySample`), `itemStatusTypes`, `boxTagStatuses`, `topGrade` 가 추가되고 요약 문장에도 상태 등급이 들어갑니다. 예시 브랜드 기록에도 칩 값을 넣어 두어 처음부터 분포가 보입니다(6건 기준).

### 8-2. 다음 사이즈 자동 알림 (“곧 80호 필요해요”)
- **홈 → 다음 사이즈 알림** 카드(또는 옷장의 `🔔 다음 사이즈 알림 받기`, 홈의 사이즈 빠른 찜 칩)에서 시트를 열어 **희망 사이즈**(60~110호, 여러 개) · **카테고리**(전체/바디슈트/우주복/외출복/실내복/잠옷/모자/양말/신발/턱받이/장난감/용품, 여러 개) · **희망 계절**(봄/가을·여름·겨울·사계절, 선택) · **원하는 브랜드**(선택, 자유 입력)를 칩으로 찜합니다. `POST /api/size-alerts` 는 최소 1개 사이즈를 요구하고 허용되지 않은 옵션은 400. `GET /api/size-alerts` 는 내 알림과 최근 매칭 목록, `DELETE /api/size-alerts/<id>` 는 삭제(본인 것만, 없으면 404).
- **새 옷 등록 시 자동 매칭**(`api_item_add` → `match_size_alerts`): 다른 이용자의 알림 조건과 사이즈(숫자 기준)·카테고리(제품명 키워드/종류)·계절(제품명·메모 키워드, 사계절은 어느 계절에나 맞음)·브랜드(부분 일치)가 모두 맞으면 `size_alert_matches` 에 기록하고 `notifications`(kind `size_alert`, 제목 예: **“방금 딱 맞는 80호 바디슈트가 올라왔어요!”**, `ref_item_id`=새 옷 id)를 만듭니다. 같은 알림·같은 옷은 한 번만 알립니다.
- **알림 확인·이동**: 상단 `알림 N` 배지 → 알림 시트에서 사이즈 알림 항목이 `확인 ›` 로 클릭 가능합니다. 누르면 해당 알림을 단건 읽음 처리(`POST /api/notifications/read {id}`)하고, 매칭된 옷의 미리보기 시트(`GET /api/items/<id>/preview`, 사진은 `GET /api/items/<id>/photo`)를 엽니다. 미리보기는 그 알림에 매칭된 사람(과 주인·관리자)만 볼 수 있고(아니면 404), 브랜드·제품명·사이즈·상태 칩·케어라벨 사진·올린 집 아이 태명만 보여 줍니다(연락처·주소 없음).
- 미리보기의 **`받고 싶어요 🔔`** → `POST /api/items/<id>/interest` → `item_interests` 에 기록하고 옷 주인에게 “관심을 보였어요” 알림을 한 번 보냅니다(같은 사람이 다시 눌러도 중복 알림 없음). 홈 카드의 `딱 맞는 새 옷이 올라왔어요` 목록에서도 같은 미리보기로 들어갈 수 있습니다.
- 회원 탈퇴 시 `size_alerts`·`size_alert_matches`·`item_interests` 와 케어라벨 사진 파일도 함께 삭제합니다.

### 8-3. 마이그레이션 (스키마 v5 → v6)
- `SCHEMA_VERSION = 6`. `init_db()` 가 예전 DB에 `ALTER TABLE user_items` 로 새 컬럼 8개를 붙이고, `notifications.ref_item_id` 와 새 테이블 `size_alerts`·`size_alert_matches`·`item_interests`, 인덱스를 만듭니다(자동·재실행 안전, 기존 데이터 보존). 새 DB에는 `SCHEMA` 에 처음부터 들어 있습니다.
- 테스트: `tests/e2e_api.py` 10-6(사진·케어라벨 AI 인식 프리셋·파일 업로드·옵션 저장·검증·브랜드 지표 반영), 10-7(사이즈 알림 등록·검증·자동 매칭 알림·미리보기·관심·단건 읽음·삭제), 12(v5→v6 ALTER 마이그레이션) 포함 **180개 확인 통과**. `tests/e2e_browser.py` 7-3(10초 등록: 프리셋 인식·사진/케어라벨 업로드·사이즈 수정·원터치 칩 선택·카드 배지), 7-4(사이즈 알림 칩 설정 → 새 옷 매칭 → 알림 배지·알림 목록·미리보기·관심 보내기) 포함 **73개 확인 통과 · 콘솔 오류 0**.
- 화면 캡처(420×900): `/workspace/screens/20-ai-register-top.png`(10초 등록 상단: 사진 업로드·AI 인식 채움·추천 월령) · `21-ai-register-chips.png`(원터치 칩 5종 선택 상태) · `22-ai-item-card.png`(등록 완료 아이템 카드·배지) · `23-size-alert-sheet.png`(다음 사이즈 알림 설정) · `24-size-alert-home.png`(홈 알림 카드·매칭된 새 옷) · `25-size-alert-notif.png`(알림 목록) · `26-size-alert-preview.png`(매칭 옷 미리보기·받고 싶어요) · `27-brand-stats-v6.png`(브랜드 지표 새 분포).

---

## 9. 2026-12-22 셋톡 검토 의견 반영 (스키마 v6 유지 · DB 컬럼 추가 없음)

2026-12-22 아침 사용자 지시로, 셋톡 방(클로드·뮤즈2·피클2) 검토 의견 중 **포인트·'박스' 명칭을 제외한 7가지**를 앱과 제안 문서에 반영했습니다. 서비스명은 가칭 ‘베베 릴레이’ 그대로입니다.

| # | 의견 | 반영 위치 |
|---|---|---|
| 1 | 가격 근거 — 파일럿 목표 규모(첫 3개월 출생월 6개 층 × 40가정 ≈ 240가정, 첫 캠페인 20~30가정·제안 단계 목표치) | `ideas/릴레이-브랜드-제안서.md`(이미 있음)·`.html` 패키지 노트, 요약본 md/html, **`brand.html` ① 대상 고르기 아래** |
| 2 | 예시 수치에 ‘가정치’ 표기 | API `brand_stats()`에 `exampleRecords`·`realRecords`·`hasExampleData` 추가. **`index.html` 브랜드 상세 데이터 지표**에 `가정치` 태그·안내, **`brand.html` 지표**에 `가정치` 칩·안내. 제안서 md/html·요약본 |
| 3 | 표시광고 — ‘리스크가 낮다’ 단정 빼고 ‘제공받음’ 표시가 자동으로 붙는다까지만 | **`index.html` 샘플 화면 ‘샘플 동의·개인정보’**·신청 시트 안내·브랜드 상세 캠페인 머리말, **`brand.html` ② 캠페인 내용**, 제안서 html(기존 ‘표시광고법 리스크 낮음’ 문구 수정) |
| 4 | 샘플 배송 동의 — 신청 화면 별도 체크 + 배송 완료 후 주소 파기 | **`index.html` `sheetSample()`에 `#sampleShipConsent`(필수) 별도 체크 추가**·안내 문구·`sheetPolicy()` 4·5·9항 수정. **`app.py` `api_sample_apply`가 `shippingConsent: true` 없으면 400**. `viewSamples`·`brand.html`·제안서/요약본 안내 |
| 5 | 택배비 — 파일럿 첫 30건 플랫폼 최대 10만 원, 이후 받는 사람 착불, 브랜드 후원은 브랜드 부담, 도서산간 3,000~4,000원 | **`index.html` 홈 ‘꼭 지켜 주세요’ 카드**에 ‘택배비 — 옷값은 무료, 배송비만 이렇게’ 추가·넘김 시트 안내, 제안서 html 8장·요약본 |
| 6 | 위생·상태 — 세탁 의무, 오염·파손 발송 금지, 상태 이의는 수령 후 24시간 이내 앱에서만 | **`index.html` 홈 ‘꼭 지켜 주세요’**·넘김 시트(`sheetPass` 안내)·받음 인증 시트(`sheetCert` 안내), 제안서 html 8장·요약본 |
| 7 | 1년 추적 시차 — 최소 12개월 뒤, 파일럿은 받음 인증·넘김 후기까지 | **`index.html` 브랜드 상세 데이터 지표 안내**·`viewSamples` 샘플 동의 카드, **`brand.html` 지표 안내**, 제안서 html 카드③·상품 C·흐름도·요약본 |

- **동의 기록**: `shippingConsent`는 신청 시 서버가 검증하고, 그 신청의 `sample_requests.applied_at` 시각을 동의 시각으로 삼습니다. 별도 컬럼은 두지 않았습니다(스키마 v6 유지).
- **테스트**: `tests/e2e_api.py` — 배송 동의 없이 신청 400·가정치 플래그 2건 추가(**183개 통과**). `tests/e2e_browser.py` — `#sampleShipConsent` 노출·배송 동의만으로는 비활성 확인 2건 추가(**75개 통과 · 콘솔 오류 0**).
- **제안 문서**: `ideas/릴레이-브랜드-제안서.md`는 이미 7가지가 모두 반영돼 있어 수정하지 않았습니다. `.html`은 md와 맞추면서 한 장(A4)에 들어가도록 글자·간격을 축소했고, 요약본 md/html에는 빠져 있던 1·4번과 ‘운영 원칙’ 섹션을 추가했습니다. **PDF는 지시대로 재생성하지 않았습니다**(이전 버전 그대로).

---

## 10. 2026-12-22 포인트·응모 규칙 2가지 확정 반영 (스키마 v7)

2026-12-22 아침 사용자가 확정한 포인트 규칙 2가지를 앱(`relay-web/`)과 브랜드 제안서(`ideas/릴레이-브랜드-제안서*`, 요약본)에 반영했습니다. 서비스명은 가칭 ‘베베 릴레이’ 그대로입니다.

### 10-1. 확정 규칙과 상수 (`app.py`)

| 항목 | 값 | 비고 |
|---|---|---|
| **넘김 완료** (`pass`) | **+30P** | **단일 항목 최대** — 공급 쪽(옷을 넘긴 선배)을 가장 크게 보상 |
| **받음 인증** (`cert`) | +10P | 받은 날 사진 1장 인증 |
| **후기** (`review`) | +10P | 받음 인증을 남긴 뒤에만(서버 검사) · 처음 쓸 때 한 번 |
| 가입 보너스 (`signup`) | +100P | 인증 전에는 보이기만 하고 응모 불가 |
| **등록만** | **0P** | 옷을 등록만 하고 넘기지 않으면 포인트 없음 |
| 응모 한도 | 1~20P | 물건마다 같은 상한(`APPLY_MIN_POINTS`·`APPLY_MAX_POINTS`) |
| 낙찰 차감 | **낙찰 때만** | 응모 시점에는 차감하지 않음(`apply_win` −N P) |
| 첫 응모 | **본인 인증 후** | 미인증이면 403 + “본인 인증 후에 응모할 수 있어요.” |

- **받음 인증과 연결**: 후기는 받음 인증(`item_records.cert_json`) 뒤에만 쓸 수 있고, 넘김도 받음 인증 뒤에만 가능합니다. **같은 사진 재사용은 막습니다** — `photo_fingerprints(user_key, sha256)`로 사용자가 같은 사진을 다른 옷 인증에 다시 쓰면 400(뮤즈2 지적 반영).
- **용어**: 사용자에게 보이는 문구는 전부 **‘응모’**입니다(“베팅” 없음). API 경로도 `/api/items/<id>/apply`, 상태 `applied|won|lost|cancelled`.
- **본인 인증**: `POST /api/account/verify {confirm:true}` → `profiles.verified_at` 기록(한 번만). 파일럿에서는 보호자 확인 체크로 대신하고, 정식 운영 전에 카카오·휴대폰 인증을 붙이는 자리입니다.
- **응모 흐름**: `POST /api/items/<id>/apply {points}`(미인증 403 · 0P/21P/잔액 초과/내 옷 400, 응모 시점 차감 없음) → 주인에게 `apply` 알림 → 주인이 미리보기에서 `POST /api/items/<id>/applications/<app_id>/accept`(**낙찰**: 응모자 잔액 검사 후 `points_ledger`에 −N P 기록, 나머지 응모 `lost`, 낙찰 알림) · 응모자는 낙찰 전 `…/cancel` 가능 · 이미 낙찰된 옷에는 새 응모 400.

### 10-2. 새 테이블·컬럼 (스키마 v7)

- `points_ledger(id, user_key, delta, reason, note, ref_item_id, created_at)` — `reason`: `signup|cert|pass|review|apply_win|admin`. 같은 (사용자·이유·기준) 중복 적립 금지(부분 UNIQUE 인덱스 `idx_points_once`).
- `item_applications(id, item_id, applicant_key, points, status, created_at, updated_at)` — `UNIQUE(item_id, applicant_key)`. `status`: `applied|won|lost|cancelled`.
- `photo_fingerprints(id, user_key, sha256, ref_item_id, created_at)` — 같은 사진 재사용 방지.
- `profiles.verified_at TEXT` — 본인 인증 시각.
- `SCHEMA_VERSION = 7`. 기존 DB에는 `init_db()`가 `ALTER TABLE profiles ADD COLUMN verified_at` + 새 테이블 3개를 자동으로 붙입니다(재실행 안전). 회원 탈퇴 시 `points_ledger`·`item_applications`·`photo_fingerprints`도 함께 삭제합니다.

### 10-3. 화면·API

- **회원 앱(`index.html`)**:
  - 홈: **내 포인트** 카드(잔액·본인 인증 여부·받은 응모 수·보상 규칙 한 줄·[포인트 내역·규칙]·[본인 인증하기]).
  - 미리보기(`sheetAlertItem`): **포인트로 응모하기** — 응모 한도 1~20P 스테퍼(−/＋), 인증 전에는 안내 + 응모 버튼 비활성 + [본인 인증하기]. 응모 후 “지금 응모 중 N P · 응모 바꾸기 · 응모 취소”. 주인에게는 **받은 응모 목록**(높은 포인트 순) + [이 응모로 낙찰하기].
  - `sheetPoints`(포인트 내역·규칙), `sheetVerify`(본인 인증 확인 체크 — `#verifyConfirm`, `#verifySubmit`), 마이페이지 **내 포인트** 섹션(최근 포인트·내 응모), 홈 ‘꼭 지켜 주세요’에 포인트 한 줄, 후기 시트 안내 문구 갱신.
  - 미리보기 응답에 `myPoints`·`verified`·`myApplication`·`applications`(주인만)·`applyMin`·`applyMax`; `/api/config`에 `pointRules`; `/api/me`에 `points{balance, verified, rules, ledger, applications, incomingApplications}`.
- **브랜드 화면(`brand.html`)**: 회원 참여 보상 한 줄 추가, “추가 질문에 답하면 포인트가 더 쌓여요” 문구는 확정 규칙에 맞게 “답할수록 후기가 자세해져요”로 바꿈.
- **관리자(`/admin`, `admin.html`)**: 요약 카드에 발행·차감·남은 포인트 합계·응모·낙찰·본인 인증 수 추가, 이용자 표에 포인트·인증 열. 맨 아래 **내부 메모 — 아직 정하지 않은 포인트 규칙** 표(유효기간 / 동점 처리 / 미낙첨·취소 반환 — 미확정, 회원·브랜드 화면 비노출).
- **테스트**: `tests/e2e_api.py` — 10-8(인증 전 403·인증·응모 검증·차감 없음·낙찰 차감·미낙첨·취소·관리자 통계) + 기본 적립 검사 포함 **226개 통과**. `tests/e2e_browser.py` — 7-5(홈 포인트 카드·인증 전 잠금·본인 인증 시트·10P→12P 스테퍼·응모 저장·마이페이지 내 응모) 포함 **89개 통과 · 콘솔 오류 0**. `python3 -c "import ast; ast.parse(open('app.py').read())"` 통과. (기존 183·75개에서 증가.)

### 10-4. 제안 문서

- `ideas/릴레이-브랜드-제안서.md`: 제공 상품 (b) 아래에 **회원 참여 포인트**·**응모** 두 줄 추가(넘김 완료 +30P · 받음 인증 +10P · 후기 +10P · 가입 100P · 등록만 0P · 낙찰 때만 차감 · 첫 응모 본인 인증 후 · 받음 인증과 연결·사진 재사용 금지).
- `ideas/릴레이-브랜드-제안서.html`: 상품 B 카드 문단 끝에 같은 규칙 한 문장 추가. **A4 한 장 유지**(`scrollHeight == clientHeight == 1123`, 넘침 없음, 글자 크기 그대로 5.7pt).
- `ideas/릴레이-브랜드-제안서-요약본.md`: 운영 원칙에 **회원 포인트·응모** 한 줄 추가. `.html`은 운영 원칙 목록에 한 줄 추가(가장 아래 LIST) + 소제목에 ‘회원 포인트’. **A4 한 장 유지**.
- **PDF는 재생성하지 않았습니다**(지시대로 이전 버전 그대로).
- **미확정 3가지는 제안서·회원 화면에 넣지 않았습니다.** 내부 문서 `ideas/베베-릴레이-남은-결정.md`(건드리지 않음)와 `/admin` 내부 메모에만 있습니다: ① 포인트 유효기간 ② 최고 한도 동점 처리(추첨/선착순/이력) ③ 미낙첨·취소 시 반환.

---

## 11. 2026-12-22 후기 사진 브랜드 사용 동의 (스키마 v7 유지 · DB 컬럼 추가 없음)

2026-12-22 사용자가 확정한 **아기 사진 브랜드 사용 범위** 규칙을 앱과 제안서에 반영했습니다.

| # | 확정 규칙 | 앱에서 |
|---|---|---|
| 1 | **기본은 막는다** — 후기 사진은 앱 안에서만 보이고 브랜드 사용은 기본 불가 | `item_records.cert_json`에 동의 필드가 없으면 `blocked` · 브랜드관 후기 `photo=null` |
| 2 | 후기 작성 화면의 **선택 체크**로만 동의(체크 안 하면 브랜드 못 씀) | `sheetCert`의 `#certBrandConsent`, `sheetPass`의 `#passBrandConsent` (둘 다 기본 미체크) |
| 3 | **얼굴 가려진 사진**(뒷모습·손·옷만)은 기본 허용 · 얼굴 노출 사진만 별도 동의 | `cert_json.faceHidden` — 얼굴 여부 칩 2개(기본 `얼굴 나옴`) · 얼굴 안 나옴이면 동의 체크 없이 `face_hidden` |
| 4 | **동의는 언제든 철회** — 철회하면 이후 브랜드 사용이 멈춤 | 마이페이지 `#mePhotoConsent`의 [동의 철회](`POST /api/items/<id>/photo-consent/revoke`) · [전체 철회](`POST /api/photo-consents/revoke`) → `revokedAt` |
| 5 | 브랜드에 넘기는 것은 **옷·사이즈 같은 지표와 동의된 사진만** | `brand_reviews`의 `photo`는 허용된 것만 · `GET /api/brand/photos`(브랜드 세션)는 허용 사진만 내려주고 나머지는 개수만 |

### 11-1. 저장 필드 (스키마 v7 유지 · `cert_json`/`pass_json` JSON 안)

- `faceHidden` (bool) · `brandUseConsent` (bool) · `consentAt` (시각) · `revokedAt` (시각) — 사진이 있는 쪽인 `item_records.cert_json`이 기준, `pass_json`에도 같은 값을 비춥니다.
- 브랜드 사용 가능 = 사진 있음 · `revokedAt` 없음 · (`faceHidden` 또는 `brandUseConsent`). 철회된 사진은 다시 동의 체크를 해야 풀립니다(넘김 후기 재저장만으로는 안 풀림).
- 상태: `face_hidden`(얼굴 가려짐 기본 허용) · `consented`(얼굴 노출+동의) · `blocked`(동의 안 함) · `revoked`(철회됨) · `none`(사진 없음).
- `/api/me`에 `photoConsents[]`·`photoConsentSummary{photoTotal, photoBrandUsable, photoFaceHidden, photoConsented, photoRevoked, photoBlocked}` 추가, `/api/config`에 `photoRules` 추가. `/api/admin/summary`에 같은 6개 카운트 추가.

### 11-2. API

- `POST /api/items/<id>/cert` · `POST /api/items/<id>/pass` — 본문에 `faceHidden`, `brandUseConsent`(선택).
- `POST /api/items/<id>/photo-consent` `{faceHidden, brandUseConsent}` — 사후 변경(본인 옷만, 사진 있는 옷만).
- `POST /api/items/<id>/photo-consent/revoke` — 이 사진 철회. `POST /api/photo-consents/revoke` — 내 사진 전체 철회(`revokedCount`).
- `GET /api/brand/photos` (브랜드 세션) — 브랜드가 쓸 수 있는 사진만 `photos[]`로, 나머지는 `blocked`·`revoked` 카운트만. `note`에 안내 문구.

### 11-3. 화면·문서

- `index.html`: 받음 인증·넘김 후기 시트에 얼굴 여부 칩 + 선택 동의 체크박스, 마이페이지 **후기 사진 브랜드 사용 동의**(상태·철회·전체 철회), 브랜드관 후기 사진 비공개 표시, 가입·샘플·처리방침 문구 갱신.
- `brand.html`: `#photoRuleNote` — “브랜드에는 동의된 사진만 · 얼굴 가려진 사진은 기본 허용 · 얼굴 노출 사진은 별도 동의”.
- `admin.html`: 사진 동의 현황 카드 6개(전체·사용 가능·얼굴 가려짐·얼굴 노출 동의·철회·동의 안 함).
- `ideas/릴레이-브랜드-제안서.md`·`.html`: 개인정보 표 **후기·사진** 행과 ‘브랜드에 넘기는 것’ 문단 갱신. HTML **A4 한 장 유지**(`scrollHeight == clientHeight == 1123`, 내부 넘침 0, 글자 크기 그대로). PDF는 재생성하지 않음.
- **테스트**: `tests/e2e_api.py` **258개 통과**(226→+32, 10-9), `tests/e2e_browser.py` **111개 통과 · 콘솔 오류 0 · 페이지 오류 0**(89→+22, 7-6).

## 12. 사이트 설정 페이지 신설 · 상단 '가+' → 설정(기어) 버튼 (2026-12-23 · 스키마 v8)

- 상단 헤더의 '가+' 글씨 크기 버튼(`#fontQuick`)을 제거하고, 같은 자리에 **기어 아이콘 설정 버튼**(`#settingsBtn`, `aria-label="설정"`, 해시 `#settings`)을 두었습니다. 누르면 다크 차콜 톤의 **사이트 설정** 화면이 열리고, 마이 화면에는 '사이트 설정' 진입 행(`#meSettingsOpen`)을 더했습니다. 브라우저 뒤로/앞으로가기와 해시(`#settings`)가 연동됩니다.
- **설정 화면 구성**(설정 화면만 다크 차콜, 다른 화면은 앱 테마 그대로 — 2026-12-22 팝 스티커 리디자인과도 어울리도록 상단 기어 버튼·하단 캡슐 탭은 설정 화면에서만 어둡게 전환): 큰 세리프 `Settings` 제목(Playfair Display, Google Fonts) · 짧은 헤어라인 구분선 · 원형 라디오 · 켬/끔 토글.
  1. **화면** — 언어(한국어, 준비 중) · 글씨 크기 원형 라디오 **작게(sm, --fs 0.88) / 보통(md, 1) / 크게(lg, 1.16)**. localStorage `relay.font`, 예전 `xl` 값은 `md`로 폴백. '아주 크게' 선택지는 없앴습니다.
  2. **알림** — 토글 3개(알림 받기 / 다음 사이즈 알림 / 샘플 마감 알림), 기기 localStorage `relay.notif = {all, size, samples}`. 전체 알림을 끄면 상단 알림 버튼(배지)이 숨겨지고, 꺼 둔 종류(`size_alert`, `sample`·`campaign`)는 알림 시트와 배지 수에서 빠집니다.
  3. **우리 아기** — 보호자·아이 닉네임 · 성별 · 상태('아직 임신 중' = 출생 예정일 / '태어났어요' = 생년월일) · 날짜 선택(`input[type=date]`) · 오늘 기준 개월 수(태어나기 전이면 출생 예정일까지 남은 일수). 저장하면 홈·마이의 개월 수와 월령 층이 바로 바뀝니다.
  4. **사진·동의** — 후기 사진 브랜드 사용 동의 현황 요약(`photoConsentSummary`, 브랜드 사용 가능한 사진 장수 · 얼굴 가려짐/동의/철회)과 마이 화면 `#mePhotoConsent` 섹션으로 이동하는 '동의 바꾸기 · 철회하러 가기 ›' 링크. 마이의 기존 동의 동작·API는 그대로.
  5. **계정** — 로그인한 계정 표시 · 로그아웃 · 회원 탈퇴(기존 흐름 연결).
  6. **안내** — 이용약관(`sheetTerms`, 초안) · 개인정보 처리방침(기존 `sheetPolicy`) · 앱 버전(`APP_VERSION`).
- **프로필 날짜(스키마 v8)** — `profiles.birth_date TEXT`(선택, `YYYY-MM-DD`) 추가(`_ensure_column`, 재실행 안전). `POST /api/profile`이 `birthDate`를 받으면 검증 후 `birth_ym`도 그 달로 맞추고, 없으면 기존처럼 `birthYm`(연·월)으로 폴백합니다. `/api/me`의 `profile.birthDate`로 내려갑니다. 가입·'가입 정보·동의 바꾸기' 화면은 연·월 흐름을 유지하고, 연·월이 그대로면 기존 `birthDate`를 보존합니다.
- **테스트**: `tests/e2e_api.py` **265개 통과**(스키마 v8·birthDate 저장·검증·폴백·마이그레이션 포함), `tests/e2e_browser.py` **177개 통과 · 콘솔 오류 0 · 페이지 오류 0**(2-2~2-6: 기어 버튼·설정 진입·다크 테마·글씨 크기 sm/md/lg·새로 열기 유지·xl 폴백·뒤로가기·알림 토글·사진 동의 링크·임신 중 예정일→태어나기 전→생년월일→개월 수 갱신·이용약관/개인정보/회원 탈퇴 시트).

## 13. 설정 페이지 디자인 통일 — 기존 팝 스티커 디자인 가이드에 맞춤 (2026-12-23)

- 설정 화면(`#settings`)에만 쓰던 다크 차콜 테마(`#1E1E1D`)·`Playfair Display` 세리프 제목·전용 헤어라인/원형 라디오 스타일을 제거하고, 다른 화면과 같은 2026-12-22 레트로 에디토리얼 팝 스티커 디자인 토큰으로 맞췄습니다: 크림 캔버스(`#FAF7EE`), 차콜 잉크 실선(`#1E2028`), 화이트 카드(`.card`, 16px 라운드 · 팝 그림자), `.sec-head h2` + 스티커 `.sec-meta`, 알약 선택 버튼(글씨 크기·성별·아이 상태), `.input`, `.btn primary`(코발트)/`.btn ghost`, Pretendard Variable 제목(`Settings` + `사이트 설정` 스티커).
- `Playfair Display` Google Fonts import와 preconnect를 지웠습니다. `settings-mode` 클래스는 화면 상태 표시용으로만 남고 색을 바꾸지 않습니다.
- 6개 섹션 구성·기능·저장 방식(localStorage `relay.font`/`relay.notif`, `profiles.birth_date`, `#mePhotoConsent` 이동, 약관 시트, 로그아웃·탈퇴)은 그대로입니다.
- **테스트**: `tests/e2e_api.py` **265개 통과**, `tests/e2e_browser.py` **182개 통과 · 콘솔 오류 0 · 페이지 오류 0** — 설정 화면이 크림 배경·화이트 카드·Pretendard 제목·Playfair 없음·390px 가로 스크롤 없음까지 확인합니다.

## 14. 간편 기부 · 2트랙 하이브리드 (2026-12-23 · 스키마 v8 유지 · DB 컬럼 추가 없음)

2026-12-23 새벽 사용자의 사업 방향 지시를 앱과 브랜드 포털에 반영했습니다. 입구는 **간편 기부(당근 올리기 귀찮은 아기옷 넘기기)** 와 **브랜드 B급·촬영 샘플 나눔**, 본체는 **신제품 출시 전 테스트베드(월령별 실사용 리뷰·데이터 리포트)** 인 2트랙 하이브리드 구조입니다. 디자인은 기존 레트로 에디토리얼 팝 스티커 가이드(크림 `#FAF7EE`·차콜 `#1E2028`·코발트 `#3B57D9`·Pretendard Variable)를 그대로 따랐습니다.

| 구분 | 내용 | 위치 |
|---|---|---|
| 랜딩(로그인) | 히어로에 “당근 올리기 귀찮은 아기옷은 간편 기부, 브랜드 B급·촬영 샘플, 신제품은 출시 전 테스트베드” 문구 + “기부금영수증 없는 물품 나눔(현금 모금 아님) · 수거·검수 없이 직송/직거래 연결” 한 줄 | `index.html` `viewLogin` |
| 홈 | 히어로 제목·소개를 간편 기부·B급·샘플·신제품 테스트 흐름으로 다듬고, **`#pivotSec` 3장 바로가기**(① 간편 기부 → 옷 등록 시트를 간편 기부 모드로, ② B급·샘플 나눔 → 샘플 탭 B급 필터, ③ 신제품 테스트 → 샘플 탭 신제품 필터) + `기부금영수증 없는 물품 나눔 · 수거·검수 없이 직송 연결` 가이드 줄. 샘플 슬라이드·탐색 피드 카드에 B급 배지·트랙 문구 | `index.html` `viewHome`·`exploreCards` |
| 샘플 탭 | **2트랙 안내 카드**(트랙 1 `B급·촬영 샘플 나눔` — 입구·폐기 줄이기 / 트랙 2 `신제품 출시 전 테스트베드` — 본체·리뷰·데이터, KC 인증 완료·위험 부자재 제외·라벨 컷 허용·되팔기 금지) + **필터 칩 3개(`전체 / B급·샘플 나눔 / 신제품 테스트`)** . 카드마다 트랙 배지, B급 카드는 버튼이 `나눔 신청` | `index.html` `viewSamples` |
| 샘플 신청 시트 | B급·샘플 항목이면 시트 제목 `B급·샘플 나눔 신청`, 안전 안내, **`#sampleNoResaleConsent` [필수] 재판매 금지 동의 체크박스**(당근 등 되팔기 금지·다음 가정에 무료로 넘김). 체크 전에는 신청 버튼 비활성 | `index.html` `sheetSample`·`submitSample` |
| 옷 등록 시트 | **`릴레이 넘김` / `간편 기부(물품 나눔)` 알약 버튼**(`.opts`), 간편 기부 설명 “당근 올리기 귀찮은 옷 한 번에 나눔 · 영수증 없음 · 직송/직거래 연결 · 기부금영수증 없는 물품 나눔”. 등록 시 기존 API와 호환되게 메모 앞에 `[간편 기부]` 접두(별도 컬럼 없음, `listingMode`는 선택 필드) → 옷장 아이템 카드에 `간편 기부 · 물품 나눔` 표시와 `간편 기부 · 영수증 없는 물품 나눔` 칩 | `index.html` `sheetItem`·`submitItem`·`itemCard`·`itemTagChips`·`viewWardrobe` |
| 브랜드 포털 | 상단 소개를 2트랙 구조(입구 B급·촬영 샘플 나눔 → 본체 신제품 테스트베드)로 개편, **안전·보호 기준 3가지 카드**(① KC 인증 완료·위험 요소 제외 ② 라벨 컷 허용·회원 재판매 금지 동의 ③ 폐기 줄이기·재고 순환 등 사실 기반 표현), 캠페인 폼에 **트랙 선택(`#track`) + 안전 기준 확인 체크(`#safetyConfirm`)**(미확인 시 전송 막고 안내) | `brand.html` |
| 예시 샘플(SEED) | 기존 12개에 `"track": "testbed"`, B급·촬영 샘플 4개(`s13`~`s16`: 촬영용 배냇저고리 라벨 미스 · 촬영 샘플 속싸개 실밥 정리 · 촬영 샘플 실리콘 턱받이 미세 오염 · 사이즈 품절 이월 모자 라벨 미스)를 `"track": "b-grade"`로 추가. B급 나눔은 브랜드 캠페인이 아니므로 `brandSlug: ""`(브랜드 상세 캠페인 수는 그대로 3) | `app.py` `SEED["samples"]` |
| API | `POST /api/samples/<id>/apply` — B급 샘플은 `noResaleConsent: true`가 없으면 400(배송 동의·브랜드 동의 검증은 기존 그대로). `POST /api/brand/campaign` — 선택 `track`(`b-grade`/`testbed`, 기본 `testbed`)을 받아 응답에 되돌려 줌(DB 저장 없음). `GET /api/load` 샘플에 `track` 필드 | `app.py` |

- **표현·안전 가드레일**: `'친환경'` 같은 과장 표현은 앱·브랜드 포털 어디에도 쓰지 않고 `'버려질 샘플의 두 번째 쓸모'`·`'폐기 줄이기'`·`'재고 순환'`만 씁니다. `'파주'`·`'헤이리'`·`'탄현'` 등 지역 단서도 넣지 않았습니다(테스트로 미노출 확인). 간편 기부는 플랫폼이 수거·세탁·검수·재배송을 하지 않고 엄마→엄마/필요한 가정 직송·직거래 연결만 하며, 기부금영수증 없는 물품 나눔(현금 모금 아님)입니다.
- **라이브 `/brand` 접근 권한**: 라이브는 `RELAY_BRAND_KEY` 키로 입장하는 별도 브랜드 세션이고 관리자(`/admin`, `RELAY_ADMIN_KEY`)와 분리돼 있습니다. 키 없이 `GET https://baby-relay-web-1.onrender.com/brand` → 403 `브랜드 키가 필요해요. /brand?key=<RELAY_BRAND_KEY> 로 열어 주세요.` / `/admin` → 403.
- **테스트**: `tests/e2e_api.py` **276개 통과**(265→+11: 10-10 트랙 태그·B급 안전 문구·재판매 금지 동의 400·B급 신청·신제품 기존 흐름·간편 기부 등록 호환·브랜드 캠페인 track·`친환경` 부재), `tests/e2e_browser.py` **206개 통과 · 콘솔 오류 0 · 페이지 오류 0**(182→+24: 7-7 홈 히어로·2트랙 바로가기·간편 기부 등록·샘플 2트랙 필터·B급 재판매 금지 동의·브랜드 포털 2트랙/안전 3카드/트랙 선택·안전 확인 체크·지역 단서 부재).
- **화면 캡처**: `/workspace/downloads/bebe-pivot-home.png`(모바일 홈) · `/workspace/downloads/bebe-pivot-samples.png`(샘플 탭 2트랙 필터·B급 카드) · `/workspace/downloads/bebe-pivot-brand.png`(브랜드 포털 2트랙·안전 기준).

## 15. 브랜드 스토리 — 확정 전문 추가 (2026-12-23 · 스키마 v8 유지 · DB·API 변경 없음)

2026-12-23 확정된 **브랜드 스토리** 전문을 베베 릴레이 랜딩과 홈에 넣었습니다. 디자인은 기존 레트로 에디토리얼 팝 스티커 가이드(크림 `#FAF7EE` · 차콜 `#1E2028` 1.5px 실선 + 오프셋 그림자 · 코발트 `#3B57D9` 버튼 · 써니 옐로우 스티커 · `Pretendard Variable`)를 그대로 따랐고, 새 다크/세리프 스타일은 없습니다.

| 구분 | 내용 | 위치 |
|---|---|---|
| 전문 데이터 | 제목 `브랜드 스토리` · 부제 `예전에 본 기사 하나에서 시작했습니다.` · 본문 **10문단(1,112자)** 을 `BRAND_STORY_BODY` 한 곳에 문구 그대로 보존(축약·변형 없음). `**지금의 내가 실제로 할 수 있는 일**`은 단어를 바꾸지 않고 `<strong>` 굵게만 표시(`storyInline`) | `index.html` |
| 홈 요약 카드 | `#pivotSec` 바로 아래·`#feedSec`(릴레이 탐색) 위에 `#storySec` — 스티커 `OUR STORY` · 부제 · 핵심 2줄(확정 문장 그대로: “그렇다면 우리 아이들이 살아갈 세상만큼은…” / “그 마음을 담아, 베베 릴레이를 시작합니다.”) · `전체 이야기 읽기` 버튼(`#storyOpenBtn`) | `viewHome` → `storyCardHtml()` |
| 랜딩 카드 | 로그인 전 화면(`viewLogin`) 맨 아래 규칙 카드 다음에 같은 요약 카드 — 같은 시트로 전문이 열림 | `viewLogin` → `storyCardHtml()` |
| 전문 시트 | `#storyFull`(10문단, 문단·줄바꿈 보존) + 닫기. `openSheet()`가 열 때마다 `#sheet.scrollTop = 0`으로 되돌려, 끝까지 내려 닫았다 다시 열어도 맨 위(제목)부터 보임 | `sheetStory()` |
| 진입 경로 | 설정 › 안내(`#settingGuide`)에 `브랜드 스토리` 행, 브랜드 포털 `brand.html` 하단에 `/#story` 링크(`#story` 해시로 열면 시트가 자동으로 열림) | `viewSettings` · `brand.html` · `boot()` |
| 금지어 | `친환경` · `파주` · `헤이리` · `탄현` · `리와인드` · `그리너오브젝트` — 홈페이지·브랜드 포털 모두 **0건** 유지 | 테스트로 확인 |

- **테스트**: `tests/e2e_api.py` **289개 통과**(276→+13, 10-11: 전문 글자 단위 일치·10문단·요약 문장 출처·배치·금지어 0건·브랜드 포털 링크), `tests/e2e_browser.py` **231개 통과 · 콘솔 오류 0 · 페이지 오류 0**(206→+25: 1-2 랜딩 카드·시트·굵게·스크롤 초기화, 7-8 홈 배치·팝 스티커 계산값·가로 스크롤 없음·개인 서사 문단·전문 10문단·재열기·설정 진입).
- **화면 캡처**: `/workspace/downloads/bebe-story-card.png`(홈 브랜드 스토리 카드, 390×1250) · `/workspace/downloads/bebe-story-open.png`(브랜드 스토리 전문 시트, 390×2000 — 스크롤 없이 10문단 전체).
- 확정 문구의 추가 서사(마흔여섯 · 3년 난임 · 천기저귀 · “완벽하게 참는 대신, 지금의 내가 실제로 할 수 있는 일은 무엇일까.” · “완벽하진 않지만,”)까지 포함한 최종본이며, 부제·제목은 그대로입니다.

## 16. 전용 브랜드 스토리 페이지(`/story` · `/story/en`) (2026-12-23 · 스키마 v8 유지 · DB·API 변경 없음)

브랜드 스토리를 요약 카드 + 바텀시트에서 **전용 페이지**로 옮기고, 같은 구성의 **영문 페이지(`/story/en`)**를 추가했습니다. 로그인 없이 누구나 열 수 있어 투자자·협찬사·신규 방문자가 링크를 바로 공유할 수 있습니다. 디자인은 기존 레트로 에디토리얼 팝 스티커 가이드(크림 `#FAF7EE` · 차콜 `#1E2028` 1.5px 실선 + 오프셋 그림자 · 코발트 `#3B57D9` · 스티커 민트 `#9BE0D3` / 라벤더 `#C3BCF7` / 옐로우 `#F5E453` · `Pretendard Variable`)를 그대로 따랐고, 다크·세리프 신규 도입이나 통이미지는 없습니다(전부 텍스트·HTML/CSS 카드).

| 구분 | 내용 | 위치 |
|---|---|---|
| 라우트 | `GET /story` → `story.html` · `GET /story/en` → `story-en.html` — `send_from_directory` 로 반환, 로그인 없이 200 | `app.py` |
| 헤더 | `← 홈으로`(영문 `← Home`) · `베베 릴레이 BETA` 로고(클릭 → `/`) · 오른쪽 작은 언어 전환 버튼(`EN` → `/story/en`, 영문 페이지에서는 `KR` → `/story`) | `story.html` · `story-en.html` |
| 섹션 1 · 히어로 | 슬로건 **`버릴 것 없는 육아`**(영문 `Waste Nothing. Pass It On.`) · 부제 `예전에 본 기사 하나에서 시작했습니다.` · 2줄 요약. `CANDIDATE`·가칭·최종 슬로건 확정 전 같은 내부 메모 없음 | `#secHero` |
| 섹션 2 · Philosophy | 확정 전문 **10문단(1,112자)** 을 한 글자도 바꾸지 않고 3장 카드로 나눠 배치 — `시작`(1~2문단) · `현실의 질문`(3~5문단) · `우리가 찾은 답`(6~10문단). `**지금의 내가 실제로 할 수 있는 일**`은 별표 없이 `<strong>` 굵게. 영문 페이지는 같은 10문단을 자연스러운 영문(2,441자)으로 옮기고 강조 문구만 굵게 | `#secPhilosophy` `p.phil-p` |
| 섹션 3 · Brand Identity | 최종 로고는 미정이므로 의미를 지어내지 않고 **이름 `베베 릴레이(bebe relay)` 의 뜻**(베베=아기, 릴레이=바통을 건넴)과 **인라인 SVG 새싹 심볼 프리뷰 + `로고 최종안 준비 중` 안내**만 배치 | `#secIdentity` |
| 섹션 4 · Vision | 3줄 큰 그림(`한 번 더 입고, / 한 번 더 건너가고, / 쓰레기는 한 겹 줄입니다.`) + **플로우 카드 3장** — `입구 · 간편 기부`(기부금영수증 없는 물품 나눔 · 수거·검수 없이 직송/직거래) · `트랙 1 · B급·촬영 샘플 나눔`(폐기 줄이기 · 재고 순환 · KC 인증 · 라벨 컷 허용 · 재판매 금지 동의) · `트랙 2 · 신제품 테스트베드`(핏·소재·세탁 후 상태·재구매 의향 리뷰). 하단 CTA `베베 릴레이 시작하기` → `/`, `브랜드·협찬 문의` → `/`(`/brand`·`/#samples` 는 키 제한·동선 문제로 홈 연결) | `#secVision` `#storyCta` |
| 진입점 연결 | `index.html` 홈(`viewHome`)·랜딩(`viewLogin`) `#storySec` 요약 카드의 `전체 이야기 읽기`(`#storyOpenBtn`)와 설정 › 안내(`#settingGuide`)의 `브랜드 스토리` 행을 모두 `/story` 링크로 변경. 기존 `sheetStory` 바텀시트·`#story` 해시 자동 열기·`BRAND_STORY_BODY`(홈 내장 전문)는 제거해 전문은 `/story` 한 곳에만 둠. `brand.html` 하단 푸터는 `브랜드 스토리` → `/story`, `English story` → `/story/en` | `index.html` · `brand.html` |
| 금지어 | 한국어 페이지: `친환경` · `파주` · `헤이리` · `탄현` · `리와인드` · `그리너오브젝트` 0건. 영문 페이지: `eco-friendly` · `greenwashing` · `Paju` · `Heyri` · `Tanhyeon` · `Rewind` · `Greener Object` 0건(사실 기반 표현만: `less waste` · `reducing waste` · `no donation receipt` · `not a cash fundraiser`) | 테스트로 확인 |

- **테스트**: `tests/e2e_api.py` **339개 통과**(10-11: `/story`·`/story/en` 200 · 4단 섹션 · 10문단 글자 단위 일치(HTML 파서로 문단 추출) · `<strong>` · 헤더/언어 전환 링크 · 디자인 토큰 · 금지어 0건 · 홈/랜딩/설정/브랜드 포털 링크), `tests/e2e_browser.py` **251개 통과 · 콘솔 오류 0 · 페이지 오류 0**(1-2~1-4 랜딩→`/story`→`/story/en`→`KR`→홈, 7-8 홈→`/story`·뒤로가기·설정 행, 390px 가로 스크롤 없음).
- **화면 캡처**: `/workspace/downloads/bebe-story-page-top.png`(모바일 390×1100 — 히어로 + Philosophy 시작) · `/workspace/downloads/bebe-story-page-full.png`(모바일 390px fullPage, 390×4421) · `/workspace/downloads/bebe-story-en-top.png`(영문 390×1100).

## 17. 가벼운 카드 리듬 · 2트랙 재정리 · 미완성 문구 제거 (2026-12-23 · 스키마 v8 유지 · DB·API 변경 없음)

사용자가 지적한 세 가지를 `index.html` · `story.html` · `story-en.html` · `brand.html` 전체에 한 번에 반영했습니다. 크림 캔버스(`#FAF7EE`) · 차콜 잉크(`#1E2028`) · 코발트(`#3B57D9`) · 스티커 민트/라벤더/옐로우(`#9BE0D3`/`#C3BCF7`/`#F5E453`) · `Pretendard Variable` 브랜드 토큰은 그대로입니다. `app.py`·DB 스키마(v8)·API 엔드포인트는 손대지 않았습니다.

| 구분 | 내용 | 위치 |
|---|---|---|
| 카드 리듬 | 카드·내부 박스·칩·점선 박스에 겹치던 `1.5px solid #1E2028` + 오프셋 그림자를 걷어냈습니다. 일반 카드(`.card`·`.item`·`.sample`·`.bcard`·`.b-hero`·`.brev`·`.floor`·`.stat`·`.fcard`·`.hcard`·`.hbrand`·`.rank-item`·`.story-card`·`.phil-card`·`.id-card`·`.hero-sum`)는 **순백 + `1px solid rgba(30,32,40,.08)` 헤어라인 · 18~22px 라운드 · 그림자 없음**으로, 모바일 좌우 여백은 20px·카드 안쪽 패딩은 18~24px로 넓혔습니다. 히어로 블록(`.home-hero`·`.my-hero`·`.su-hero`)은 **실선·그림자 없이 컬러 블록만** 남겼습니다. 카드 안 박스(`.track-card`·`.notice`·`.empty`·`.review`·`.metric`)는 테두리 없이 **연한 틴트**만, 칩은 **파스텔 무테두리 알약**으로 바꿨습니다. 입력·선택 버튼은 헤어라인, 선택(`aria-pressed=true`) 상태만 차콜 채움입니다 | `index.html`(끝 `<style>` "가벼워진 카드 리듬" 블록) · `story.html` · `story-en.html` · `brand.html` |
| 팝 스티커 유지 | **핵심 CTA(`.btn.primary`)** 와 작은 포인트 스티커 배지 — `.story-tag`(OUR STORY) · `.sec-meta` · `.stk-tag` · `.pivot-k`(트랙 1·2) · `.phil-tag` · `.flow-k` · `.hero-tag` · `.hero-title .hl` · `.fbadge` · `.hero-sum-badge` · `.dhead-kr` — 만 검은 실선·오프셋 그림자를 유지합니다 | 위 파일들 |
| 트랙 2개로 통합 | 홈 `#pivotSec` 3장 → **2장**: `트랙 1 · 엄마 → 후배 엄마` **간편 기부 · 릴레이**(기부금영수증 없는 물품 나눔 · 수거·검수 없이 직송/직거래 연결, 클릭 → 간편 기부 등록 시트) / `트랙 2 · 기업 → 엄마` **기업 샘플 · 테스트**(브랜드 B급·촬영 샘플 나눔 + 신제품 출시 전 테스트베드 · KC 인증 완료 · 라벨 컷 허용 · 재판매 금지 동의 · 핏·소재·세탁 후 상태·재구매 의향 리뷰, 클릭 → 샘플 탭 전체). 랜딩 소개·규칙 문구와 홈 샘플 섹션 안내도 두 트랙 기준으로 수정 | `index.html`(`viewLogin` · `viewHome` · `#pivotSec`) |
| 샘플 탭 | 안내 카드를 **트랙 2 · 기업 → 엄마** 안의 두 유형(`유형 A · 기업 샘플` B급·촬영 샘플 나눔 / `유형 B · 신제품 테스트` 신제품 출시 전 테스트베드)으로 재구성. 트랙 1(간편 기부·릴레이)은 옷장에서 넘긴다고 안내. 필터 칩(`전체 / B급·샘플 나눔 / 신제품 테스트`)과 `track` 값(`b-grade`/`testbed`)은 그대로 | `index.html`(`viewSamples`) |
| 브랜드 포털 | 상단 소개·트랙 카드·캠페인 폼 라벨을 **"이 포털은 트랙 2 공간이며 두 유형(B급·촬영 샘플 나눔 / 신제품 테스트베드)이 모두 트랙 2 안에서 운영된다"**로 명확히 했습니다. 폼의 `#track` 옵션 값 `b-grade`/`testbed` 와 API 계약은 유지 | `brand.html` |
| /story · /story/en Identity | `로고 최종안 준비 중` 배지와 "임시 프리뷰" 점선 박스(영문 `Final logo coming soon` / temporary preview)를 삭제. 민트 라운드 사각형 위 깔끔한 새싹 심볼 + 이름의 뜻 + `베베` / `릴레이` 두 카드만 남겼습니다 | `story.html` · `story-en.html`(`#secIdentity`) |
| /story · /story/en Vision | 플로우 카드 3장 → **2장**: `트랙 1 · 엄마 → 후배 엄마` 간편 기부 · 릴레이 / `트랙 2 · 기업 → 엄마` 기업 샘플 · 테스트. 영문은 `Track 1 · Parent → Next Parent` **Parent-to-Parent Relay & Easy Giving** / `Track 2 · Brand → Parent` **Brand Samples & Pre-Launch Testbed** | `story.html` · `story-en.html`(`#secVision`) |
| 그대로 둔 것 | 메인 브랜드 스토리 요약 카드의 첫 줄 훅 카피(`BRAND_STORY_SUB` · `BRAND_STORY_PEEK`)와 확정 전문 10문단은 손대지 않았습니다 | `index.html` |
| 금지어 | 한국어 페이지 `친환경`·`파주`·`헤이리`·`탄현`·`리와인드`·`그리너오브젝트` 0건, 영문 `eco-friendly`·`greenwashing`·`Paju`·`Heyri`·`Tanhyeon`·`Rewind`·`Greener Object` 0건 유지 | 테스트로 확인 |

- **테스트**: `tests/e2e_api.py` **349개 통과**(339→+10: 홈 피벗 2장·예전 3장 문구 제거·`/story` Identity 미완성 문구 삭제·2트랙 Vision 2장·`/story/en` 동일·브랜드 포털 트랙 2 안 두 유형 안내·`b-grade`/`testbed` 값 유지), `tests/e2e_browser.py` **259개 통과 · 콘솔 오류 0 · 페이지 오류 0**(251→+8: `/story`·`/story/en` Identity·Vision 2장, 미완성 문구 없음, 가벼운 카드·스티커 유지 계산값, 샘플 탭 트랙 2 안 두 유형, 브랜드 포털 카드 톤, 390px 가로 스크롤 없음).
- **화면 캡처**: `/workspace/downloads/bebe-clean-home.png`(모바일 390×1250 홈 — 가벼워진 카드 + 2트랙) · `/workspace/downloads/bebe-clean-story.png`(390×1250 `/story` 상단) · `/workspace/downloads/bebe-clean-identity.png`(390×1100 `/story` Brand Identity + Vision — 미완성 문구 제거·가벼운 박스 확인).

## 18. 스토리 첫 줄 훅 교체 · 버튼 슬림·라운드 축소 (2026-12-23 · 스키마 v8 유지 · DB·API 변경 없음)

사용자가 캡처(IMG_3693 · IMG_3692)로 짚은 두 가지를 `index.html` · `story.html` · `story-en.html` · `brand.html` 전체에 반영했습니다. `app.py`·DB 스키마(v8)·API 엔드포인트는 손대지 않았습니다.

| 구분 | 내용 | 위치 |
|---|---|---|
| 스토리 훅 교체 | 기존 `예전에 본 기사 하나에서 시작했습니다.`가 공감이 약하다는 피드백 → 제목/훅 **`마흔여섯에 만난 귀한 아이, 우리 아이부터 실천하고 싶었어요.`** · 요약 카드 본문 **`아이가 살아갈 세상이 조금 더 깨끗했으면 하는 마음으로, 지금 실제로 할 수 있는 것부터 만들어 보려 했어요.`** · 맺음 `그 마음을 담아, 베베 릴레이를 시작합니다.`(기존 유지) | `index.html` `BRAND_STORY_SUB` · `BRAND_STORY_PEEK` |
| /story · /story/en 히어로 | 부제를 같은 훅으로 교체. 영문 **`A precious child at forty-six — I wanted to start with what we can actually do.`**. 확정 전문 10문단(`PHILOSOPHY`, 1,112자)과 히어로 2줄 요약은 그대로 | `story.html` · `story-en.html` `#secHero` |
| 주요 버튼 슬림 | `.btn` 은 `min-height: 42px · padding: 10px 18px · border-radius: 12px`(`.btn.big` 46px), 카드 안 액션 버튼(`.item .actions .btn`·`.me-card .actions .btn`·`.me-row .row-actions .btn`·`.todo .btn`·`.s-foot .btn`·`.camp-foot .btn`·`.set-account-actions .btn`·`.set-goto`)도 40~42px · 12px 라운드 | `index.html` 끝 "버튼 슬림 · 라운드 축소" 블록 |
| 선택 버튼 슬림 | `.seg button`(남아/여아 등) 40px·`padding: 9px 14px`, `.su-opts button`(가입 성별) 42px, `.opts button` 42px, `.set-radio` 40px, `.rate-opts button` 44px, `.hchip`·`.jchip`·`.pick-chip`·`.preset-chip`·`.feed-reset`·`.set-value-link` 도 12px 라운드로 축소 | 같은 블록 |
| 작은 태그·칩 | `.sec-meta`·`.dhead-kr`·`.pivot-k`·`.story-tag`·`.stk-tag`·`.size`·`.me-badge`·`.floor-chip`·`.hero-age`·`.rec-n`·`.age-badge`·`.tag-ex`·`.flow span`·역할 배지 → 8px, `.chip` → 10px | 같은 블록 |
| 헤더·다른 페이지 | `.top-fs`·`.pill-demo`·`.top-gear` 10px, `/story`·`/story/en` `.top-back`·`.lang-switch` 10px + `padding: 8px 12px`, `.btn` 44px · 12px, 스티커 `.sec-kicker`·`.hero-stickers span`·`.phil-tag`·`.flow-k` 10px, `.flow-chips span` 8px, `brand.html` `button` 42px · 12px, `.chip` 10px | `story.html` · `story-en.html` · `brand.html` 끝 블록 |
| 그대로 둔 것 | 플로팅 `+` FAB·검색 지우기·스테퍼 −/+·`flow-arrow` 같은 원형 아이콘 버튼, 토글 스위치(`.set-toggle`), 하단 캡슐 내비게이션(`.tabbar`·`.tab`), 진행 바, 로고 심볼 박스는 그대로 | 위 파일들 |
| 금지어 | 한국어 페이지 `친환경`·`파주`·`헤이리`·`탄현`·`리와인드`·`그리너오브젝트` 0건, 영문 `eco-friendly`·`greenwashing`·`Paju`·`Heyri`·`Tanhyeon`·`Rewind`·`Greener Object` 0건 유지 | 테스트로 확인 |

- **테스트**: `tests/e2e_api.py` **351개 통과**(349→+2: 새 훅·본문 카피·맺음 문장 확정 전문 일치, 예전 부제 제거, `/story/en` 새 부제), `tests/e2e_browser.py` **266개 통과 · 콘솔 오류 0 · 페이지 오류 0**(259→+7: 랜딩/홈/가입/`/story` 버튼 계산값 12px 라운드·40~46px 높이, 예전 부제 제거, `/story/en` 새 부제, 390px 가로 스크롤 없음).
- **화면 캡처**: `/workspace/downloads/bebe-hook-card.png`(홈 브랜드 스토리 요약 카드 + 슬림해진 `전체 이야기 읽기`, 390×1250) · `/workspace/downloads/bebe-buttons-slim.png`(가입 화면 `남아`/`여아` 선택 버튼, 390×844).


## 19. 29CM 스타일 브랜드관 — 입점 브랜드 페이지 · 디렉터리 · 브랜드 포털 꾸미기 (2026-12-23 · 스키마 v9)

29CM의 브랜드 페이지(버드베베)를 벤치마킹해, 입점 브랜드마다 **전용 브랜드관 페이지(`/brands/<slug>`)** 와 **입점 브랜드 디렉터리(`/brands`)** 를 만들고, 브랜드 포털(`/brand`)에 **「내 브랜드관 꾸미기」** 폼을 붙였습니다. 홈·샘플·브랜드 탭의 브랜드 카드는 모두 `/brands/<slug>` 브랜드관으로 이동합니다. 디자인은 18편의 가벼운 카드 리듬(크림 `#FAF7EE` · 차콜 `#1E2028` · 코발트 `#3B57D9` · `Pretendard Variable` · 순백 카드 + `1px solid rgba(30,32,40,.08)` 헤어라인 · 18~22px 라운드 · 그림자 없음 · 버튼 40~44px·`12px` 라운드 · 팝 스티커는 영문명 스티커·`LOOKBOOK` 스티커 2곳만)을 그대로 따랐습니다.

| 구분 | 내용 | 위치 |
|---|---|---|
| 브랜드관 페이지 `GET /brands/<slug>` | `brand-page.html` — 로그인 없이 열람. 없는 슬러그는 404(안내 HTML) · `RELAY_SEED_EXAMPLES=0`이면 예시 브랜드관 404. 4단 구조 ① **풀와이드 히어로**(영문명 팝 스티커 · 큰 국문명 · 2줄 철학 소개 · 찜 하트 버튼+카운트 · `← 베베 릴레이` / `브랜드 목록` 네비 · `hero_color` 그라데이션 + 인라인 SVG 모티프, 선택 `hero_image`) ② **진행 중 캠페인 배너**(진행 샘플 N건 · 가장 가까운 마감일 · `D-day` 칩 · `샘플 보러가기` → `#bSamples`) ③ **브랜드 스토리 · 룩북**(LOOKBOOK 커버 카드 `story_title` + 탭 `스토리` / `소재 · 인증` · 앞 2문단 + `스토리 더 읽기` 펼침 · `materials` 키워드·취급 품목·웹사이트) ④ **샘플 & 릴레이 그리드**(이 브랜드 트랙 2 샘플 카드 — 클릭 시 `/?tab=samples&track=testbed&sample=<id>`로 샘플 신청 시트 자동 열림 · `relayItems` 모아보기 · `이 브랜드 옷 릴레이에 올리기` → `/?brand=<slug>&newItem=1`) + **이 브랜드 옷 후기**(`.brev`, 사진은 동의·얼굴 가려짐만, 비공개는 `사진 비공개`) + 푸터 | `brand-page.html` · `app.py` |
| 브랜드 디렉터리 `GET /brands` | 같은 `brand-page.html`의 목록 뷰(`#brandDir`) — 입점 브랜드 쇼케이스 카드(영문명·국문명·2줄 소개·소재 키워드·진행 샘플/찜/후기 수·`예시 브랜드` 표시) + 하단 `브랜드 입점·관리 포털`(`/brand`) 링크 | `brand-page.html` |
| 스키마 v9 (`brands` 확장) | `name_en`(영문명) · `hero_color`(#RRGGBB, 비면 accent) · `hero_image`(data:image/… 또는 https, 선택) · `story_title`(룩북 제목) · `story_body`(스토리 본문) · `materials_json`(소재/인증 키워드 목록) · `likes_base`(예시 기본 찜 수). `website_url`은 기존 `link` 컬럼을 그대로 쓰고 API에는 `websiteUrl` 로도 노출. `_migrate()`의 ALTER TABLE + 예시 브랜드 4곳 upsert로 자동 채움 | `app.py` · `migrate.py` |
| 스키마 v9 (`brand_likes`) | `brand_id`, `liker_key`(로그인 `u:<user_key>` / 기기별 익명 세션 토큰 `a:<토큰>`), `created_at`, PK(brand_id, liker_key). 카운트 = `likes_base` + 실제 토글 수 | `app.py` |
| API `GET /api/brands` | 기존 필드 유지 + `nameEn` · `heroColor` · `heroImage` · `storyTitle` · `storyBody` · `materials` · `websiteUrl` · `likesCount` · `liked` · `sampleCount` · `openSampleCount` · `nextCloseAt` · `nextCloseDday` (2줄 `tagline`은 `\n` 포함) | `app.py` |
| API `GET /api/brands/<slug>` | 기존(소개·캠페인·후기·지표) + `samples`(트랙 2 샘플 — `track`·`trackLabel`·`dday`·`open`·`sampleId`·`closeAt`, 마감 임박 순) · `relayItems`(예시 시드 아이템) · `relayItemCount`/`relayLiveCount` · 브랜드 쇼케이스 필드 | `app.py` |
| API `POST /api/brands/<slug>/like` | 찜 토글 → `{ok, slug, liked, likesCount}`. 비로그인은 서명 세션 쿠키의 익명 기기 토큰으로 안전하게 1회만 — 개인 정보를 저장하지 않음. 없는 브랜드 404 | `app.py` |
| API `PUT /api/brand-portal/profile` | 브랜드 키 세션(`session["brand"]`) 필수(없으면 403). 국문명·영문명·슬러그·2줄 소개(최대 2줄, 셋째 줄 이하 잘림)·룩북 제목/본문·소재 키워드(콤마 분리·중복 제거·최대 10개)·히어로 컬러(#RRGGBB)·히어로 이미지·웹사이트(http/https). 아직 brands 행이 없으면 새 운영 브랜드(is_seed=0)를 만들고 `previewUrl: "/brands/<slug>"` 를 돌려준다. 예시 브랜드의 슬러그 변경·중복 슬러그·형식 오류는 400 | `app.py` |
| `brand.html` 「내 브랜드관 꾸미기」 | `#brandPortalEdit` 폼(국문명·영문명·URL 슬러그·히어로 컬러+스와치·2줄 소개·룩북 제목·스토리 본문·소재 키워드·웹사이트) → `#bpSave` → `PUT /api/brand-portal/profile` → `#bpPreview`(`/brands/<slug>`) 갱신. 기존 `#track`(`b-grade`/`testbed`) 캠페인 폼·`POST /api/brand/campaign` 계약은 그대로 | `brand.html` |
| `index.html` 연결 | **브랜드 탭**을 입점 브랜드 쇼케이스 카드(`a.bcard.brand-show[href="/brands/<slug>"]` — 영문명·국문명·2줄 소개·소재 키워드·진행 샘플/찜/후기 수·`예시 브랜드`)로 교체하고 하단에 `브랜드 입점·관리 포털`(`a.portal-card[href="/brand"]`) 유지 · **홈 '함께하는 브랜드' `.hbrand`** 도 `/brands/<slug>` 앵커로 변경 · **샘플 탭** 카드의 브랜드명(`.s-brand-link`)을 `/brands/<slug>` 링크로 · `/?tab=&track=&sample=&brand=&newItem=` 쿼리 지원(브랜드관→샘플 신청 시트·릴레이 등록 시트·홈 탭 연동) · 기존 `/?brand=<slug>` 인앱 상세(지표·사진 동의 후기)는 유지하고 `브랜드관 페이지 보기 →` 링크 추가 | `index.html` |
| 예시 브랜드 표시 | 시드 4곳(코코리 `cocori` · 마더스 `mothers` · 아뜰리에 봄 `atelier-bom` · 하루베이비 `haru-baby`)에만 영문명·2줄 소개·룩북 제목/본문·소재 키워드·기본 찜 수를 시드. 히어로 `예시 브랜드` 배지 + 페이지 하단·디렉터리·브랜드 탭에 `예시 브랜드` 표기(운영 브랜드는 표시 없음) | `app.py` SEED · `brand-page.html` |
| 금지어 | `/brands/<slug>` HTML · `/brands` HTML · 브랜드관 API 응답 모두 `친환경`·`파주`·`헤이리`·`탄현`·`리와인드`·`그리너오브젝트` 0건 | 테스트로 확인 |

- **테스트**: `tests/e2e_api.py` **391개 통과**(351→+40: 10-12 — 목록/상세 쇼케이스 필드·트랙 2 샘플·D-day·릴레이 아이템·찜 토글 익명/로그인/원복/404·`/brands/cocori` 200 4단 마크업·디자인 토큰·`/brands` 디렉터리·없는 브랜드 404·금지어 0건·포털 꾸미기 생성/부분 저장/검증 400·기존 캠페인 API 계약·시드 꺼짐 404/200·v9 마이그레이션 컬럼 7종·`brand_likes`), `tests/e2e_browser.py` **307개 통과 · 콘솔 오류 0 · 페이지 오류 0**(266→+41: 7-9 — 브랜드 탭 쇼케이스 카드·포털 링크·예시 표시·가로 스크롤 없음, 브랜드관 히어로·캠페인 배너·룩북 탭/더 읽기·샘플 그리드·릴레이 아이템·후기·디자인 계산값(헤어라인·그림자 없음·42px·12px·스티커)·찜 토글+새로고침 유지·스크린샷·1280px 다단·디렉터리·샘플 카드→샘플 시트·포털 꾸미기 저장→`/brands/portal-test` 반영·`#track` 폼 유지).
- **화면 캡처**: `/workspace/downloads/bebe-brand-page.png`(390×1250, `/brands/cocori` — 히어로 + 캠페인 배너 + LOOKBOOK 룩북 + 제품 그리드 시작) · `/workspace/downloads/bebe-brands-tab.png`(390×900, `index.html` 브랜드 탭 쇼케이스 목록) · `/workspace/downloads/bebe-brand-portal-edit.png`(390×1100, `brand.html` 내 브랜드관 꾸미기 폼 · 저장 완료).

## 20. 아기방 집들이 — 오늘의집 '집들이'에서 착안한 사진 위 + 제품 태그 (2026-12-23 · 스키마 v10)

사용자가 `"오늘의 집 사이트에 보면 내 방 자랑하기가 있는데, 내 방 자랑하기. 그것도 하면 좋을 것 같아."`라고 제안하고 승인(`"바로 만들어 줘"`)한 **아기방 집들이**를 구현했습니다. 다른 집 아기방 사진을 구경하고, 사진 위 **`+` 제품 태그 핀**을 눌러 제품명·`릴레이로 받았어요` 배지·브랜드관(`/brands/<slug>`)·`궁금해요` 실시간 카운트 토글로 이어지는 구조입니다. 디자인은 크림 `#FAF7EE` · 차콜 `#1E2028` · 코발트 `#3B57D9` · `Pretendard Variable` · 순백 카드 + `1px solid rgba(30,32,40,.08)` 헤어라인 · 20px 라운드 · 그림자 없음 · 컴팩트 12px 라운드 버튼을 그대로 따랐습니다.

| 구분 | 내용 | 위치 |
|---|---|---|
| 스키마 v10 (`SCHEMA_VERSION = 10`) | `rooms`(아기방 집들이 글 — `user_key`·`author_name`·`title`·`zone`·`baby_months`·`area_text`·`body`·`image_url`·`is_seed`·`curious_count_base`·`created_at`) · `room_tags`(사진 속 `+` 제품 태그 — `room_id`·`label`·`brand_slug`·`sample_id`·`relay_item_id`·`is_relayed`·`pos_x`·`pos_y`·`curious_count`) · `room_tag_curious`(`tag_id`·`liker_key`·`created_at`, PK 복합키로 1인 1회) + 인덱스 4개. `_migrate()` 에서도 새 테이블을 보장해 v5~v9 구 DB에서 자동 생성 | `app.py` · `migrate.py` |
| 예시 집들이 4곳 | `is_seed=1` 시드 4곳 — **침대존**「잠투정 줄인 6개월 침대존」· **수유존**「밤수유 동선 짧게 만든 수유존」· **이유식존**「이유식 시작한 7개월 이유식존」· **놀이방**「뒤집기 연습하는 놀이방」. 기존 예시 브랜드 `cocori`·`mothers`·`atelier-bom`·`haru-baby` 와 연결된 제품 태그(샘플 `s1`~`s12` 연결). 화면에는 `예시 집들이` 배지로 정직하게 표시하고, `RELAY_SEED_EXAMPLES=0` 이면 목록·상세·페이지에서 숨김(404) | `app.py` `SEED_ROOMS` |
| 기본 공간 커버 일러스트 | 아기 얼굴 없이 공간만 그린 정적 SVG 5종(`침대존`·`수유존`·`이유식존`·`놀이방`·`전체방`) — 크림·파스텔·차콜 라인. 사진을 안 올리면 고른 공간의 일러스트가 대표 사진이 됨. `_room_cover_svg(zone)` | `app.py` · `GET /api/rooms` `covers` |
| API `GET /api/rooms?zone=&brand=` | 최신순 목록. 각 방에 `tags[]`·`tagCount`·`relayedCount`·`curiousTotal`·`isSeed`·`imageUrl` 포함, `zones`·`covers` 도 함께 반환. `zone`(침대존/수유존/이유식존/놀이방/전체방/전체)과 `brand`(태그된 브랜드 slug) 필터 | `app.py` |
| API `GET /api/rooms/<id>` | 단건 상세 + `tags[]`(연결된 `brandName`·`brandSlug`·`curiousCount`·`curioused` 포함). 없는 id·예시 꺼짐은 404 | `app.py` |
| API `POST /api/rooms` | 로그인 필수(없으면 401). 제목·공간(`zone`)·사진(`imageUrl` — `data:image/`·`https://`·본인 `/media/` 또는 `coverZone` 기본 일러스트)·개월 수·평수·팁·`tags[]`(`label`, `brandSlug`, `isRelayed`, `posX`, `posY` 0~100%) 저장. 작성자 닉네임은 프로필 `guardian_nick`. **첫 아기방 집들이 1회만 +20P**(포인트 원장 `reason="room"`, `ref_item_id="first-room"` 유일 인덱스로 중복 차단, `pointsAwarded`·`pointsBalance` 반환) | `app.py` |
| API `POST /api/room-tags/<tag_id>/curious` | `릴레이로 받았어요`와 무관하게 궁금해요 토글 — 로그인 `u:<user_key>` 또는 비로그인 서명 세션 `a:<토큰>`으로 1회. `{ok, tagId, curiousCount, curioused}` 반환. 카운트 = `room_tags.curious_count`(시드 기본) + 실제 토글 수 | `app.py` |
| API `GET /api/brands/<slug>` 확장 | 응답 `brand.rooms` 와 최상위 `rooms` 에 그 브랜드 `slug` 가 태그된 아기방 집들이 목록 추가 | `app.py` |
| 전용 페이지 `GET /rooms` · `GET /rooms/<id>` | `rooms.html` — 로그인 없이 열람. **목록 뷰**: 상단 `← 베베 릴레이`·`브랜드관`, `BABY ROOM TOUR` 팝 스티커, `+ 우리 아기방 올리기`, 프라이버시 안내 한 줄(`아기 얼굴 없이 공간·용품 사진만 올려도 좋아요`), 공간 필터 칩 6개(`전체` + 5), 카드(사진 위 `+` 핀·`예시 집들이` 배지·제목·개월 수·평수·닉네임·궁금해요 합계). **상세 뷰**: 큰 사진 위 실제 클릭 가능한 `+` 태그 핀(`posX%`·`posY%`) → 하단 팝오버(제품명, `릴레이로 받았어요` 배지, `브랜드관 보러가기 → /brands/<slug>`, `궁금해요` 버튼 실시간 카운트 토글) + 제품 태그 목록. **글쓰기 시트**: 로그인 필요(비로그인은 안내만), 공간 선택·제목·개월 수·공간 크기·팁·기본 공간 커버 선택/사진 업로드(`POST /api/photos`)·사진을 터치해 `+` 태그 위치 찍기 + 제품명·브랜드 선택·`릴레이로 받았어요` 체크 | `rooms.html` · `app.py` |
| 홈 (`index.html`) | 하단 탭 8개는 그대로 두고, 홈에 **「아기방 집들이」 미리보기 섹션 `#roomsPreview`**(최신 카드 3개 + `전체 보기 → /rooms` + `+ 우리 아기방 올리기 → /rooms?write=1`) 추가. `boot()` 에서 `GET /api/rooms` 를 불러 `state.rooms` 에 담음 | `index.html` |
| 브랜드관 (`brand-page.html`) | 하단에 **「이 브랜드가 놓인 아기방」 `#bRooms`** 섹션(태그된 집들이 카드 → `/rooms/<id>`). 요청대로 히어로 안쪽 중복 `← 베베 릴레이`/`브랜드 목록` 버튼(`.hero-nav`·`.nav-btn`)을 제거해 상단 스티키 헤더 한 곳에만 남김 | `brand-page.html` |
| 금지어 | `/rooms`·`/rooms/<id>` HTML · `/api/rooms` 응답 · 시드 모두 `친환경`·`파주`·`헤이리`·`탄현`·`리와인드`·`그리너오브젝트` 0건 | 테스트로 확인 |

- **테스트**: `tests/e2e_api.py` **440개 통과**(391→+49: 10-13 — 예시 집들이 4곳·isSeed·tags·relayedCount·curiousTotal·공간 커버 일러스트 5종·상세 태그의 brandName/brandSlug/curiousCount/curioused·zone/brand 필터·로그인 전 401·검증 400 4종·첫 집들이 +20P·두 번째 중복 지급 0·원장 1건만·최신순·브랜드관 API rooms 연결·궁금해요 익명 세션/다른 기기/로그인 토글·원복·404·`/rooms` 200 페이지·디자인 토큰·금지어 0건·브랜드관 `#bRooms`·히어로 중복 버튼 제거·예시 꺼짐 빈 목록·v10 마이그레이션 테이블 3종·시드 4곳·v5→v10), `tests/e2e_browser.py` **343개 통과 · 콘솔 오류 0 · 페이지 오류 0**(307→+36: 7-10 — 홈 미리보기 카드 3개·전체 보기/올리기 링크·가로 스크롤 없음, `/rooms` 4곳·필터 칩 6종·프라이버시 안내·+ 핀·놀이방 필터→1곳→전체 4곳·카드 디자인 계산값·금지어, `/rooms/<id>` + 태그 핀 4개·팝오버 제품명/릴레이 배지/브랜드관 링크·궁금해요 토글 +1/−1/원복·다른 핀 브랜드관·상세 스크린샷, 글쓰기 시트 로그인 폼·캔버스 터치로 태그 위치 2개·등록→상세 이동·+20P 안내·목록 5곳 반영, 비로그인 글쓰기 안내·익명 궁금해요 토글, 브랜드관 「이 브랜드가 놓인 아기방」 카드·히어로 중복 버튼 제거·카드→`/rooms/<id>` 이동·스크린샷).
- **화면 캡처**: `/workspace/downloads/bebe-rooms-list.png`(390×900, `/rooms` 목록) · `/workspace/downloads/bebe-rooms-detail.png`(390×950, `/rooms/1` 상세 + `+` 태그 팝오버 열린 상태 — 궁금해요 13) · `/workspace/downloads/bebe-brand-rooms.png`(390×1100, `/brands/cocori` 하단 「이 브랜드가 놓인 아기방」 — 히어로 중복 버튼 제거 확인).
