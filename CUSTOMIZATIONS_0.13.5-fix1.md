# Open WebUI 0.13.5 커스터마이징 명세 (브랜치 `0.13.5-fix1` 계열, 현행 `0.13.5-fix1.1`)

> **문서 목적**: 순정 Open WebUI **0.13.5**(태그 `v0.13.5`, 커밋 `926f826ea`) 대비 이 저장소에 적용된 **모든 커스텀 사항**과, 그것을 차기 업스트림 버전 위에 다시 얹는 절차를 기술한다.
>
> - **비교 기준**: `v0.13.5` ↔ 브랜치 `0.13.5-fix1.1` (이 문서 이름은 계열 첫 버전을 따르고, fix1.x 는 여기에 이어 적는다)
> - **이전 기준**: `0.10.2-fix1.2` (문서 `CUSTOMIZATIONS_0.10.2-fix1.md` — 대체됨, 역사적 기록)
> - **작성일**: 2026-11-27. 모든 내용은 `git diff v0.13.5` 및 실제 트리 기준이다.
> - 코드 인용은 최소화했다. 각 항목의 **파일·함수 이름**으로 찾고, 라인 번호에 의존하지 말 것.

**버전 이력**

| 버전 | 내용 | DB 변경 |
|---|---|---|
| `0.13.5-fix1` | 0.10.2-fix1.2 의 커스텀을 v0.13.5 로 이식. 검토 후 보완(웹소켓 단일 세션, 네이티브 세션 차단, 탭 동기화 계정 확인, 오류 은닉 추가 경로). 비밀번호 재설정(SMTP) 추가 | merge 리비전 `b2d4f6a8c0e1` |
| `0.13.5-fix1.1` | 비밀번호 재설정 메일을 **사내 메일 API**로 발송(§2.7). SMTP 는 대안으로 유지, `SMTP_FROM_SELF` 추가 | 없음 — fix1 에서 이미지 태그만 바꿔 재기동 |

---

## 0. 한눈에 보기

| # | 커스텀 | 핵심 파일 | 0.13.5 이식 시 달라진 점 |
|---|---|---|---|
| A1 | JWT 기본 수명 24h | `config.py` | 변화 없음 |
| A2 | JTI 단일 세션 강제 | `utils/auth.py`, `models/auths.py`, `routers/auths.py` | 저장 지점이 `utils/auth.py::create_session_response` 한 곳으로 통합. 면제 토큰에 `subagent` 추가. OAuth 전용 삽입 불필요 |
| A3 | `POST /auths/refresh` + `server_timestamp` + `features.jwt_expires_in` | `routers/auths.py`, `models/auths.py`, `main.py` | 로그인 증빙 클레임(`auth_method`/`auth_time`/`session_stamp`/`mfa_verified`)을 이어받도록 재작성 |
| A4 | alembic: `auth.token_jti` + merge 리비전 | `migrations/versions/` | **`down_revision` 갱신 방식 폐기 → merge 리비전 방식** (§1.4) |
| A5 | 토큰 저장소 sessionStorage | `src/` 235개 파일 | 스크립트 재실행. 로그아웃 정리 지점 14곳 |
| A6 | 세션 타이머·배지·만료 모달·자동 갱신·탭 동기화·시계차 보정 | `src/routes/(app)/+layout.svelte`, `src/routes/+layout.svelte` | 업스트림 구조 변경에 맞춰 재배치 (§1.6) |
| B1 | 외부 LLM 오류 마스킹, 연결검증 400 통일 | `routers/ollama.py`, `routers/openai.py` | **라이선스 표시 식별자는 원복** (§2.1) |
| B2 | 업로드 확장자 메시지 은닉 | `routers/files.py` | 변화 없음 |
| B3 | `DISABLE_ADMIN` | `env.py`, `utils/auth.py`, `main.py`, `src/routes/(app)/admin/+layout.svelte` | 변화 없음 |
| B4 | 백엔드 메시지 한글화 | `constants.py` | 신규 키 4개 번역. `SERVER_CONNECTION_ERROR`는 업스트림 원문 유지 (§2.1) |
| B5 | 비밀번호 정책 | `utils/auth.py`, `env.py`, 호출부 4곳 | 변화 없음 |
| B6 | 기능 토글 3종 | `config.py`, `main.py`, 프런트 4곳 | 프런트 접점이 바뀜 (§3.2) |
| B7 | 대화 자동 삭제 | `config.py`, `main.py`, `models/chats.py` | 정리 대상 테이블 추가 (§2.4) |
| B8 | Tika 로깅·에러 처리 | `retrieval/loaders/main.py` | 엔드포인트는 업스트림 로직 유지(Tika 4 분기 포함) |
| B9 | 인사·조직 일일 동기화 | `utils/hr_sync.py`, `main.py` | 파일 그대로. 태스크 핸들을 `app.state`에 보관 |
| B10 | 기동 시 alembic 실행, 구 포크 stamp 교정 | `backend/start.sh`, `migrations/env.py` | 변화 없음 |
| B11 | 비밀번호 재설정(메일 인증코드) | `routers/password_reset.py`, `utils/mailer.py`, `main.py`, `PasswordResetModal.svelte`, `src/routes/auth/+page.svelte` | **0.13.5-fix1에서 새로 만든 기능**(이식 아님). 기본 꺼짐 (§2.7) |
| C1 | 이용 동의 모달, 변경 내역 자동 팝업 제거 | `AgreementModal.svelte`, `static/agreement.md`, `Modal.svelte` | 변경 내역 모달 컴포넌트는 유지 (§3.1) |
| C2 | 오류 문구 일반화 | `Error.svelte`, `apis/files`, `MessageInput.svelte`, `Account.svelte`, ko-KR 번역 | 새 마크업에 맞춰 재작성 |
| D1 | 비루트 이미지, 파싱 의존성 | `Dockerfile` | 변화 없음 (4지점) |
| D2 | compose, 운영 스크립트 3종 | `docker-compose.yaml`, `scripts/*.sh` | 스크립트 SQL을 새 스키마에 맞춤 (§4.2) |

규모: `v0.13.5` 대비 문서를 뺀 변경 파일 274개(+3,664 / −1,327). 그중 `src/`가 249개이고 대부분 토큰 저장소 치환 단독 변경이다. 손으로 고친 파일은 백엔드 18개 + 프런트 20여 개다.

---

## 공통 주의사항

1. **라인 번호가 아니라 코드 문맥으로 이식한다.**
2. **업스트림이 이미 흡수한 것은 중복 적용하지 않는다.** 0.13.5 기준 흡수·변화 목록은 §5.
3. **설정은 DB `config` 테이블이 env보다 우선한다.** `ENABLE_PERSISTENT_CONFIG`는 기본값(`true`) 그대로 쓴다. `DEFAULT_CONFIG`에 등록된 키는 DB에 행이 없을 때만 env 값이 시드된다. 그래서 **env 없이 한 번이라도 기동하면 기본값이 행으로 굳는다**(리허설에서 `CHAT_DELETE_ENABLED` 없이 먼저 띄운 DB는 이후 env를 줘도 `chat.delete.enable=false`였다). 기존 설치본에서 값을 바꾸려면 DB를 직접 고친다(`value`는 JSON 컬럼).
   ```sql
   UPDATE config SET value = 'false'::json, updated_at = EXTRACT(EPOCH FROM NOW())::bigint
   WHERE key IN ('ui.enable_webpage_attachment', 'ui.enable_user_personal_info');
   ```
4. **alembic: 기존 커스텀 리비전의 `down_revision`을 바꾸지 않는다.** merge 리비전을 추가한다 (§1.4). 이전 문서의 "down_revision을 새 head로 갱신" 지침은 **운영 DB를 깨뜨리므로 폐기**했다.
5. **시간 검증은 서버에서만 한다.** 프런트는 `server_timestamp`로 clockSkew를 보정해 표시·타이머에만 쓴다.
6. **업스트림 라이선스 표시를 건드리지 않는다.** 0.13.x부터 소스 곳곳에 `LICENSE covers this Open WebUI ... identifier. Do not alter, remove, obscure, or replace it` 주석이 붙어 있다. 이 주석이 붙은 문자열·UI는 번역·치환·삭제하지 않는다. 이식 전 `grep -rn "LICENSE covers" backend src`로 접점을 확인할 것.
7. **이 저장소는 공개다.** 사내 식별자(API 주소·헤더·기관 코드 등)는 코드·문서·compose에 넣지 않고 배포 서버 compose에만 둔다.
8. 빌드·배포·테스트 규칙은 `CLAUDE.md`를 따른다.

---

## 차기 버전 업그레이드 절차

0.10.2 → 0.13.5 이식에서 실제로 쓴 방법이다. 커밋을 하나씩 cherry-pick하는 것보다 충돌이 훨씬 적다.

1. **대상 태그 확보·브랜치 생성**
   ```bash
   git ls-remote --tags --refs https://github.com/open-webui/open-webui.git | sort -V | tail   # 최신 태그 확인
   git fetch --no-tags https://github.com/open-webui/open-webui.git refs/tags/vX.Y.Z:refs/tags/vX.Y.Z
   git ls-remote --heads origin 'X.Y*'          # 리모트에 같은 이름 브랜치가 없는지 확인
   git checkout -b X.Y.Z-fix1 vX.Y.Z
   ```
2. **"기계적 치환을 뺀" 커스텀 패치 만들기** — 이전 fix 브랜치를 임시 worktree로 꺼내 토큰 저장소 치환을 되돌린 뒤 이전 업스트림 태그와 diff를 뜬다. 이렇게 해야 수백 개 파일의 한 줄짜리 치환이 충돌을 일으키지 않는다.
   ```bash
   git worktree add --detach /tmp/prev <이전 fix 브랜치>
   cd /tmp/prev
   grep -rl "sessionStorage\.token\|sessionStorage.getItem('token')" src | xargs sed -i '' \
     -e "s/sessionStorage\.token/localStorage.token/g" \
     -e "s/sessionStorage\.getItem('token')/localStorage.getItem('token')/g"
   git diff <이전 업스트림 태그> -- . ':(exclude,glob)*.md' ':!package.json' > /tmp/custom.patch
   ```
   (GNU sed에서는 `-i ''` 대신 `-i`.) 루트의 문서(`*.md`)는 패치에서 빼고 따로 가져온다. **`':!*.md'`로 쓰면 `static/agreement.md`까지 빠지므로** 반드시 `glob` 형태로 루트만 제외할 것 — 0.13.5 이식 때 실제로 이 파일이 누락됐다가 검증 단계에서 발견됐다.
3. **3-way 적용 후 충돌 해소** — `git apply -3 --whitespace=nowarn /tmp/custom.patch`. 충돌 파일을 이 문서의 해당 절을 보며 푼다. **"깨끗이 적용됨"으로 나온 파일도 의미가 맞는지 다시 읽을 것**(주변 구조가 바뀌었을 수 있다).
4. **토큰 저장소 치환 재실행** (§1.5 스크립트) → grep 검증.
5. **alembic merge 리비전 추가** (§1.4).
6. **신규 접점 전수 조사** — 아래 grep으로 업스트림이 새로 만든 지점을 찾아 같은 원칙을 적용한다.
   ```bash
   grep -rn "create_token(" backend/open_webui            # 클라이언트로 나가는 세션 토큰 발급 지점
   grep -rn "'typ'" backend/open_webui                    # 새 내부 토큰 종류 (JTI 면제 목록 검토)
   grep -rn "validate_password(" backend/open_webui       # user_data 전달 누락
   grep -n "upstream_error" backend/open_webui/routers/*.py   # 외부 오류 본문을 그대로 내보내는 지점
   grep -rn "localStorage.removeItem('token')" src        # sessionStorage 병기 누락
   grep -rn "LICENSE covers" backend src                  # 건드리면 안 되는 지점
   grep -n "update_user_password_by_id\|disconnect_user_sessions" backend/open_webui/routers/auths.py   # 비밀번호 변경 경로가 바뀌면 routers/password_reset.py 도 맞출 것
   ```
7. **버전·태그 갱신** — `package.json` version = 브랜치명, compose 이미지 태그.
8. **빌드·검증** (§6) → **폐쇄망 적용 가이드 작성**(`UPGRADE_GUIDE_to_0.13.5.md`를 틀로 사용) → **이 문서를 새 버전 기준으로 재작성**하고 구 문서에 대체 배너, `CLAUDE.md` 참조 갱신.

---

# 1. 인증 / 세션 / 토큰

**0.13.5 업스트림 인증 구조 (전제)**
- 모든 사람 로그인(password/ldap/signup/oauth/trusted header/MFA 완료)은 `utils/auth.py::create_signin_response` → `create_session_response`를 거친다. 세션 토큰은 `typ: 'session'`과 `auth_method`·`auth_time`·`session_stamp`·`mfa_verified` 클레임을 갖는다.
- `auth.session_stamp`: 계정 단위 무효화 스탬프. 비밀번호 변경 등으로 바뀌면 그 계정의 모든 토큰이 무효가 된다(`is_valid_token`).
- `auth_session` 테이블 + `/auths/sessions/*`: **네이티브(데스크톱) 클라이언트용** 지속 세션. 15분 액세스 토큰(`sid` 클레임)과 리프레시 토큰을 쓴다. 브라우저 세션과는 별개다.
- 브라우저 세션의 **단일 세션 강제와 토큰 갱신은 업스트림에 없다** → 아래 커스텀이 계속 필요하다.

### 1.1 JWT 기본 수명 24h
- `config.py`: `JWT_EXPIRES_IN = os.getenv('JWT_EXPIRES_IN', '24h')` (업스트림 `'4w'`). 바로 아래 `SESSION_EXPIRES_IN`(네이티브 세션, 90d)은 업스트림 그대로.
- `auth.jwt_expiry`는 `DEFAULT_CONFIG` 키라 기존 DB에는 반영되지 않는다 — compose에 명시하고 DB 값을 확인할 것.

### 1.2 JTI 단일 세션 강제
사용자당 유효한 세션 토큰을 1개로 제한한다. `auth.token_jti`에 "현재 유효한 jti"를 저장하고 매 요청 대조한다.

| 지점 | 위치 | 내용 |
|---|---|---|
| 컬럼·모델 | `models/auths.py` | `Auth.token_jti`, `AuthModel.token_jti`, `update_user_token_jti_by_id` / `get_user_token_jti_by_id` (`update_user_password_by_id` 뒤) |
| 저장 | `utils/auth.py::create_session_response` — `create_token` 직후 | 새 토큰의 jti 저장. **모든 로그인 경로가 여기를 지나므로 이 한 곳이면 된다** |
| 검사 | `utils/auth.py::is_valid_token` — `session_stamp`·토큰 종류 검사 바로 뒤 | 토큰 jti ≠ DB jti 이면 무효. **HTTP(`get_current_user`)·웹소켓 접속(`user-join`)·30초 주기 소켓 재검증·`/api/config`가 모두 이 함수를 거친다.** `get_auth`가 이미 읽어 온 `auth.token_jti`를 쓰므로 추가 조회가 없다 |
| 면제 | `utils/auth.py::JTI_EXEMPT_TOKEN_TYPES` | `automation`, `subagent` — 서버가 자동화·하위 에이전트 실행용으로 만드는 단명 토큰. 브라우저 로그인 세션이 아니다(인증 방식이 `session`인 도구 서버·연결에는 전달된다) |
| 네이티브 세션 차단 | `routers/sessions.py::native_sessions_disabled`(라우터 의존성), `is_valid_token`의 `sid` 분기 | 아래 "알려진 동작" |
| 회전 | `routers/auths.py::refresh_session` | §1.3 |
| 해제 | `routers/auths.py::signout` — `invalidate_token` 직후 | **현재 유효한 토큰일 때만** DB jti를 비운다 |

**0.10.2 대비 바뀐 점**
- `utils/oauth.py`는 더 이상 직접 토큰을 발급하지 않는다(`create_signin_response` 사용) → **커스텀 없음, 업스트림과 동일**.
- 면제 조건을 화이트리스트 상수로 바꿨다. 새 내부 토큰 종류가 생기면 "사람의 로그인 세션이 아닌가"를 확인한 뒤에만 추가한다(기본은 검사 대상 = fail-closed).
- 검사 위치를 `get_current_user`에서 `is_valid_token`으로 옮겼다. 0.13.x는 소켓 토큰을 30초마다 다시 검증하므로(`periodic_socket_authentication`), HTTP에서만 검사하면 다른 곳에서 재로그인한 뒤에도 이전 토큰으로 웹소켓 접속·수신이 계속된다(실제로 재현됨).
- signout의 jti 해제에 "현재 토큰일 때만" 조건을 추가했다. 업스트림이 `invalidate_token`에 넣은 원칙("무효화된 토큰이 새 세션을 끊을 수 없다")과 맞춘 것이다. 이전에는 다른 곳에서 재로그인해 이미 무효가 된 토큰으로 signout을 호출해도 새 세션이 끊겼다.

**알려진 동작**
- **네이티브(데스크톱) 클라이언트 세션은 막혀 있다.** `/api/v1/auths/sessions/*` 전체가 403을 돌려주고(라우터 의존성), `sid` 클레임이 있는 토큰은 `is_valid_token`에서 무효다. 이 채널은 브라우저 세션과 별개로 최대 90일 갱신되므로 열어 두면 로그아웃·재로그인 뒤에도 살아남는다(JTI 검사만으로는 HTTP만 막히고, 갱신과 웹소켓은 통했다 — 실제로 재현됨). 환경변수 스위치는 일부러 두지 않았다. 데스크톱 앱 연동이 필요해지면 단일 세션 정책에서 이 채널을 어떻게 다룰지부터 정해야 한다. 차기 버전에서 `routers/sessions.py`에 새 엔드포인트가 생겨도 라우터 의존성이라 자동으로 막힌다.
- 관리자 `POST /auths/add`가 돌려주는 토큰(업스트림 코드)은 jti를 저장하지 않으므로 사용할 수 없다. 새 사용자는 직접 로그인한다.
- WebSocket 인증(`get_verified_user_by_token`, `periodic_socket_authentication`)도 JTI 검사를 받는다. 그래서 **세션을 연장하면 소켓이 들고 있는 토큰도 바꿔 줘야 한다**(§1.6 "소켓 토큰 교체"). 빠뜨리면 연장할 때마다 최대 30초 안에 소켓이 끊겼다 다시 붙는다.
- API 키(`sk-`) 경로는 JTI 검사 대상이 아니다.

### 1.3 `POST /api/v1/auths/refresh`, `server_timestamp`, `features.jwt_expires_in`
- `routers/auths.py::refresh_session` (`get_session_user` 뒤): `Depends(get_human_user)`로 브라우저 사람 세션만 받는다. 현재 토큰의 증빙 클레임(`sessions.PROOF_KEYS`)을 그대로 이어받은 새 토큰을 발급 → jti 회전 → httpOnly 쿠키 갱신 → `SessionUserResponse` 반환. `sid`가 있는 토큰(네이티브 세션)은 400으로 거절한다(자체 갱신 경로가 있다).
  - **증빙 클레임을 빠뜨리면 안 된다.** `session_stamp`가 없으면 `is_valid_token`에서 바로 무효가 되고, `mfa_verified`가 빠지면 MFA 필수 환경에서 갱신 직후 로그아웃된다.
  - `routers/auths.py`의 라우터는 `MfaRoute`를 쓴다. MFA를 켜면 이 라우터의 모든 POST(로그인·로그아웃·refresh 포함)에 IP당 15분 100회 제한이 걸린다. 사용자들이 서버에 같은 IP로 보이는 구성이면 세션 연장까지 함께 막힐 수 있다.
- `server_timestamp`(응답 생성 시점 서버 epoch 초): `utils/auth.py::create_session_response`, `routers/auths.py::get_session_user`, `refresh_session` 응답. 스키마는 `models/auths.py::SessionUserResponse`.
- `main.py::get_app_config`: 조회 키 목록에 `'auth.jwt_expiry'`, 인증 사용자 features에 `'jwt_expires_in'`(초, 문자열).
- 프런트: `src/lib/apis/auths/index.ts::refreshSession` — 다른 헬퍼와 달리 `{ status, detail }`를 throw한다(401과 일시 장애 구분용). `src/lib/stores/index.ts`의 `SessionUser.expires_at/server_timestamp`, `Config.features.jwt_expires_in`.

### 1.4 alembic — merge 리비전 방식 (중요)
- `f1a2b3c4d5e6_add_token_jti_to_auth.py`: `auth.token_jti` 추가(멱등). `down_revision = '42e2978c7933'`(0.10.2 head) **그대로 둔다.**
- `b2d4f6a8c0e1_merge_token_jti_into_0_13_5.py`: `down_revision = ('5e7a2c9d4b13', 'f1a2b3c4d5e6')`. 스키마 변경 없는 merge 리비전.

**왜 이렇게 하는가.** 0.10.2-fix1 계열 운영 DB는 `alembic_version = f1a2b3c4d5e6`으로 stamp돼 있다. 이 리비전의 `down_revision`을 새 업스트림 head로 옮기면 alembic은 그 DB를 "이미 최신"으로 판단해 **0.11~0.13의 마이그레이션 전부를 건너뛴다**(→ 컬럼·테이블 누락으로 기동 실패). 업스트림 체인과 커스텀 리비전은 같은 부모(`42e2978c7933`)에서 갈라진 두 갈래이므로, merge 리비전으로 합쳐야 stamp된 DB가 업스트림 갈래를 순서대로 적용한 뒤 head에 도달한다.

**차기 버전에서**: 기존 리비전은 건드리지 않고, `(이전 merge 리비전, 새 업스트림 head)`를 부모로 하는 merge 리비전을 **새로 하나 추가**한다. 새 리비전 ID는 `grep -rn "<id>" backend/open_webui/migrations/versions/`로 충돌이 없는지 확인한다. 추가 후 head가 하나인지 확인:
```bash
cd backend/open_webui/migrations/versions && python3 - <<'EOF'
import re, glob
revs, downs = {}, set()
for f in glob.glob('*.py'):
    s = open(f).read()
    r = re.search(r"^revision(?::[^=]+)?\s*=\s*['\"]([^'\"]+)", s, re.M)
    d = re.search(r"^down_revision(?:[^=]*)=\s*(.+)$", s, re.M)
    if r:
        revs[r.group(1)] = f
        if d: downs.update(re.findall(r"['\"]([0-9a-f]+)['\"]", d.group(1)))
print([revs[r] for r in revs if r not in downs])   # 정확히 1개여야 한다
EOF
```
- `migrations/env.py::_fix_legacy_fork_stamp`: 0.6.43-fix2.1 DB(`a1b2c3d4e5f6` stamp + `skill` 테이블 없음)를 `c440947495f3`으로 되돌려 재생시키는 안전장치. 0.6.43에서 직접 올라오는 DB가 더 없다면 차기 이식에서 생략 가능하나, 조건이 매우 특정적이라 유지해도 무해하다.
- `backend/start.sh`: uvicorn 기동 직전 `(cd open_webui && WEBUI_SECRET_KEY="${WEBUI_SECRET_KEY:-}" alembic upgrade head)`. `alembic.ini`의 `script_location`이 CWD 기준이라 반드시 `cd` 방식으로 실행한다.

### 1.5 토큰 저장소: localStorage → sessionStorage
탭·브라우저를 닫으면 토큰이 사라지게 한다. 새 탭은 다시 로그인해야 한다(의도된 동작).
```bash
grep -rl "localStorage\.token\|localStorage\.getItem('token')\|localStorage\.setItem('token'" src | xargs sed -i '' \
  -e "s/localStorage\.token/sessionStorage.token/g" \
  -e "s/localStorage\.getItem('token')/sessionStorage.getItem('token')/g" \
  -e "s/localStorage\.setItem('token'/sessionStorage.setItem('token'/g"
```
- `localStorage.removeItem('token')`은 치환하지 않는다(구버전이 남긴 토큰 청소용). 대신 바로 다음 줄에 `sessionStorage.removeItem('token');`을 **병기**한다. 0.13.5 기준 14곳.
- 검증:
  ```bash
  grep -rn "localStorage\.token" src | wc -l                    # 0
  grep -rn "localStorage.getItem('token')" src | wc -l          # 0
  grep -rn "localStorage.removeItem('token')" src | wc -l       # = 아래 값과 같아야 함
  grep -rn "sessionStorage.removeItem('token')" src | wc -l
  ```
- 업스트림 `userSignOut()`(`apis/auths`)은 저장소에서 토큰을 읽어 Authorization 헤더로 보내고 성공하면 `sessionStorage.clear()`를 호출한다 → 치환만으로 자연스럽게 맞물린다.
- `agreedToTerms`, `redirectPath`, `locale`, `theme` 등 토큰이 아닌 키는 localStorage에 그대로 둔다.

### 1.6 세션 UI — 타이머·배지·만료 모달·자동 갱신·탭 동기화·시계차 보정
전부 `src/routes/(app)/+layout.svelte`에 있다. 0.13.5에서 이 파일이 크게 바뀌어, 업스트림 파일에 아래 블록을 얹는 방식으로 다시 구성했다.

| 블록 | 위치 | 역할 |
|---|---|---|
| 상태 선언 | `const i18n` 앞 | `clockSkew`, `tokenDuration`, `timerInterval`, `sessionChannel` 등 |
| `onUserActivity` / `calculateClockSkew` / `adoptRefreshedToken` / `refreshSessionHelper` | `gotoAuth` 뒤 | 활동 감지, skew 계산, 토큰 채택, 갱신 요청 합류(coalescing) |
| skew·수명 초기화 + `startSessionWatch()` 호출 | 메인 `onMount`의 역할 가드 직후 | 로그인/세션 응답의 `server_timestamp`로 즉시 보정 |
| `startSessionWatch` / `onDestroy` / `logoutHandler` / `attemptAutoRefresh` / `onManualRefresh` | `checkForVersionUpdates` 앞 | BroadcastChannel, 리스너 4종, 1초 타이머, 정리 |
| 배지 + `SessionTimeoutModal` | 마크업 | 남은시간·수동 연장 버튼(10초 쿨다운), 만료 임박 모달 |

동작 요약
- **1초 타이머**: 남은 시간 = `expires_at − (브라우저 시각 − clockSkew)`. 60초 이하(수명 ≤ 60초면 10초)에서 모달, 0 이하에서 `logoutHandler`.
- **자동 갱신(이벤트 구동)**: `keydown` / `click` / `touchstart` / `scroll(capture)`이 발생한 순간 남은 시간이 수명의 절반 이하이면 갱신. `mousemove`는 쓰지 않는다. 시도 간격 최소 10초.
- **탭 동기화**: 갱신 성공 시 `BroadcastChannel('session-token')`으로 새 토큰을 방송하고 다른 탭이 채택한다. JTI가 사용자당 1개라 이것이 없으면 한 탭의 갱신이 다른 탭을 로그아웃시킨다 — **자동 갱신과 반드시 세트**. 방송에는 `user_id`를 싣고, 받는 탭은 자기 `$user.id`와 같을 때만 채택한다(토큰 저장소가 탭별 sessionStorage라 한 브라우저에 다른 계정 탭이 있을 수 있고, 검사가 없으면 그 탭이 남의 토큰으로 바뀐다).
- **소켓 토큰 교체**: `adoptRefreshedToken`이 새 토큰으로 `user-join`을 다시 보낸다(직접 갱신한 탭과 방송을 받은 탭 모두). 서버의 `user_join`은 같은 사용자면 소켓 세션의 토큰만 바꾼다. 소켓이 서버에서 끊기더라도 루트 레이아웃이 재접속하면서 현재 토큰으로 `user-join`을 보내므로 복구된다.
- **수명 기준값**: `tokenDuration`은 `features.jwt_expires_in`(설정값)을 우선한다. 세션 응답의 `expires_at − server_timestamp`는 새로고침으로 들어온 경우 "남은 시간"이라 수명으로 쓰면 갱신 임계가 어긋난다.
- **등록 시점**: `startSessionWatch()`를 설정·모델 로딩 전에 호출한다. 업스트림 `onMount`는 사용자 설정 로딩에 실패하면 조기 `return`하므로, 뒤에 두면 그 경우 세션 타이머가 걸리지 않는다.
- **정리**: `onMount`가 async라 반환 cleanup이 무시된다 → `onDestroy`에서 해제. 리스너를 바꾸면 등록·해제 시그니처(특히 scroll의 `true`)를 맞출 것.
- `logoutHandler`: `userSignOut()` → 양쪽 저장소 정리 → `getLogoutRedirectUrl()`로 **전체 리로드** 이동(`/auth?state=logout`). `state=logout`은 업스트림이 로그아웃 직후 SSO 자동 재로그인을 막는 데 쓴다.

루트 레이아웃(`src/routes/+layout.svelte`) — 업스트림 로직 위에 정책만 얹는다.
- `TOKEN_EXPIRY_BUFFER = 0` (업스트림 60). 만료 60초 전 선제 로그아웃 대신 (app) 레이아웃의 모달·자동 갱신이 담당.
- `unwrappedFetch`: 401 인터셉터로 감싸기 전의 원본 fetch를 보관.
- `checkTokenExpiry`: 브라우저 시계로 만료가 의심되면 **로그아웃 전에 `isCurrentSessionUnauthorized(unwrappedFetch)`로 서버 401을 확인**한다. 서버 시계가 브라우저보다 느릴 때 로그인 직후 로그아웃되던 문제의 수정이다.
- `clearExpiredSession`(업스트림 함수): `sessionStorage` 정리와, `/auth`가 아닌 화면이면 전체 리로드로 `/auth?redirect=…` 이동을 추가.
- 업스트림이 이미 갖고 있는 것: 401 fetch 인터셉터, 15초 주기 `checkTokenExpiry`, 만료 세션 정리(`clearExpiredSession`), `/auth`의 `$user` 조건(`if ($user && !logout)`). **새로 넣지 말 것.**

**원칙과 구현의 차이 (알아둘 것)**: (app) 레이아웃의 1초 타이머는 clockSkew로 보정한 값이 0 이하가 되면 서버 확인 없이 로그아웃한다. skew는 로그인·갱신 시점에만 계산되므로, 세션 도중 브라우저 시계가 크게 바뀌면 오판할 수 있다. 서버 401 확인이 있는 곳은 루트 레이아웃 두 경로뿐이다.

---

# 2. 백엔드

### 2.1 외부 LLM 오류 마스킹, 연결검증 400 통일 — 라이선스 식별자 예외
외부 서버의 원문 오류(내부 URL, 모델명, 키 힌트)가 클라이언트로 나가지 않게 한다. 원문은 `log.error`로 남기고 클라이언트에는 `'An error occurred. Please contact the administrator.'`만 보낸다.

- `routers/ollama.py::send_request`: `'error' in res` 분기와 함수 말미 `except Exception`. `verify_connection`: 실패를 400으로 통일, `except HTTPException: raise` 추가.
- `routers/openai.py`: `speech`(외부 detail 추출 블록 삭제), `verify_connection`(상태코드만 400 고정, 본문은 유지 — 관리자용 연결 테스트 편의), `generate_chat_completion` / `embeddings` / `responses` / `proxy`의 오류 본문 반환 지점, `count_anthropic_tokens`. `embeddings` / `responses` / `proxy`는 오류 상태(≥400)가 SSE로 와도 스트림으로 흘려보내지 않고 같은 문구의 JSON으로 바꾼다. `Retry-After` 헤더(`retry_headers`)는 업스트림대로 유지한다.
- `main.py::passthrough_anthropic_messages`(Anthropic 호환 `/api/v1/messages`): 오류 본문·오류 SSE 모두 같은 방식. 0.10.2 이후 생긴 경로라 **차기 버전에서도 "새로 생긴 외부 호출 경로"를 `detail=response_data` / `content=response_data` / `status_code=r.status`로 grep 해서 확인할 것.**

**0.10.2 대비 바뀐 점 — 반드시 지킬 것**
업스트림이 `'Open WebUI: Server Connection Error'`(= `ERROR_MESSAGES.SERVER_CONNECTION_ERROR`)에 라이선스 보호 주석을 붙였다. 그래서
- `constants.py`의 `SERVER_CONNECTION_ERROR`는 **번역하지 않고 업스트림 원문**을 둔다.
- 업스트림이 이 식별자를 내보내던 지점(각 함수 말미의 `except`, `speech`의 폴백)은 **식별자를 그대로 내보낸다.** 일반 문구로 바꾸지 않는다. 이 문자열은 고정값이라 내부 정보를 노출하지 않는다.
- 마스킹은 "외부 서버가 준 원문을 그대로 내보내는 지점"에만 적용한다.

### 2.2 업로드 확장자 메시지 은닉
`routers/files.py::upload_file_handler`: 허용 외 확장자면 `ERROR_MESSAGES.FILE_NOT_SUPPORTED`(한글 고정 문구).

### 2.3 `DISABLE_ADMIN`, 비밀번호 정책, 메시지 한글화
- `env.py`: `DISABLE_ADMIN`(기본 False), `PASSWORD_BLACKLIST`(콤마 구분).
- `utils/auth.py::get_admin_user` 최상단에서 403. `main.py::get_app_config`의 **비인증 공통 features**에 `'disable_admin'`. 프런트는 `src/routes/(app)/admin/+layout.svelte`에서 `/`로 보낸다.
- `utils/auth.py::validate_password(password, user_data=None)`: `ENABLE_PASSWORD_VALIDATION`이 켜져 있으면 ① 8자 이상 ② 영문·숫자·특수문자 ③ 4자 연속 금지 ④ 4자 반복 금지 ⑤ 블랙리스트 ⑥ 이메일 아이디·이름 포함 금지. 호출부 4곳 모두 대상 사용자의 `email`/`name`을 넘긴다: `routers/auths.py`의 `update_password` / `signup` / `add_user`, `routers/users.py::update_user_by_id`.
- `constants.py`: 사용자 노출 메시지를 한글로 바꾸고 **원문 영어를 바로 위 주석으로 보존**한다. 0.13.5에서 추가 번역한 키: `OAUTH_LOGIN_FAILED`, `COMPRESSED_RESPONSE`, `AUTOMATION_COUNT_REQUIRES_DTSTART`, `CALENDAR_RRULE_TOO_FREQUENT`. `WEB_SEARCH_ERROR`는 업스트림이 lambda에서 문자열로 바꿨으므로 문자열로 둔다. 커스텀 추가 키는 `PASSWORD_*` 6종.
  - 이식 후 키 집합을 업스트림과 대조할 것: 누락 0, 잉여는 `PASSWORD_*` 6개여야 한다.

### 2.4 기능 토글 3종, 대화 자동 삭제
- `config.py`: `ENABLE_IMAGE_CAPTURE` / `ENABLE_WEBPAGE_ATTACHMENT` / `ENABLE_USER_PERSONAL_INFO`(기본 True) → `DEFAULT_CONFIG`의 `ui.enable_*`. `CHAT_DELETE_ENABLED`(False) / `CHAT_DELETE_DAYS`(365) → `chat.delete.enable` / `chat.delete.days`.
- `main.py::get_app_config`: 조회 키 목록 + **인증 사용자 features**에 `enable_image_capture` 등 3개.
- `main.py::lifespan`: `periodic_chat_deletion()` — 1시간마다 `chat.delete.enable` 확인 후 `Chats.delete_chats_older_than(days)`. 태스크 핸들은 업스트림 관례대로 `app.state`에 두고 종료 시 `cancel()`한다.
- `models/chats.py::ChatTable.delete_chats_older_than`: `updated_at` 기준. 정리 대상은 `delete_chats_by_user_id_and_folder_id`와 같다 — `AutomationRun.chat_id` NULL, 댓글·알림(`delete_resource_comments`), `ChatMessage`, 태그 링크(`delete_resource_tags`), `SharedChat`, `ChatViewState`, 마지막에 `Chat`. **업스트림이 채팅 연관 테이블을 추가하면 여기에도 반영한다.** 첨부 파일은 지우지 않는다.
- 토글 3종은 UI 숨김 전용이고 쓰기 API가 없다. 값 변경은 공통 주의사항 3의 UPDATE로 한다.

### 2.5 Tika 로더
`retrieval/loaders/main.py::TikaLoader.load`: 로깅·연결 실패 구분·상세 예외만 추가한다. **엔드포인트 선택은 업스트림 로직 그대로**(Tika 3: `tika/text`, 서버 버전 설정이 `4`면 `tika/json/md`). `mime_type`도 넘기지 않는다. `rmeta/text` 전환과 MIME 전달은 HWP/HWPX 본문 유실을 일으킨 전력이 있으므로 다시 시도하지 말 것. 검증은 HWP 업로드 실테스트로 한다(Tika가 200을 주므로 로그만으로는 실패가 보이지 않는다).

### 2.6 인사·조직 일일 동기화 (`HR_SYNC_*`)
`utils/hr_sync.py`(파일 그대로 복사) + `main.py::lifespan`에서 `scheduler_worker_loop` 등록 직후 `app.state.hr_sync_loop = asyncio.create_task(hr_sync_loop())`. 설정은 전부 환경변수이고 기본 비활성이다. 항목 설명은 파일 상단 docstring 참조.

알려진 문제(0.10.2-fix1.2에서 그대로 가져옴, 미수정)
- 롤오버 시각 전에 기동했는데 전날 라벨 파일이 없으면, 기동 보충 실행이 "오늘 실행 완료"로 표시해 그날 정시 실행이 생략된다.
- `HR_SYNC_TIME` 형식 오류 시 로그는 08:00이라고 하지만 실제 기본값은 08:10이다.
- `useYn`은 `Y`와 빈 값만 유지한다(주석의 "명시적 N만 제외"와 다르다).

### 2.7 비밀번호 재설정 — 메일 인증코드 (`PASSWORD_RESET_*`, `MAIL_API_*`, `SMTP_*`)
업스트림에는 비밀번호를 잊었을 때 쓸 기능이 없다(관리자 수정, 현재 비밀번호를 아는 본인 변경뿐). 사내 메일로 6자리 인증코드를 보내 본인 확인 후 새 비밀번호를 정하게 한다. **기본 꺼짐.**

| 구분 | 위치 | 내용 |
|---|---|---|
| 발송부 | `utils/mailer.py` (신규) | `send_mail(계정 이메일, 제목, 본문, html=, redact=)` 하나. `MAIL_API_URL`이 있으면 **사내 메일 API**(HTTP POST, `requests`), 없고 `SMTP_HOST`가 있으면 SMTP(표준 `smtplib`). 새 의존성 없음 |
| API | `routers/password_reset.py` (신규) | `POST /api/v1/auths/password/reset/request`, `.../confirm`. 설정·코드 보관·대상 판정이 모두 이 파일에 있다 |
| 등록 | `main.py` — `auths.router` 등록 바로 아래 | `include_router(..., prefix='/api/v1/auths/password')` + import 한 줄 |
| 노출 | `main.py` — `/api/config` features의 `disable_admin` 아래 | `enable_password_reset` (로그인 화면이 쓰므로 **인증 전** 구역) |
| 메시지 | `constants.py` | `PASSWORD_RESET_DISABLED`, `PASSWORD_RESET_INVALID_CODE` |
| 화면 | `src/lib/components/PasswordResetModal.svelte` (신규), `src/routes/auth/+page.svelte` | 비밀번호 칸 아래 링크(로그인 모드 + 기능 켜짐일 때만), 모달 2단계 |
| API 함수·번역 | `src/lib/apis/auths/index.ts`, ko-KR `translation.json` | `requestPasswordReset` / `confirmPasswordReset`, 번역 키 15개 |

동작과 그렇게 정한 이유
- **임시 비밀번호가 아니라 인증코드**: 임시 비밀번호는 요청 즉시 기존 비밀번호를 바꾸므로 남의 이메일만 넣어도 그 사람 로그인을 막을 수 있고, 메일에 비밀번호가 평문으로 남는다. 코드는 확인 전까지 계정을 건드리지 않는다.
- **계정 유무를 알려 주지 않는다**: 요청 응답은 항상 같고(`{status, expires_in, resend_after}`), 메일은 응답과 분리해 백그라운드로 보낸다. 확인 단계도 비밀번호 정책을 **계정을 찾기 전에** 입력값만으로 먼저 본다(계정을 찾은 뒤에 보면 "정책 오류 = 있는 계정"으로 드러난다). 이름이 들어간 비밀번호 같은 계정 정보 기반 규칙은 코드가 맞은 뒤에 한 번 더 본다.
- **코드**: 6자리, `WEBUI_SECRET_KEY`로 HMAC한 해시만 보관, 유효 10분, 5회 틀리면 폐기, 1회용. 실패 횟수는 비교보다 먼저 올린다(동시 요청으로 한도를 넘지 못하게).
- **한도**: 주소당 요청 15분 3회·확인 15분 10회, IP당 15분 100회, 같은 계정 재발송 간격 60초(간격 안의 요청은 응답만 같고 새 코드를 만들지 않는다). 한도는 없는 주소에도 똑같이 적용된다.
- **변경은 업스트림 경로 그대로**: `Auths.update_user_password_by_id` → `session_stamp`가 바뀌어 그 계정의 기존 토큰이 HTTP·웹소켓 모두 무효. 이어서 `token_jti`를 비우고 소켓을 끊고 `AUTH_PASSWORD_CHANGED` 이벤트를 낸다. 자동 로그인은 하지 않는다.
- **대상**: 로컬 비밀번호 계정만. OAuth 연동 계정(`user.oauth`가 있음)과 LDAP 계정(비밀번호 칸이 해시가 아님)은 제외한다 — 재설정하면 외부 인증을 우회하는 로컬 비밀번호가 생긴다. 관리자는 기본 포함, `PASSWORD_RESET_ALLOW_ADMIN=false`로 제외.
- **코드 보관은 Redis 또는 프로세스 메모리**(업스트림 `RateLimiter`와 같은 방식). **DB 테이블·마이그레이션이 없다.** 재기동하면 발급된 코드가 사라지고(다시 요청), 워커·복제본이 여럿이면 Redis가 필요하다.
- **설정은 환경변수 전용**(`HR_SYNC_*`와 같은 방식, DB `config`를 거치지 않음): 메일 서버 주소·계정을 저장소가 아니라 배포 compose에만 두기 위해서다. 그래서 compose 값을 고치고 재기동하면 바로 반영된다. 항목은 두 파일 상단 docstring 참조. `PASSWORD_RESET_ENABLED=true`여도 메일 발송 설정(`MAIL_API_URL`, 또는 `SMTP_HOST`와 발신 주소)이 없으면 꺼진 것으로 본다(경고 로그).
- **메일 API 방식(운영에서 쓰는 방식)**: `POST <MAIL_API_URL>`, UTF-8, 파라미터 `from`(보내는 사람 사원번호) · `to`(받는 사람 사원번호) · `subject` · `body`(HTML). 기본은 `application/x-www-form-urlencoded; charset=UTF-8`이고, 받는 쪽 구현에 맞춰 `MAIL_API_FORMAT`으로 `json` / `query`를 고를 수 있다. 문자셋을 헤더에 명시하지 않으면 받는 쪽이 한글을 다른 인코딩으로 풀 수 있다.
  - **사원번호는 인사 스냅샷에서 찾는다**: `utils/hr_sync.py`가 매일 만드는 `emp.json`을 계정 이메일(대소문자 무시)로 조회한다(`hr_sync._records_of` 재사용 → `useYn≠Y` 제외). 파일 수정 시각이 바뀔 때만 다시 읽는다. 그래서 **메일 API 방식은 인사 동기화가 켜져 있어야 하고**, 스냅샷에 없는 계정에는 메일이 가지 않는다(로그에 원인). 경로·필드 이름은 `MAIL_API_EMP_FILE` / `MAIL_API_EMP_EMAIL_FIELD` / `MAIL_API_EMP_NO_FIELD`로 바꿀 수 있다.
  - **보내는 사람**: `MAIL_API_FROM`이 있으면 그 사원번호, 없으면 받는 사람 본인(본인이 본인에게 보낸 메일).
  - **성공 판정**: HTTP 2xx. "200인데 본문에 실패"를 주는 API면 `MAIL_API_SUCCESS_TEXT`로 성공 표시 문자열을 정한다. 응답 앞부분은 `Mail API accepted … body=`로 로그에 남긴다 — 폐쇄망에서 처음 연동할 때 응답 형식을 로그만으로 확인할 수 있게 하려는 것이다. 응답·예외 문구가 요청 본문을 되돌려 줄 수 있어 `redact`로 받은 값(인증코드)은 가린다.
  - API 규격(응답 형식, 인증)은 문서 없이 구두로 받은 것이라 **형식 차이를 환경변수로 흡수**하게 만들었다. 실제 API로는 확인하지 못했다.
- **SMTP 방식**: 계정 이메일 주소로 직접 보낸다(스냅샷 불필요). 발신자는 `SMTP_FROM`, 또는 `SMTP_FROM_SELF=true`면 받는 사람 본인 주소(이때 `SMTP_FROM`이 있으면 봉투 발신자로만 쓴다). 사내 주소 사칭을 거르는 메일 서버에서는 본인 발신이 거절·격리될 수 있다.
- **로그**: `Password reset code issued / mail sent / mail failed / wrong code / completed` 등. 코드는 어디에도 남기지 않고 주소는 가려서 남긴다. 발송 실패는 원인(접속 거부, HTTP 오류, 사원번호 없음, 릴레이 거부, 인증 실패, 인증서 오류)을 한 줄로 남긴다 — 사용자 응답은 성공과 같으므로 **메일이 안 온다는 문의는 로그로만 확인된다.**
- 화면의 재발송 대기 표시는 브라우저 시계가 아니라 지나간 틱 수로 센다. 만료·한도 판정은 전부 서버가 한다.

알려진 한계
- 남의 주소로 요청을 반복하면 그 주소는 15분 동안 재설정 요청이 막힌다(로그인에는 영향 없음). 메일은 15분에 최대 3통.
- 메일 API 방식에서는 계정 이메일이 인사 정보의 이메일과 같아야 한다. 다르거나 스냅샷에 없으면 이 기능으로 복구할 수 없다(관리자가 사용자 관리에서 바꿔 준다).

---

# 3. 프런트엔드

### 3.1 이용 동의 모달, 변경 내역 자동 팝업 제거
- `src/lib/components/AgreementModal.svelte` + `static/agreement.md`: 최초 접속 시 고지문을 띄우고 "동의하기"를 눌러야 닫힌다. 동의 여부는 `localStorage.agreedToTerms`(브라우저 단위). 문구 수정은 `agreement.md`만 바꾸면 된다.
  - 0.13.5에서 화면을 업스트림 디자인(base 팔레트, 작은 본문 글자, 머리글·본문·바닥 3단)에 맞춰 다시 만들었다. 문구는 그대로다.
  - 고지문은 마크다운을 그대로 렌더링하고, 모양은 래퍼의 Tailwind 임의 변형(`[&>p:first-child]:…` 등)으로 입힌다. 규칙: **첫 문단 = 제목**, **번호 목록 = 항목(굵게)**, **하위 목록 = 세부 내용(흐리게, 불릿 없음)**, **마지막 문단 = 안내 상자**. `agreement.md`를 고칠 때 이 구조를 유지하면 모양이 그대로 따라온다.
  - 하위 목록은 번호 항목 아래 **3칸 들여쓰기**로 써야 번호 항목 안에 중첩된다(2칸이면 별도 목록으로 떨어진다). 강조 표시(`**…**`)가 어긋나면 `*`가 화면에 그대로 보이니 주의.
- `src/lib/components/common/Modal.svelte`: `export let dismissible = true`. 0.13.5에서는 닫기 경로(Escape·닫기 단축키·배경 클릭)가 `requestClose` 하나로 모였으므로 **그 함수에서 막는다.**
- `(app)/+layout.svelte`: `onMount`의 `showChangelog.set(...)` 트리거를 제거해 로그인 시 변경 내역 모달이 자동으로 뜨지 않게 한다. **`<ChangelogModal>` 컴포넌트는 그대로 둔다** — 그 안에 라이선스 표시가 붙은 릴리스 식별자가 있고, 설정 > 정보의 "새로운 기능 보기" 버튼이 이 컴포넌트를 쓴다. (0.10.2-fix1에서는 컴포넌트까지 주석 처리했었다.)

### 3.2 기능 토글 UI
| 토글 | 위치 | 방법 |
|---|---|---|
| 화면/카메라 캡처 | `chat/MessageInput/InputMenu.svelte` | `showImageCapture` 조건에 `($config?.features?.enable_image_capture ?? true)` |
| 웹페이지 첨부 | `chat/MessageInput/InputMenu.svelte` | `showAttachWebpage` 파생값을 만들어 버튼과 `showAddContext`에 사용 |
| 웹페이지 첨부(지식) | `workspace/Knowledge/KnowledgeBase/AddContentMenu.svelte`, `EntryRow.svelte` | "Add webpage" 버튼을 `{#if}`로 감쌈 (`EntryRow`는 0.13.5 신규 진입점) |
| 개인정보(성별·생년월일) | `chat/Settings/Account.svelte` | 두 `UserSettingField`를 `{#if}`로 감쌈 |

- 키가 없으면(미인증 등) `?? true`로 노출된다. 끄려면 `false`가 내려와야 한다.
- 업스트림에 **`ui.visibility`(`UI_VISIBILITY` env, 관리자 설정 > 인터페이스 > 표시)** 가 새로 생겨 `chat.capture`, `chat.attach_webpage`를 포함한 컨트롤을 숨길 수 있다. 다만 관리자에게는 항상 보이고, 지식 베이스의 "Add webpage"와 개인정보 입력은 대상이 아니라서 커스텀 토글을 유지했다. 차기 버전에서 범위가 넓어지면 캡처·웹 첨부 토글은 업스트림 기능으로 대체를 검토할 것.

### 3.3 오류 문구 일반화
- `chat/Messages/Error.svelte`: 원문 대신 `$i18n.t('An error occurred. Please contact the administrator.')`만 표시한다. 업스트림의 새 마크업(Markdown 렌더링)을 대체했다.
  - 코드에는 `console.error('Chat Error:', content)`가 있지만 **프로덕션 빌드에서는 남지 않는다.** `vite.config.ts`가 `console.log`/`console.debug`/`console.error` 호출을 제거하기 때문이다(0.10.2도 동일). 원문은 서버 로그와 브라우저 네트워크 응답에서 확인한다. `Clock skew:` 로그도 같은 이유로 개발 빌드에서만 보인다.
- `apis/files/index.ts::uploadFile`: 비-JSON 오류 응답 대응, 폴백 문구.
- `chat/MessageInput.svelte`: 업로드 실패 토스트를 `$i18n.t(...)`로.
- `chat/Settings/Account.svelte`: 프로필·세션 조회 실패 토스트를 고정 문구로.
- `i18n/locales/ko-KR/translation.json`: 키 2개 추가(`An error occurred. Please contact the administrator.`, `Something went wrong. Please contact administrator.`), `Something went wrong :/` 번역 수정.

---

# 4. 배포 / 운영

### 4.1 Dockerfile, compose
- `Dockerfile` 4지점: ① `ARG UID=1000` / `GID=1000` ② 프런트 스테이지 `ENV NODE_OPTIONS="--max-old-space-size=4096"` ③ `ENV HOME=/home/appusr` + `appgrp`/`appusr` 생성 + 권한 강화 블록의 `/root` → `$HOME` ④ 의존성 설치 직후 `pip3 install msoffcrypto-tool chardet nltk pyhwp` + nltk 데이터. `USE_CUDA`는 업스트림 기본(false) 그대로.
  - 0.13.5는 해시 고정 lock 파일로 설치한다. `msoffcrypto-tool`·`chardet`는 이미 lock에 있고, `nltk`·`pyhwp`만 추가 설치된다.
  - **빌드 메모리**: 0.13.x의 `npm run build`는 `node --max-old-space-size=12288`로 돈다. Docker VM 메모리가 8GB면 프런트 스테이지가 `cannot allocate memory`로 실패한다(단독으로 돌려도 실패). 빌드 전에 Docker 메모리를 14GB 이상으로 올릴 것.
- `docker-compose.yaml`: 우리 파일을 유지한다(단일 서비스, 커스텀 env 집약). 이미지 태그만 버전에 맞춘다.
- `package.json` version = 브랜치명. `.gitignore`에서 `CLAUDE.md` 제외 해제.
- CI 워크플로우는 업스트림과 동일(커스텀 없음). 이미지는 로컬에서 빌드한다.

### 4.2 운영 스크립트 (`scripts/*.sh`, PostgreSQL 직결)
- `cleanup_chats.sh`: N일 지난 chat 삭제(기본 dry-run). 0.13.5에서 **FK가 없는 연관 테이블 정리**(`automation_run.chat_id` NULL, `chat_view_state`, `resource_tag`)를 본 삭제 앞에 추가했다. `chat_message`/`shared_chat`/`chat_file`은 FK CASCADE로 지워진다. 댓글·알림은 앱 스케줄러만 정리한다.
- `chat_audit_report.sh`: `--detail`의 본문 조회를 `chat.chat->'messages'`에서 **`chat_message` 테이블**로 바꿨다. 0.13.x부터 메시지는 chat JSON에 없다.
- `daily_active_users.sh`: 변경 없음(chat의 `created_at`/`updated_at`만 사용).

---

# 5. 업스트림이 흡수했거나 바뀐 것 (중복 적용 금지)

| 항목 | 0.13.5 상태 |
|---|---|
| OAuth 로그인의 JTI 저장 (`utils/oauth.py`) | 불필요 — 공통 로그인 경로 사용 |
| `/auth`의 `$user !== undefined` 리다이렉트 버그 | 업스트림 수정됨 |
| 401 인터셉터, 15초 만료 점검, 만료 세션 정리 | 업스트림 보유 (`clearExpiredSession`) |
| 로그아웃 시 저장소·뷰 상태 정리 | 업스트림 `userSignOut()`이 수행 |
| 변경 내역 모달 표시 여부 | 사용자 설정(`showChangelog`)으로도 끌 수 있음 |
| 컨트롤 숨김 | `ui.visibility` 신설 (§3.2) |
| 계정 단위 토큰 무효화 | `auth.session_stamp` 신설 |
| 채팅 메시지 저장 위치 | `chat_message` 테이블로 일원화 (`5e7a2c9d4b13`) |
| Tika 4 지원 | `rag.tika_server_version` 분기 신설 |
| `SERVER_CONNECTION_ERROR` 등 식별자 | 라이선스 보호 주석 신설 — 변경 금지 |

---

# 6. 검증

차기 버전에서도 최소 아래 항목을 다시 확인한다. 0.13.5 이식 때의 결과는 아래 "검증 기록"에 있다.

1. 빌드 통과(프런트 전체 빌드 포함), 컨테이너 기동, `/health` 200.
2. **이전 버전 상태 DB의 업그레이드**: `alembic_version = f1a2b3c4d5e6`인 PostgreSQL DB를 새 이미지로 기동 → head가 merge 리비전 하나, 신규 테이블·컬럼 생성, 레거시 채팅의 메시지가 `chat_message`로 이전.
3. API: 재로그인 시 이전 토큰 401, refresh 후 이전 토큰 401·새 토큰 200, signout 후 401, 무효 토큰 signout이 현재 세션을 끊지 않음, 비밀번호 정책 거부, `/api/config` features.
4. **브라우저 시계 시프트(Playwright, `JWT_EXPIRES_IN=3m`)**: `Date`를 +180초/−180초 옮긴 브라우저로 로그인 → 세션 유지, 유휴 시 서버 시간 기준 만료 시점에 로그아웃, 수명 절반 경과 후 클릭 시 자동 갱신.
5. 수동: 이용 동의 모달, 토글된 메뉴 숨김, HWP 업로드, 관리자 설정 저장 후 재기동 유지.

### 검증 기록 (2026-11-27, 로컬 arm64 테스트 이미지)

| 항목 | 방법 | 결과 |
|---|---|---|
| 프런트 전체 빌드 | 호스트에서 `npm run build` | 통과 |
| 신규 DB 기동 | SQLite, 새 컨테이너 | head `b2d4f6a8c0e1` 도달, `/health` 200, uid 1000, 파싱 의존성 import 정상 |
| 구 버전 상태 DB 업그레이드 | PostgreSQL 18에 0.10.2-fix1 스키마(`f1a2b3c4d5e6`)를 만들고 사용자·JSON 형식 채팅·config 행을 넣은 뒤 새 이미지 기동 | 업스트림 28개 + merge 리비전 적용, 채팅 메시지가 `chat_message`로 이전, config 행 보존, 기존 계정 로그인 성공 |
| API 21항목 | curl | 전부 통과 |
| 브라우저 시계 ±180초 | Playwright, 토큰 수명 3분 | 로그인 유지, 배지는 서버 시간 기준, 유휴 시 180.9초·181.4초에 로그아웃, 활동 시 자동 연장 |
| 오류 원문 은닉과 로그 | 내부 정보를 담은 오류를 내는 가짜 모델 서버, 8개 유형 | 화면·응답에 원문 없음, 서버 로그에 원문 기록. 예외: 스트림 도중 오류는 원문이 DB·브라우저로 전달되고 화면만 숨김, TTS 오류 본문은 로그에 없음 |
| 업로드 확장자, `DISABLE_ADMIN`, 대화 자동 삭제, 운영 스크립트 3종 | 각각 실행 (자동 삭제·스크립트는 PostgreSQL) | 통과 |
| 네트워크 차단 기동 | `--network none` 컨테이너 | 16초 만에 기동, 가입·로그인, 파일 업로드와 임베딩(기본 모델) 정상 |
| `mcp-server` 연동 Filter (v2.13.1 / v1.5.1) | 가짜 n8n·모델·인사 API로 실제 채팅, 0.10.2-fix1.1 이미지와 비교 | 핵심 흐름 동일. 차이 3건: 첨부 시 n8n 질문에 `<attached_files>` 블록, 저장본에 AI 고지 중복, 임시 채팅 ID 접두(`temporary:`) 미인식 |

**검토 후 수정분 재검증 (2026-11-30, 같은 방식의 arm64 테스트 이미지)**

| 항목 | 방법 | 결과 |
|---|---|---|
| 웹소켓의 단일 세션 | 컨테이너 안에서 소켓 클라이언트 | 재로그인·로그아웃 뒤 이전 토큰 `user-join` 거절, 붙어 있던 소켓은 21초 뒤 끊김, 연장 후 새 토큰으로 `user-join`을 다시 보낸 소켓은 70초 이상 유지 |
| 네이티브 세션 차단 | `/auths/sessions/*` 6개 경로, 유효한 jti에 `sid`만 넣어 다시 서명한 토큰 | 전부 403, 위조 토큰은 HTTP 401·웹소켓 거절 |
| 탭 간 계정 섞임 | 한 브라우저에 서로 다른 계정 탭 두 개, 한쪽에서 연장 | 다른 탭은 자기 계정 그대로 |
| 연장 뒤 소켓 | 브라우저, 토큰 수명 3분, 연장 후 처음 토큰 만료 시점을 지나는 55초 스트리밍 | 소켓 끊김 없음(수정 전에는 1회 끊김), 응답 완주 |
| 브라우저 시계 ±180초 | 위와 같음 | 동일하게 통과 |
| API 21항목, 연동 Filter(도구 호출·확인 창) | 위와 같음 | 통과, 결과 동일 |
| Anthropic 호환 경로·SSE 오류 은닉 | 오류를 내는 가짜 서버에 `/api/v1/messages`, `/api/v1/messages/count_tokens`, 임베딩·responses(SSE 400) | 응답은 고정 문구, 원문은 서버 로그에 기록 |

**비밀번호 재설정 검증 (2026-11-30, arm64 테스트 이미지 + 가짜 SMTP 서버)**

| 항목 | 방법 | 결과 |
|---|---|---|
| API 38항목 | 기능 켠 컨테이너, 코드 수명 3초·관리자 제외 컨테이너, 기본값 컨테이너 | 전부 통과 — 계정 유무와 무관한 응답(요청·확인 모두), 틀린 코드·만료·5회 초과·재사용 거절, 정책 위반 시 같은 코드로 재시도, 재발송 간격, 주소당 요청 한도(없는 주소 포함), 변경 후 기존 토큰 HTTP 401·웹소켓 거절, LDAP 형태·OAuth 연동 계정 제외, 관리자 포함/제외, 기본값에서는 403 |
| 메일 서버 방식 | 평문 / STARTTLS / SSL / 계정 인증 서버 각각 | 발송 성공(한글 제목·본문·표시 이름 정상). 사설 인증서는 검증 켬 = 실패, CA 파일 지정·검증 끔 = 성공 |
| 발송 실패 | 릴레이 거부(550), 인증 실패, 평문 거부, 닫힌 포트, 응답 없는 주소 | 사용자 응답은 성공과 같고, 원인이 `Password reset mail failed … cause=…` 한 줄로 기록 |
| 코드 노출 | 발급된 코드 전부를 서버 로그에서 검색 | 0건 |
| 화면 15항목 | 운영 빌드, Playwright (밝은·어두운·좁은 화면) | 통과 — 링크 → 코드 수신 → 불일치·틀린 코드·정책 안내 → 재발송 → 변경 → 새 비밀번호 로그인. 기능이 꺼져 있으면 링크 없음 |
| 회귀 | API 21항목, 브라우저 시계 ±180초 | 이전과 같은 결과 |
| 메일 API 방식 29항목 (2026-12-03) | 가짜 메일 API 서버 + 직원 스냅샷을 넣은 컨테이너 | 통과 — `from`·`to`가 본인 사원번호, 파라미터 4개, form·json·query 모두 한글 정상, HTML 본문, 받은 코드로 변경 성공, 스냅샷에 없는 계정·사용 중지 직원은 호출 없음(로그에 원인), 고정 발신 사원번호, 추가 헤더, HTTP 500·"200+실패"·접속 거부 처리, 응답에 되돌아온 코드 가림, 발송 방식 선택 |
| SMTP 방식 재확인 (2026-12-03) | 위 API 38항목을 고친 발송부로 다시 | 통과 |

실제 사내 메일 API·메일 서버로의 발송은 확인하지 못했다(운영 적용 가이드 7장의 시험 명령으로 확인).

확인하지 못한 것: 실제 데이터 규모의 마이그레이션 시간, 벡터 DB의 기존 컬렉션 검색, Tika/HWP 업로드, LDAP·OAuth 로그인, 인사 동기화의 실제 API 연동, 다중 탭 토큰 동기화의 수동 조작.

**업스트림 동작 변화 (커스텀과 무관, 운영에 영향)**: 0.13.5는 기본 설정에서 첨부 문서 본문을 모델 입력에 넣지 않고(`<attached_files>` 참조 + 파일 조회 도구), 내장 도구를 43개(0.10.2는 34개) 넘긴다. 모델 매개변수 `function_calling`을 `legacy`로 두면 본문이 다시 들어가고 내장 도구는 넘기지 않는다. 또 첨부 참조 블록은 **inlet Filter보다 먼저** 사용자 메시지에 붙는다(0.10.2는 Filter 뒤).
