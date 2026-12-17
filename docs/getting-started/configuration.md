# Configuration Guide

This guide covers all configuration options for `nui-python-shared-utils`, including environment variables, programmatic configuration, and AWS integration.

**Last Updated**: 2026-12-11

## Configuration System Overview

The package uses a hierarchical configuration system with the following priority order:

1. **Direct Parameters** - Values passed to function/class constructors
2. **Environment Variables** - System environment variables
3. **Configuration Defaults** - Package default values

### Credential Resolution Precedence

All clients (Slack, Elasticsearch, Database) resolve credentials in this order:

1. **Explicit `credentials` dict** - Passed to constructor, skips other credential sources;
   an Elasticsearch `host` key still follows the host order below
2. **Credential environment variables** - Per-client env vars, skips Secrets Manager
3. **AWS Secrets Manager** - Default behavior (unchanged)

The helper functions `get_elasticsearch_credentials`, `get_database_credentials` and
`get_slack_credentials` follow the same order from step 2: when the client's env vars are set
they return those values without calling Secrets Manager. `get_database_credentials` applies the
MySQL defaults; `PostgreSQLClient` applies the PostgreSQL ones on both the env and the secret path.

When the env tier wins while a secret is named, by the `secret_name` argument or by a
secret-name variable such as `DB_CREDENTIALS_SECRET`, the client or helper logs a warning naming
the secret it would otherwise read, so leftover env credentials (a local `.env`, a stale function variable) cannot
silently replace it. A secret named only with `configure(...)` does not warn, because the config
cannot tell a name set that way from the package default. To read the named secret, unset the env
credentials; if the env credentials are the ones you want, stop naming the secret.
`get_snowflake_credentials` fills each field separately and warns only when the environment left the
secret nothing to fill: see [Snowflake integration](../guides/snowflake-integration.md#credential-resolution).

The Elasticsearch host resolves as: the client's `host` argument, then `ES_HOST` (or
`ELASTICSEARCH_HOST`), then an explicit config host set with `nui.configure(es_host=...)`,
`Config(es_host=...)` or `get_config().es_host = ...`, then the secret's `host` field, then the built-in default
(`localhost:9200`). The client and `get_elasticsearch_credentials` use the same order. A `host`
key in an explicit `credentials` dict ranks where the secret's does, so to pin one client's host
pass `host=` instead.

Assigning `None` to `get_config().es_host` resets it to the current host environment variable
or `localhost:9200` and removes its explicit config priority. Deleting the attribute does the
same. Every non-`None` assignment is explicit, including writing back a saved or default
value. To restore the complete config state after a temporary override, keep the saved
`Config` object unchanged and apply the override through `configure`, which creates a
separate config object:

```python
from nui_shared_utils.config import configure, get_config, set_config

saved_config = get_config()
try:
    configure(es_host="temporary-host:9200")
    # Use the temporary configuration here.
finally:
    set_config(saved_config)
```

## Database Timeouts

Set timeouts as keyword-only constructor arguments, in seconds:

```python
from nui_shared_utils import DatabaseClient, PostgreSQLClient

mysql = DatabaseClient(connect_timeout=2, read_timeout=4)
postgres = PostgreSQLClient(connect_timeout=3)
```

| Client | Argument | Default | Accepted values |
|--------|----------|---------|-----------------|
| MySQL | `connect_timeout` | `10` | Positive finite `int` or `float`, at most `31536000` |
| MySQL | `read_timeout` | `30` | Positive finite `int` or `float`, at most `31536000`, or `None` for no read limit |
| PostgreSQL | `connect_timeout` | `5` | Integer seconds from `1` to `2147483647` inclusive |

Invalid values, including booleans, fail with `ValueError` before credentials are fetched
or connections are accessed. Settings belong to each client at construction; clients
with equivalent MySQL timeout values can reuse a pooled connection, while different
values use separate pools. Existing positional constructor arguments keep their meaning.
Timeout settings do not come from credential dictionaries or environment variables.

MySQL's read timeout applies to individual socket reads. PostgreSQL passes the connection
limit to libpq, which controls effective timing and applies the limit separately to each
host or address attempted. Timing details depend on the linked libpq version. `PostgreSQLClient` exposes no socket
`read_timeout`; a server statement timeout has different semantics. These limits are
not a total query or Lambda invocation deadline; leave time for credential resolution,
connection setup, multiple reads and application work.

References: [PyMySQL connection parameters](https://pymysql.readthedocs.io/en/latest/modules/connections.html)
and [libpq connection parameters](https://www.postgresql.org/docs/current/libpq-connect.html#LIBPQ-PARAMKEYWORDS).

## Environment Variables

### Core Configuration

| Variable | Description | Default |
|----------|-------------|---------|
| `ES_HOST` | Elasticsearch host and port | `localhost:9200` |
| `ES_CREDENTIALS_SECRET` | AWS secret name for Elasticsearch credentials | `elasticsearch-credentials` |
| `DB_CREDENTIALS_SECRET` | AWS secret name for database credentials | `database-credentials` |
| `SLACK_CREDENTIALS_SECRET` | AWS secret name for Slack credentials | `slack-credentials` |
| `JWT_PUBLIC_KEY_SECRET` | AWS secret name for JWT public key | *(none)* |
| `AWS_REGION` | AWS region for services | `us-east-1` |

### Token Status Check

Read by `require_auth` and `check_auth`. `TOKEN_REVOCATION_MODE` turns the check on; with it `shadow` or
`enforce` and `TOKEN_STATUS_URL` unset, every check is unavailable with no call, and `TOKEN_REVOCATION_FAIL`
decides. What each does: [the JWT guide](../guides/jwt-authentication.md#configuration).

| Variable | Description | Default |
|----------|-------------|---------|
| `TOKEN_REVOCATION_MODE` | `off` (no check), `shadow` (check and log, refuse nothing) or `enforce` | `off` |
| `TOKEN_STATUS_URL` | The token issuer's status endpoint, `https` (plain `http` only to a loopback host) | *(none)* |
| `TOKEN_REVOCATION_FAIL` | `open` admits a token whose status cannot be checked, the URL unset included; `closed` refuses it in `enforce` and only logs `would reject` in `shadow` | `open` |
| `TOKEN_STATUS_TOKEN_URL` | OAuth token endpoint for this service's client-credentials token, `https` (plain `http` only to a loopback host) | *(none)* |
| `TOKEN_STATUS_CLIENT_ID` | OAuth client ID, used with `TOKEN_STATUS_CLIENT_SECRET` when both are set | *(none)* |
| `TOKEN_STATUS_CLIENT_SECRET` | OAuth client secret | *(none)* |
| `TOKEN_STATUS_CREDENTIALS_SECRET` | AWS secret name holding `client_id` and `client_secret`, used when the two above are not both set | *(none)* |

### Alternative Variable Names

The package supports alternative environment variable names for compatibility:

| Primary | Alternative |
|---------|-------------|
| `ES_HOST` | `ELASTICSEARCH_HOST` |
| `ES_CREDENTIALS_SECRET` | `ELASTICSEARCH_CREDENTIALS_SECRET` |
| `DB_CREDENTIALS_SECRET` | `DATABASE_CREDENTIALS_SECRET` |
| `AWS_REGION` | `AWS_DEFAULT_REGION` |

### Credential Environment Variables

These environment variables provide credentials directly, bypassing AWS Secrets Manager:

#### Slack

| Variable | Required | Default |
|----------|----------|---------|
| `SLACK_BOT_TOKEN` | Yes (triggers env var path) | - |
| `SLACK_WEBHOOK_URL` | No | - |

#### Elasticsearch

| Variable | Required | Default |
|----------|----------|---------|
| `ES_PASSWORD` | Yes (triggers env var path) | - |
| `ES_USERNAME` | No | `elastic` |

#### Database (MySQL)

| Variable | Required | Default |
|----------|----------|---------|
| `DB_HOST` | Yes (both required) | - |
| `DB_PASSWORD` | Yes (both required) | - |
| `DB_PORT` | No | `3306` |
| `DB_USERNAME` | No | `root` |
| `DB_DATABASE` | No | `app` |

#### Database (PostgreSQL)

| Variable | Required | Default |
|----------|----------|---------|
| `DB_HOST` | Yes (both required) | - |
| `DB_PASSWORD` | Yes (both required) | - |
| `DB_PORT` | No | `5432` |
| `DB_USERNAME` | No | `postgres` |
| `DB_DATABASE` | No | `postgres` |

### Example Environment Setup

```bash
# Secrets Manager configuration (default)
export ES_HOST="prod-elasticsearch:9200"
export ES_CREDENTIALS_SECRET="prod/elasticsearch-creds"
export DB_CREDENTIALS_SECRET="prod/database-creds"
export SLACK_CREDENTIALS_SECRET="prod/slack-token"
export AWS_REGION="us-west-2"

# Direct credentials (bypass Secrets Manager)
export SLACK_BOT_TOKEN="xoxb-your-token"
export ES_PASSWORD="your-password"
export DB_HOST="localhost"
export DB_PASSWORD="your-password"
export DB_DATABASE="mydb"
```

## Programmatic Configuration

### Using the Config Class

```python
import nui_shared_utils as nui

# Create configuration object
config = nui.Config(
    es_host="prod-elastic:9200",
    es_credentials_secret="prod/elasticsearch",
    db_credentials_secret="prod/database",
    slack_credentials_secret="prod/slack",
    aws_region="us-west-2"
)

# Set as global configuration
nui.set_config(config)
```

### Using the Configure Helper

```python
import nui_shared_utils as nui

# Convenient one-liner configuration
nui.configure(
    es_host="localhost:9200",
    slack_credentials_secret="dev/slack-token",
    aws_region="us-east-1"
)
```

### Getting Current Configuration

```python
import nui_shared_utils as nui

# Get current configuration
config = nui.get_config()
print(config.to_dict())

# Access individual settings
print(f"ES Host: {config.es_host}")
print(f"AWS Region: {config.aws_region}")
```

## AWS Secrets Manager Integration

### Secret Formats

The package expects AWS secrets in specific JSON formats:

#### Elasticsearch Credentials

```json
{
  "host": "your-elasticsearch-host:9200",
  "username": "elastic",
  "password": "your-password"
}
```

**Optional Fields:**

- `host` - Used when the credentials come from this secret (no `ES_PASSWORD` or `ES_PASS`) and
  no `host=` argument, `ES_HOST`, `ELASTICSEARCH_HOST` or explicit config host names one
- `username` - Defaults to "elastic" if not provided

#### Database Credentials

```json
{
  "host": "your-db-host",
  "port": 3306,
  "username": "dbuser",
  "password": "dbpassword",
  "database": "your_database"
}
```

`host`, `username` and `password` are required. A missing `port` or `database` takes the
engine's default: `3306`/`app` for MySQL, `5432`/`postgres` for `PostgreSQLClient`.

#### Slack Credentials

```json
{
  "bot_token": "YOUR_SLACK_BOT_TOKEN_HERE",
  "webhook_url": "YOUR_WEBHOOK_URL_HERE"
}
```

**Optional Fields:**

- `webhook_url` - Alternative to bot token for simple messaging

#### JWT Public Key

```json
{
  "TOKEN_PUBLIC_KEY": "-----BEGIN PUBLIC KEY-----\nMIIBIjANBgkqh...\n-----END PUBLIC KEY-----"
}
```

The key must be in PKCS#8 PEM format (`BEGIN PUBLIC KEY`). The field name is configurable via the `key_field` parameter on `get_jwt_public_key()`.

### Secret Cache Freshness

`get_secret(secret_name, *, ttl_seconds=300, force_refresh=False)` caches each
successful retrieval for up to 300 seconds by default, measured with a monotonic
clock. Each caller compares the entry's actual retrieval age with its own TTL;
a caller using a longer TTL does not weaken a later caller's shorter bound.
At exact expiry, the next retrieval fetches the secret from AWS.

```python
# Bypass the cached read and replace the shared entry on successful retrieval.
secret = nui.get_secret("my-service/api-keys", force_refresh=True)

# Use a shorter freshness bound, or zero to fetch on every call.
secret = nui.get_secret("my-service/api-keys", ttl_seconds=60)
secret = nui.get_secret("my-service/api-keys", ttl_seconds=0)
```

TTL values must be finite, nonnegative numbers, excluding booleans.
`force_refresh` must be a boolean. Invalid options raise `ValueError` before AWS
work. Expired entries and explicit refreshes surface retrieval errors instead of
returning stale values. A successful retrieval replaces both value and retrieval
time, including after a zero-TTL call. `clear_cache()` removes all cached values
and their freshness state.

The cache is process-local and keyed only by the supplied secret name. It does
not partition by AWS account, credentials or region. Clear it when changing AWS
context in a running process; distinct full secret ARNs can avoid name aliases,
while the AWS client still needs the correct account and region. Concurrent
calls can fetch independently; there is no single-flight guarantee.

TTL bounds cache reuse at retrieval calls, not rotation propagation or immediate
revocation. Existing `BaseClient` instances retain credentials resolved at
construction, and previously fetched RSA key objects retain their value.
Recreate clients or retrieve keys again to adopt refreshed credentials. For MySQL,
fresh authentication requires a new physical connection: `DatabaseClient(use_pool=False)`
requests one. Recreating a client does not itself guarantee that a pooled
connection is new. Explicit credentials and credential environment variables keep
their existing precedence and bypass Secrets Manager.

### Creating Secrets

#### Using AWS CLI

```bash
# Create Elasticsearch secret
aws secretsmanager create-secret \
  --name "elasticsearch-credentials" \
  --description "Elasticsearch credentials for Lambda functions" \
  --secret-string '{"host":"es-cluster:9200","username":"elastic","password":"secret"}'

# Create database secret
aws secretsmanager create-secret \
  --name "database-credentials" \
  --description "Database credentials for Lambda functions" \
  --secret-string '{"host":"db-host","port":3306,"username":"user","password":"pass","database":"mydb"}'

# Create Slack secret
aws secretsmanager create-secret \
  --name "slack-credentials" \
  --description "Slack bot token for notifications" \
  --secret-string '{"bot_token":"YOUR_SLACK_BOT_TOKEN_HERE"}'
```

#### Using AWS Console

1. Navigate to AWS Secrets Manager
2. Click "Store a new secret"
3. Select "Other type of secret"
4. Enter the JSON values as key-value pairs
5. Name the secret according to your configuration

### Credential Access Patterns

#### Direct Credentials (No AWS Required)

```python
# Pass credentials directly — Secrets Manager is never called
slack = nui.SlackClient(credentials={"bot_token": "xoxb-your-token"})
es = nui.ElasticsearchClient(credentials={"username": "elastic", "password": "secret"})
db = nui.DatabaseClient(credentials={
    "host": "localhost", "port": 3306,
    "username": "root", "password": "secret", "database": "mydb"
})
```

#### Automatic Credential Loading (Secrets Manager)

```python
# Credentials are automatically loaded based on configuration
es = nui.ElasticsearchClient()  # Uses ES_CREDENTIALS_SECRET
db = nui.DatabaseClient()       # Uses DB_CREDENTIALS_SECRET
slack = nui.SlackClient()       # Uses SLACK_CREDENTIALS_SECRET
```

#### Override Secret Names

```python
# Override default secret names
es = nui.ElasticsearchClient(secret_name="custom-es-secret")
db = nui.DatabaseClient(secret_name="custom-db-secret")
slack = nui.SlackClient(secret_name="custom-slack-secret")
```

#### Manual Credential Retrieval

```python
# Get credentials directly
es_creds = nui.get_elasticsearch_credentials("custom-es-secret")
db_creds = nui.get_database_credentials("custom-db-secret")
slack_creds = nui.get_slack_credentials("custom-slack-secret")
# These three return the env values instead, ignoring the secret name, when the
# client's credential env vars are set (ES_PASSWORD, DB_HOST + DB_PASSWORD, SLACK_BOT_TOKEN).

# Generic secret retrieval
api_keys = nui.get_secret("my-service/api-keys")
```

### MySQL Connection Pooling

`DatabaseClient` pools connections within the current process by host, port, database,
authenticated user, password and timeout settings. Pool identifiers in `get_pool_stats()` and debug logs
are opaque process-local values; they contain no usernames or passwords. The client
snapshots its connection credentials at construction, so later edits to the original
credentials dictionary do not change its connection settings. String and bytes subclasses
use their underlying values; mutable bytearray values are copied to immutable bytes.
Connection text fields accept strings, bytes, bytearrays or `None`; the port accepts an
integer or `None`. Other value types raise `TypeError` during construction.

Construct a new client to adopt changed credentials. For a Secrets Manager secret that
keeps its name, a new client reads the cached value until that entry is older than the
default 300-second TTL (see [Secret Cache Freshness](#secret-cache-freshness)). To adopt
a rotated value immediately, call `nui_shared_utils.secrets_helper.clear_cache()` before
constructing the client. Fresh explicit credentials and `DB_*` environment values do not
use the secrets cache.

Every pooled return rolls back any unfinished transaction, including a SELECT-only
transaction, before checking connection health. Cleanup failure closes the connection
and preserves any exception from the borrower. Commit writes explicitly inside
`get_connection()`; the context manager never commits them for you. `execute()` and
`bulk_insert()` commit their successful writes.

`pool_recycle` is the age from creation at which a pooled connection is discarded. A
connection returning to the pool records its expiry from the returning client's
`pool_recycle`; a connection at or beyond that age closes instead of returning, and a
nonpositive value disables age-based recycling. Every pooled return whose connection
passes its rollback and health check also closes idle connections past their recorded
expiry in every pool, not only the returning client's, and removes pools it leaves empty.
A return judges each idle connection by its recorded expiry, not by the returning
client's own `pool_recycle`. After a credential rotation, the previous credentials' idle
connections therefore close at their expiry once any client in the process returns a
pooled connection, without a client for the old credentials being used again. Clients with `use_pool=False` and `database=` overrides do not trigger this sweep.
A borrow discards an idle connection at its recorded expiry or at the borrowing client's
`pool_recycle`, whichever comes first. Expiry is checked only on borrow and return, so a
connection can stay open past it while borrowed or idle until the next pooled return.
Connections pooled with recycling disabled stay idle until MySQL's `wait_timeout` closes
them. `aged_connections` in pool statistics counts
connections created more than one hour ago. `pool_size` is checked when a client returns
its connection. Clients with the same identity share a pool even when their limits differ;
a smaller limit can close that client's returned connection while other idle connections
remain. A `database=` override bypasses pooling and closes its connection on exit.
Rollback ends transactions but does not reset arbitrary SQL session state, including a
selected database changed with `USE`. Use `database=` for a separate database connection.

The process-wide pool and its health statistics have no synchronization for concurrent
threads. Do not share pooled operations or call `get_pool_stats()` concurrently across
threads; use `use_pool=False` with separate connections for concurrent work.

## Environment-Specific Configuration

### Development Environment

```python
# Option 1: Direct credentials (no AWS needed)
slack = nui.SlackClient(credentials={"bot_token": "xoxb-dev-token"})
db = nui.DatabaseClient(credentials={
    "host": "localhost", "port": 3306,
    "username": "root", "password": "dev", "database": "app_dev"
})

# Option 2: Environment variables (set SLACK_BOT_TOKEN, DB_HOST, DB_PASSWORD, etc.)
slack = nui.SlackClient()  # picks up SLACK_BOT_TOKEN from env

# Option 3: Secrets Manager
nui.configure(
    es_host="localhost:9200",
    es_credentials_secret="dev/elasticsearch",
    db_credentials_secret="dev/database",
    slack_credentials_secret="dev/slack",
    aws_region="us-east-1"
)
```

### Production Environment

```python
# Production configuration
nui.configure(
    es_host="prod-cluster:9200",
    es_credentials_secret="prod/elasticsearch",
    db_credentials_secret="prod/database",
    slack_credentials_secret="prod/slack",
    aws_region="us-west-2"
)
```

### Lambda Environment Configuration

```python
import os
import nui_shared_utils as nui

def lambda_handler(event, context):
    # Configure based on Lambda environment variables
    stage = os.environ.get('STAGE', 'dev')
    
    nui.configure(
        es_host=os.environ.get('ES_HOST'),
        es_credentials_secret=f"{stage}/elasticsearch",
        db_credentials_secret=f"{stage}/database", 
        slack_credentials_secret=f"{stage}/slack"
    )
    
    # Use configured clients
    slack = nui.SlackClient()
    # ... rest of Lambda logic
```

## Configuration Validation

### Checking Configuration

```python
import nui_shared_utils as nui

# Get configuration and check values
config = nui.get_config()
print("Configuration:")
for key, value in config.to_dict().items():
    print(f"  {key}: {value}")

# Test secret access
try:
    es_creds = nui.get_elasticsearch_credentials()
    print("Elasticsearch credentials: OK")
except Exception as e:
    print(f"Elasticsearch credentials: ERROR - {e}")
```

### Configuration Debug Mode

```python
import nui_shared_utils as nui
import json

# Enable debug logging for configuration issues
config = nui.get_config()
print(json.dumps(config.to_dict(), indent=2))

# Test each integration
integrations = [
    ("Elasticsearch", lambda: nui.get_elasticsearch_credentials()),
    ("Database", lambda: nui.get_database_credentials()),
    ("Slack", lambda: nui.get_slack_credentials()),
]

for name, test_func in integrations:
    try:
        test_func()
        print(f"{name}: Configuration OK")
    except Exception as e:
        print(f"{name}: Configuration ERROR - {e}")
```

## Best Practices

1. **Use Environment Variables in Lambda**: Set configuration via Lambda environment variables
2. **Separate Secrets by Environment**: Use prefixes like `dev/`, `staging/`, `prod/`
3. **Validate Configuration Early**: Check configuration during application startup
4. **Use Descriptive Secret Names**: Make secret names self-documenting
5. **Rotate Secrets Regularly**: Implement secret rotation for production environments
6. **Minimize Secret Scope**: Only include necessary fields in secrets
7. **Cache Configuration**: Use the default 300-second secret retrieval TTL or an explicit freshness bound; recreate clients to adopt refreshed credentials
