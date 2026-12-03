"""
비밀번호 재설정 — 메일로 받은 인증코드로 본인 확인 후 새 비밀번호를 정한다.

흐름
    1) POST /api/v1/auths/password/reset/request  {email}
       계정이 있든 없든 같은 응답을 준다(계정 존재 여부를 알려 주지 않는다). 대상 계정이면
       6자리 코드를 만들어 해시만 보관하고 메일로 보낸다. 이 단계에서는 계정에 아무 변화가 없다.
    2) POST /api/v1/auths/password/reset/confirm  {email, code, new_password}
       코드와 비밀번호 정책(utils/auth.py::validate_password)을 확인한 뒤 비밀번호를 바꾼다.
       업스트림의 비밀번호 변경과 같은 경로라 그 계정의 기존 세션은 전부 무효가 된다.
       자동 로그인은 하지 않는다.

임시 비밀번호를 보내는 방식을 쓰지 않은 이유: 요청 즉시 기존 비밀번호가 바뀌므로 남의
이메일만 입력해도 그 사람의 로그인을 막을 수 있고, 메일에 비밀번호가 평문으로 남는다.

대상 계정
    로컬 비밀번호로 로그인하는 계정만. OAuth 연동 계정과 LDAP 계정(비밀번호 칸이 해시가 아님)은
    제외한다 — 재설정하면 외부 인증을 우회하는 로컬 비밀번호가 생기기 때문이다.
    관리자 계정은 기본 포함(PASSWORD_RESET_ALLOW_ADMIN 으로 제외 가능).

코드 보관
    Redis 가 있으면 Redis, 없으면 프로세스 메모리(업스트림 RateLimiter 와 같은 방식).
    DB 테이블을 만들지 않았으므로 마이그레이션이 없다. 재기동하면 발급된 코드는 사라진다
    (다시 요청하면 된다). 워커·복제본이 여럿이면 Redis 가 필요하다 — 업스트림의 다중 워커
    요건과 같다.

시간 판정은 전부 서버에서 한다. 화면은 응답의 expires_in / resend_after 를 안내용으로만 쓴다.

Environment:
    PASSWORD_RESET_ENABLED          – 기능 사용 여부 (기본 false). 메일 발송 설정이 없으면 켜도 꺼진 것으로 본다
    PASSWORD_RESET_CODE_TTL         – 인증코드 유효 시간 초 (기본 600)
    PASSWORD_RESET_MAX_ATTEMPTS     – 코드 하나당 허용하는 입력 실패 횟수 (기본 5). 넘으면 코드 폐기
    PASSWORD_RESET_RESEND_INTERVAL  – 같은 계정에 코드를 다시 보내기까지의 최소 간격 초 (기본 60)
    PASSWORD_RESET_REQUEST_LIMIT    – 이메일 주소 하나당 15분 동안 받을 수 있는 요청 수 (기본 3)
    PASSWORD_RESET_ALLOW_ADMIN      – 관리자 계정도 재설정 허용 (기본 true)
    메일 발송 설정(MAIL_API_* 또는 SMTP_*)은 utils/mailer.py 참조. 메일 API 방식은 받는 사람을
    사원번호로 지정하므로, 인사 스냅샷에서 사원번호를 찾을 수 없는 계정에는 메일이 가지 않는다.
"""

import asyncio
import hashlib
import hmac
import json
import logging
import os
import secrets
import time

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from open_webui.config import ENABLE_PASSWORD_AUTH
from open_webui.constants import ERROR_MESSAGES
from open_webui.env import (
    REDIS_KEY_PREFIX,
    WEBUI_AUTH,
    WEBUI_AUTH_TRUSTED_EMAIL_HEADER,
    WEBUI_NAME,
    WEBUI_SECRET_KEY,
)
from open_webui.events import EVENTS, publish_event
from open_webui.internal.db import get_async_session
from open_webui.models.auths import Auths
from open_webui.models.users import Users
from open_webui.utils import mailer
from open_webui.utils.auth import get_password_hash, validate_password
from open_webui.utils.rate_limit import RateLimiter

log = logging.getLogger(__name__)


def _int_env(name: str, default: int, minimum: int = 0) -> int:
    try:
        return max(minimum, int(os.getenv(name, '') or default))
    except ValueError:
        log.warning('%s 값이 숫자가 아니라 기본값 %s 을(를) 쓴다', name, default)
        return default


PASSWORD_RESET_ENABLED = os.getenv('PASSWORD_RESET_ENABLED', 'false').lower() == 'true'
PASSWORD_RESET_CODE_TTL = _int_env('PASSWORD_RESET_CODE_TTL', 600, minimum=1)
PASSWORD_RESET_MAX_ATTEMPTS = _int_env('PASSWORD_RESET_MAX_ATTEMPTS', 5, minimum=1)
PASSWORD_RESET_RESEND_INTERVAL = _int_env('PASSWORD_RESET_RESEND_INTERVAL', 60)
PASSWORD_RESET_REQUEST_LIMIT = _int_env('PASSWORD_RESET_REQUEST_LIMIT', 3, minimum=1)
PASSWORD_RESET_ALLOW_ADMIN = os.getenv('PASSWORD_RESET_ALLOW_ADMIN', 'true').lower() == 'true'

CODE_LENGTH = 6
LIMIT_WINDOW = 15 * 60

# 이메일 주소 기준(계정 존재 여부와 무관하게 센다 — 응답 차이로 계정을 알아낼 수 없게)
request_limiter = RateLimiter(limit=PASSWORD_RESET_REQUEST_LIMIT, window=LIMIT_WINDOW)
confirm_limiter = RateLimiter(limit=10, window=LIMIT_WINDOW)
# IP 기준. 사용자들이 프록시 한 대 뒤에서 같은 IP 로 보일 수 있어 넉넉하게 둔다
ip_limiter = RateLimiter(limit=100, window=LIMIT_WINDOW)

if PASSWORD_RESET_ENABLED and not mailer.is_configured():
    log.warning('PASSWORD_RESET_ENABLED=true 이지만 메일 발송 설정(MAIL_API_URL, 또는 SMTP_HOST 와 발신 주소)이 없어 비밀번호 재설정을 끈다')


def is_enabled() -> bool:
    """재설정 기능이 실제로 쓸 수 있는 상태인지 (/api/config 의 features 로도 노출된다)."""
    return bool(
        PASSWORD_RESET_ENABLED
        and mailer.is_configured()
        and WEBUI_AUTH
        and ENABLE_PASSWORD_AUTH
        # 신뢰 헤더 인증은 비밀번호를 프록시가 관리한다
        and not WEBUI_AUTH_TRUSTED_EMAIL_HEADER
    )


####################
# 코드 보관
####################


class _CodeStore:
    """사용자별 코드 1건. 값: {'hash', 'expires_at', 'created_at', 'attempts'}"""

    def __init__(self):
        self._memory: dict[str, dict] = {}

    @staticmethod
    def _key(user_id: str) -> str:
        return f'{REDIS_KEY_PREFIX}:auth:password_reset:{user_id}'

    async def put(self, redis, user_id: str, entry: dict) -> None:
        if redis is not None:
            try:
                ttl = max(1, entry['expires_at'] - int(time.time()))
                await redis.set(self._key(user_id), json.dumps(entry), ex=ttl)
                await redis.delete(f'{self._key(user_id)}:attempts')
                return
            except Exception:
                log.exception('Password reset: Redis 저장 실패, 프로세스 메모리에 보관한다')
        now = int(time.time())
        for stale in [k for k, v in self._memory.items() if v['expires_at'] <= now]:
            del self._memory[stale]
        self._memory[user_id] = {**entry, 'attempts': 0}

    async def get(self, redis, user_id: str) -> dict | None:
        entry = None
        if redis is not None:
            try:
                raw = await redis.get(self._key(user_id))
                if raw:
                    entry = json.loads(raw)
                    entry['attempts'] = int(await redis.get(f'{self._key(user_id)}:attempts') or 0)
            except Exception:
                log.exception('Password reset: Redis 조회 실패')
        if entry is None:
            entry = self._memory.get(user_id)
        if entry and entry['expires_at'] <= int(time.time()):
            await self.delete(redis, user_id)
            return None
        return entry

    async def add_attempt(self, redis, user_id: str) -> int:
        """실패 횟수를 1 올리고 올린 뒤의 값을 돌려준다. 비교보다 먼저 호출해 동시 요청으로 한도를 넘지 못하게 한다."""
        if redis is not None:
            try:
                key = f'{self._key(user_id)}:attempts'
                count = int(await redis.incr(key))
                await redis.expire(key, PASSWORD_RESET_CODE_TTL)
                return count
            except Exception:
                log.exception('Password reset: Redis 갱신 실패')
        entry = self._memory.get(user_id)
        if entry is None:
            return PASSWORD_RESET_MAX_ATTEMPTS + 1
        entry['attempts'] = entry.get('attempts', 0) + 1
        return entry['attempts']

    async def delete(self, redis, user_id: str) -> None:
        if redis is not None:
            try:
                await redis.delete(self._key(user_id), f'{self._key(user_id)}:attempts')
            except Exception:
                log.exception('Password reset: Redis 삭제 실패')
        self._memory.pop(user_id, None)


code_store = _CodeStore()
# 발송 태스크가 끝나기 전에 가비지 컬렉션되지 않도록 참조를 잡아 둔다
_mail_tasks: set[asyncio.Task] = set()


def _hash_code(user_id: str, code: str) -> str:
    return hmac.new(str(WEBUI_SECRET_KEY).encode(), f'{user_id}:{code}'.encode(), hashlib.sha256).hexdigest()


def _mask_email(email: str) -> str:
    """로그용. 주소 전체를 남기지 않는다."""
    local, _, domain = email.partition('@')
    return f'{local[:2]}***@{domain}' if domain else f'{email[:2]}***'


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else 'unknown'


async def _find_eligible_account(email: str, db: AsyncSession):
    """재설정 대상이면 (user, auth), 아니면 None. 이유는 호출한 쪽에 알려 주지 않는다."""
    user = await Users.get_user_by_email(email, db=db)
    if not user:
        return None
    if user.role == 'admin' and not PASSWORD_RESET_ALLOW_ADMIN:
        return None
    if user.oauth:
        return None
    auth = await Auths.get_auth_by_id(user.id, db=db)
    if not auth or not auth.active:
        return None
    # 로컬 비밀번호 해시(bcrypt `$2…`, argon2 `$argon2…`)가 아니면 LDAP 등 외부 인증 계정이다
    if not (auth.password or '').startswith('$'):
        return None
    return user, auth


async def _send_code_mail(user_id: str, email: str, code: str) -> None:
    minutes = max(1, round(PASSWORD_RESET_CODE_TTL / 60))
    subject = f'[{WEBUI_NAME}] 비밀번호 재설정 인증코드'
    usage = f'이 코드는 {minutes}분 동안 유효합니다. 비밀번호 재설정 화면에 입력해 주세요.'
    notice = '본인이 요청하지 않았다면 이 메일을 무시하셔도 됩니다. 코드를 입력하기 전에는 비밀번호가 바뀌지 않습니다.'
    text = f'비밀번호 재설정 인증코드: {code}\n\n{usage}\n\n{notice}\n'
    # 메일 API 는 HTML 본문을 받는다. 메일 프로그램마다 지원 범위가 달라 인라인 스타일만 쓴다
    html = (
        '<div style="font-family:\'Malgun Gothic\',\'Apple SD Gothic Neo\',sans-serif;font-size:14px;line-height:1.7;color:#222">'
        '<p style="margin:0 0 8px">비밀번호 재설정 인증코드입니다.</p>'
        f'<p style="margin:0 0 16px;font-size:26px;font-weight:bold;letter-spacing:6px">{code}</p>'
        f'<p style="margin:0 0 8px">{usage}</p>'
        f'<p style="margin:0;color:#777">{notice}</p>'
        '</div>'
    )
    try:
        await mailer.send_mail(email, subject, text, html=html, redact=[code])
        log.info('Password reset mail sent: user=%s via=%s', user_id, mailer.transport())
    except Exception as e:
        # 코드는 로그에 남기지 않는다. 원인(접속 거부, 릴레이 거부, 인증 실패, 인증서 오류, 사원번호 없음 등)을 한 줄로 남긴다
        log.error('Password reset mail failed: user=%s cause=%s: %s', user_id, type(e).__name__, e)


####################
# API
####################

router = APIRouter()


class PasswordResetRequestForm(BaseModel):
    email: str


class PasswordResetConfirmForm(BaseModel):
    email: str
    code: str
    new_password: str


def _require_enabled():
    if not is_enabled():
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=ERROR_MESSAGES.PASSWORD_RESET_DISABLED)


async def _check_limits(request: Request, limiter: RateLimiter, email: str):
    redis = request.app.state.redis
    # 두 한도를 모두 세고 나서 판정한다 (한쪽이 걸려도 다른 쪽 계수는 올라가야 한다)
    by_ip = await ip_limiter.is_limited(redis, f'password_reset:ip:{_client_ip(request)}')
    by_email = await limiter.is_limited(redis, f'password_reset:email:{email}')
    if by_ip or by_email:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, detail=ERROR_MESSAGES.RATE_LIMIT_EXCEEDED)


@router.post('/reset/request')
async def request_password_reset(
    request: Request,
    form_data: PasswordResetRequestForm,
    db: AsyncSession = Depends(get_async_session),
):
    _require_enabled()
    email = form_data.email.strip().lower()[:254]
    await _check_limits(request, request_limiter, email)

    # 계정 유무와 무관하게 같은 응답을 돌려준다
    response = {
        'status': True,
        'expires_in': PASSWORD_RESET_CODE_TTL,
        'resend_after': PASSWORD_RESET_RESEND_INTERVAL,
    }

    account = await _find_eligible_account(email, db) if email else None
    if not account:
        log.info('Password reset requested for unknown or ineligible account: %s ip=%s', _mask_email(email), _client_ip(request))
        return response
    user, _ = account

    redis = request.app.state.redis
    now = int(time.time())
    existing = await code_store.get(redis, user.id)
    if existing and now - existing['created_at'] < PASSWORD_RESET_RESEND_INTERVAL:
        # 재발송 간격 안의 요청은 새 코드를 만들지 않는다 (이미 보낸 코드가 그대로 유효)
        log.info('Password reset resend suppressed: user=%s ip=%s', user.id, _client_ip(request))
        return response

    code = f'{secrets.randbelow(10**CODE_LENGTH):0{CODE_LENGTH}d}'
    await code_store.put(
        redis,
        user.id,
        {'hash': _hash_code(user.id, code), 'expires_at': now + PASSWORD_RESET_CODE_TTL, 'created_at': now},
    )
    log.info('Password reset code issued: user=%s ip=%s', user.id, _client_ip(request))

    # 발송은 응답과 분리한다 — 메일 서버 응답 시간으로 계정 유무가 드러나지 않게
    task = asyncio.create_task(_send_code_mail(user.id, user.email, code))
    _mail_tasks.add(task)
    task.add_done_callback(_mail_tasks.discard)
    return response


@router.post('/reset/confirm', response_model=bool)
async def confirm_password_reset(
    request: Request,
    form_data: PasswordResetConfirmForm,
    db: AsyncSession = Depends(get_async_session),
):
    _require_enabled()
    email = form_data.email.strip().lower()[:254]
    await _check_limits(request, confirm_limiter, email)

    invalid = HTTPException(status.HTTP_400_BAD_REQUEST, detail=ERROR_MESSAGES.PASSWORD_RESET_INVALID_CODE)
    redis = request.app.state.redis
    code = form_data.code.strip()

    # 비밀번호 정책은 계정을 찾기 전에, 입력값만으로 먼저 본다. 계정을 찾은 뒤에 보면 "정책 오류가
    # 나오면 있는 계정, 코드 오류가 나오면 없는 계정"으로 계정 유무가 드러난다. 코드를 소모하기
    # 전이라 정책에 걸려도 같은 코드로 다시 시도할 수 있다.
    try:
        validate_password(form_data.new_password, {'email': email})
    except Exception as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    account = await _find_eligible_account(email, db) if email else None
    if not account:
        raise invalid
    user, auth = account

    entry = await code_store.get(redis, user.id)
    if not entry:
        raise invalid

    attempts = await code_store.add_attempt(redis, user.id)
    if attempts > PASSWORD_RESET_MAX_ATTEMPTS:
        await code_store.delete(redis, user.id)
        log.warning('Password reset code discarded after too many attempts: user=%s ip=%s', user.id, _client_ip(request))
        raise invalid

    if not hmac.compare_digest(entry['hash'], _hash_code(user.id, code)):
        log.warning(
            'Password reset wrong code: user=%s attempt=%s/%s ip=%s',
            user.id,
            attempts,
            PASSWORD_RESET_MAX_ATTEMPTS,
            _client_ip(request),
        )
        raise invalid

    # 코드가 맞았으니 본인이다. 이름이 들어간 비밀번호 같은 계정 정보 기반 규칙은 여기서 본다
    # (코드는 아직 지우지 않았으므로 비밀번호만 고쳐 다시 보내면 된다).
    try:
        validate_password(form_data.new_password, {'email': user.email, 'name': user.name})
    except Exception as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail=str(e))

    # 코드는 한 번만 쓴다. 비밀번호를 바꾸기 전에 먼저 지운다
    await code_store.delete(redis, user.id)

    hashed = await get_password_hash(form_data.new_password)
    try:
        # 업스트림 경로 그대로: session_stamp 가 바뀌어 이 계정의 기존 토큰이 전부 무효가 된다
        success = await Auths.update_user_password_by_id(user.id, hashed, current_auth=auth, db=db)
    except ValueError:
        raise HTTPException(status.HTTP_409_CONFLICT, detail=ERROR_MESSAGES.PASSWORD_RESET_INVALID_CODE) from None
    if not success:
        raise invalid

    await Auths.update_user_token_jti_by_id(user.id, None, db=db)

    from open_webui.socket.main import disconnect_user_sessions

    await disconnect_user_sessions(user.id)
    await publish_event(
        request,
        EVENTS.AUTH_PASSWORD_CHANGED,
        actor=user,
        subject_id=user.id,
        subject_type='user',
    )
    log.info('Password reset completed: user=%s ip=%s', user.id, _client_ip(request))
    return True
