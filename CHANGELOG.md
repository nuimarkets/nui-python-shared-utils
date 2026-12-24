# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and breaking changes are called out explicitly below, including historical minor releases
that contained them.

## [Unreleased]

### Fixed

- The `powertools_handler` Slack alert shows the error in the channel. The alert carried the
  error only in `text`, and a message with blocks shows its blocks and keeps `text` as the
  notification fallback, so the channel showed the context header (function, account,
  region, log group) and no error. The escaped error now goes in a section block after the
  header, with `verbatim` set so a bare `@here` in an exception message is not a mention.
  The block's exception message, and a service name over 200 characters, are cut to keep
  the section within Slack's 3000-character limit, counted in UTF-16 code units so an emoji
  counts as two; `text` keeps them whole.

### Removed

- The source of the `nui-lambda-shared-utils` redirect distribution (`redirect/`). The published
  2.0.0 stays on PyPI and keeps resolving to `nui-python-shared-utils`; it gets no further releases.
- `SlackClient` no longer looks up the function's deployment age. The lookup read the context
  before it was assigned, so it always gave `"Unknown"`, and no message showed it. With it go
  the `deploy_time` key of the private `_lambda_context` and `_get_deployment_age()`. Messages
  are unchanged, and constructing a client still needs no `lambda:GetFunction` permission.

## [4.1.0] - 2026-12-17

### Added

- Token status check in `require_auth` (and so `check_auth`): after the signature and expiry check, the
  validator asks the token issuer whether the token is still active. `TOKEN_REVOCATION_MODE` turns it on
  (`off`, `shadow`, `enforce`; default `off`, with which `require_auth` behaves as before, with no call, cache
  or token fetch), and `TOKEN_STATUS_URL` names the issuer's status endpoint. An `active` answer is cached in
  the process for at most 30 seconds, so while the issuer answers, `enforce` refuses a token revoked there
  within 30 seconds plus one call, and `shadow` only logs it; a `revoked` answer is kept until a minute past the
  token's expiry, and at least a minute. `TOKEN_REVOCATION_FAIL` (`open`, `closed`; default `open`) decides a
  check that gets no answer, the URL unset included. The validator's own client-credentials token comes from
  `TOKEN_STATUS_TOKEN_URL` with `TOKEN_STATUS_CLIENT_ID` and `TOKEN_STATUS_CLIENT_SECRET`, or a Secrets Manager
  secret named by `TOKEN_STATUS_CREDENTIALS_SECRET`. Both URLs must be `https`, or plain `http` to a loopback
  host. The whole check ends within 2 seconds, follows no redirects and reads at most 1 KB of the answer;
  anything but a 200 with a boolean `active` is `unavailable` and caches nothing, and an outcome that says the
  issuer or the path to it failed pauses calls for 10 seconds. Standard library only. `validate_jwt` is
  unchanged. See
  [the JWT guide](docs/guides/jwt-authentication.md#token-status-check-revocation).

### Changed

- `get_snowflake_credentials`, and the client factories that call it, log a warning naming a
  secret that `SNOWFLAKE_*` environment variables left unread. It fires when no field came from
  the secret, at least one came from the environment, and the secret was named by the
  `secret_name` argument or `SNOWFLAKE_CREDENTIALS_SECRET`. Precedence is unchanged. Unset the
  variables the warning lists to read the secret, or stop naming the secret if they are intended.

## [4.0.0] - 2026-12-16

### Breaking Changes

- `create_snowflake_client()` and `create_async_snowflake_client()` no longer default
  `timezone` to `"Pacific/Auckland"` or `role` to `"NUI_LAMBDA"`. Both default to `None`,
  which leaves them out of the request: Snowflake uses the user's `DEFAULT_ROLE`, and no
  `TIMEZONE` is sent. The SQL API does not document which zone a statement runs in when
  the request sends none, so do not rely on either. The `DEFAULT_TIMEZONE` and
  `DEFAULT_ROLE` constants are removed from `nui_shared_utils.snowflake_client`. To keep
  the 3.x behaviour, pass `timezone="Pacific/Auckland"` and `role="NUI_LAMBDA"` at the
  factory call. A query whose results depend on the session timezone (`CURRENT_DATE`, a
  `TIMESTAMP_LTZ` cast to a date or to text, a zoneless date or timestamp string or naive
  `datetime` parameter compared with a `TIMESTAMP_LTZ` or `TIMESTAMP_TZ` column) should
  pass `timezone=` explicitly either way. A `TIMEZONE` passed through `parameters=` now
  applies when `timezone=` is omitted; in 3.x the default overwrote it.

### Added

- `escape_mrkdwn(value)` escapes `&`, `<` and `>` in a value placed in Slack `mrkdwn`, so
  text the caller does not control (an exception message, a request header, a name a
  customer typed) cannot post `<!channel>`, user or channel references, or links whose
  label hides their target. It leaves `*`, `_`, `~` and backticks formatting, and in block
  text Slack still turns a bare `@here` into a mention unless the text object sets
  `"verbatim": true`; the Slack integration guide covers both. Exported from
  `nui_shared_utils`, and imports nothing, so it works without timezone data.

### Changed

- When env credentials win over a named secret, every `BaseClient` subclass (the database,
  Elasticsearch and Slack clients, and a consumer's own) and the `get_database_credentials`,
  `get_elasticsearch_credentials` and `get_slack_credentials` helpers log a warning naming the
  ignored secret. A secret counts as named when it comes from the `secret_name` argument or a
  secret-name environment variable such as `DB_CREDENTIALS_SECRET`; a name set with
  `configure(...)` does not warn. Precedence is unchanged: env credentials still win. Unset
  them to read the secret, or stop naming the secret if the env credentials are intended.

### Fixed

- The `powertools_handler` Slack alert escapes the service name, exception type, exception
  message and function name, so an exception quoting upstream text shows it as typed.

## [3.0.1] - 2026-12-02

### Fixed

- Pooled MySQL returns that pass their rollback and health check close idle connections
  past their expiry in every pool, so after a credential rotation the previous credentials'
  idle connections close at the first such return past their `pool_recycle` age and their
  pool is removed, instead of staying open until MySQL's `wait_timeout`. Connections
  pooled with recycling disabled have no expiry and still stay until `wait_timeout`. Each
  idle connection expires on the `pool_recycle` of the client that returned it, or earlier
  at a borrowing client's own `pool_recycle`. Pool entries carry that deadline as
  `expires_at` (`None` when recycling is disabled), and `get_pool_stats()` no longer lists
  pools the cleanup removed, so `total_pools` drops with them.

## [3.0.0] - 2026-11-27

### Breaking Changes

- `DatabaseClient.query()` and `PostgreSQLClient.query()` raise the original exception
  on connection, execution or fetch failures after logging it. Callers must handle errors
  explicitly instead of treating failures as an empty result. Successful results keep
  their existing shapes, including MySQL's empty tuple and PostgreSQL's empty list.
  See [database error handling](docs/getting-started/quickstart.md#2-database-operations)
  for a migration example.
- Pooled `DatabaseClient.get_connection()` borrowers must commit their writes before the
  context exits. The pool rolls back unfinished transactions on return, so writes that
  previously reached the database through a later borrower's commit are now discarded.
  `execute()` and `bulk_insert()` still commit their successful writes.
- `get_pool_stats()` pool keys are opaque per-process identifiers instead of
  `host:port_database` strings; read connection details from
  `DatabaseClient.get_connection_info()`. Explicit MySQL credentials must give text
  fields as `str`, `bytes`, `bytearray` or `None` and `port` as an integer or `None`;
  other types raise `TypeError` at construction.
- The installed `slack-channel-setup` executable takes the documented setup options
  directly, such as `slack-channel-setup --config channels.yaml`. The nested
  `slack-channel-setup slack setup-channels ...` form no longer works: drop the
  `slack setup-channels` prefix. Python callers keep the grouped route through
  `cli(["slack", "setup-channels", ...])`, and both commands report the installed
  package version.
- Cached secret retrievals expire after 300 seconds by default, where 2.x kept the
  first retrieval for the life of the process. The first `get_secret()` call at or
  after expiry fetches from AWS again, and a failed fetch raises instead of returning
  the cached value. This reaches `get_jwt_public_key()` and the `get_*_credentials`
  helpers, which use the default: a warm Lambda that looks up its key per request now
  calls Secrets Manager every five minutes and must handle a failed lookup. To keep a
  value for longer, fetch it once and hold it; clients and previously fetched keys
  keep their credentials. `get_secret()` takes keyword-only `ttl_seconds` and
  `force_refresh` to set the bound per call.

### Added

- Keyword-only `connect_timeout` and `read_timeout` on `DatabaseClient`, with the existing
  10-second and 30-second defaults. `read_timeout=None` disables the MySQL read limit.
  Pooled MySQL connections are separated by timeout settings.
- Keyword-only `connect_timeout` on `PostgreSQLClient`, with the existing 5-second
  default. PostgreSQL has no socket `read_timeout` option on this client.

### Fixed

- MySQL pooled connections roll back unfinished transactions before reuse, including
  SELECT-only transactions, and close if cleanup fails. Pool identities separate
  users, passwords and connection settings without exposing credentials in diagnostics.
  Clients snapshot connection credentials at construction, and recycling measures
  connection age from creation rather than the most recent return to the pool.
- JWT validation rejects malformed compact encodings, non-object headers and payloads,
  and present `exp`/`nbf` values that are not finite numbers. These tokens follow the
  existing authentication error and 401 paths; absent optional time claims and the
  30-second clock-skew tolerance remain supported.
- `MetricsPublisher.flush()` removes each acknowledged batch before sending the next,
  so retrying a partial failure preserves pending samples without resending successful
  batches. A lost response can still cause duplicate samples on retry.
- `SlackClient` logs a warning, once per client, when it renders a Lambda header with no
  AWS account context, naming `set_handler_context(context)` and `powertools_handler` as
  the fixes. The header itself is unchanged.

## [2.7.0] - 2026-11-25

### Added

- `SlackBlockBuilder.build_messages()` returns all blocks in ordered chunks of up to
  50 for sending continuation messages.
- `ChannelCreator.setup_channel(definition)` exposes single-channel setup, including
  bot membership, configuration, invitations, welcome messages, and pacing.

### Fixed

- `SlackBlockBuilder.build()` logs a warning when it omits blocks beyond the first 50.
- Slack channel setup through the CLI observes the same one-second delay as batch setup.

### Deprecated

- `RetryableOperationMixin` is deprecated: its `execute_with_retry()` method emits a
  `DeprecationWarning` on use. Use the public `with_retry` decorator directly instead.
  The mixin stays in the public API until 3.0 at the earliest. Callers that treat
  `DeprecationWarning` as an error must migrate first, since the warning raises before
  the operation runs.

## [2.6.0] - 2026-11-18

### Fixed

- Lambda loggers respect the configured log level by disabling DEBUG sampling by default.
  Set `POWERTOOLS_LOGGER_SAMPLE_RATE` to opt into sampling.
- `SlackClient` instances without explicit handler context inherit the current
  `powertools_handler` invocation's account when rendering Lambda or local headers. Reused
  clients resolve the current invocation; inherited context expires on exit even in copied
  execution contexts, and nested calls restore their caller's context.
- Assigning `get_config().es_host` gives the host explicit config priority above a credentials
  host and below host environment variables or the client's `host` argument. Assigning `None`
  (or deleting the attribute) resets it to the current environment/default value and removes
  explicit priority. Writing back a saved or default string counts as an explicit assignment.
- `DatabaseClient` fetches Secrets Manager credentials without rechecking environment variables
  after selecting the store tier, matching `PostgreSQLClient`. The public
  `get_database_credentials` helper keeps its environment-first behavior.

## [2.5.1] - 2026-11-17

### Fixed

- The separate `nui-lambda-validation` build-time tool enforces declared offline pytest
  plugins and runs verification against the recorded Lambda image. This release changes
  `tools/` only; the runtime wheel is unchanged.

## [2.5.0] - 2026-11-14

### Added

- `nui-lambda-validation`, a separate build-time distribution under `tools/`, validates
  Lambda artifacts, dependency closure, native extensions and offline runtime behavior.
  It is excluded from this package's wheel and source distribution.

## [2.4.2] - 2026-11-09

### Changed

This patch release includes a breaking credential-resolution change.

- **BREAKING**: `get_database_credentials` and `get_slack_credentials` check environment
  variables before Secrets Manager, matching `DatabaseClient`, `SlackClient` and
  `get_elasticsearch_credentials`. With `DB_HOST` and `DB_PASSWORD` set, or `SLACK_BOT_TOKEN`
  set, they return the env values (MySQL defaults for unset `DB_PORT`, `DB_USERNAME`,
  `DB_DATABASE`) and make no AWS call, even when a `secret_name` is passed, and they no longer
  raise for a missing secret name in that case. A caller that reads a second database or
  workspace through `get_database_credentials("<other secret>")` or
  `get_slack_credentials("<other secret>")` while the `DB_*` or `SLACK_BOT_TOKEN` env vars
  describe the first gets the first; read that secret with `get_secret` and map its fields.
- `ElasticsearchClient` reads the `host` field of its resolved credentials. Host order on the
  client and `get_elasticsearch_credentials` is: `host` argument (client only), `ES_HOST` or
  `ELASTICSEARCH_HOST`, a host set with `configure(es_host=...)`, the credentials' `host`, then
  `localhost:9200`. A client built from a secret that carries a host, with neither `ES_HOST` nor
  `configure(es_host=...)` set, connects to that host instead of `localhost:9200`. The helper
  appends `:9200` to any host that is not a URL and names no port, including one that starts
  with `http` (`httpd-es`), as the client does.
- `ElasticsearchClient` and `SlackClient` add the normalised fields the helpers return to
  credentials fetched from Secrets Manager (`host`/`username`/`password`, and
  `bot_token`/`webhook_url`), keeping the secret's other keys. A legacy `token` field is used
  when `bot_token` is missing, null or empty; the helper used to keep a null or empty
  `bot_token`. `SlackClient.credentials` from env vars always carries a `webhook_url` key,
  `None` when `SLACK_WEBHOOK_URL` is unset.

- Powertools docstring and guide examples use generic service and namespace names
  (`order-processor`, `Ecommerce/Orders`) instead of internal repo names. Docs only, no
  behaviour change.

### Fixed

- `PostgreSQLClient` given a secret with no `port` or `database` fills PostgreSQL defaults
  (`5432`, `postgres`) instead of the MySQL ones (`3306`, `app`).
- Optional-import and database pool-cleanup tests exercise their production paths;
  unused pool-cleanup code and unconditional placeholder tests are removed.

## [2.4.1] - 2026-10-23

### Changed

- **BREAKING**: require Python 3.10 or newer. Python 3.9 is no longer supported or included
  in CI test matrices. The legacy redirect's source was raised to match, but no redirect
  release carried it: the published `nui-lambda-shared-utils` 2.0.0 still declares Python 3.9.

### Fixed

- Use canonical IANA names `America/New_York` and `America/Los_Angeles` for US timezone
  constants and option labels, so importing timezone utilities and Slack formatting works
  on systems without legacy timezone links.

## [2.4] - 2026-10-20

### Added

- Add an opt-in `reraise_exceptions` parameter to `powertools_handler`. When enabled,
  handler failures are logged and alerted before the original exception is re-raised so
  stream and asynchronous event sources can apply their configured failure handling.
  The default remains the existing 500 response, while SQS events continue to re-raise
  unconditionally.

## [2.3] - 2026-10-12

### Fixed

- `powertools_handler` re-raises exceptions for SQS event-source mappings after logging and
  alerting, so failed batches are redelivered and can reach a configured DLQ instead of
  being acknowledged by the wrapper's 500 response.

## [2.2] - 2026-09-14

### Added

- Add response-returning Slack write methods (`post_message`, `post_thread_reply`,
  `post_update`, and `post_file`) for callers that need message timestamps, channel IDs,
  or the raw upload response. The existing bool-returning `send_*` methods retain their
  error-swallowing behavior.
- Add `SentMessage` as the result type for posted messages and thread replies.

### Changed

- `send_file` and `post_file` accept bytes and can upload into a thread with `thread_ts`.

## [2.1] - 2026-08-03

### Changed

- **BREAKING**: replace `pytz` with the standard-library `zoneinfo` API and remove `pytz`
  from the base dependencies. Code importing timezone constants must replace `.localize()`
  with `tzinfo=...`, passing `fold=1` for repeated wall times where the old `is_dst=False`
  default mattered, and replace `.zone` with `.key`. Declare `pytz` directly if application
  code still imports it. The `[timezone]` extra supplies `tzdata` for minimal images without
  a system IANA database.
- Allow Elasticsearch client majors 7.17, 8.x, and 9.x through the `[elasticsearch]` and
  `all` extras. See
  [ADR-007](docs/decisions/ADR-007-elasticsearch-client-version-range.md).

### Fixed

- Send Elasticsearch search `size` inside a copied request body, avoiding caller-dict
  mutation and duplicate-value errors on client majors 8.x and 9.x.
- Return a plain `list` from `ElasticsearchClient.get_indices_info()` on every supported
  Elasticsearch client major.
- Make no-argument `slack_formatter.format_nz_time()` independent of the host timezone.

### Added

- Add an Elasticsearch compatibility test matrix for client majors 7.17, 8.x, and 9.x.
- Add ADRs covering Elasticsearch version support and the move to `zoneinfo`.

## [2.0] - 2026-07-13

### Removed

- **BREAKING**: the `nui_lambda_shared_utils` import shim. Import from `nui_shared_utils` instead (`from nui_shared_utils import ...`). The shim forwarded to `nui_shared_utils` with a `DeprecationWarning` since the 1.3.1 import-root rename and was always slated for removal in 2.0.0.
  - The old distribution name still installs: `pip install nui-lambda-shared-utils` continues to resolve via the redirect package (which depends on `nui-python-shared-utils`). Only the old import root is gone.

### Added

- Add ADRs for the package's generic scope, lazy integrations, credential precedence,
  explicit Secrets Manager region resolution, and Snowflake SQL API choice.

## [1.6.0] - 2026-07-13

### Added

- Add a backend-neutral structured logging field registry, request-scoped Powertools and
  stdlib binders, binding helpers, field validation, and recursive payload redaction.
- Add the structured logging contract guide and ADR-001.

## [1.5.0] - 2026-07-02

### Added

- Add optional `unfurl_links` and `unfurl_media` controls to `SlackClient.send_message`.
  Unset values preserve Slack's existing defaults.

## [1.4.1] - 2026-06-29

### Fixed

- Replace the Snowflake extra's direct Git dependency with the published
  `snowflake-sql-api>=0.1.1,<0.2.0` range so PyPI accepts the package metadata.

## [1.4.0] - 2026-06-29

### Added

- Add the pure-Python Snowflake SQL API client behind the optional `[snowflake]` extra,
  including sync and async factories, key-pair credential resolution, query logging, and
  offline tests.
- Add a generic Anthropic client helper behind the optional `[llm]` extra, with API-key and
  Bedrock authentication, forced tool-use calls, and text calls.
- Add Snowflake and LLM integration guides.

### Changed

- **BREAKING**: resolve the Secrets Manager region from the boto3 session, `AWS_REGION`, or
  `AWS_DEFAULT_REGION`, and fail explicitly instead of silently defaulting to
  `ap-southeast-2`.

## [1.3.3] - 2026-05-06

### Performance

- Cold-start init for Lambda consumers reduced by ~400ms.
  - `boto3` and `botocore` are no longer imported at module load. They are deferred to first use inside `secrets_helper.get_secret`, `utils.create_aws_client`/`resolve_aws_region`, and `cloudwatch_metrics.MetricsPublisher` (now lazy-constructs its boto3 client on first metric publish).
  - The package `__init__` uses PEP 562 `__getattr__` so submodules (`slack_client`, `es_client`, `db_client`, `jwt_auth`, `powertools_helpers`, etc.) only load when their attributes are first accessed. `import nui_shared_utils` is ~10ms, down from ~700ms+.
- Public API is unchanged. Optional integrations still resolve to `None` when their backing dependency is not installed (matching the previous behaviour).

### Added

- `scripts/bench_imports.py` for measuring `python -X importtime` cumulative cost across common entry points.
- `tests/test_lazy_imports.py` regression tests (boto3 must not appear in `sys.modules` after a bare package import or after importing `jwt_auth`/`powertools_helpers`).

## [1.3.2] - 2026-04-10

### Fixed

- `get_elasticsearch_credentials()` now checks env vars (`ES_PASSWORD`/`ES_PASS`) before Secrets Manager, aligning with `BaseServiceClient` credential precedence
- `ESClient._resolve_credentials_from_env()` accepts both `ES_PASSWORD`/`ES_USERNAME` and `ES_PASS`/`ES_USER` conventions

## [1.3.1] - 2026-04-05

### Changed

- Renamed internal import from `nui_lambda_shared_utils` to `nui_shared_utils`

## [1.3.0] - 2026-04-05

### Changed

- Renamed PyPI package from `nui-lambda-shared-utils` to `nui-python-shared-utils`
- Added explicit license field for twine 6.x compatibility
- Updated CI publish workflow for new package name and tag pattern

## [1.0.0 - 1.2.3] - 2025-11 to 2026-03

### Added

- **Log Processors Module** - `log_processors` for Kinesis/CloudWatch log extraction
- **AWS Powertools Integration** - `powertools_helpers` module with `get_powertools_logger()` and `powertools_handler()`
- **JWT Authentication** - RS256 token validation for API Gateway Lambdas
- **Slack Block Kit improvements** - Enhanced block builder patterns
- **`slack-channel-setup` CLI tool** for Slack workspace automation
- `service_name` parameter to `SlackClient` for custom display names
- `[powertools]` optional dependency group
- Streaming bulk operations for Elasticsearch
- Environment-based credential resolution in `BaseServiceClient`
- Pass-through account names support

### Changed

- Rebranded as generic production-ready package (not NUI-specific)
- Improved Slack Lambda header formatting (cleaner 2-line layout)
- Documentation reorganization and expansion

### Breaking Changes

- Removed `SERVICE_EMOJI` from public API exports
- Removed `get_entity_stats()` and `get_record_stats()` from `DatabaseClient`
- `format_currency()` now requires explicit currency parameter

## [0.0.6] - 2025-11-16

### Added

- Configuration YAML support for account info
- RabbitMQ integration utilities

### Changed

- Enhanced configuration system

## [0.0.5] - 2025-09-29

### Added

- Comprehensive test improvements
- Better test coverage across modules

### Fixed

- Various test fixes and improvements

## [0.0.4] - 2025-09-05

### Changed

- Minor improvements and fixes

## [0.0.3] - 2025-09-05

### Changed

- Initial improvements

## [0.0.2] - 2025-09-05

### Added

- Initial package structure
- Core client implementations (Slack, Elasticsearch, Database)
- Metrics publishing utilities
- Error handling decorators
- Timezone utilities for NZ timezone handling

## [0.0.1] - 2025-09-05

### Added

- Initial release
- Basic project structure
- Python package configuration

[Unreleased]: https://github.com/nuimarkets/nui-python-shared-utils/compare/4.1.0...HEAD
[4.1.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/4.0.0...4.1.0
[4.0.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/3.0.1...4.0.0
[3.0.1]: https://github.com/nuimarkets/nui-python-shared-utils/compare/3.0.0...3.0.1
[3.0.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.7.0...3.0.0
[2.7.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.6.0...2.7.0
[2.6.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.5.1...2.6.0
[2.5.1]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.5.0...2.5.1
[2.5.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.4.2...2.5.0
[2.4.2]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.4.1...2.4.2
[2.4.1]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.4...2.4.1
[2.4]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.3...2.4
[2.3]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.2...2.3
[2.2]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.1...2.2
[2.1]: https://github.com/nuimarkets/nui-python-shared-utils/compare/2.0...2.1
[2.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.6.0...2.0
[1.6.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.5.0...1.6.0
[1.5.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.4.1...1.5.0
[1.4.1]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.4.0...1.4.1
[1.4.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.3.3...1.4.0
[1.3.3]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.3.2...1.3.3
[1.3.2]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.3.1...1.3.2
[1.3.1]: https://github.com/nuimarkets/nui-python-shared-utils/compare/1.3.0...1.3.1
[1.3.0]: https://github.com/nuimarkets/nui-python-shared-utils/compare/0.0.6...1.3.0
[0.0.6]: https://github.com/nuimarkets/nui-python-shared-utils/compare/0.0.5...0.0.6
[0.0.5]: https://github.com/nuimarkets/nui-python-shared-utils/compare/0.0.4...0.0.5
[0.0.4]: https://github.com/nuimarkets/nui-python-shared-utils/compare/0.0.3...0.0.4
[0.0.3]: https://github.com/nuimarkets/nui-python-shared-utils/compare/0.0.2...0.0.3
[0.0.2]: https://github.com/nuimarkets/nui-python-shared-utils/compare/0.0.1...0.0.2
[0.0.1]: https://github.com/nuimarkets/nui-python-shared-utils/releases/tag/0.0.1
