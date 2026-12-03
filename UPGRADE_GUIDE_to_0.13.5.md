# Open WebUI 0.13.5-fix1.1 폐쇄망 운영 적용 가이드

폐쇄망 운영 서버를 `0.10.2-fix1.x`에서 `0.13.5-fix1.1`로 올리는 절차다. 이미지 빌드와 반입 준비는 다루지 않는다 — 이미지 파일이 서버에 들어와 있는 상태에서 시작한다.

> **이미 `0.13.5-fix1`을 올린 서버라면** 아래 1~6장은 필요 없다. DB 변경이 없으므로 ① 2장대로 새 이미지를 로드하고 ② compose의 `image:`를 `ax/open-webui:0.13.5-fix1.1`로 바꿔 `docker compose up -d <서비스명>` 하면 끝이다. 되돌릴 때는 태그를 `0.13.5-fix1`로 돌려 다시 올린다. fix1.1에서 달라진 것은 비밀번호 재설정 메일을 사내 메일 API로 보내는 것뿐이다 → 7장.

**전제**
- 현재 `0.10.2-fix1` ~ `0.10.2-fix1.2` 또는 `0.10.2-fix2`로 운영 중이다(DB 구조가 모두 같다).
- 구성: PostgreSQL(메인 DB) + 벡터 DB + 데이터 볼륨(`/app/backend/data`).
- 컨테이너는 기동할 때 DB 마이그레이션을 스스로 실행한다. 수동 명령은 없다.
- 전환 중 서버에서 인터넷 접속이 필요한 단계는 없다. 네트워크를 끊은 컨테이너에서 기동·로그인·파일 업로드·임베딩까지 확인했다(기본 임베딩 모델 기준).

> **되돌릴 수 없는 전환이다.** 새 버전은 채팅 메시지를 다른 테이블(`chat_message`)로 옮긴다. 전환에 성공한 DB에 구 이미지를 다시 물리면 대화 본문이 비어 보인다. 내려가는 방법은 **백업 복원**뿐이다.

## 반입물
- 이미지 파일: `ax-open-webui-0.13.5-fix1.1-linux-amd64` (확장자 없음. 내용은 gzip으로 압축한 `docker save` 결과)
  - 크기 약 1.6GB, 플랫폼 `linux/amd64`, 이미지 이름 `ax/open-webui:0.13.5-fix1.1`
  - 빌드 기준 커밋 `b8f6b237c` — 로드 후 `docker run --rm --entrypoint sh ax/open-webui:0.13.5-fix1.1 -c 'echo $WEBUI_BUILD_HASH'`로 확인할 수 있다
  - 반입 후 손상 여부 확인: `sha256sum ax-open-webui-0.13.5-fix1.1-linux-amd64`
    → `9d32cb2d1f9120ab5c7e23b80c4232b5d79e1c3388514f39e0282508a2e0aa71`
- 운영 스크립트 3종: `scripts/cleanup_chats.sh`, `chat_audit_report.sh`, `daily_active_users.sh`
- 이 문서

---

## 1. 사전 조사 (전환 전, 읽기 전용)

운영 DB에서 실행하고 결과를 적어 둔다.

- [ ] **① 마이그레이션 상태**
  ```sql
  SELECT version_num FROM alembic_version;
  ```
  | 결과 | 판정 |
  |---|---|
  | `f1a2b3c4d5e6` 1행 | 정상. 진행 |
  | `42e2978c7933` 1행 | 진행 가능 |
  | 2행 이상 / 그 외 값 | **중단.** 상태를 분석한 뒤 진행 |

- [ ] **② 이메일 중복 — 있으면 전환이 멈춘다**
  ```sql
  SELECT lower(email) AS email, count(*) FROM "user"
  WHERE email IS NOT NULL GROUP BY lower(email) HAVING count(*) > 1;
  ```
  새 버전은 대소문자를 무시한 이메일 유일성을 강제한다. 결과가 한 줄이라도 나오면 계정을 합치거나 지운 뒤 진행한다.

- [ ] **③ 설정 스냅샷** (전환 후 그대로인지 대조)
  ```sql
  SELECT key, value FROM config
  WHERE key IN ('auth.jwt_expiry', 'chat.delete.enable', 'chat.delete.days',
                'ui.enable_image_capture', 'ui.enable_webpage_attachment', 'ui.enable_user_personal_info')
  ORDER BY key;
  ```

- [ ] **④ 건수와 크기** (전환 후 대조, 소요 시간 가늠)
  ```sql
  SELECT 'user' t, count(*) FROM "user"
  UNION ALL SELECT 'auth', count(*) FROM auth
  UNION ALL SELECT 'chat', count(*) FROM chat
  UNION ALL SELECT 'chat_message', count(*) FROM chat_message
  UNION ALL SELECT 'file', count(*) FROM file
  UNION ALL SELECT 'knowledge', count(*) FROM knowledge;
  SELECT pg_size_pretty(pg_database_size(current_database()));
  ```

- [ ] **⑤ compose 환경변수 점검**
  - 없어진 변수가 남아 있으면 지운다(남아 있어도 무시된다): `ENABLE_DIRECT_CONNECTIONS`, `USER_PERMISSIONS_FEATURES_DIRECT_TOOL_SERVERS`, `ENABLE_EVALUATION_ARENA_MODELS`, `EVALUATION_ARENA_MODELS`, `FONTS_DIR`
  - 새 기능 중 끌 것을 정해 **첫 기동 전에** 넣는다 → 7장
  - 비밀번호 재설정(메일 인증코드)을 쓸 거면 메일 API 주소를 준비하고 인사 동기화가 켜져 있는지 확인한다 → 7장. 넣지 않으면 꺼진 채로 올라가고, 나중에 켜도 된다.
  - `PASSWORD_BLACKLIST`는 운영 compose의 현재 값을 그대로 둔다. 저장소의 compose에는 기관명 같은 금지어가 들어 있지 않으므로, 저장소 파일로 덮어쓰면 그 단어가 빠진다.

## 2. 이미지 로드

운영 중에 미리 해 둘 수 있다(구 컨테이너에 영향 없음).

```bash
docker load -i ax-open-webui-0.13.5-fix1.1-linux-amd64     # 확장자가 없어도 docker 가 압축 형식을 알아서 인식한다
docker images | grep ax/open-webui
```
파일을 나눠서 반입했다면 먼저 합친다: `cat <분할 파일들> | docker load`
- [ ] `ax/open-webui:0.13.5-fix1.1`이 목록에 보인다.
- [ ] 비루트 계정과 문서 파싱 모듈 확인
  ```bash
  docker run --rm --entrypoint sh ax/open-webui:0.13.5-fix1.1 -c 'id; python3 -c "import hwp5, nltk, msoffcrypto, chardet; print(\"deps ok\")"'
  # uid=1000(appusr) gid=1000(appgrp) ... / deps ok
  ```

## 3. 리허설 (권장)

운영 DB를 복제해 미리 돌려 보면 소요 시간과 실패 여부를 전환 전에 알 수 있다.

1. 운영 DB를 덤프해 별도 DB로 복원한다.
   ```bash
   pg_dump -Fc -f owui-rehearsal.dump <운영 DB명>
   createdb <복제 DB명> && pg_restore -d <복제 DB명> owui-rehearsal.dump
   ```
2. 운영과 같은 환경변수로 새 이미지를 **다른 컨테이너 이름·포트**로 띄우되 `DATABASE_URL`만 복제 DB로 바꾼다. 데이터 볼륨과 벡터 DB는 운영 것을 쓰지 말고 복사본을 쓰거나 생략한다.
3. 소요 시간을 잰다. 마이그레이션 로그 줄에는 시각이 없으므로 `-t`로 Docker가 붙이는 시각을 본다(첫 줄과 마지막 줄의 차이).
   ```bash
   docker logs -t <리허설 컨테이너> 2>&1 | grep -E "Running upgrade|Migration progress" | sed -n '1p;$p'
   ```
4. 5장의 확인 항목을 리허설 환경에서 먼저 수행한다.

- [ ] 로그가 `-> b2d4f6a8c0e1`까지 도달했다.
- [ ] 소요 시간: ______ 분
- [ ] 개발 단계에서 확인하지 못한 항목을 봤다: 벡터 DB의 기존 컬렉션 검색, HWP 업로드(Tika), 사용 중인 로그인 방식(LDAP·OAuth), 인사 동기화의 실제 API 연동.

## 4. 전환

- [ ] **① 사용자 공지** — 작업 시간, 작업 후 새로고침·재로그인 필요.
- [ ] **② 구 컨테이너 정지**
  ```bash
  docker compose stop <서비스명>
  ```
- [ ] **③ 백업 3종** (정지한 뒤에 받아야 마지막 대화까지 들어간다)
  ```bash
  pg_dump -Fc -f owui-$(date +%Y%m%d-%H%M).dump <운영 DB명>
  ```
  - 데이터 볼륨(`/app/backend/data`) 복사 또는 스냅샷
  - 벡터 DB 스냅샷
  - 현재 compose 파일과 이미지 태그(롤백용)
- [ ] **④ compose 수정** — `image:`를 `ax/open-webui:0.13.5-fix1.1`로 바꾼다. `WEBUI_SECRET_KEY`, `DATABASE_URL`, 벡터 DB 관련 값, 데이터 볼륨은 **그대로 둔다**(임베딩 모델 캐시도 이 볼륨 안에 있다).
- [ ] **⑤ 기동하고 로그를 따라간다**
  ```bash
  docker compose up -d <서비스명>
  docker logs -f <컨테이너> 2>&1 | grep -E "Running upgrade|Migration progress|Traceback|ERROR"
  ```
  정상 흐름:
  - `Running upgrade 42e2978c7933 -> 856c5b02fb54`부터 순서대로 진행
  - `Migration progress: moved the messages of N chats into chat_message` (채팅 100건마다)
  - 마지막 줄 `Running upgrade 5e7a2c9d4b13, f1a2b3c4d5e6 -> b2d4f6a8c0e1`
- [ ] **⑥ 상태 확인**
  ```bash
  curl -s http://localhost:<포트>/health      # {"status":true}
  ```

## 5. 확인

**DB**
```sql
SELECT version_num FROM alembic_version;                 -- b2d4f6a8c0e1 1행
SELECT to_regclass('public.auth_session') IS NOT NULL;   -- t
SELECT count(*) FROM information_schema.columns
WHERE table_name = 'auth' AND column_name IN ('token_jti', 'session_stamp', 'mfa');   -- 3
```
- [ ] 위 세 결과가 맞다.
- [ ] 1장 ④의 건수와 대조했다. `user`/`auth`/`chat`/`file`/`knowledge`는 같고 `chat_message`는 늘어난다.
- [ ] 1장 ③의 설정값이 그대로다.

**기능**
- [ ] 로그인 / 로그아웃
- [ ] **기존 대화를 열었을 때 본문이 보인다**
- [ ] 새 대화에 응답이 온다
- [ ] 파일 업로드(HWP 포함)와 지식 베이스 검색
- [ ] 이용 동의 모달, 세션 남은시간 배지와 연장 버튼
- [ ] 다른 브라우저에서 같은 계정으로 로그인하면 먼저 로그인한 쪽이 로그아웃된다
- [ ] 연장 버튼을 누른 뒤에도 응답이 끊기지 않고 끝까지 나온다(연장 직후 긴 질문 하나)
- [ ] 꺼 둔 기능(웹페이지 첨부, 개인정보 입력 등)이 화면에 보이지 않는다
- [ ] 관리자 설정을 하나 바꾸고 재기동해도 값이 유지된다
- [ ] 업무 연동 Filter: 질문 → 출처 칩·AI 고지 표시, 미등록 계정 차단 (7장 참고)
- [ ] (비밀번호 재설정을 켰다면) 로그인 화면의 "비밀번호를 잊으셨나요?" → 내 주소로 코드 수신 → 변경 → 새 비밀번호로 로그인

**마무리**
- [ ] 서버의 `scripts/*.sh`를 반입한 새 버전으로 교체했다(cron 포함). **구 버전 스크립트를 새 DB에 쓰면 안 된다.**
- [ ] 며칠간 로그의 `ERROR` 추이를 본다 → 8장
- [ ] 문제가 없으면 구 이미지와 리허설 환경을 정리한다. 백업은 보존 기간을 정해 남긴다.

## 6. 롤백

실패 원인은 로그의 첫 `Traceback` 바로 위 `Running upgrade A -> B` 줄로 어느 단계인지 확인한다.

| 상황 | 조치 |
|---|---|
| 컨테이너가 DB에 붙기 전에 죽음 | compose를 구 태그로 되돌려 재기동 |
| **메시지 이전(`5e7a2c9d4b13`) 전에** 실패 (예: 이메일 중복) | 그때까지의 변경은 전부 취소된다. 원인을 고쳐 다시 기동하거나, 구 이미지로 그대로 재기동 |
| **메시지 이전 도중** 실패 | 앞 단계는 이미 반영됐고 채팅도 100건 단위로 반영된다 = **부분 적용 상태.** 구 이미지로 재기동하지 말 것. 원인을 해결하고 새 이미지를 다시 기동하면 남은 채팅부터 이어서 처리한다. 해결이 어려우면 백업 복원 |
| 전환 성공 후 문제 발견 | 컨테이너 정지 → 백업 3종 복원 → 구 이미지 기동. 전환 이후 쌓인 대화는 사라진다 |

## 7. 설정과 달라지는 동작

**설정은 DB가 환경변수보다 우선한다.** 관리자 설정 항목은 DB `config` 테이블에 행이 없을 때만 환경변수 값이 들어간다.
- 기존 항목(1장 ③)은 환경변수를 바꿔도 **바뀌지 않는다.** DB를 직접 고친다.
  ```sql
  UPDATE config SET value = 'false'::json, updated_at = EXTRACT(EPOCH FROM NOW())::bigint
  WHERE key = 'ui.enable_webpage_attachment';
  ```
- 새 버전에서 생긴 항목은 **첫 기동 때의 환경변수 값으로 굳는다.** 끄고 싶은 기능은 첫 기동 전에 compose에 넣는다. 놓쳤다면 관리자 화면이나 위와 같은 UPDATE로 바꾼다.

**새로 생긴 기능과 기본값**
| 환경변수 | 기본값 | 기능 |
|---|---|---|
| `ENABLE_NOTIFICATIONS` | **켜짐** | 알림함 |
| `ENABLE_AUTOMATION_WEBHOOKS` | **켜짐** | 자동화 웹훅 트리거 |
| `ENABLE_OAUTH` | **켜짐** | OAuth 로그인 스위치(제공자를 설정하지 않았으면 영향 없음) |
| `ENABLE_MFA` | 꺼짐 | 2단계 인증 |
| `ENABLE_COMMENTS`, `ENABLE_APPS`, `ENABLE_SUBAGENTS` | 꺼짐 | 댓글, 앱, 하위 에이전트 |
| `ENABLE_TOOL_PERMISSIONS`, `ENABLE_TOOL_SEARCH` | 꺼짐 | 도구 승인, 도구 검색 |

기존 커스텀 환경변수(`JWT_EXPIRES_IN`, `DISABLE_ADMIN`, `CHAT_DELETE_*`, `ENABLE_PASSWORD_VALIDATION`, `PASSWORD_BLACKLIST`, `ENABLE_IMAGE_CAPTURE`, `ENABLE_WEBPAGE_ATTACHMENT`, `ENABLE_USER_PERSONAL_INFO`, `HR_SYNC_*`)는 이름과 의미가 그대로다.

**비밀번호 재설정 (새 기능, 기본 꺼짐)**

로그인 화면에서 메일로 6자리 인증코드를 받아 비밀번호를 다시 정하는 기능이다. 메일은 **사내 메일 API**로 보낸다(SMTP 서버가 있으면 SMTP도 쓸 수 있다). 켜려면 compose에 아래를 넣고 재기동한다. 이 값들은 DB에 저장되지 않으므로 compose를 고치고 재기동하면 바로 바뀐다.

```yaml
- 'PASSWORD_RESET_ENABLED=true'
- 'MAIL_API_URL=<메일 API 주소>'
# - 'MAIL_API_FORMAT=form'        # 파라미터를 싣는 방식: form(기본) | json | query
# - 'MAIL_API_FROM=<사원번호>'      # 보내는 사람. 비우면 받는 사람 본인 = 본인이 본인에게 보낸 메일
# - 'MAIL_API_SUCCESS_TEXT=<문자열>' # 응답 본문에 이 문자열이 있어야 성공으로 본다 (비우면 HTTP 2xx 면 성공)
```

- **인사 동기화가 켜져 있어야 한다.** 메일 API는 받는 사람을 사원번호로 지정하므로, 계정 이메일로 직원 스냅샷(`emp.json`)에서 사원번호를 찾는다. 스냅샷은 인사 동기화(`HR_SYNC_*`)가 매일 만든다. 파일이 다른 곳에 있으면 `MAIL_API_EMP_FILE`로 경로를 준다.
  ```bash
  docker exec <컨테이너> sh -c 'ls -l ${HR_SYNC_DIR:-/app/backend/data/hr}/emp.json'
  ```
- 켜기 전에 컨테이너 안에서 한 통 보내 본다. 아무 출력 없이 끝나면 성공이고, 실패하면 원인이 예외로 찍힌다. **메일함에 실제로 들어왔는지, 한글이 깨지지 않았는지**까지 본다.
  ```bash
  docker exec <컨테이너> python3 -c "import asyncio; from open_webui.utils import mailer; asyncio.run(mailer.send_mail('<내 계정 이메일>', '발송 시험', '본문 한글'))"
  docker logs --since 1m <컨테이너> 2>&1 | grep "Mail API"     # 메일 API 가 돌려준 응답 앞부분이 찍힌다
  ```
  - 출력 없이 끝났는데 메일이 안 오면: 로그의 `Mail API accepted … body=…`에 찍힌 응답을 본다. 응답이 "200인데 본문에 실패"를 담는 형식이면 성공 때만 나오는 문자열을 `MAIL_API_SUCCESS_TEXT`에 넣어 실패를 잡아내게 한다.
  - `HTTP 4xx/5xx`나 파라미터 오류가 나오면 `MAIL_API_FORMAT`을 `json` 또는 `query`로 바꿔 본다(파라미터 이름은 `from` / `to` / `subject` / `body` 고정, 인코딩은 UTF-8).
  - `사원번호를 찾지 못했다`가 나오면 그 계정의 이메일이 인사 정보의 이메일과 다르거나 스냅샷에 아직 없는 것이다.
- `MAIL_API_URL`이 없으면 `PASSWORD_RESET_ENABLED=true`여도 꺼진다(로그인 화면에 링크가 안 보인다).
- 대상은 이메일·비밀번호로 로그인하는 계정 중 **직원 스냅샷에 이메일이 있는 사람**이다. LDAP·OAuth 계정은 제외된다. 관리자 계정도 포함되며 `PASSWORD_RESET_ALLOW_ADMIN=false`로 뺄 수 있다.
- 코드는 10분간 유효하고 5회 틀리면 폐기된다. 같은 주소는 15분에 3번까지 요청할 수 있다. 비밀번호가 바뀌면 그 계정의 기존 로그인은 모두 끊긴다.
- 화면은 계정이 있든 없든, 메일이 나갔든 실패했든 **같은 안내**를 보여 준다. "메일이 안 온다"는 문의는 로그로 확인한다 → 8장.
- 컨테이너를 재기동하면 발급돼 있던 코드는 사라진다(사용자가 다시 요청하면 된다).
- SMTP 서버를 쓸 수 있는 환경이면 `MAIL_API_URL` 대신 `SMTP_HOST` / `SMTP_PORT` / `SMTP_SECURITY` / `SMTP_FROM`(또는 `SMTP_FROM_SELF=true`)을 넣는다. 이때는 계정 이메일 주소로 바로 보내므로 직원 스냅샷이 필요 없다. 둘 다 넣으면 메일 API를 쓴다. 항목은 `backend/open_webui/utils/mailer.py` 상단 참조.

**전환 후 달라지는 동작**
- **화면**: 색상·레이아웃·설정 화면이 전면 개편됐다. 세션 배지, 만료 모달, 이용 동의 모달은 그대로 있다.
- **첨부 문서**: 기본 설정에서는 첨부 본문이 모델 입력에 자동으로 들어가지 않는다. 모델이 파일 조회 도구를 직접 호출해 읽는 방식으로 바뀌었고, 모델에 넘기는 내장 도구도 34개에서 43개로 늘었다. 모델 설정의 고급 매개변수 `function_calling`을 `legacy`로 두면 이전처럼 본문이 들어가고 내장 도구는 넘기지 않는다.
- **업무 연동 Filter**(`mcp-server` 저장소, v2.13.1 기준): 핵심 흐름은 그대로 동작한다. 다만 ① 첨부가 있으면 n8n으로 가는 질문 앞에 `<attached_files>` 블록이 붙고 ② DB에 저장되는 답변에 AI 고지가 두 번 들어가며(화면은 한 번) ③ 임시 채팅을 Filter가 구분하지 못한다. ①은 위 `legacy` 설정으로 사라진다.
- **데스크톱 앱 로그인**: 막혀 있다(의도된 차단). 사용자당 세션 1개 정책을 우회하는 별도 로그인 채널이라 발급 주소(`/api/v1/auths/sessions`)가 403을 돌려준다.
- **다른 곳에서 다시 로그인하면** 이전 브라우저는 화면 요청뿐 아니라 실시간 연결(웹소켓)도 30초 안에 끊긴다.
- **`ENABLE_MFA`를 켤 경우**: 로그인·로그아웃·세션 연장 요청에 IP당 15분 100회 제한이 걸린다. 사용자들이 프록시 한 대 뒤에 있어 서버에 같은 IP로 보이면 함께 막히므로, 프록시의 클라이언트 IP 전달 설정을 먼저 확인한다.

## 8. 로그 보는 법

화면에는 오류 원문 대신 고정 문구만 보인다. 원인은 서버 로그에서 찾는다.

| 찾을 것 | 검색어 |
|---|---|
| 모델 서버가 돌려준 오류 원문 | `Upstream`, `OpenAI Error`, `Ollama Error`, `Anthropic Messages Error`, `Anthropic count_tokens Error`, `Provider returned HTTP` |
| 응답 도중 발생한 오류 | `Provider returned error` |
| 모델 서버 연결 실패 | `Server disconnected`, `Client error`, 스택 트레이스 |
| 문서 추출 실패 | `Error calling Tika`, `Failed to connect to Tika` |
| 대화 자동 삭제 | `Deleted N old chats`, `Failed to delete chats` |
| 인사 동기화 | `HR sync` |
| 비밀번호 재설정 | `Password reset` (`mail failed … cause=` = 발송 실패와 원인, `unknown or ineligible` = 없는 주소·대상 아님, `wrong code`, `completed`), `Mail API` (메일 API 응답, 직원 스냅샷 읽기) |

```bash
docker logs --since 1h <컨테이너> 2>&1 | grep -E "Upstream|OpenAI Error|Ollama Error|Anthropic .* Error|Provider returned"
```
- `Error processing chat payload: An error occurred. Please contact the administrator.` 줄은 **원문이 아니다.** 사용자에게 나간 고정 문구가 다시 찍힌 것이므로 같은 시각의 바로 위 줄들을 본다.
- DB의 대화 기록에도 고정 문구가 저장된다. 원인 추적은 대화 시각으로 서버 로그를 맞춰 본다.
- 음성 합성(TTS) 오류는 상태 코드와 주소만 남고 모델 서버의 오류 본문은 로그에 남지 않는다.
