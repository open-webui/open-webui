"""Secret references: settings that name a secret in a secret manager instead of holding its value.

A reference is stored, shown and exported as it was entered. Code that needs the value resolves it right
before use and never writes the result back to config, Redis or the database.

This module is imported by ``open_webui.env``, so it must not import other Open WebUI modules.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger(__name__)

CACHE_TTL_SECONDS = 300
# How long to wait before asking again after a failed read.
RETRY_SECONDS = 15

SECRET_FILES_DIR = Path('/run/secrets')


class SecretError(Exception):
    """A secret could not be read. The message is safe for any user; ``reason`` is for logs and admins."""

    def __init__(self, reason: str):
        super().__init__('A secret this feature needs could not be read. Check the server logs.')
        self.reason = reason


class SecretUnavailableError(SecretError):
    """The secret manager could not be reached, so the last value read is still the best one."""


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
        return SecretReference(self, path)

    def get_secret(self, reference: SecretReference) -> Secret:
        try:
            path = Path(reference.secret_id).resolve(strict=True)
            if SECRET_FILES_DIR.resolve() not in path.parents:
                raise SecretError(f'the file links outside {SECRET_FILES_DIR}')
            value = path.read_text()
        except (OSError, RuntimeError, UnicodeDecodeError) as e:
            raise SecretError(f'the file could not be read ({type(e).__name__})') from e
        # Editors and `echo` end files with a newline that is not part of the secret.
        return Secret(str(path), value.removesuffix('\n').removesuffix('\r'))


SECRET_PROVIDERS: list[SecretProvider] = [AWSSecretsManagerProvider(), FileSecretProvider()]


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
    lock: threading.Lock = field(default_factory=threading.Lock)
    secret: Secret | None = None
    error: SecretError | None = None
    expires_at: float = 0


_entries: dict[tuple, _Entry] = {}
_entries_lock = threading.Lock()

# Secrets read for the deployment itself, such as WEBUI_SECRET_KEY. Settings must not be able to send them out.
_startup_secrets: set[tuple[str, str]] = set()


def _read(reference: SecretReference) -> Secret:
    with _entries_lock:
        entry = _entries.setdefault(reference.cache_key, _Entry())

    # Requests for the same secret wait for one read.
    with entry.lock:
        if time.monotonic() >= entry.expires_at:
            try:
                entry.secret, entry.error = reference.provider.get_secret(reference), None
                entry.expires_at = time.monotonic() + CACHE_TTL_SECONDS
            except SecretError as e:
                log.warning('Could not read secret %s: %s', reference.secret_id, e.reason)
                if not isinstance(e, SecretUnavailableError):
                    # Access was removed or the secret is gone, so stop using it.
                    entry.secret = None
                entry.error = e
                entry.expires_at = time.monotonic() + RETRY_SECONDS
        if entry.secret is None:
            raise type(entry.error)(entry.error.reason)
        return entry.secret


def _value(reference: SecretReference, secret: Secret) -> str:
    if not reference.json_key:
        return secret.value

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
    return str(data[reference.json_key])


def _check_allowed(reference: SecretReference, secret_id: str) -> None:
    if (reference.provider.name, secret_id) in _startup_secrets:
        raise SecretReferenceError(
            'This secret is used to start Open WebUI, so settings cannot use it. Keep settings in a separate secret.'
        )


def _is_cached(reference: SecretReference) -> bool:
    entry = _entries.get(reference.cache_key)
    return entry is not None and time.monotonic() < entry.expires_at


def _resolve(reference: SecretReference) -> str:
    _check_allowed(reference, reference.secret_id)
    secret = _read(reference)
    # The reference may have spelled the name differently.
    _check_allowed(reference, secret.id)
    return _value(reference, secret)


# Settings


def resolve_secret_sync(value: Any) -> Any:
    """``resolve_secret`` for code that already runs in a worker thread."""
    reference = parse_secret_reference(value)
    return value if reference is None else _resolve(reference)


async def resolve_secret(value: Any) -> Any:
    """The secret a setting refers to; any other value is returned as it is.

    Only for values an admin or the deployment set, never for ones a user can choose.
    """
    reference = parse_secret_reference(value)
    if reference is None:
        return value
    if _is_cached(reference):
        return _resolve(reference)
    return await asyncio.to_thread(_resolve, reference)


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
        secret = _read(reference)
        resolved = _value(reference, secret)
    except SecretError as e:
        raise SystemExit(f'{name} refers to a secret that could not be read: {e.reason}') from e
    _startup_secrets.update({(reference.provider.name, reference.secret_id), (reference.provider.name, secret.id)})
    return resolved
