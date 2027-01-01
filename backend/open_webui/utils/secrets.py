"""Secret references: settings that name a secret in a secret manager instead of holding its value.

A reference is stored, shown and exported as it was entered. Code that needs the value resolves it right
before use and never writes the result back to config, Redis or the database.

This module is imported by ``open_webui.env``, so it must not import other Open WebUI modules.
"""

from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 300
# How long to wait before asking again after a failed read.
RETRY_SECONDS = 15

SECRET_FILES_DIR = Path('/run/secrets')
# Where Kubernetes, EKS and AKS mount the tokens a pod signs in with.
IDENTITY_DIRS = ('kubernetes.io', 'eks.amazonaws.com', 'azure')
KUBERNETES_TOKEN_FILE = Path('/var/run/secrets/kubernetes.io/serviceaccount/token')


class SecretError(Exception):
    """A secret could not be read. The message is safe for any user; ``reason`` is for logs and admins."""

    def __init__(self, reason: str):
        super().__init__('A secret this feature needs could not be read. Check the server logs.')
        self.reason = reason


class SecretUnavailableError(SecretError):
    """The secret manager could not be reached, so the last value read is still the best one."""


class SecretDeniedError(SecretError):
    """The secret manager refused access."""


class SecretReferenceError(SecretError, ValueError):
    """The reference itself is invalid or not allowed."""

    def __str__(self) -> str:
        return self.reason


@dataclass(frozen=True)
class SecretReference:
    provider: SecretProvider = field(repr=False)
    # Names the secret within its provider.
    secret_id: str
    # One value of a secret that holds a JSON object.
    json_key: str = ''
    version_stage: str = ''
    version_id: str = ''

    @property
    def cache_key(self) -> tuple[str, str, str, str]:
        return self.provider.name, self.secret_id, self.version_stage, self.version_id


@dataclass(frozen=True)
class Secret:
    # The provider's own full name for the secret, the same however the reference spelled it.
    id: str
    value: str = field(repr=False)


class SecretProvider(Protocol):
    """A secret manager. Caching, JSON keys and error handling are shared, so a provider only reads."""

    name: str
    # Shown next to references in the admin settings.
    label: str
    # Matches the start of this provider's references. Browsers use it too, so keep it valid in JavaScript.
    pattern: re.Pattern

    def parse_reference(self, value: str) -> SecretReference | None:
        """The reference ``value`` holds, or None if it is not one of this provider's.

        Raises SecretReferenceError when it is this provider's but malformed.
        """
        ...

    def get_secret(self, reference: SecretReference) -> Secret:
        """Read the secret. Raises SecretUnavailableError for failures that say nothing about the secret."""
        ...


class AWSSecretsManagerProvider:
    """``arn:aws:secretsmanager:REGION:ACCOUNT:secret:NAME[:JSON_KEY:VERSION_STAGE:VERSION_ID]``, as in Amazon ECS."""

    name = 'aws_secrets_manager'
    label = 'AWS'
    pattern = re.compile(r'arn:aws[a-z0-9-]*:secretsmanager:')

    REFERENCE = re.compile(
        r'(?P<secret_id>arn:aws[a-z0-9-]*:secretsmanager:(?P<region>[a-z0-9-]+):\d{12}:secret:[A-Za-z0-9/_+=.@-]+)'
        r'(?::(?P<json_key>[^:]*):(?P<version_stage>[^:]*):(?P<version_id>[^:]*))?'
    )
    # Answers about the secret itself, rather than a failure to get one.
    REFUSED = {
        'AccessDeniedException',
        'DecryptionFailure',
        'InvalidParameterException',
        'InvalidRequestException',
        'ResourceNotFoundException',
    }

    def __init__(self):
        self._clients: dict[str, Any] = {}
        self._lock = threading.Lock()

    def parse_reference(self, value: str) -> SecretReference | None:
        if not self.pattern.match(value):
            return None
        match = self.REFERENCE.fullmatch(value)
        if not match:
            raise SecretReferenceError(
                'Invalid AWS Secrets Manager reference. Use the secret ARN, optionally followed by '
                ':JSON_KEY:VERSION_STAGE:VERSION_ID (leave parts you do not need empty, but keep the colons).'
            )
        parts = match.groupdict(default='')
        return SecretReference(
            self, parts['secret_id'], parts['json_key'], parts['version_stage'], parts['version_id']
        )

    def _client(self, region: str):
        import boto3
        from botocore.config import Config

        # At debug level botocore logs whole responses, which here are the secrets.
        logging.getLogger('botocore.parsers').setLevel(logging.INFO)

        # Creating clients is not thread-safe; using them is.
        with self._lock:
            if region not in self._clients:
                self._clients[region] = boto3.session.Session().client(
                    'secretsmanager',
                    region_name=region,
                    config=Config(connect_timeout=3, read_timeout=5, retries={'total_max_attempts': 2}),
                )
            return self._clients[region]

    def get_secret(self, reference: SecretReference) -> Secret:
        from botocore.exceptions import BotoCoreError, ClientError

        request = {'SecretId': reference.secret_id}
        if reference.version_stage:
            request['VersionStage'] = reference.version_stage
        if reference.version_id:
            request['VersionId'] = reference.version_id

        try:
            response = self._client(reference.secret_id.split(':')[3]).get_secret_value(**request)
        except ClientError as e:
            code = e.response.get('Error', {}).get('Code', '')
            error = SecretError if code in self.REFUSED else SecretUnavailableError
            raise error(f'AWS Secrets Manager returned {code or "an error"}') from e
        except BotoCoreError as e:
            raise SecretUnavailableError(f'AWS Secrets Manager could not be reached ({type(e).__name__})') from e

        if 'SecretString' not in response:
            raise SecretError('binary secrets are not supported')
        return Secret(response['ARN'], response['SecretString'])


def _request_json(name: str, url: str, headers: dict, body: dict | None = None, verify: bool | str = True) -> dict:
    """Call a secret manager's REST API, with POST if there is a body. ``name`` is for error messages."""
    import requests

    try:
        # Never follow a redirect with the access token.
        response = requests.request(
            'GET' if body is None else 'POST',
            url,
            headers=headers,
            json=body,
            timeout=(3, 5),
            allow_redirects=False,
            verify=verify,
        )
    except OSError as e:
        # Includes every requests exception, and a CA file that does not exist.
        raise SecretUnavailableError(f'{name} could not be reached ({type(e).__name__})') from e
    if response.status_code != 200:
        # Answers about the secret itself, rather than a failure to get one.
        errors = {400: SecretError, 403: SecretDeniedError, 404: SecretError}
        raise errors.get(response.status_code, SecretUnavailableError)(f'{name} returned HTTP {response.status_code}')
    try:
        return response.json()
    except ValueError as e:
        raise SecretUnavailableError(f'{name} returned an unexpected response') from e


class AzureKeyVaultProvider:
    """``https://VAULT.vault.azure.net/secrets/NAME[/VERSION]``, the secret identifier Azure shows."""

    name = 'azure_key_vault'
    label = 'Azure'
    # Only Microsoft's own hosts, since they are sent an access token.
    pattern = re.compile(r'https://[A-Za-z0-9-]+\.vault\.(?:azure\.net|azure\.cn|usgovcloudapi\.net)(?=[:/]|$)')

    REFERENCE = re.compile(
        r'(?P<secret_id>https://[A-Za-z0-9-]+\.(?P<domain>vault\.[a-z.]+)/secrets/[A-Za-z0-9-]+)'
        r'(?:/(?P<version_id>[A-Za-z0-9]+))?/?'
    )

    def __init__(self):
        self._credential = None
        self._lock = threading.Lock()

    def parse_reference(self, value: str) -> SecretReference | None:
        if not self.pattern.match(value):
            return None
        match = self.REFERENCE.fullmatch(value)
        if not match:
            raise SecretReferenceError(
                'Invalid Azure Key Vault reference. Use the secret identifier: '
                'https://VAULT.vault.azure.net/secrets/NAME, optionally followed by /VERSION.'
            )
        # Azure ignores case in vault and secret names.
        return SecretReference(self, match['secret_id'].lower(), version_id=(match['version_id'] or '').lower())

    def _token(self, domain: str) -> str:
        from azure.core.exceptions import AzureError
        from azure.identity import DefaultAzureCredential

        try:
            with self._lock:
                if self._credential is None:
                    self._credential = DefaultAzureCredential()
            return self._credential.get_token(f'https://{domain}/.default').token
        except (AzureError, ValueError) as e:
            raise SecretUnavailableError(f'could not sign in to Azure ({type(e).__name__})') from e

    def get_secret(self, reference: SecretReference) -> Secret:
        token = self._token(self.REFERENCE.fullmatch(reference.secret_id)['domain'])
        url = f'{reference.secret_id}/{reference.version_id}'.rstrip('/')
        data = _request_json('Azure Key Vault', f'{url}?api-version=7.4', {'Authorization': f'Bearer {token}'})
        if not isinstance(data.get('value'), str):
            raise SecretError('Azure Key Vault returned no value')
        return Secret(reference.secret_id, data['value'])


class GoogleSecretManagerProvider:
    """``projects/PROJECT[/locations/LOCATION]/secrets/NAME/versions/VERSION``, Google's own resource name."""

    name = 'google_secret_manager'
    label = 'Google'
    pattern = re.compile(r'projects/[^/]+/(?:locations/[^/]+/)?secrets/')

    REFERENCE = re.compile(
        r'(?P<secret_id>projects/[a-z0-9][a-z0-9.:-]*/(?:locations/(?P<location>[a-z0-9-]+)/)?secrets/[A-Za-z0-9_-]+)'
        r'/versions/(?P<version_id>[A-Za-z0-9_-]+)'
    )

    def __init__(self):
        self._credentials = None
        self._lock = threading.Lock()

    def parse_reference(self, value: str) -> SecretReference | None:
        if not self.pattern.match(value):
            return None
        match = self.REFERENCE.fullmatch(value)
        if not match:
            raise SecretReferenceError(
                'Invalid Google Secret Manager reference. Use the version resource name: '
                'projects/PROJECT/secrets/NAME/versions/VERSION, where VERSION can be latest.'
            )
        return SecretReference(self, match['secret_id'], version_id=match['version_id'])

    def _token(self) -> str:
        import google.auth
        from google.auth.exceptions import GoogleAuthError
        from google.auth.transport.requests import Request

        try:
            # Refreshing credentials is not thread-safe.
            with self._lock:
                if self._credentials is None:
                    self._credentials, _ = google.auth.default(
                        scopes=['https://www.googleapis.com/auth/cloud-platform']
                    )
                if not self._credentials.valid:
                    self._credentials.refresh(Request())
                return self._credentials.token
        except (GoogleAuthError, OSError, ValueError) as e:
            raise SecretUnavailableError(f'could not sign in to Google Cloud ({type(e).__name__})') from e

    def get_secret(self, reference: SecretReference) -> Secret:
        location = self.REFERENCE.fullmatch(f'{reference.secret_id}/versions/{reference.version_id}')['location']
        host = f'secretmanager.{location}.rep.googleapis.com' if location else 'secretmanager.googleapis.com'
        # Not google.auth's AuthorizedSession, which logs whole responses at debug level.
        data = _request_json(
            'Google Secret Manager',
            f'https://{host}/v1/{reference.secret_id}/versions/{reference.version_id}:access',
            {'Authorization': f'Bearer {self._token()}'},
        )
        try:
            value = base64.b64decode(data['payload']['data']).decode()
            # Google answers with the project number, even if the reference has the project ID.
            return Secret(data['name'].split('/versions/')[0], value)
        except UnicodeDecodeError as e:
            raise SecretError('binary secrets are not supported') from e
        except (KeyError, TypeError, ValueError) as e:
            raise SecretError('Google Secret Manager returned no value') from e


class VaultProvider:
    """``vault:ENGINE/data/PATH#KEY[#VERSION]``, as in Bank-Vaults. Reads version 2 key-value engines.

    The server and sign-in come from the environment, so that settings cannot send the sign-in elsewhere.
    """

    name = 'vault'
    label = 'Vault / OpenBao'
    pattern = re.compile(r'vault:\S+$')

    REFERENCE = re.compile(
        r'vault:(?P<secret_id>(?:[\w.@=+-]+/)+data(?:/[\w.@=+-]+)+)#(?P<json_key>[^#]+)(?:#(?P<version_id>[1-9]\d*))?',
        re.ASCII,
    )

    def __init__(self):
        self._login_token = ''
        self._renew_at = 0.0
        self._lock = threading.Lock()

    def parse_reference(self, value: str) -> SecretReference | None:
        if not self.pattern.match(value):
            return None
        match = self.REFERENCE.fullmatch(value)
        if not match or {'.', '..'} & set(match['secret_id'].split('/')):
            path, _, rest = value.removeprefix('vault:').partition('#')
            engine, _, name = path.partition('/')
            if engine and name and rest and 'data' not in path.split('/'):
                raise SecretReferenceError(
                    'Vault paths need data/ after the engine name. '
                    f'Did you mean vault:{engine}/data/{name}#{rest}?'
                )
            raise SecretReferenceError(
                'Invalid Vault reference. Use vault:ENGINE/data/PATH#KEY, optionally followed by #VERSION.'
            )
        return SecretReference(self, match['secret_id'], match['json_key'], version_id=match['version_id'] or '')

    def _request(self, path: str, token: str = '', body: dict | None = None) -> dict:
        address = os.getenv('VAULT_ADDR', '').strip().rstrip('/')
        if not address:
            raise SecretError('VAULT_ADDR is not set')
        headers = {'X-Vault-Request': 'true'}
        if namespace := os.getenv('VAULT_NAMESPACE', '').strip():
            headers['X-Vault-Namespace'] = namespace
        if token:
            headers['X-Vault-Token'] = token
        return _request_json(
            'Vault', f'{address}/v1/{path}', headers, body, verify=os.getenv('VAULT_CACERT', '').strip() or True
        )

    def _login_request(self) -> tuple[str, dict]:
        """The default auth path and the request body for the configured sign-in."""
        if role := os.getenv('VAULT_ROLE', '').strip():
            return 'kubernetes', {'role': role, 'jwt': self._read_file(KUBERNETES_TOKEN_FILE)}

        secret_id = os.getenv('VAULT_SECRET_ID', '').strip()
        if secret_id_file := os.getenv('VAULT_SECRET_ID_FILE', '').strip():
            if secret_id:
                raise SecretError('set only one of VAULT_SECRET_ID and VAULT_SECRET_ID_FILE')
            secret_id = self._read_file(Path(secret_id_file))
        body = {'role_id': os.getenv('VAULT_ROLE_ID', '').strip()}
        # Roles can be set up not to need a secret ID.
        return 'approle', {**body, 'secret_id': secret_id} if secret_id else body

    @staticmethod
    def _read_file(path: Path) -> str:
        try:
            return path.read_text().strip()
        except (OSError, UnicodeDecodeError) as e:
            raise SecretError(f'the Vault sign-in file {path} could not be read ({type(e).__name__})') from e

    def _token(self, rejected: str = '') -> str:
        """A token to read with, signing in if needed. ``rejected`` is one Vault no longer accepts."""
        methods = [name for name in ('VAULT_TOKEN', 'VAULT_ROLE_ID', 'VAULT_ROLE') if os.getenv(name, '').strip()]
        if len(methods) != 1:
            raise SecretError(
                f'set only one of {" and ".join(methods)}'
                if methods
                else 'no Vault sign-in is set (VAULT_ROLE, VAULT_ROLE_ID or VAULT_TOKEN)'
            )
        if methods == ['VAULT_TOKEN']:
            return os.environ['VAULT_TOKEN'].strip()

        with self._lock:
            if not self._login_token or self._login_token == rejected or time.monotonic() >= self._renew_at:
                default_path, body = self._login_request()
                auth_path = os.getenv('VAULT_AUTH_PATH', '').strip().strip('/') or default_path
                try:
                    auth = self._request(f'auth/{auth_path}/login', body=body)['auth']
                    token, lifetime = auth['client_token'], auth['lease_duration']
                except SecretError as e:
                    raise type(e)(f'could not sign in to Vault: {e.reason}') from e
                except (KeyError, TypeError) as e:
                    raise SecretUnavailableError('Vault returned an unexpected sign-in response') from e
                self._login_token = token
                # Tokens without a lifetime do not expire.
                self._renew_at = time.monotonic() + lifetime * 0.9 if lifetime else float('inf')
            return self._login_token

    def get_secret(self, reference: SecretReference) -> Secret:
        path = f'{reference.secret_id}?version={reference.version_id or 0}'
        token = self._token()
        try:
            response = self._request(path, token)
        except SecretDeniedError:
            # Vault gives the same answer for a revoked token as for a secret the policy does not allow.
            new_token = self._token(rejected=token)
            if new_token == token:
                raise
            response = self._request(path, new_token)

        data = response.get('data')
        if not isinstance(data, dict) or not isinstance(data.get('data'), dict) or 'metadata' not in data:
            raise SecretError('the path is not in a version 2 key-value engine')
        return Secret(reference.secret_id, json.dumps(data['data']))


def _is_identity_file(path: Path) -> bool:
    """Whether a file holds what Open WebUI signs in to a secret manager or cluster with."""
    path = path.resolve()
    vault_file = os.getenv('VAULT_SECRET_ID_FILE', '').strip()
    if vault_file and path == Path(vault_file).resolve():
        return True
    return any((SECRET_FILES_DIR / name).resolve() in path.parents for name in IDENTITY_DIRS)


class FileSecretProvider:
    """``file:///run/secrets/NAME``: Docker and Kubernetes secrets, and anything else that writes files there."""

    name = 'file'
    label = 'File'
    pattern = re.compile(r'file://')

    def parse_reference(self, value: str) -> SecretReference | None:
        if not self.pattern.match(value):
            return None
        path = value.removeprefix('file://')
        if '..' in Path(path).parts or SECRET_FILES_DIR not in Path(path).parents:
            raise SecretReferenceError(f'Secret files must be in {SECRET_FILES_DIR}.')
        if _is_identity_file(Path(path)):
            raise SecretReferenceError('This file is what Open WebUI signs in with, so it cannot be used as a secret.')
        return SecretReference(self, path)

    def get_secret(self, reference: SecretReference) -> Secret:
        try:
            path = Path(reference.secret_id).resolve(strict=True)
            if SECRET_FILES_DIR.resolve() not in path.parents:
                raise SecretError(f'the file links outside {SECRET_FILES_DIR}')
            if _is_identity_file(path):
                raise SecretError('the file is what Open WebUI signs in with')
            value = path.read_text()
        except (OSError, RuntimeError, UnicodeDecodeError) as e:
            raise SecretError(f'the file could not be read ({type(e).__name__})') from e
        return Secret(str(path), value)


SECRET_PROVIDERS: list[SecretProvider] = [
    AWSSecretsManagerProvider(),
    AzureKeyVaultProvider(),
    GoogleSecretManagerProvider(),
    VaultProvider(),
    FileSecretProvider(),
]


def parse_secret_reference(value: Any) -> SecretReference | None:
    """The reference ``value`` holds, or None for a plain value. Raises SecretReferenceError if it is malformed."""
    if not isinstance(value, str):
        return None
    value = value.strip()
    for provider in SECRET_PROVIDERS:
        if reference := provider.parse_reference(value):
            return reference
    return None


def is_secret_reference(value: Any) -> bool:
    return parse_secret_reference(value) is not None


# Reading


@dataclass
class _Entry:
    secret: Secret | None = None
    error: SecretError | None = None
    expires_at: float = 0
    read: Future | None = None


_entries: dict[tuple, _Entry] = {}
_entries_lock = threading.Lock()
_executor = ThreadPoolExecutor(max_workers=32, thread_name_prefix='secrets')

# Secrets read for the deployment itself, such as WEBUI_SECRET_KEY. Settings must not be able to send them out.
_startup_secrets: set[tuple[str, str]] = set()


def _read(reference: SecretReference, entry: _Entry) -> None:
    try:
        entry.secret, entry.error = reference.provider.get_secret(reference), None
        entry.expires_at = time.monotonic() + CACHE_TTL_SECONDS
    except SecretError as e:
        log.warning('Could not read secret %s: %s', reference.secret_id, e.reason)
        entry.error = e
        if not isinstance(e, SecretUnavailableError):
            # Access was removed or the secret is gone, so stop using it.
            entry.secret = None
        entry.expires_at = time.monotonic() + RETRY_SECONDS
    except Exception as e:
        log.exception('Could not read secret %s', reference.secret_id)
        entry.error = SecretUnavailableError(f'unexpected {type(e).__name__}')
        entry.expires_at = time.monotonic() + RETRY_SECONDS


def _start_read(reference: SecretReference) -> _Entry:
    _check_allowed(reference, reference.secret_id)
    with _entries_lock:
        entry = _entries.setdefault(reference.cache_key, _Entry())
        # Requests for the same secret wait for one read.
        if time.monotonic() >= entry.expires_at and (entry.read is None or entry.read.done()):
            entry.read = _executor.submit(_read, reference, entry)
    return entry


def _value(reference: SecretReference, secret: Secret) -> str:
    # Editors and `echo` end text with a newline that is not part of the secret.
    if not reference.json_key:
        return secret.value.rstrip('\r\n')

    error = None
    try:
        data = json.loads(secret.value)
    except json.JSONDecodeError:
        data = None
    if not isinstance(data, dict):
        error = f'it is not a JSON object, so it has no key "{reference.json_key}"'
    elif reference.json_key not in data:
        error = f'it has no key "{reference.json_key}"'
    elif not isinstance(data[reference.json_key], (str, int, float)) or isinstance(data[reference.json_key], bool):
        error = f'the value of "{reference.json_key}" is not text'
    if error:
        log.warning('Could not use secret %s: %s', reference.secret_id, error)
        raise SecretError(error)
    return str(data[reference.json_key]).rstrip('\r\n')


def _check_allowed(reference: SecretReference, secret_id: str) -> None:
    if (reference.provider.name, secret_id) in _startup_secrets:
        raise SecretReferenceError(
            'This secret is used to start Open WebUI, so settings cannot use it. Keep settings in a separate secret.'
        )


def _resolve(reference: SecretReference, entry: _Entry) -> str:
    # While a read takes too long, a value read earlier is still good enough.
    secret = entry.secret
    if secret is None:
        error = entry.error
        if error is None:
            error = entry.error = SecretUnavailableError('no answer yet')
            log.warning('Could not read secret %s: %s', reference.secret_id, error.reason)
        raise type(error)(error.reason)
    # The reference may have spelled the name differently.
    _check_allowed(reference, secret.id)
    return _value(reference, secret)


# Settings


def resolve_secret_sync(value: Any) -> Any:
    """``resolve_secret`` for code that already runs in a worker thread."""
    reference = parse_secret_reference(value)
    if reference is None:
        return value
    entry = _start_read(reference)
    wait([entry.read], timeout=1 if entry.secret else 30)
    return _resolve(reference, entry)


async def resolve_secret(value: Any) -> Any:
    """The secret a setting refers to; any other value is returned as it is.

    Only for values an admin or the deployment set, never for ones a user can choose.
    """
    reference = parse_secret_reference(value)
    if reference is None:
        return value
    entry = _start_read(reference)
    if not entry.read.done():
        await asyncio.wait([asyncio.wrap_future(entry.read)], timeout=1 if entry.secret else 30)
    return _resolve(reference, entry)


def resolve_header_secrets_sync(headers: Any) -> Any:
    """``resolve_header_secrets`` for code that already runs in a worker thread."""
    if not isinstance(headers, dict):
        return headers
    return {key: resolve_secret_sync(value) for key, value in headers.items()}


async def resolve_header_secrets(headers: Any) -> Any:
    """A copy of a connection's custom headers with the secrets they refer to."""
    if not isinstance(headers, dict):
        return headers
    return {key: await resolve_secret(value) for key, value in headers.items()}


def validate_secret_references(value: Any) -> None:
    """Raise SecretReferenceError if a setting about to be saved holds a malformed or disallowed reference.

    Does not read the secrets, so settings can be saved while the secret manager is down.
    """
    if isinstance(value, dict):
        for item in value.values():
            validate_secret_references(item)
    elif isinstance(value, (list, tuple)):
        for item in value:
            validate_secret_references(item)
    elif reference := parse_secret_reference(value):
        _check_allowed(reference, reference.secret_id)


# Startup


def get_secret_env(name: str, default: Any = None) -> Any:
    """``os.getenv`` for a secret the deployment needs to start. Exits if its reference cannot be read."""
    value = os.getenv(name)
    if value is None:
        return default
    try:
        reference = parse_secret_reference(value)
        if reference is None:
            return value
        entry = _entries.setdefault(reference.cache_key, _Entry())
        if entry.secret is None:
            _read(reference, entry)
        secret = entry.secret
        if secret is None:
            raise entry.error
        resolved = _value(reference, secret)
    except SecretError as e:
        raise SystemExit(f'{name} refers to a secret that could not be read: {e.reason}') from e
    _startup_secrets.update({(reference.provider.name, reference.secret_id), (reference.provider.name, secret.id)})
    return resolved
