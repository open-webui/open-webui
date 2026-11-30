"""
메일 발송 (SMTP).

폐쇄망의 사내 메일 서버로 안내 메일을 보내는 얇은 발송부다. 파이썬 표준 라이브러리만 쓴다
(새 의존성 없음). 지금은 비밀번호 재설정 인증코드(routers/password_reset.py)만 이걸 쓴다.

설정은 전부 환경변수다 — 관리자 UI·DB config 를 거치지 않는다. 메일 서버 주소·계정 같은
사내 정보를 저장소가 아니라 배포 compose 에만 두기 위한 선택이며(HR_SYNC_* 와 같은 방식),
값을 바꾸면 재기동이 필요하다.

발송 방식을 메일 API 로 바꾸려면 send_mail() 하나만 갈아 끼우면 된다. 호출하는 쪽은
(받는 사람, 제목, 본문)만 넘긴다.

Environment:
    SMTP_HOST          – 메일 서버 주소 (비우면 발송 불가 = 이 발송부를 쓰는 기능도 꺼진다)
    SMTP_PORT          – 포트 (비우면 SMTP_SECURITY 에 따라 none=25 / starttls=587 / ssl=465)
    SMTP_SECURITY      – none | starttls | ssl (기본 none)
    SMTP_TLS_VERIFY    – TLS 인증서 검증 (기본 true). 사설 인증서면 SMTP_TLS_CA_FILE 을 주거나 false
    SMTP_TLS_CA_FILE   – 메일 서버 인증서를 검증할 CA 파일 경로 (선택)
    SMTP_USERNAME      – 인증 계정 (비우면 인증 없이 보낸다 = IP 허용 방식 릴레이)
    SMTP_PASSWORD      – 인증 비밀번호
    SMTP_FROM          – 발신 주소 (필수)
    SMTP_FROM_NAME     – 발신자 표시 이름 (선택)
    SMTP_HELO_NAME     – EHLO 에 쓸 호스트 이름 (선택. 비우면 컨테이너 호스트 이름)
    SMTP_TIMEOUT       – 접속·응답 타임아웃 초 (기본 10)
"""

import asyncio
import logging
import os
import smtplib
import ssl
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid

log = logging.getLogger(__name__)

SMTP_HOST = os.getenv('SMTP_HOST', '').strip()
SMTP_SECURITY = os.getenv('SMTP_SECURITY', 'none').strip().lower() or 'none'
SMTP_TLS_VERIFY = os.getenv('SMTP_TLS_VERIFY', 'true').strip().lower() == 'true'
SMTP_TLS_CA_FILE = os.getenv('SMTP_TLS_CA_FILE', '').strip()
SMTP_USERNAME = os.getenv('SMTP_USERNAME', '').strip()
SMTP_PASSWORD = os.getenv('SMTP_PASSWORD', '')
SMTP_FROM = os.getenv('SMTP_FROM', '').strip()
SMTP_FROM_NAME = os.getenv('SMTP_FROM_NAME', '').strip()
SMTP_HELO_NAME = os.getenv('SMTP_HELO_NAME', '').strip()

_DEFAULT_PORTS = {'none': 25, 'starttls': 587, 'ssl': 465}

if SMTP_SECURITY not in _DEFAULT_PORTS:
    log.warning("SMTP_SECURITY=%r 는 알 수 없는 값이라 'none' 으로 처리한다 (none | starttls | ssl)", SMTP_SECURITY)
    SMTP_SECURITY = 'none'


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, '') or default)
    except ValueError:
        log.warning('%s 값이 숫자가 아니라 기본값 %s 을(를) 쓴다', name, default)
        return default


SMTP_PORT = _int_env('SMTP_PORT', _DEFAULT_PORTS[SMTP_SECURITY])
SMTP_TIMEOUT = _int_env('SMTP_TIMEOUT', 10)


def is_configured() -> bool:
    """발송에 필요한 최소 설정(서버 주소, 발신 주소)이 있는지."""
    return bool(SMTP_HOST and SMTP_FROM)


def _tls_context() -> ssl.SSLContext:
    context = ssl.create_default_context(cafile=SMTP_TLS_CA_FILE or None)
    if not SMTP_TLS_VERIFY:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
    return context


def _send_sync(to: str, subject: str, text: str) -> None:
    message = EmailMessage()
    message['Subject'] = subject
    message['From'] = formataddr((SMTP_FROM_NAME, SMTP_FROM)) if SMTP_FROM_NAME else SMTP_FROM
    message['To'] = to
    message['Date'] = formatdate(localtime=True)
    message['Message-ID'] = make_msgid(domain=SMTP_FROM.rsplit('@', 1)[-1] or None)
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
        client.send_message(message)


async def send_mail(to: str, subject: str, text: str) -> None:
    """메일 한 통을 보낸다. 실패하면 예외를 그대로 올린다(호출하는 쪽이 기록한다)."""
    if not is_configured():
        raise RuntimeError('SMTP_HOST / SMTP_FROM 이 설정되지 않았다')
    # smtplib 은 블로킹이라 이벤트 루프 밖에서 돌린다
    await asyncio.to_thread(_send_sync, to, subject, text)
