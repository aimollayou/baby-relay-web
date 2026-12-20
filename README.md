# 아기 릴레이 — 웹사이트 (relay-web)

같은 출생월·같은 성별의 1년 터울 아기를 **의형제·자매**로 엮어 옷·용품을 물려주고, 그 기록을 남기는 매칭 플랫폼의 **실제 웹서비스 코드**입니다.
미니앱 미리보기(`mini-apps/baby-relay-idea/`)를 여러 사람이 함께 쓰는 웹 수준으로 끌어올렸습니다. **배포·결제·도메인 구입은 하지 않았습니다**(아래 "사용자가 직접 해야 할 일" 참고).

- 서비스 이름은 아직 미확정이라 화면에는 임시명 **아기 릴레이**가 그대로 들어 있습니다.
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
| `RELAY_SEED_EXAMPLES` | `1` | 예시 데이터(예시 엄마 4명·옷 4개·짝 5개·샘플 4개) **켜기(1)/끄기(0)**. 운영은 `0`. |
| `RELAY_ALLOW_DEV_LOGIN` | 키 없으면 1, 있으면 0 | 로그인 없이 로컬 세션을 만드는 버튼. 운영은 `0`. |
| `RELAY_PREFILL` | 시드와 같음 | 가입 화면에 예시(티애·알콩이)를 미리 채움. 운영은 `0`. |
| `RELAY_ADMIN_KEY` | (없음) | 관리자 페이지 입장 키. `/admin?key=<값>`. 없으면 `/admin` 안 열림. |
| `RELAY_BRAND_KEY` | (없음) | 브랜드 페이지 입장 키. `/brand?key=<값>`. 없으면 `/brand` 안 열림. |
| `RELAY_BRAND_NAME` | `테스트 브랜드` | 브랜드 페이지에 보이는 브랜드 이름(또는 `/brand?key=...&name=브랜드명`). |
| `RELAY_HTTPS` | `0` | `1` 이면 세션 쿠키 `Secure`(HTTPS 전용). |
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
├── app.py                 Flask 백엔드 + 스키마(SCHEMA) + 예시 카탈로그(SEED)
├── index.html             화면 전체(표준 HTML/CSS/JS, 외부 리소스 0) — 로그인·가입·홈·옷장·층 지도·옷 여정·선배 등급·샘플·알림·탈퇴·옷 추가 등록
├── admin.html             운영 관리자 화면(집계·이용자 목록·알림 발송함)
├── brand.html             브랜드 캠페인 화면(월령·등급으로 대상 고르기, 추가 질문, 보낸 캠페인)
├── migrate.py             구 미니앱 SQLite → relay-web DB 마이그레이션
├── requirements.txt       Flask / gunicorn / requests
└── tests/
    ├── e2e_api.py         API 통합 테스트(실제 서버 기동, 69개 확인)
    ├── e2e_browser.py     헤드리스 Chromium E2E(30개 확인 · 콘솔 오류 0)
    └── screenshots/       E2E가 남긴 화면 캡처
```

### DB 테이블 (SQLite, 사용자별 `user_key` 행 분리)

| 테이블 | 내용 |
|---|---|
| `users` | `user_key`(PK), `auth_provider`(kakao/dev/pickle), `kakao_id`(회원번호만), `status`, `is_admin`, `created_at`, `last_login_at` |
| `profiles` | 보호자 닉네임, 아이 태명·닉네임, 출생 연·월, 성별, 필수 동의 2개(수집·이용 / 보호자), 선택 동의 여부·시각 |
| `user_items` | 이용자가 추가 등록한 옷·용품(종류·이름·사이즈·상태·받은 곳·받은 날·메모·사진 경로). 선배가 넘긴 복사본이면 `giver_item_id`·`giver_key`로 원본 연결 |
| `item_records` | 받음 인증(`cert_json`: 시각·사진), 넘김 후기(`pass_json`: 몇 달·상태·한마디·사진 동의) |
| `sample_requests` | 샘플 신청·수령 시각 |
| `matches` | 자동 매칭 제안(선배 `from_key` → 후배 `to_key`, 옷=같은 달 12개월 터울 / 장난감=개월 수 차이, 상태 suggested→certified→passed) |
| `notifications` | 웹 알림(매칭·인증 받음·릴레이·샘플·옷 등록) |
| `email_outbox` | 이메일 발송 자리(주소는 수집하지 않아 지금은 적재만; 실제 발송 워커는 아직 없음) |
| `reviews` | 받은 상품 후기(한마디·상태) — 선배가 넘긴 복사본이면 선배의 ‘준 상품’에 후기로 달림 |
| `review_requests` | ‘후기 좀 달아주세요’ 요청(준 상품별) — 지금은 사이트 안 알림으로 전달 |
| `brand_campaigns` / `brand_campaign_targets` | 브랜드가 월령·등급으로 보낸 캠페인과 대상(회원별 알림만 발송) |
| `schema_meta` | 스키마 버전(`version=4`) |

> **일부러 없는 컬럼**: 실명, 생일의 ‘일’, 주소·동네, 전화번호, 이메일, 비밀번호. 추가하지 마세요.

### API 요약

- 화면: `GET /` · `GET /admin` · `GET /media/<경로>`(본인 사진만, 관리자는 전체)
- 설정·카탈로그: `GET /api/config` · `GET /api/load`(예시 데이터는 플래그에 따라 빔)
- 로그인: `POST /api/auth/dev` · `GET /api/auth/kakao/start` · `GET /api/auth/kakao/callback` · `POST /api/auth/logout` · `POST /api/account/withdraw`(즉시 파기)
- 내 정보: `GET /api/me` · `POST /api/profile`(저장 시 자동 매칭 제안 + 알림)
- 옷·사진: `POST /api/items` · `POST /api/photos`(multipart, 2MB·JPG/PNG/WebP) · `POST /api/items/<id>/cert` · `POST /api/items/<id>/pass`
- 샘플·알림: `POST /api/samples/<id>/apply` · `POST /api/samples/<id>/receive` · `POST /api/notifications/read`
- 후기·검색: `POST /api/items/<id>/review` · `POST /api/review-requests/<giver_item_id>` · `GET /api/search?q=`(후기 등급·후기 수만)
- 브랜드(키 세션): `GET /brand` · `GET /api/brand/members?band=&grade=` · `POST /api/brand/campaign` · `GET /api/brand/campaigns` — 회원에게는 사이트 안 알림만 가고, 브랜드에 보이는 정보는 닉네임·아이 태명·월령·등급·후기 수뿐(주소·연락처·실명 없음)
- 관리자: `GET /api/admin/summary` · `GET /api/admin/users`(`X-Admin-Key` 헤더 또는 `/admin?key=` 세션)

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

1. https://developers.kakao.com → 로그인 → **내 애플리케이션 → 애플리케이션 추가하기** (앱 이름: 아기 릴레이, 사업자명: 개인사업자 또는 개인)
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
- **이름**: 임시명 ‘아기 릴레이’. 화면 제목·브랜드 문구에 하드코딩 — 확정 후 `index.html`(title/브랜드 h1)·`admin.html`·README 교체.
- **매칭은 제안까지**: 같은 달 12개월 터울 자동 제안과 알림은 되지만, 관리자가 수동으로 짝을 바꾸거나 그룹(3~5팀)을 묶는 화면은 없음. 연락처 교환은 지금처럼 당사자끼리.
- **카카오 로그인 실서버 검증**: 코드는 완성(키 넣으면 바로 동작)이나, 이번에는 키가 없어 실제 카카오 서버 왕복은 시험하지 못함. 노션 4장 순서대로 키를 넣은 뒤 로그인 1회 확인 필요.
- **이메일·알림톡 발송**: 자리(`email_outbox`)만. 주소를 수집하지 않으므로 어떤 채널로 보낼지(알림톡·푸시·별도 동의 이메일) 결정 필요.
- **사진 모자이크·30일 자동 파기**, 신고·차단, 관리자 수동 매칭 편집, 백업 자동화는 다음 단계.
- **층·등급 이름**(0~3/3~6… 6개 층, 씨앗·릴레이·골드 선배)과 시드 예시 데이터 유지 여부는 이전 결정 그대로.
- **개인정보보호 책임자 연락처·위탁 서비스** 문구 확정 전.
