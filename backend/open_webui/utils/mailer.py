"""
메일 발송 — 사내 메일 API 또는 SMTP.

폐쇄망에서 안내 메일을 보내는 얇은 발송부다. 표준 라이브러리와 이미 쓰고 있는 requests 만
쓴다(새 의존성 없음). 지금은 비밀번호 재설정 인증코드(routers/password_reset.py)만 이걸 쓴다.
호출하는 쪽은 send_mail(받는 사람 이메일, 제목, 본문) 만 부르고, 어떤 방식으로 나가는지는
여기서 정한다.

    MAIL_API_URL 이 있으면  → 메일 API (받는 사람을 사원번호로 지정하는 HTTP 호출)
    없고 SMTP_HOST 가 있으면 → SMTP
    둘 다 없으면            → 발송 불가 = 이 발송부를 쓰는 기능도 꺼진다

설정은 전부 환경변수다 — 관리자 UI·DB config 를 거치지 않는다. 메일 서버·API 주소 같은 사내
정보를 저장소가 아니라 배포 compose 에만 두기 위한 선택이며(HR_SYNC_* 와 같은 방식), 값을
바꾸면 재기동이 필요하다.

메일 API 방식
    POST <MAIL_API_URL>, UTF-8, 파라미터 4개: from(보내는 사람 사원번호) · to(받는 사람
    사원번호) · subject(제목) · body(HTML 본문).
    사원번호는 인사 스냅샷(utils/hr_sync.py 가 매일 만드는 emp.json)에서 계정 이메일로 찾는다.
    스냅샷에 없는 계정에는 보낼 수 없다(예외 → 호출한 쪽이 로그에 남긴다).
    보내는 사람은 MAIL_API_FROM 이 있으면 그 사원번호, 없으면 받는 사람 본인(본인이 본인에게
    보낸 메일)이다.

Environment (메일 API):
    MAIL_API_URL            – 메일 API 주소 (있으면 이 방식을 쓴다)
    MAIL_API_FORMAT         – 파라미터를 싣는 방식: form(기본, application/x-www-form-urlencoded)
                              | json | query(주소 뒤 쿼리 문자열)
    MAIL_API_FROM           – 보내는 사람 사원번호 (비우면 받는 사람 본인)
    MAIL_API_SUCCESS_TEXT   – 응답 본문에 이 문자열이 있어야 성공으로 본다 (비우면 HTTP 2xx 면 성공).
                              "200 인데 본문에 실패가 적혀 오는" API 용
    MAIL_API_HEADER_NAME    – 추가 요청 헤더 이름 (비우면 미전송)
    MAIL_API_HEADER_VALUE   – 위 헤더 값
    MAIL_API_TIMEOUT        – 호출 타임아웃 초 (기본 10)
    MAIL_API_EMP_FILE       – 사원번호를 찾을 직원 스냅샷 파일 (기본 <HR_SYNC_DIR>/emp.json)
    MAIL_API_EMP_EMAIL_FIELD – 스냅샷 레코드의 이메일 필드 이름 (기본 email)
    MAIL_API_EMP_NO_FIELD    – 스냅샷 레코드의 사원번호 필드 이름 (기본 empNo)
    TLS 인증서 검증은 전역 REQUESTS_VERIFY 를 따른다(HR 동기화와 같다).

Environment (SMTP):
    SMTP_HOST          – 메일 서버 주소
    SMTP_PORT          – 포트 (비우면 SMTP_SECURITY 에 따라 none=25 / starttls=587 / ssl=465)
    SMTP_SECURITY      – none | starttls | ssl (기본 none)
    SMTP_TLS_VERIFY    – TLS 인증서 검증 (기본 true). 사설 인증서면 SMTP_TLS_CA_FILE 을 주거나 false
    SMTP_TLS_CA_FILE   – 메일 서버 인증서를 검증할 CA 파일 경로 (선택)
    SMTP_USERNAME      – 인증 계정 (비우면 인증 없이 보낸다 = IP 허용 방식 릴레이)
    SMTP_PASSWORD      – 인증 비밀번호
    SMTP_FROM          – 발신 주소 (SMTP_FROM_SELF 를 켜지 않으면 필수)
    SMTP_FROM_SELF     – true 면 보내는 사람 칸에 받는 사람 주소를 넣는다 = 본인이 본인에게 보낸 메일로 보인다
                         (기본 false). 시스템 발송용 주소를 따로 두지 않을 때 쓴다. 이때 SMTP_FROM 은 없어도
                         되고, 있으면 반송 주소(봉투 발신자)로만 쓴다 — 봉투 발신자를 허용 목록으로 검사하는
                         서버용. 사내 주소를 사칭한 메일을 걸러내는 서버는 이 방식을 거절하거나 격리할 수 있다.
    SMTP_FROM_NAME     – 발신자 표시 이름 (선택)
    SMTP_HELO_NAME     – EHLO 에 쓸 호스트 이름 (선택. 비우면 컨테이너 호스트 이름)
    SMTP_TIMEOUT       – 접속·응답 타임아웃 초 (기본 10)
"""

import asyncio
import html as html_lib
import json
import logging
import os
import smtplib
import ssl
import threading
from collections.abc import Sequence
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

import requests

from open_webui.env import REQUESTS_VERIFY

log = logging.getLogger(__name__)


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, '') or default)
    except ValueError:
        log.warning('%s 값이 숫자가 아니라 기본값 %s 을(를) 쓴다', name, default)
        return default


class MailError(Exception):
    """발송하지 못한 이유를 한 줄로 담는다(로그에 그대로 찍힌다)."""


####################
# 메일 API
####################

MAIL_API_URL = os.getenv('MAIL_API_URL', '').strip()
MAIL_API_FORMAT = os.getenv('MAIL_API_FORMAT', 'form').strip().lower() or 'form'
MAIL_API_FROM = os.getenv('MAIL_API_FROM', '').strip()
MAIL_API_SUCCESS_TEXT = os.getenv('MAIL_API_SUCCESS_TEXT', '').strip()
MAIL_API_HEADER_NAME = os.getenv('MAIL_API_HEADER_NAME', '').strip()
MAIL_API_HEADER_VALUE = os.getenv('MAIL_API_HEADER_VALUE', '').strip()
MAIL_API_TIMEOUT = _int_env('MAIL_API_TIMEOUT', 10)
MAIL_API_EMP_FILE = os.getenv('MAIL_API_EMP_FILE', '').strip()
MAIL_API_EMP_EMAIL_FIELD = os.getenv('MAIL_API_EMP_EMAIL_FIELD', '').strip() or 'email'
MAIL_API_EMP_NO_FIELD = os.getenv('MAIL_API_EMP_NO_FIELD', '').strip() or 'empNo'

if MAIL_API_FORMAT not in ('form', 'json', 'query'):
    log.warning("MAIL_API_FORMAT=%r 는 알 수 없는 값이라 'form' 으로 처리한다 (form | json | query)", MAIL_API_FORMAT)
    MAIL_API_FORMAT = 'form'

# 직원 스냅샷은 하루 한 번 바뀌는 파일이라, 수정 시각이 바뀔 때만 다시 읽는다
_emp_lock = threading.Lock()
_emp_cache: dict = {'path': None, 'mtime': None, 'index': {}}


def _emp_file() -> Path:
    if MAIL_API_EMP_FILE:
        return Path(MAIL_API_EMP_FILE)
    # 지연 import: hr_sync 는 이 모듈과 무관하게도 쓰이고, 순환 import 를 피한다
    from open_webui.utils.hr_sync import EMP_FILENAME, HR_SYNC_DIR

    return Path(HR_SYNC_DIR) / EMP_FILENAME


def _employee_no(email: str) -> str:
    """계정 이메일 → 사원번호. 찾지 못하면 MailError."""
    from open_webui.utils.hr_sync import _records_of

    path = _emp_file()
    try:
        mtime = path.stat().st_mtime
    except OSError:
        raise MailError(f'직원 스냅샷 파일이 없다: {path} (HR 동기화가 켜져 있는지, MAIL_API_EMP_FILE 경로가 맞는지 확인)')

    with _emp_lock:
        if _emp_cache['path'] != str(path) or _emp_cache['mtime'] != mtime:
            try:
                records = _records_of(json.loads(path.read_text(encoding='utf-8')))
            except (OSError, ValueError) as e:
                raise MailError(f'직원 스냅샷을 읽지 못했다: {path} ({type(e).__name__})')
            index = {}
            for record in records:
                key = str(record.get(MAIL_API_EMP_EMAIL_FIELD) or '').strip().lower()
                number = str(record.get(MAIL_API_EMP_NO_FIELD) or '').strip()
                if key and number:
                    index.setdefault(key, number)
            _emp_cache.update({'path': str(path), 'mtime': mtime, 'index': index})
            log.info('Mail API: 직원 스냅샷을 읽었다 (%d명, %s)', len(index), path)
        number = _emp_cache['index'].get(email.strip().lower())

    if not number:
        raise MailError('직원 스냅샷에서 이 계정의 사원번호를 찾지 못했다 (이메일이 인사 정보와 다르거나 아직 반영 전)')
    return number


def _redact(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, '******')
    return text


def _send_api_sync(to: str, subject: str, text: str, html: str | None, redact: Sequence[str]) -> None:
    recipient = _employee_no(to)
    params = {
        'from': MAIL_API_FROM or recipient,
        'to': recipient,
        'subject': subject,
        # 본문은 HTML 이다. 따로 받은 HTML 이 없으면 일반 문장을 줄바꿈만 살려 HTML 로 바꾼다
        'body': html or html_lib.escape(text).replace('\n', '<br>\n'),
    }
    headers = {}
    if MAIL_API_HEADER_NAME:
        headers[MAIL_API_HEADER_NAME] = MAIL_API_HEADER_VALUE

    options = {'headers': headers, 'timeout': MAIL_API_TIMEOUT, 'verify': REQUESTS_VERIFY}
    if MAIL_API_FORMAT == 'json':
        headers['Content-Type'] = 'application/json; charset=UTF-8'
        options['data'] = json.dumps(params, ensure_ascii=False).encode('utf-8')
    elif MAIL_API_FORMAT == 'query':
        options['params'] = params
    else:
        # 문자셋을 명시한다 — 빠뜨리면 받는 쪽이 한글을 다른 인코딩으로 풀어 깨진다
        headers['Content-Type'] = 'application/x-www-form-urlencoded; charset=UTF-8'
        options['data'] = {k: v.encode('utf-8') for k, v in params.items()}

    try:
        response = requests.post(MAIL_API_URL, **options)
    except requests.RequestException as e:
        # requests 의 예외 문구에는 호출 주소(query 방식이면 본문까지)가 들어가므로 가려서 올린다
        raise MailError(f'메일 API 호출 실패: {type(e).__name__}: {_redact(str(e), redact)[:300]}') from None
    # 응답 본문은 운영자가 처음 연동할 때 봐야 하므로 앞부분만 남긴다. 본문을 되돌려 주는 API 일 수 있어
    # 호출한 쪽이 넘긴 값(인증코드 등)은 가린다.
    snippet = _redact(' '.join((response.text or '').split())[:300], redact)
    if not response.ok:
        raise MailError(f'메일 API 가 HTTP {response.status_code} 을 돌려줬다: {snippet}')
    if MAIL_API_SUCCESS_TEXT and MAIL_API_SUCCESS_TEXT not in (response.text or ''):
        raise MailError(f'메일 API 응답에 성공 표시({MAIL_API_SUCCESS_TEXT})가 없다: {snippet}')
    log.info('Mail API accepted: status=%s body=%s', response.status_code, snippet)


####################
# SMTP
####################

SMTP_HOST = os.getenv('SMTP_HOST', '').strip()
SMTP_SECURITY = os.getenv('SMTP_SECURITY', 'none').strip().lower() or 'none'
SMTP_TLS_VERIFY = os.getenv('SMTP_TLS_VERIFY', 'true').strip().lower() == 'true'
SMTP_TLS_CA_FILE = os.getenv('SMTP_TLS_CA_FILE', '').strip()
SMTP_USERNAME = os.getenv('SMTP_USERNAME', '').strip()
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
SMTP_FROM = os.getenv('SMTP_FROM', '').strip()
SMTP_FROM_SELF = os.getenv('SMTP_FROM_SELF', 'false').strip().lower() == 'true'
SMTP_FROM_NAME = os.getenv('SMTP_FROM_NAME', '').strip()
SMTP_HELO_NAME = os.getenv('SMTP_HELO_NAME', '').strip()

_DEFAULT_PORTS = {'none': 25, 'starttls': 587, 'ssl': 465}

if SMTP_SECURITY not in _DEFAULT_PORTS:
    log.warning("SMTP_SECURITY=%r 는 알 수 없는 값이라 'none' 으로 처리한다 (none | starttls | ssl)", SMTP_SECURITY)
    SMTP_SECURITY = 'none'

SMTP_PORT = _int_env('SMTP_PORT', _DEFAULT_PORTS[SMTP_SECURITY])
SMTP_TIMEOUT = _int_env('SMTP_TIMEOUT', 10)


def _tls_context() -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=SMTP_TLS_CA_FILE or None)
    if not SMTP_TLS_VERIFY:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def _send_smtp_sync(to: str, subject: str, text: str) -> None:
    # 보이는 발신자(From 헤더)와 봉투 발신자(반송 주소)를 따로 정한다.
    # SMTP_FROM_SELF 면 보이는 발신자는 받는 사람 본인이고, 봉투 발신자는 SMTP_FROM 이 있으면 그것, 없으면 본인이다.
    sender = to if SMTP_FROM_SELF else SMTP_FROM
    envelope_sender = SMTP_FROM or sender

    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = formataddr((SMTP_FROM_NAME, sender)) if SMTP_FROM_NAME else sender
    message['To'] = to
    message['Date'] = formatdate(localtime=True)
    message['Message-ID'] = make_msgid(domain=sender.rsplit('@', 1)[-1] or None)
    # 본문은 base64 로 고정한다 — 짧은 한글 본문은 8bit 로 나가는데, 8BITMIME 을 받지 않는 오래된 중계 서버가 있다
    message.set_content(text, charset='utf-8', cte='base64')

    options = {'host': SMTP_HOST, 'port': SMTP_PORT, 'timeout': SMTP_TIMEOUT}
    if SMTP_HELO_NAME:
        options['local_hostname'] = SMTP_HELO_NAME

    if SMTP_SECURITY == 'ssl':
        client = smtplib.SMTP_SSL(context=_tls_context(), **options)
    else:
        client = smtplib.SMTP(**options)
    with client:
        if SMTP_SECURITY == 'starttls':
            client.starttls(context=_tls_context())
        if SMTP_USERNAME:
            client.login(SMTP_USERNAME, SMTP_PASSWORD)
        client.send_message(message, from_addr=envelope_sender)


####################
# 공통
####################


def transport() -> str | None:
    """지금 설정으로 쓰게 되는 발송 방식: 'api' | 'smtp' | None(설정 없음)."""
    if MAIL_API_URL:
        return 'api'
    if SMTP_HOST and (SMTP_FROM or SMTP_FROM_SELF):
        return 'smtp'
    return None


def is_configured() -> bool:
    """발송에 필요한 최소 설정이 있는지."""
    return transport() is not None


if MAIL_API_URL and SMTP_HOST:
    log.info('MAIL_API_URL 과 SMTP_HOST 가 모두 있어 메일 API 를 쓴다')


async def send_mail(to: str, subject: str, text: str, *, html: str | None = None, redact: Sequence[str] = ()) -> None:
    """메일 한 통을 보낸다. 실패하면 예외를 올린다(호출하는 쪽이 기록한다).

    to     – 받는 사람의 계정 이메일. 메일 API 방식이면 여기서 사원번호로 바꾼다.
    html   – HTML 본문(선택). 메일 API 는 이것을 본문으로 쓴다. SMTP 는 일반 본문(text)만 보낸다.
    redact – 로그·예외 문구에 남으면 안 되는 값(인증코드 등). 메일 API 응답을 남길 때 가린다.
    """
    kind = transport()
    # requests·smtplib 은 블로킹이라 이벤트 루프 밖에서 돌린다
    if kind == 'api':
        await asyncio.to_thread(_send_api_sync, to, subject, text, html, redact)
    elif kind == 'smtp':
        await asyncio.to_thread(_send_smtp_sync, to, subject, text)
    else:
        raise MailError('메일 발송 설정이 없다 (MAIL_API_URL, 또는 SMTP_HOST 와 SMTP_FROM/SMTP_FROM_SELF)')
