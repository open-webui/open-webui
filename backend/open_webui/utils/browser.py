from fastapi import HTTPException
from open_webui.models.auths import Auths
from open_webui.utils.auth import create_token, decode_token, is_verified_user


def create_browser_token(
    server_id,
    user_id,
    instance_user_id,
    chat_id,
    session,
    headers=None,
    cookies=None,
    *,
    resource='browser',
    session_stamp: str | None,
):
    from open_webui.utils.oauth import encrypt_data

    relay = encrypt_data(
        {
            'authorization': (headers or {}).get('Authorization'),
            'cookies': cookies or {},
        }
    )
    return create_token(
        {
            'typ': 'browser_view',
            'server': server_id,
            'user': user_id,
            'session_stamp': session_stamp,
            'instance_user': instance_user_id,
            'chat': chat_id,
            'session': session['id'],
            'resource': resource,
            'model': (headers or {}).get('X-Terminal-Model-Id'),
            'capability': session['token'],
            'relay': relay,
        },
    )


async def browser_access(server_id, sid, browser_token):
    data = decode_token(browser_token)
    if not data or data.get('typ') != 'browser_view' or data.get('server') != server_id or data.get('session') != sid:
        raise HTTPException(401, 'Browser session expired')
    auth, user, _ = await Auths.get_auth_user_session(data.get('user') or '')
    if auth is None or not is_verified_user(user) or data.get('session_stamp') != auth.session_stamp:
        raise HTTPException(401, 'Browser session expired')
    from open_webui.utils.oauth import decrypt_data

    data['relay'] = decrypt_data(data['relay'])
    return user, data
