"""
AWS Secrets Manager helper for retrieving credentials.
Shared across all AWS Lambda functions.
"""

import os
import json
import logging
import math
import time
from urllib.parse import urlparse
from typing import Any, Callable, Dict, Optional, Sequence, Tuple

from . import config as _config_module
from .config import Config, get_config

log = logging.getLogger(__name__)

# Process-local, secret-name cache: retrieval time and value are replaced together.
_secrets_cache: Dict[str, Tuple[float, Dict]] = {}


def get_secret(secret_name: str, *, ttl_seconds: float = 300, force_refresh: bool = False) -> Dict:
    """
    Retrieve secret from AWS Secrets Manager.

    Args:
        secret_name: Name of the secret in Secrets Manager.
        ttl_seconds: Maximum cached retrieval age in seconds; zero bypasses cached reads.
            Each call applies its own finite, nonnegative TTL to the shared entry.
        force_refresh: Fetch from AWS even when a cached value is fresh.

    Returns:
        Dict containing the secret values

    Raises:
        ValueError: If a cache option is invalid, before any AWS lookup.
        Exception: If retrieval fails, including expiry and explicit refresh.
            A stale value is never returned as a fallback.

    The cache is process-local and keyed only by secret name, not AWS account or
    region. Clear it before changing AWS context or use context-specific ARNs.
    Retrieved values do not update existing clients or previously fetched keys.
    Concurrent calls can retrieve independently; no single-flight guarantee is made.
    """
    if (
        isinstance(ttl_seconds, bool)
        or not isinstance(ttl_seconds, (int, float))
        or ttl_seconds < 0
        or (isinstance(ttl_seconds, float) and not math.isfinite(ttl_seconds))
    ):
        raise ValueError("ttl_seconds must be a finite, nonnegative number")
    if not isinstance(force_refresh, bool):
        raise ValueError("force_refresh must be a boolean")

    cached = _secrets_cache.get(secret_name)
    if cached is not None and not force_refresh and ttl_seconds > 0:
        retrieved_at, value = cached
        if time.monotonic() - retrieved_at < ttl_seconds:
            return value

    import boto3
    from botocore.exceptions import ClientError

    # Create a Secrets Manager client
    session = boto3.session.Session()
    region = session.region_name or os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION")
    if not region:
        raise Exception("AWS region not configured for Secrets Manager lookup; set AWS_REGION or AWS_DEFAULT_REGION")

    client = session.client(service_name="secretsmanager", region_name=region)

    try:
        response = client.get_secret_value(SecretId=secret_name)

        # Secrets Manager stores either a string or binary
        if "SecretString" in response:
            secret = json.loads(response["SecretString"])
        else:
            # Binary secret (not typically used for credentials)
            secret = json.loads(response["SecretBinary"].decode("utf-8"))

        # A completed retrieval replaces value and age as one cache entry.
        _secrets_cache[secret_name] = (time.monotonic(), secret)

        log.info(f"Successfully retrieved secret: {secret_name}")
        return secret

    except ClientError as e:
        error_code = e.response["Error"]["Code"]

        if error_code == "DecryptionFailureException":
            log.error(f"Cannot decrypt secret {secret_name}: {e}")
            raise Exception(f"Cannot decrypt secret {secret_name}")
        elif error_code == "InternalServiceErrorException":
            log.error(f"Internal service error retrieving {secret_name}: {e}")
            raise Exception(f"Internal service error retrieving {secret_name}")
        elif error_code == "InvalidParameterException":
            log.error(f"Invalid parameter for {secret_name}: {e}")
            raise Exception(f"Invalid parameter for {secret_name}")
        elif error_code == "InvalidRequestException":
            log.error(f"Invalid request for {secret_name}: {e}")
            raise Exception(f"Invalid request for {secret_name}")
        elif error_code == "ResourceNotFoundException":
            log.error(f"Secret {secret_name} not found: {e}")
            raise Exception(f"Secret {secret_name} not found")
        else:
            log.error(f"Unknown error retrieving {secret_name}: {e}")
            raise Exception(f"Error retrieving secret {secret_name}: {error_code}")
    except Exception as e:
        log.error(f"Unexpected error retrieving {secret_name}: {e}")
        raise Exception(f"Unexpected error retrieving secret {secret_name}: {str(e)}")


# Per-engine defaults for database credentials. The env tier fills all three;
# the Secrets Manager tier fills port and database only, so a secret missing its
# username stays visibly broken rather than borrowing a guessed one.
_DB_DEFAULTS: Dict[str, Dict[str, Any]] = {
    "mysql": {"port": 3306, "username": "root", "database": "app"},
    "postgresql": {"port": 5432, "username": "postgres", "database": "postgres"},
}


def _db_credentials_from_env(engine: str = "mysql") -> Optional[Dict[str, Any]]:
    """
    Resolve database credentials from DB_* environment variables.

    Both DB_HOST and DB_PASSWORD must be set; otherwise returns None so the
    caller falls through to Secrets Manager. Shared by the database clients and
    get_database_credentials.

    Args:
        engine: Key into the per-engine defaults ("mysql" or "postgresql")

    Raises:
        ValueError: DB_PORT is set but is not an integer
    """
    host = os.environ.get("DB_HOST")
    password = os.environ.get("DB_PASSWORD")
    if not host or not password:
        return None
    defaults = _DB_DEFAULTS[engine]
    port_str = os.environ.get("DB_PORT", str(defaults["port"]))
    try:
        port = int(port_str)
    except ValueError:
        raise ValueError(f"DB_PORT must be an integer, got: {port_str!r}")
    return {
        "host": host,
        "port": port,
        "username": os.environ.get("DB_USERNAME", defaults["username"]),
        "password": password,
        "database": os.environ.get("DB_DATABASE", defaults["database"]),
    }


def _normalise_db_secret(creds: Dict[str, Any], engine: str = "mysql") -> Dict[str, Any]:
    """
    Map a database secret onto host, port, username, password, database.

    Accepts the common alternative field names (endpoint/hostname, user, dbname)
    and fills a missing port or database from the engine's defaults.
    """
    defaults = _DB_DEFAULTS[engine]
    return {
        "host": creds.get("host", creds.get("endpoint", creds.get("hostname"))),
        "port": int(creds.get("port", defaults["port"])),
        "username": creds.get("username", creds.get("user")),
        "password": creds.get("password"),
        "database": creds.get("database", creds.get("dbname", defaults["database"])),
    }


def _es_credentials_from_env() -> Optional[Dict[str, Any]]:
    """
    Resolve Elasticsearch username and password from environment variables.

    Accepts ES_PASSWORD/ES_USERNAME and ES_PASS/ES_USER. A password is required
    to trigger; the username defaults to "elastic". Returns None otherwise.
    """
    password = os.environ.get("ES_PASSWORD") or os.environ.get("ES_PASS")
    if not password:
        return None
    return {
        "username": os.environ.get("ES_USERNAME") or os.environ.get("ES_USER") or "elastic",
        "password": password,
    }


def _normalise_es_secret(creds: Dict[str, Any]) -> Dict[str, Any]:
    """Map an Elasticsearch secret onto host, username, password (host may be None)."""
    return {
        "host": creds.get("host"),
        "username": creds.get("username", "elastic"),
        "password": creds.get("password"),
    }


def _resolve_es_host(credentials_host: Optional[str] = None) -> str:
    """
    Pick the Elasticsearch host: ES_HOST (or ELASTICSEARCH_HOST), then a host set
    explicitly through configure(es_host=...), Config(es_host=...) or assignment to
    get_config().es_host, then the credentials' host, then the default (localhost:9200).
    """
    env_host = os.environ.get("ES_HOST") or os.environ.get("ELASTICSEARCH_HOST")
    if env_host:
        return env_host
    config = get_config()
    if getattr(config, "_es_host_explicit", False) is True:
        return config.es_host
    return credentials_host or config.es_host


def _es_host_with_port(host: str) -> str:
    """
    Return ``host`` unchanged when it is a URL (scheme://netloc) or already names a
    port; otherwise append the default port ``:9200``.
    """
    parsed = urlparse(host)
    if parsed.scheme and parsed.netloc:
        return host
    if ":" not in host:
        return f"{host}:9200"
    return host


def _slack_credentials_from_env() -> Optional[Dict[str, Any]]:
    """
    Resolve Slack credentials from SLACK_BOT_TOKEN (required to trigger) and
    SLACK_WEBHOOK_URL (optional). Returns None when no bot token is set.
    """
    bot_token = os.environ.get("SLACK_BOT_TOKEN")
    if not bot_token:
        return None
    return {"bot_token": bot_token, "webhook_url": os.environ.get("SLACK_WEBHOOK_URL") or None}


def _normalise_slack_secret(creds: Dict[str, Any]) -> Dict[str, Any]:
    """Map a Slack secret onto bot_token (or legacy token) and optional webhook_url.

    An empty or null ``bot_token`` falls back to ``token``.
    """
    return {
        "bot_token": creds.get("bot_token") or creds.get("token"),
        "webhook_url": creds.get("webhook_url"),
    }


# Secret-name environment variables the config reads for a prefix, so they reach both
# the clients (through the config fallback) and the get_*_credentials helpers.
_SECRET_NAME_ENV_ALIASES: Dict[str, Tuple[str, ...]] = {
    "db": ("DB_CREDENTIALS_SECRET", "DATABASE_CREDENTIALS_SECRET"),
    "es": ("ES_CREDENTIALS_SECRET", "ELASTICSEARCH_CREDENTIALS_SECRET"),
    "slack": ("SLACK_CREDENTIALS_SECRET",),
}

# The environment variables that make each prefix resolve from the environment.
_ENV_CREDENTIAL_TRIGGERS: Dict[str, str] = {
    "db": "DB_HOST + DB_PASSWORD",
    "es": "ES_PASSWORD or ES_PASS",
    "slack": "SLACK_BOT_TOKEN",
}


def _config_snapshot() -> Config:
    """
    The global config if one exists, else a throwaway one built from the current
    environment, which is what get_config() would create now. Never installs it, so
    an env-only credential call leaves the global config uncreated, as before.
    """
    return _config_module._default_config or Config()


def _warn_if_secret_ignored(
    prefix: str,
    secret_name: Optional[str],
    resolve_secret: Callable[[], Optional[str]],
    secret_env_vars: Sequence[str],
    trigger: Optional[str] = None,
) -> None:
    """
    Log a warning when environment credentials win over a secret the caller named.

    ``resolve_secret`` returns the name the store tier of the same path would read;
    it runs only when a name is in play, and if it raises, the warning is skipped
    (logged at debug), so a log-only path never fails credential resolution. That secret counts as named when the caller
    passed ``secret_name`` or when one of ``secret_env_vars`` (the variables that
    path reads) holds it. A name from config or the package default does not warn: the
    config keeps no record of names set with configure(), so it cannot tell one from the
    default. The message carries secret names only, never a credential value.

    Args:
        prefix: Credential prefix ("db", "es", "slack" or a client's own)
        secret_name: The secret name the caller passed, if any
        resolve_secret: Returns the secret the store tier would read, if any
        secret_env_vars: Secret-name variables the calling path reads
        trigger: The environment variables to unset for the secret to be read, when the
            path knows them; defaults to the prefix's entry in _ENV_CREDENTIAL_TRIGGERS
    """
    if not secret_name and not any(os.environ.get(var) for var in secret_env_vars):
        return
    try:
        resolved_secret = resolve_secret()
    except Exception:
        log.debug(f"Could not resolve the {prefix} secret name for the ignored-secret warning", exc_info=True)
        return
    if not resolved_secret:
        return
    if secret_name:
        source = "the secret_name argument"
    else:
        source = next((var for var in secret_env_vars if os.environ.get(var) == resolved_secret), "")
        if not source:
            return
    trigger = trigger or _ENV_CREDENTIAL_TRIGGERS.get(prefix, "environment variables")
    log.warning(
        f"Using {prefix} credentials from the environment ({trigger}) and ignoring secret "
        f"{resolved_secret!r}, named by {source}. Unset the environment credentials to read the secret, "
        f"or stop naming it ({source}) if the environment credentials are intended."
    )


def get_database_credentials(secret_name: Optional[str] = None) -> Dict:
    """
    Get MySQL database credentials with standardized field names.

    Precedence (matching DatabaseClient):
    1. Environment variables (DB_HOST + DB_PASSWORD, optional DB_PORT,
       DB_USERNAME, DB_DATABASE)
    2. AWS Secrets Manager

    Args:
        secret_name: Override default secret name for Secrets Manager lookup.
            Ignored when credentials are resolved from environment variables,
            with a warning logged when this argument or a secret-name environment
            variable this function reads names the secret it would otherwise read.

    Returns:
        Dict with host, port, username, password, database
    """
    env_creds = _db_credentials_from_env("mysql")
    if env_creds is not None:
        _warn_if_secret_ignored(
            "db",
            secret_name,
            lambda: secret_name or os.environ.get("DB_CREDENTIALS_SECRET") or _config_snapshot().db_credentials_secret,
            _SECRET_NAME_ENV_ALIASES["db"],
        )
        return env_creds

    config = get_config()
    secret = secret_name or os.environ.get("DB_CREDENTIALS_SECRET") or config.db_credentials_secret
    if not secret:
        raise ValueError("No database secret name provided")

    return _normalise_db_secret(get_secret(secret), "mysql")


def get_elasticsearch_credentials(secret_name: Optional[str] = None) -> Dict:
    """
    Get Elasticsearch credentials.

    Precedence (matching ElasticsearchClient):
    1. Environment variables (ES_PASSWORD/ES_PASS + ES_USERNAME/ES_USER)
    2. AWS Secrets Manager

    The host is ES_HOST (or ELASTICSEARCH_HOST), then an explicit config host
    (configure, Config constructor or assignment to get_config().es_host), then
    the secret's ``host`` field, then the default. Append ``:9200`` when no port
    is given and it is not a URL.

    Args:
        secret_name: Override default secret name for Secrets Manager lookup.
            Ignored when credentials are resolved from environment variables,
            with a warning logged when this argument or a secret-name environment
            variable this function reads names the secret it would otherwise read.

    Returns:
        Dict with host, username, password
    """
    creds = _es_credentials_from_env()
    if creds is not None:
        _warn_if_secret_ignored(
            "es",
            secret_name,
            lambda: secret_name or os.environ.get("ES_CREDENTIALS_SECRET") or _config_snapshot().es_credentials_secret,
            _SECRET_NAME_ENV_ALIASES["es"],
        )
    else:
        config = get_config()
        secret = secret_name or os.environ.get("ES_CREDENTIALS_SECRET") or config.es_credentials_secret
        if not secret:
            raise ValueError("No Elasticsearch secret name provided")
        creds = _normalise_es_secret(get_secret(secret))

    host = _es_host_with_port(_resolve_es_host(creds.get("host")))

    return {"host": host, "username": creds["username"], "password": creds["password"]}


def get_slack_credentials(secret_name: Optional[str] = None) -> Dict:
    """
    Get Slack bot credentials.

    Precedence (matching SlackClient):
    1. Environment variables (SLACK_BOT_TOKEN, optional SLACK_WEBHOOK_URL)
    2. AWS Secrets Manager

    Args:
        secret_name: Override default secret name for Secrets Manager lookup.
            Ignored when credentials are resolved from environment variables,
            with a warning logged when this argument or a secret-name environment
            variable this function reads names the secret it would otherwise read.

    Returns:
        Dict with bot_token and optional webhook_url
    """
    env_creds = _slack_credentials_from_env()
    if env_creds is not None:
        _warn_if_secret_ignored(
            "slack",
            secret_name,
            lambda: secret_name
            or os.environ.get("SLACK_CREDENTIALS_SECRET")
            or _config_snapshot().slack_credentials_secret,
            _SECRET_NAME_ENV_ALIASES["slack"],
        )
        return env_creds

    config = get_config()
    secret = secret_name or os.environ.get("SLACK_CREDENTIALS_SECRET") or config.slack_credentials_secret
    if not secret:
        raise ValueError("No Slack secret name provided")

    return _normalise_slack_secret(get_secret(secret))


def get_api_key(secret_name: str, key_field: str = "api_key") -> str:
    """
    Get a simple API key from secrets.

    Args:
        secret_name: Name of the secret
        key_field: Field name containing the key (default: 'api_key')

    Returns:
        The API key string
    """
    secret = get_secret(secret_name)

    if key_field not in secret:
        raise KeyError(f"Field '{key_field}' not found in secret {secret_name}")

    return secret[key_field]


def clear_cache() -> None:
    """Clear the secrets cache. Useful for long-running Lambdas."""
    global _secrets_cache
    _secrets_cache.clear()
    log.info("Cleared secrets cache")
