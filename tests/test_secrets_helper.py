"""
Tests for secrets_helper module.
"""

import logging

import pytest
import json
import os
from unittest.mock import patch, Mock
from botocore.exceptions import ClientError
from nui_shared_utils import secrets_helper


class TestGetSecret:
    """Tests for get_secret function."""

    def test_get_secret_success(self, mock_secrets_manager):
        """Test successful secret retrieval."""
        result = secrets_helper.get_secret("test-secret")

        assert result == {
            "username": "test_user",
            "password": "test_pass",
            "host": "test_host",
            "port": 3306,
            "database": "test_db",
        }
        mock_secrets_manager.get_secret_value.assert_called_once_with(SecretId="test-secret")

    @pytest.mark.unit
    def test_get_secret_uses_aws_region_when_session_region_missing(self, mock_boto3_session, mock_secrets_manager):
        """Test AWS_REGION fallback when boto3 session has no region."""
        mock_boto3_session.region_name = None

        with patch.dict(os.environ, {"AWS_REGION": "eu-west-1"}, clear=True):
            secrets_helper.get_secret("test-secret")

        mock_boto3_session.client.assert_called_once_with(service_name="secretsmanager", region_name="eu-west-1")

    @pytest.mark.unit
    def test_get_secret_requires_region_when_session_and_env_missing(self, mock_boto3_session):
        """Test clear error when no Secrets Manager region is configured."""
        mock_boto3_session.region_name = None

        with patch.dict(os.environ, {}, clear=True):
            with pytest.raises(Exception) as exc_info:
                secrets_helper.get_secret("test-secret")

        assert "AWS region not configured for Secrets Manager lookup" in str(exc_info.value)
        mock_boto3_session.client.assert_not_called()

    def test_get_secret_cached(self, mock_secrets_manager):
        """Test that secrets are cached after first retrieval."""
        # First call
        result1 = secrets_helper.get_secret("test-secret")
        # Second call should use cache
        result2 = secrets_helper.get_secret("test-secret")

        assert result1 == result2
        # Should only call AWS once
        assert mock_secrets_manager.get_secret_value.call_count == 1

    def test_get_secret_binary(self, mock_secrets_manager):
        """Test retrieving binary secret."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretBinary": json.dumps({"key": "value"}).encode("utf-8")
        }

        result = secrets_helper.get_secret("binary-secret")
        assert result == {"key": "value"}

    def test_get_secret_not_found(self, mock_secrets_manager):
        """Test handling of non-existent secret."""
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "ResourceNotFoundException"}}, "GetSecretValue"
        )

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("missing-secret")

        assert "Secret missing-secret not found" in str(exc_info.value)

    def test_get_secret_decryption_failure(self, mock_secrets_manager):
        """Test handling of decryption failure."""
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "DecryptionFailureException"}}, "GetSecretValue"
        )

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("encrypted-secret")

        assert "Cannot decrypt secret encrypted-secret" in str(exc_info.value)

    def test_get_secret_internal_error(self, mock_secrets_manager):
        """Test handling of internal service error."""
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "InternalServiceErrorException"}}, "GetSecretValue"
        )

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("test-secret")

        assert "Internal service error retrieving test-secret" in str(exc_info.value)

    def test_get_secret_invalid_parameter(self, mock_secrets_manager):
        """Test handling of invalid parameter."""
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "InvalidParameterException"}}, "GetSecretValue"
        )

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("test-secret")

        assert "Invalid parameter for test-secret" in str(exc_info.value)

    def test_get_secret_invalid_request(self, mock_secrets_manager):
        """Test handling of invalid request."""
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "InvalidRequestException"}}, "GetSecretValue"
        )

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("test-secret")

        assert "Invalid request for test-secret" in str(exc_info.value)

    def test_get_secret_unknown_error(self, mock_secrets_manager):
        """Test handling of unknown AWS error."""
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "UnknownError"}}, "GetSecretValue"
        )

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("test-secret")

        assert "Error retrieving secret test-secret: UnknownError" in str(exc_info.value)

    def test_get_secret_unexpected_error(self, mock_secrets_manager):
        """Test handling of non-AWS errors."""
        mock_secrets_manager.get_secret_value.side_effect = ValueError("Unexpected error")

        with pytest.raises(Exception) as exc_info:
            secrets_helper.get_secret("test-secret")

        assert "Unexpected error retrieving secret test-secret" in str(exc_info.value)


@pytest.mark.unit
class TestSecretFreshness:
    @pytest.fixture
    def clock(self):
        with patch("time.monotonic", return_value=100) as clock:
            yield clock

    def test_default_cache_expires_at_300_seconds(self, mock_secrets_manager, clock):
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 1}'}
        assert secrets_helper.get_secret("rotating") == {"version": 1}
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 2}'}
        clock.return_value = 399.999
        assert secrets_helper.get_secret("rotating") == {"version": 1}
        clock.return_value = 400
        assert secrets_helper.get_secret("rotating") == {"version": 2}
        assert mock_secrets_manager.get_secret_value.call_count == 2

    def test_explicit_refresh_updates_value_and_age(self, mock_secrets_manager, clock):
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 1}'}
        secrets_helper.get_secret("rotating")
        clock.return_value = 150
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 2}'}
        assert secrets_helper.get_secret("rotating", force_refresh=True) == {"version": 2}
        clock.return_value = 449.999
        assert secrets_helper.get_secret("rotating") == {"version": 2}
        clock.return_value = 450
        secrets_helper.get_secret("rotating")
        assert mock_secrets_manager.get_secret_value.call_count == 3

    def test_zero_ttl_bypasses_reads_and_refreshes_shared_entry(self, mock_secrets_manager, clock):
        mock_secrets_manager.get_secret_value.side_effect = [
            {"SecretString": '{"version": 1}'},
            {"SecretString": '{"version": 2}'},
            {"SecretString": '{"version": 3}'},
        ]
        assert secrets_helper.get_secret("rotating") == {"version": 1}
        assert secrets_helper.get_secret("rotating", ttl_seconds=0) == {"version": 2}
        assert secrets_helper.get_secret("rotating", ttl_seconds=0) == {"version": 3}
        assert secrets_helper.get_secret("rotating") == {"version": 3}
        assert mock_secrets_manager.get_secret_value.call_count == 3

    @pytest.mark.parametrize("populate_ttl, later_ttl", [(1000, 5), (5, 1000)])
    def test_current_callers_ttl_uses_actual_retrieval_age(self, mock_secrets_manager, clock, populate_ttl, later_ttl):
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 1}'}
        secrets_helper.get_secret("rotating", ttl_seconds=populate_ttl)
        clock.return_value = 106
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 2}'}
        expected = 2 if later_ttl == 5 else 1
        assert secrets_helper.get_secret("rotating", ttl_seconds=later_ttl) == {"version": expected}
        clock.return_value = 111
        assert secrets_helper.get_secret("rotating", ttl_seconds=5) == {"version": 2}
        assert mock_secrets_manager.get_secret_value.call_count == (3 if later_ttl == 5 else 2)

    @pytest.mark.parametrize("ttl", [-1, True, False, float("nan"), float("inf"), float("-inf"), "300", None])
    def test_invalid_ttl_rejected_before_aws(self, mock_boto3_session, clock, ttl):
        with pytest.raises(ValueError, match="ttl_seconds"):
            secrets_helper.get_secret("rotating", ttl_seconds=ttl)
        mock_boto3_session.client.assert_not_called()

    @pytest.mark.parametrize("refresh", [None, 0, 1, "true"])
    def test_invalid_refresh_rejected_before_aws(self, mock_boto3_session, clock, refresh):
        with pytest.raises(ValueError, match="force_refresh"):
            secrets_helper.get_secret("rotating", force_refresh=refresh)
        mock_boto3_session.client.assert_not_called()

    @pytest.mark.parametrize("options", [{}, {"force_refresh": True}, {"ttl_seconds": 0}])
    def test_failed_retrieval_does_not_serve_or_retimestamp_old_value(self, mock_secrets_manager, clock, options):
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 1}'}
        secrets_helper.get_secret("rotating")
        clock.return_value = 400
        mock_secrets_manager.get_secret_value.side_effect = ClientError(
            {"Error": {"Code": "InternalServiceErrorException"}}, "GetSecretValue"
        )
        for _ in range(2):
            with pytest.raises(Exception, match="Internal service error"):
                secrets_helper.get_secret("rotating", **options)
        assert mock_secrets_manager.get_secret_value.call_count == 3
        mock_secrets_manager.get_secret_value.side_effect = None
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 2}'}
        assert secrets_helper.get_secret("rotating") == {"version": 2}

    def test_failed_explicit_refresh_surfaces_even_before_expiry(self, mock_secrets_manager, clock):
        secrets_helper.get_secret("rotating")
        mock_secrets_manager.get_secret_value.side_effect = ValueError("retrieval failed")
        clock.return_value = 101
        with pytest.raises(Exception, match="retrieval failed"):
            secrets_helper.get_secret("rotating", force_refresh=True)

    def test_binary_secret_refreshes_at_custom_ttl(self, mock_secrets_manager, clock):
        mock_secrets_manager.get_secret_value.return_value = {"SecretBinary": b'{"version": 1}'}
        assert secrets_helper.get_secret("binary", ttl_seconds=2.5) == {"version": 1}
        clock.return_value = 102.5
        mock_secrets_manager.get_secret_value.return_value = {"SecretBinary": b'{"version": 2}'}
        assert secrets_helper.get_secret("binary", ttl_seconds=2.5) == {"version": 2}

    def test_clear_cache_removes_freshness_and_value(self, mock_secrets_manager, clock):
        secrets_helper.get_secret("rotating")
        secrets_helper.clear_cache()
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": '{"version": 2}'}
        assert secrets_helper.get_secret("rotating") == {"version": 2}
        assert mock_secrets_manager.get_secret_value.call_count == 2

    def test_retrieval_completion_starts_freshness_age(self, mock_secrets_manager, clock):
        def retrieve(**kwargs):
            clock.return_value = 150
            return {"SecretString": '{"version": 1}'}

        mock_secrets_manager.get_secret_value.side_effect = retrieve
        secrets_helper.get_secret("rotating")
        clock.return_value = 449.999
        secrets_helper.get_secret("rotating")
        assert mock_secrets_manager.get_secret_value.call_count == 1
        clock.return_value = 450
        secrets_helper.get_secret("rotating")
        assert mock_secrets_manager.get_secret_value.call_count == 2

    @pytest.mark.parametrize("options", [{"ttl_seconds": True}, {"ttl_seconds": -1}, {"force_refresh": 1}])
    def test_invalid_options_rejected_even_on_cache_hit(self, mock_secrets_manager, clock, options):
        secrets_helper.get_secret("rotating")
        with pytest.raises(ValueError):
            secrets_helper.get_secret("rotating", **options)
        assert mock_secrets_manager.get_secret_value.call_count == 1


class TestGetDatabaseCredentials:
    """Tests for get_database_credentials function."""

    @pytest.fixture(autouse=True)
    def _clear_credential_env(self, monkeypatch):
        """The helper reads these before Secrets Manager; clear them so the SM path runs."""
        for name in ["DB_HOST", "DB_PASSWORD", "DB_PORT", "DB_USERNAME", "DB_DATABASE"]:
            monkeypatch.delenv(name, raising=False)

    def test_get_database_credentials_success(self, mock_secrets_manager):
        """Test successful database credentials retrieval."""
        result = secrets_helper.get_database_credentials("db-secret")

        assert result == {
            "host": "test_host",
            "port": 3306,
            "username": "test_user",
            "password": "test_pass",
            "database": "test_db",
        }

    def test_get_database_credentials_from_env(self, mock_secrets_manager):
        """Test using environment variable for secret name."""
        with patch.dict("os.environ", {"DB_CREDENTIALS_SECRET": "env-db-secret"}):
            result = secrets_helper.get_database_credentials()

        mock_secrets_manager.get_secret_value.assert_called_with(SecretId="env-db-secret")

    @patch.dict(os.environ, {}, clear=True)  # Clear environment variables
    @patch("nui_shared_utils.secrets_helper.get_config")
    def test_get_database_credentials_no_secret(self, mock_get_config):
        """Test error when no secret name provided."""
        # Mock config to return empty/None secret name
        mock_config = Mock()
        mock_config.db_credentials_secret = None
        mock_get_config.return_value = mock_config

        with pytest.raises(ValueError) as exc_info:
            secrets_helper.get_database_credentials()

        assert "No database secret name provided" in str(exc_info.value)

    def test_get_database_credentials_field_mapping(self, mock_secrets_manager):
        """Test field name normalization."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps(
                {"endpoint": "db.example.com", "user": "dbuser", "password": "dbpass", "dbname": "mydb", "port": "5432"}
            )
        }

        result = secrets_helper.get_database_credentials("db-secret")

        assert result == {
            "host": "db.example.com",
            "port": 5432,
            "username": "dbuser",
            "password": "dbpass",
            "database": "mydb",
        }


class TestGetElasticsearchCredentials:
    """Tests for get_elasticsearch_credentials function."""

    @patch.dict("os.environ", {"ES_HOST": "localhost:9200"}, clear=True)
    def test_get_elasticsearch_credentials_success(self, mock_secrets_manager):
        """Test successful Elasticsearch credentials retrieval."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"username": "elastic", "password": "es_pass"})
        }

        result = secrets_helper.get_elasticsearch_credentials("es-secret")

        assert result == {"host": "localhost:9200", "username": "elastic", "password": "es_pass"}

    def test_get_elasticsearch_credentials_custom_host(self, mock_secrets_manager):
        """Test using custom host from environment."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"username": "elastic", "password": "es_pass"})
        }

        with patch.dict("os.environ", {"ES_HOST": "custom-es.example.com:9200"}):
            result = secrets_helper.get_elasticsearch_credentials("es-secret")

        assert result["host"] == "custom-es.example.com:9200"

    def test_get_elasticsearch_credentials_from_env(self, mock_secrets_manager):
        """Test using environment variable for secret name."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"username": "elastic", "password": "es_pass"})
        }

        with patch.dict("os.environ", {"ES_CREDENTIALS_SECRET": "env-es-secret"}):
            result = secrets_helper.get_elasticsearch_credentials()

        mock_secrets_manager.get_secret_value.assert_called_with(SecretId="env-es-secret")

    @patch.dict(os.environ, {}, clear=True)  # Clear environment variables
    @patch("nui_shared_utils.secrets_helper.get_config")
    def test_get_elasticsearch_credentials_no_secret(self, mock_get_config):
        """Test error when no secret name provided."""
        # Mock config to return empty/None secret name
        mock_config = Mock()
        mock_config.es_credentials_secret = None
        mock_get_config.return_value = mock_config

        with pytest.raises(ValueError) as exc_info:
            secrets_helper.get_elasticsearch_credentials()

        assert "No Elasticsearch secret name provided" in str(exc_info.value)

    @patch.dict(
        "os.environ", {"ES_PASSWORD": "env_pass", "ES_USERNAME": "env_user", "ES_HOST": "env-host:9200"}, clear=True
    )
    def test_get_elasticsearch_credentials_env_vars_first(self, mock_secrets_manager):
        """Env vars take precedence over Secrets Manager."""
        result = secrets_helper.get_elasticsearch_credentials("es-secret")

        assert result == {"host": "env-host:9200", "username": "env_user", "password": "env_pass"}
        mock_secrets_manager.get_secret_value.assert_not_called()

    @patch.dict("os.environ", {"ES_PASS": "env_pass2", "ES_USER": "env_user2", "ES_HOST": "env-host:9200"}, clear=True)
    def test_get_elasticsearch_credentials_short_env_vars(self, mock_secrets_manager):
        """ES_PASS/ES_USER convention also works."""
        result = secrets_helper.get_elasticsearch_credentials()

        assert result == {"host": "env-host:9200", "username": "env_user2", "password": "env_pass2"}
        mock_secrets_manager.get_secret_value.assert_not_called()

    @patch.dict("os.environ", {"ES_PASSWORD": "env_pass"}, clear=True)
    @patch("nui_shared_utils.secrets_helper.get_config")
    def test_get_elasticsearch_credentials_partial_env_vars(self, mock_get_config):
        """Password-only env var works, username defaults to 'elastic'."""
        mock_config = Mock()
        mock_config.es_host = "default-host"
        mock_get_config.return_value = mock_config

        result = secrets_helper.get_elasticsearch_credentials()

        assert result == {"host": "default-host:9200", "username": "elastic", "password": "env_pass"}

    @patch.dict("os.environ", {"ES_PASSWORD": "env_pass", "ES_HOST": "env-host:9200"}, clear=True)
    def test_get_elasticsearch_credentials_env_vars_override_secret_name(self, mock_secrets_manager):
        """Env vars win even when secret_name is explicitly passed."""
        result = secrets_helper.get_elasticsearch_credentials(secret_name="my-specific-secret")

        assert result["password"] == "env_pass"
        mock_secrets_manager.get_secret_value.assert_not_called()


class TestGetSlackCredentials:
    """Tests for get_slack_credentials function."""

    @pytest.fixture(autouse=True)
    def _clear_credential_env(self, monkeypatch):
        """The helper reads these before Secrets Manager; clear them so the SM path runs."""
        for name in ["SLACK_BOT_TOKEN", "SLACK_WEBHOOK_URL"]:
            monkeypatch.delenv(name, raising=False)

    def test_get_slack_credentials_success(self, mock_secrets_manager):
        """Test successful Slack credentials retrieval."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"bot_token": "xoxb-test-token", "webhook_url": "https://hooks.slack.com/test"})
        }

        result = secrets_helper.get_slack_credentials("slack-secret")

        assert result == {"bot_token": "xoxb-test-token", "webhook_url": "https://hooks.slack.com/test"}

    def test_get_slack_credentials_token_field(self, mock_secrets_manager):
        """Test using 'token' field instead of 'bot_token'."""
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": json.dumps({"token": "xoxb-test-token"})}

        result = secrets_helper.get_slack_credentials("slack-secret")

        assert result == {"bot_token": "xoxb-test-token", "webhook_url": None}

    def test_get_slack_credentials_from_env(self, mock_secrets_manager):
        """Test using environment variable for secret name."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"bot_token": "xoxb-test-token"})
        }

        with patch.dict("os.environ", {"SLACK_CREDENTIALS_SECRET": "env-slack-secret"}):
            result = secrets_helper.get_slack_credentials()

        mock_secrets_manager.get_secret_value.assert_called_with(SecretId="env-slack-secret")

    @patch.dict(os.environ, {}, clear=True)  # Clear environment variables
    @patch("nui_shared_utils.secrets_helper.get_config")
    def test_get_slack_credentials_no_secret(self, mock_get_config):
        """Test error when no secret name provided."""
        # Mock config to return empty/None secret name
        mock_config = Mock()
        mock_config.slack_credentials_secret = None
        mock_get_config.return_value = mock_config

        with pytest.raises(ValueError) as exc_info:
            secrets_helper.get_slack_credentials()

        assert "No Slack secret name provided" in str(exc_info.value)


class TestGetApiKey:
    """Tests for get_api_key function."""

    def test_get_api_key_success(self, mock_secrets_manager):
        """Test successful API key retrieval."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"api_key": "test-api-key-123"})
        }

        result = secrets_helper.get_api_key("api-secret")

        assert result == "test-api-key-123"

    def test_get_api_key_custom_field(self, mock_secrets_manager):
        """Test retrieving API key from custom field."""
        mock_secrets_manager.get_secret_value.return_value = {
            "SecretString": json.dumps({"custom_key": "custom-api-key-456"})
        }

        result = secrets_helper.get_api_key("api-secret", key_field="custom_key")

        assert result == "custom-api-key-456"

    def test_get_api_key_missing_field(self, mock_secrets_manager):
        """Test error when key field not found."""
        mock_secrets_manager.get_secret_value.return_value = {"SecretString": json.dumps({"other_field": "value"})}

        with pytest.raises(KeyError) as exc_info:
            secrets_helper.get_api_key("api-secret")

        assert "Field 'api_key' not found in secret api-secret" in str(exc_info.value)


class TestClearCache:
    """Tests for clear_cache function."""

    def test_clear_cache(self, mock_secrets_manager):
        """Test cache clearing functionality."""
        # Populate cache
        secrets_helper.get_secret("test-secret")
        assert "test-secret" in secrets_helper._secrets_cache

        # Clear cache
        secrets_helper.clear_cache()
        assert len(secrets_helper._secrets_cache) == 0

        # Verify next call hits AWS again
        secrets_helper.get_secret("test-secret")
        assert mock_secrets_manager.get_secret_value.call_count == 2


class TestHelperEnvBeforeSecretsManager:
    """The DB and Slack helpers check env vars before Secrets Manager, like the clients."""

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch):
        for name in [
            "DB_HOST",
            "DB_PASSWORD",
            "DB_PORT",
            "DB_USERNAME",
            "DB_DATABASE",
            "SLACK_BOT_TOKEN",
            "SLACK_WEBHOOK_URL",
        ]:
            monkeypatch.delenv(name, raising=False)

    def test_database_helper_uses_env_without_secrets_manager(self, monkeypatch):
        monkeypatch.setenv("DB_HOST", "h")
        monkeypatch.setenv("DB_PASSWORD", "p")
        monkeypatch.setenv("DB_CREDENTIALS_SECRET", "db")
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            result = secrets_helper.get_database_credentials()

        get_secret.assert_not_called()
        assert result == {"host": "h", "port": 3306, "username": "root", "password": "p", "database": "app"}

    def test_slack_helper_uses_env_without_secrets_manager(self, monkeypatch):
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-env")
        monkeypatch.setenv("SLACK_CREDENTIALS_SECRET", "sl")
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            result = secrets_helper.get_slack_credentials()

        get_secret.assert_not_called()
        assert result == {"bot_token": "xoxb-env", "webhook_url": None}

    def test_database_helper_env_needs_no_secret_name(self, monkeypatch):
        monkeypatch.setenv("DB_HOST", "h")
        monkeypatch.setenv("DB_PASSWORD", "p")
        monkeypatch.setenv("DB_PORT", "3307")
        monkeypatch.setenv("DB_USERNAME", "app-user")
        monkeypatch.setenv("DB_DATABASE", "reports")
        monkeypatch.delenv("DB_CREDENTIALS_SECRET", raising=False)
        with patch("nui_shared_utils.secrets_helper.get_config", return_value=Mock(db_credentials_secret=None)):
            result = secrets_helper.get_database_credentials()

        assert result == {"host": "h", "port": 3307, "username": "app-user", "password": "p", "database": "reports"}

    def test_database_helper_host_without_password_uses_secrets_manager(self, monkeypatch):
        monkeypatch.setenv("DB_HOST", "h")
        with patch("nui_shared_utils.secrets_helper.get_secret", return_value={"host": "sm", "password": "x"}) as gs:
            result = secrets_helper.get_database_credentials("db")

        gs.assert_called_once_with("db")
        assert result["host"] == "sm"
        assert result["port"] == 3306

    def test_database_helper_invalid_port_env_raises(self, monkeypatch):
        monkeypatch.setenv("DB_HOST", "h")
        monkeypatch.setenv("DB_PASSWORD", "p")
        monkeypatch.setenv("DB_PORT", "abc")
        with pytest.raises(ValueError, match="DB_PORT must be an integer"):
            secrets_helper.get_database_credentials()

    def test_slack_helper_env_includes_webhook(self, monkeypatch):
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-env")
        monkeypatch.setenv("SLACK_WEBHOOK_URL", "https://hooks.example.com/x")
        monkeypatch.delenv("SLACK_CREDENTIALS_SECRET", raising=False)
        with patch("nui_shared_utils.secrets_helper.get_config", return_value=Mock(slack_credentials_secret=None)):
            result = secrets_helper.get_slack_credentials()

        assert result == {"bot_token": "xoxb-env", "webhook_url": "https://hooks.example.com/x"}

    def test_slack_client_and_helper_agree_on_secret_shape(self):
        from nui_shared_utils.slack_client import SlackClient

        secret = {"token": "xoxb-legacy"}
        with patch("nui_shared_utils.secrets_helper.get_secret", return_value=dict(secret)):
            helper = secrets_helper.get_slack_credentials("sl")
        with (
            patch("nui_shared_utils.base_client.get_secret", return_value=dict(secret)),
            patch("nui_shared_utils.slack_client.WebClient"),
        ):
            client = SlackClient(secret_name="sl")

        assert helper == {"bot_token": "xoxb-legacy", "webhook_url": None}
        assert client.credentials == {"token": "xoxb-legacy", **helper}

    def test_slack_client_keeps_extra_secret_keys(self):
        from nui_shared_utils.slack_client import SlackClient

        secret = {"bot_token": "xoxb-1", "signing_secret": "s", "app_token": "xapp-1"}
        with (
            patch("nui_shared_utils.base_client.get_secret", return_value=dict(secret)),
            patch("nui_shared_utils.slack_client.WebClient"),
        ):
            client = SlackClient(secret_name="sl")

        assert client.credentials == {**secret, "webhook_url": None}

    def test_database_client_and_helper_agree_on_env(self, monkeypatch):
        from nui_shared_utils.db_client import DatabaseClient

        monkeypatch.setenv("DB_HOST", "h")
        monkeypatch.setenv("DB_PASSWORD", "p")

        assert DatabaseClient().credentials == secrets_helper.get_database_credentials()

    @pytest.mark.parametrize("bot_token", [None, ""])
    def test_slack_empty_bot_token_falls_back_to_legacy_token(self, bot_token):
        from nui_shared_utils.slack_client import SlackClient

        secret = {"bot_token": bot_token, "token": "xoxb-legacy"}
        with patch("nui_shared_utils.secrets_helper.get_secret", return_value=dict(secret)):
            helper = secrets_helper.get_slack_credentials("sl")
        with (
            patch("nui_shared_utils.base_client.get_secret", return_value=dict(secret)),
            patch("nui_shared_utils.slack_client.WebClient") as web_client,
        ):
            SlackClient(secret_name="sl")

        assert helper["bot_token"] == "xoxb-legacy"
        web_client.assert_called_once_with(token="xoxb-legacy")

    def test_helpers_ignore_secret_name_when_env_credentials_set(self, monkeypatch):
        monkeypatch.setenv("DB_HOST", "env-db")
        monkeypatch.setenv("DB_PASSWORD", "p")
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-env")
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            db = secrets_helper.get_database_credentials("other-db")
            slack = secrets_helper.get_slack_credentials("other-workspace")

        get_secret.assert_not_called()
        assert db["host"] == "env-db"
        assert slack["bot_token"] == "xoxb-env"


class TestWarnWhenNamedSecretIgnored:
    """Env credentials keep precedence, and a secret named alongside them is reported, not silently dropped."""

    LOGGER = "nui_shared_utils.secrets_helper"

    # Every variable that can trigger env credentials or name a secret, per service.
    ENV_NAMES = [
        "DB_HOST",
        "DB_PASSWORD",
        "DB_PORT",
        "DB_USERNAME",
        "DB_DATABASE",
        "DB_CREDENTIALS_SECRET",
        "DBCREDENTIALS_SECRET",
        "DATABASE_CREDENTIALS_SECRET",
        "ES_PASSWORD",
        "ES_PASS",
        "ES_USERNAME",
        "ES_USER",
        "ES_HOST",
        "ELASTICSEARCH_HOST",
        "ES_CREDENTIALS_SECRET",
        "ESCREDENTIALS_SECRET",
        "ELASTICSEARCH_CREDENTIALS_SECRET",
        "SLACK_BOT_TOKEN",
        "SLACK_WEBHOOK_URL",
        "SLACK_CREDENTIALS_SECRET",
        "SLACKCREDENTIALS_SECRET",
    ]

    # helper, env that triggers the env tier, secret-name env vars the helper reads, a valid secret
    SERVICES = {
        "db": (
            "get_database_credentials",
            {"DB_HOST": "env-db", "DB_PASSWORD": "env-db-password"},
            ["DB_CREDENTIALS_SECRET", "DATABASE_CREDENTIALS_SECRET"],
            {"host": "secret-db", "username": "u", "password": "secret-db-password"},
        ),
        "es": (
            "get_elasticsearch_credentials",
            {"ES_PASSWORD": "env-es-password"},
            ["ES_CREDENTIALS_SECRET", "ELASTICSEARCH_CREDENTIALS_SECRET"],
            {"host": "secret-es:9200", "username": "u", "password": "secret-es-password"},
        ),
        "slack": (
            "get_slack_credentials",
            {"SLACK_BOT_TOKEN": "xoxb-env"},
            ["SLACK_CREDENTIALS_SECRET"],
            {"bot_token": "xoxb-secret"},
        ),
    }

    # The clients also read the compact {PREFIX}CREDENTIALS_SECRET form; the helpers do not.
    CLIENT_SECRET_VARS = {
        "db": ["DB_CREDENTIALS_SECRET", "DBCREDENTIALS_SECRET", "DATABASE_CREDENTIALS_SECRET"],
        "es": ["ES_CREDENTIALS_SECRET", "ESCREDENTIALS_SECRET", "ELASTICSEARCH_CREDENTIALS_SECRET"],
        "slack": ["SLACK_CREDENTIALS_SECRET", "SLACKCREDENTIALS_SECRET"],
    }

    @pytest.fixture(autouse=True)
    def _clean_env(self, monkeypatch, caplog):
        for name in self.ENV_NAMES:
            monkeypatch.delenv(name, raising=False)
        self._fresh_config(monkeypatch)
        caplog.set_level(logging.WARNING, logger=self.LOGGER)

    @staticmethod
    def _fresh_config(monkeypatch):
        """Rebuild the global config on next use, so it reads the env the test just set."""
        monkeypatch.setattr("nui_shared_utils.config._default_config", None)

    @staticmethod
    def _set_env(monkeypatch, env):
        for name, value in env.items():
            monkeypatch.setenv(name, value)

    def _warnings(self, caplog):
        return [r.getMessage() for r in caplog.records if r.name == self.LOGGER and r.levelno == logging.WARNING]

    @pytest.mark.parametrize("service", SERVICES)
    def test_env_wins_over_secret_name_argument_and_warns(self, service, monkeypatch, caplog):
        helper, env, _, _ = self.SERVICES[service]
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            getattr(secrets_helper, helper)("named-secret")

        get_secret.assert_not_called()
        (message,) = self._warnings(caplog)
        assert "secret 'named-secret', named by the secret_name argument" in message
        for value in env.values():
            if "password" in value or value.startswith("xoxb"):
                assert value not in message

    @pytest.mark.parametrize("service,var", [(service, var) for service, spec in SERVICES.items() for var in spec[2]])
    def test_env_wins_over_secret_name_env_var_and_warns_with_the_secret_read_without_env(
        self, service, var, monkeypatch, caplog
    ):
        helper, env, _, secret = self.SERVICES[service]
        named = f"{var.lower()}-secret"
        monkeypatch.setenv(var, named)
        self._set_env(monkeypatch, env)
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            getattr(secrets_helper, helper)()

        get_secret.assert_not_called()
        (message,) = self._warnings(caplog)
        assert f"secret '{named}', named by {var}" in message

        # The remediation holds: without the env credentials this path reads that same secret.
        for name in env:
            monkeypatch.delenv(name)
        with patch("nui_shared_utils.secrets_helper.get_secret", return_value=dict(secret)) as get_secret:
            getattr(secrets_helper, helper)()
        get_secret.assert_called_once_with(named)

    PACKAGE_DEFAULT_SECRETS = {
        "db": "database-credentials",
        "es": "elasticsearch-credentials",
        "slack": "slack-credentials",
    }

    @pytest.mark.parametrize("service", SERVICES)
    def test_helper_ignores_a_secret_variable_it_does_not_read(self, service, monkeypatch, caplog):
        helper, env, _, _ = self.SERVICES[service]
        # The compact form holds the very name the helper resolves to (its default), so only the
        # helper's own variable list, not the value check, keeps the warning from crediting it.
        monkeypatch.setenv(f"{service.upper()}CREDENTIALS_SECRET", self.PACKAGE_DEFAULT_SECRETS[service])
        self._set_env(monkeypatch, env)
        with patch("nui_shared_utils.secrets_helper.get_secret"):
            getattr(secrets_helper, helper)()

        assert self._warnings(caplog) == []

    @pytest.mark.parametrize("service", SERVICES)
    def test_secret_name_without_env_credentials_reads_secret_without_warning(self, service, caplog):
        helper, _, _, secret = self.SERVICES[service]
        with patch("nui_shared_utils.secrets_helper.get_secret", return_value=dict(secret)) as get_secret:
            getattr(secrets_helper, helper)("named-secret")

        get_secret.assert_called_once_with("named-secret")
        assert self._warnings(caplog) == []

    @pytest.mark.parametrize("service", SERVICES)
    def test_env_credentials_with_only_a_config_default_do_not_warn(self, service, monkeypatch, caplog):
        helper, env, _, _ = self.SERVICES[service]
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            getattr(secrets_helper, helper)()

        get_secret.assert_not_called()
        assert self._warnings(caplog) == []

    @pytest.mark.parametrize("named", [False, True])
    # The Elasticsearch helper reads the config for its host unless a host variable is set.
    @pytest.mark.parametrize(
        "service,extra_env",
        [
            ("db", {}),
            ("slack", {}),
            ("es", {"ES_HOST": "env-es:9200"}),
            ("es", {"ELASTICSEARCH_HOST": "env-es:9200"}),
        ],
    )
    def test_env_only_helper_call_leaves_the_global_config_uncreated(
        self, service, extra_env, named, monkeypatch, caplog
    ):
        from nui_shared_utils import config as config_module

        helper, env, secret_vars, _ = self.SERVICES[service]
        if named:
            monkeypatch.setenv(secret_vars[-1], "named-by-env")
        self._set_env(monkeypatch, {**env, **extra_env})
        with patch("nui_shared_utils.secrets_helper.get_secret"):
            getattr(secrets_helper, helper)()

        assert config_module._default_config is None
        assert len(self._warnings(caplog)) == (1 if named else 0)

    def test_env_only_slack_call_does_not_pin_a_later_database_secret(self, monkeypatch):
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-env")
        with patch("nui_shared_utils.secrets_helper.get_secret"):
            secrets_helper.get_slack_credentials()

        monkeypatch.setenv("DATABASE_CREDENTIALS_SECRET", "late-database-secret")
        with patch(
            "nui_shared_utils.secrets_helper.get_secret",
            return_value={"host": "h", "username": "u", "password": "p"},
        ) as get_secret:
            secrets_helper.get_database_credentials()

        get_secret.assert_called_once_with("late-database-secret")

    # A config-chosen secret with a different name in a variable the config also reads: the
    # store tier reads the configured name, so the variable named nothing and must not be credited.
    @pytest.mark.parametrize("path", ["helper", "client"])
    @pytest.mark.parametrize(
        "service,config_key,var",
        [
            ("db", "db_credentials_secret", "DATABASE_CREDENTIALS_SECRET"),
            ("es", "es_credentials_secret", "ELASTICSEARCH_CREDENTIALS_SECRET"),
        ],
    )
    def test_config_chosen_secret_is_not_credited_to_a_variable_holding_another_name(
        self, service, config_key, var, path, monkeypatch, caplog
    ):
        from nui_shared_utils.config import configure

        helper, env, _, _ = self.SERVICES[service]
        monkeypatch.setenv(var, "other-secret")
        self._set_env(monkeypatch, env)
        configure(**{config_key: "cfg-secret"})
        with (
            patch("nui_shared_utils.base_client.get_secret") as base_get_secret,
            patch("nui_shared_utils.secrets_helper.get_secret") as helper_get_secret,
        ):
            if path == "helper":
                getattr(secrets_helper, helper)()
            else:
                self._build_client(service)

        base_get_secret.assert_not_called()
        helper_get_secret.assert_not_called()
        assert self._warnings(caplog) == []

    def _build_client(self, service, **kwargs):
        if service == "db":
            from nui_shared_utils.db_client import DatabaseClient

            return DatabaseClient(**kwargs)
        if service == "es":
            from nui_shared_utils.es_client import ElasticsearchClient

            with patch("nui_shared_utils.es_client.Elasticsearch"):
                return ElasticsearchClient(**kwargs)
        from nui_shared_utils.slack_client import SlackClient

        with patch("nui_shared_utils.slack_client.WebClient"):
            return SlackClient(**kwargs)

    @pytest.mark.parametrize("service", SERVICES)
    def test_client_env_wins_over_secret_name_and_warns(self, service, monkeypatch, caplog):
        _, env, _, _ = self.SERVICES[service]
        for name, value in env.items():
            monkeypatch.setenv(name, value)
        with (
            patch("nui_shared_utils.base_client.get_secret") as base_get_secret,
            patch("nui_shared_utils.secrets_helper.get_secret") as helper_get_secret,
        ):
            self._build_client(service, secret_name="named-secret")

        base_get_secret.assert_not_called()
        helper_get_secret.assert_not_called()
        (message,) = self._warnings(caplog)
        assert "secret 'named-secret', named by the secret_name argument" in message

    @pytest.mark.parametrize("service", SERVICES)
    def test_client_secret_name_without_env_credentials_reads_secret_without_warning(self, service, caplog):
        _, _, _, secret = self.SERVICES[service]
        with (
            patch("nui_shared_utils.base_client.get_secret", return_value=dict(secret)) as base_get_secret,
            patch("nui_shared_utils.secrets_helper.get_secret", return_value=dict(secret)) as helper_get_secret,
        ):
            self._build_client(service, secret_name="named-secret")

        calls = base_get_secret.call_args_list + helper_get_secret.call_args_list
        assert [c.args[0] for c in calls] == ["named-secret"]
        assert self._warnings(caplog) == []

    @pytest.mark.parametrize(
        "service,var", [(service, var) for service, names in CLIENT_SECRET_VARS.items() for var in names]
    )
    def test_client_env_wins_over_secret_name_env_var_and_warns_with_the_secret_read_without_env(
        self, service, var, monkeypatch, caplog
    ):
        _, env, _, secret = self.SERVICES[service]
        named = f"{var.lower()}-secret"
        monkeypatch.setenv(var, named)
        self._set_env(monkeypatch, env)
        with (
            patch("nui_shared_utils.base_client.get_secret") as base_get_secret,
            patch("nui_shared_utils.secrets_helper.get_secret") as helper_get_secret,
        ):
            self._build_client(service)

        base_get_secret.assert_not_called()
        helper_get_secret.assert_not_called()
        (message,) = self._warnings(caplog)
        assert f"secret '{named}', named by {var}" in message

        for name in env:
            monkeypatch.delenv(name)
        with (
            patch("nui_shared_utils.base_client.get_secret", return_value=dict(secret)) as base_get_secret,
            patch("nui_shared_utils.secrets_helper.get_secret", return_value=dict(secret)) as helper_get_secret,
        ):
            self._build_client(service)
        calls = base_get_secret.call_args_list + helper_get_secret.call_args_list
        assert [c.args[0] for c in calls] == [named]

    def test_unresolvable_secret_name_skips_the_warning_and_keeps_env_credentials(self, monkeypatch, caplog):
        from nui_shared_utils.db_client import DatabaseClient

        class EnvOnlyClient(DatabaseClient):
            def _get_default_secret_name(self) -> str:
                raise NotImplementedError("env only")

        self._set_env(monkeypatch, {"DB_HOST": "env-db", "DB_PASSWORD": "env-db-password"})
        monkeypatch.setenv("DB_CREDENTIALS_SECRET", "named-by-env")
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            client = EnvOnlyClient(secret_name="named-secret")
            with patch("nui_shared_utils.secrets_helper._config_snapshot", side_effect=RuntimeError("no config")):
                monkeypatch.delenv("DB_CREDENTIALS_SECRET")
                monkeypatch.setenv("DATABASE_CREDENTIALS_SECRET", "named-by-env")
                helper = secrets_helper.get_database_credentials()

        get_secret.assert_not_called()
        assert client.credentials["host"] == "env-db"
        assert helper["host"] == "env-db"
        assert self._warnings(caplog) == []

    def test_postgresql_client_env_wins_over_secret_name_and_warns(self, monkeypatch, caplog):
        from nui_shared_utils.db_client import PostgreSQLClient

        monkeypatch.setenv("DB_HOST", "env-db")
        monkeypatch.setenv("DB_PASSWORD", "env-db-password")
        with patch("nui_shared_utils.secrets_helper.get_secret") as get_secret:
            PostgreSQLClient(secret_name="named-secret")

        get_secret.assert_not_called()
        (message,) = self._warnings(caplog)
        assert "secret 'named-secret', named by the secret_name argument" in message
        assert "env-db-password" not in message

    def test_custom_client_warns_through_its_own_prefix(self, monkeypatch, caplog):
        """A consumer's own BaseClient subclass, whose prefix has no aliases, is credited through {PREFIX}_CREDENTIALS_SECRET."""
        from nui_shared_utils.base_client import BaseClient

        class CustomClient(BaseClient):
            def _get_default_config_prefix(self) -> str:
                return "custom"

            def _get_default_secret_name(self) -> str:
                return "custom-credentials"

            def _create_service_client(self):
                return None

            def _resolve_credentials_from_env(self):
                token = os.environ.get("CUSTOM_TOKEN")
                return {"token": token} if token else None

        monkeypatch.setenv("CUSTOM_TOKEN", "custom-env-token")
        monkeypatch.setenv("CUSTOM_CREDENTIALS_SECRET", "named-custom")
        with patch("nui_shared_utils.base_client.get_secret") as get_secret:
            client = CustomClient()

        get_secret.assert_not_called()
        assert client.credentials == {"token": "custom-env-token"}
        (message,) = self._warnings(caplog)
        assert "secret 'named-custom', named by CUSTOM_CREDENTIALS_SECRET" in message
        assert "(environment variables)" in message
        assert "custom-env-token" not in message
