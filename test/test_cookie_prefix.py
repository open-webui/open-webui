import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

BACKEND_DIR = Path(__file__).resolve().parents[1] / 'backend'
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))


def test_get_cookie_name_default_and_prefixed(monkeypatch):
    import open_webui.env as env

    monkeypatch.setenv('WEBUI_SECRET_KEY', 'test-secret')
    monkeypatch.delenv('WEBUI_COOKIE_PREFIX', raising=False)
    importlib.reload(env)

    assert env.WEBUI_COOKIE_PREFIX == ''
    assert env.get_cookie_name('token') == 'token'
    assert env.get_cookie_name('refresh_token') == 'refresh_token'
    assert env.get_cookie_name('owui-session') == 'owui-session'

    monkeypatch.setenv('WEBUI_COOKIE_PREFIX', ' app1_ ')
    importlib.reload(env)

    assert env.WEBUI_COOKIE_PREFIX == 'app1_'
    assert env.get_cookie_name('token') == 'app1_token'
    assert env.get_cookie_name('refresh_token') == 'app1_refresh_token'
    assert env.get_cookie_name('device_cookie') == 'app1_device_cookie'
    assert env.get_cookie_name('mfa_challenge') == 'app1_mfa_challenge'
    assert env.get_cookie_name('oauth_session_id') == 'app1_oauth_session_id'
    assert env.get_cookie_name('oauth_id_token') == 'app1_oauth_id_token'
    assert env.get_cookie_name('owui-session') == 'app1_owui-session'


def test_session_cookie_helpers_respect_prefix(monkeypatch):
    import open_webui.env as env
    import open_webui.utils.sessions as sessions

    monkeypatch.setenv('WEBUI_SECRET_KEY', 'test-secret')
    monkeypatch.setenv('WEBUI_COOKIE_PREFIX', 'inst2_')
    importlib.reload(env)
    importlib.reload(sessions)

    assert sessions.TOKEN_COOKIE == 'inst2_token'
    assert sessions.REFRESH_COOKIE == 'inst2_refresh_token'
    assert sessions.MFA_CHALLENGE_COOKIE == 'inst2_mfa_challenge'

    assert sessions.has_session_cookie(SimpleNamespace(cookies={'inst2_token': 'abc'})) is True
    assert sessions.has_session_cookie(SimpleNamespace(cookies={'token': 'abc'})) is False
