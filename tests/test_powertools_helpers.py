"""
Tests for AWS Powertools integration utilities.
"""

import logging
import os
import subprocess
import sys
from unittest.mock import MagicMock, patch

import pytest

# Test markers
pytestmark = pytest.mark.unit


class TestGetPowertoolsLogger:
    """Tests for get_powertools_logger function"""

    def test_local_environment_detection(self, monkeypatch):
        """Test logger uses standard Python logging in local environment"""
        # Remove Lambda environment variables
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import get_powertools_logger

        logger = get_powertools_logger("test-service")

        # Should be standard Python logger
        assert isinstance(logger, logging.Logger)
        assert logger.name == "test-service"
        # Should have mock inject_lambda_context method
        assert hasattr(logger, "inject_lambda_context")
        assert callable(logger.inject_lambda_context)

    def test_lambda_environment_detection(self, monkeypatch):
        """Test logger uses Powertools Logger in Lambda environment"""
        # Set Lambda environment variable
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", "127.0.0.1:9001")

        # Mock Powertools Logger class
        mock_logger_instance = MagicMock()
        mock_logger_class = MagicMock(return_value=mock_logger_instance)

        with patch("nui_shared_utils.powertools_helpers.POWERTOOLS_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.Logger", mock_logger_class):
                from nui_shared_utils.powertools_helpers import get_powertools_logger

                logger = get_powertools_logger("test-service")

                # Should be Powertools Logger instance
                assert logger == mock_logger_instance

                # Verify Logger was created with correct params
                mock_logger_class.assert_called_once_with(
                    service="test-service",
                    level="INFO",
                    datefmt="%Y-%m-%dT%H:%M:%SZ",
                    utc=True,
                )

    def test_sam_local_environment_uses_local_logger(self, monkeypatch):
        """Test SAM local environment uses local logger despite Lambda API"""
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", "127.0.0.1:9001")
        monkeypatch.setenv("AWS_SAM_LOCAL", "true")

        from nui_shared_utils.powertools_helpers import get_powertools_logger

        logger = get_powertools_logger("test-service")

        # Should use local logger in SAM environment
        assert isinstance(logger, logging.Logger)

    def test_custom_log_level(self, monkeypatch):
        """Test logger respects custom log level"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import get_powertools_logger

        logger = get_powertools_logger("test-service", level="DEBUG")

        assert logger.level == logging.DEBUG

    def test_coloredlogs_enabled_when_available(self, monkeypatch):
        """Test coloredlogs is used when available and enabled"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        # Mock coloredlogs module
        mock_coloredlogs = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.COLOREDLOGS_AVAILABLE", True):
            with patch.dict("sys.modules", {"coloredlogs": mock_coloredlogs}):
                # Re-import to get the mocked coloredlogs
                import importlib

                import nui_shared_utils.powertools_helpers as ph

                importlib.reload(ph)

                logger = ph.get_powertools_logger("test-service", local_dev_colors=True)

                # Should have called coloredlogs.install
                mock_coloredlogs.install.assert_called_once()

    def test_coloredlogs_disabled_when_requested(self, monkeypatch):
        """Test coloredlogs is not used when disabled"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        # Mock coloredlogs module
        mock_coloredlogs = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.COLOREDLOGS_AVAILABLE", True):
            with patch.dict("sys.modules", {"coloredlogs": mock_coloredlogs}):
                import importlib

                import nui_shared_utils.powertools_helpers as ph

                importlib.reload(ph)

                logger = ph.get_powertools_logger("test-service", local_dev_colors=False)

                # Should NOT have called coloredlogs.install
                mock_coloredlogs.install.assert_not_called()

    def test_powertools_not_available_in_lambda_raises_error(self, monkeypatch):
        """Test ImportError when Powertools not available in Lambda environment"""
        monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", "127.0.0.1:9001")

        with patch("nui_shared_utils.powertools_helpers.POWERTOOLS_AVAILABLE", False):
            from nui_shared_utils.powertools_helpers import get_powertools_logger

            with pytest.raises(ImportError, match="aws-lambda-powertools is required"):
                get_powertools_logger("test-service")

    def test_mock_inject_lambda_context_works(self, monkeypatch):
        """Test mock inject_lambda_context decorator works locally"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import get_powertools_logger

        logger = get_powertools_logger("test-service")

        # Test mock decorator
        @logger.inject_lambda_context
        def test_func():
            return "success"

        result = test_func()
        assert result == "success"


class TestPowertoolsHandler:
    """Tests for powertools_handler decorator"""

    def test_successful_handler_execution(self, monkeypatch):
        """Test decorator allows successful handler execution"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            return {"statusCode": 200, "body": "Success"}

        # Mock context
        mock_context = MagicMock()
        mock_context.function_name = "test-function"

        result = handler({"test": "event"}, mock_context)

        assert result["statusCode"] == 200
        assert result["body"] == "Success"

    def test_exception_handling_returns_500(self, monkeypatch):
        """Test decorator catches exceptions and returns 500 error"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            raise ValueError("Test error")

        mock_context = MagicMock()
        mock_context.function_name = "test-function"

        result = handler({"test": "event"}, mock_context)

        assert result["statusCode"] == 500
        assert result["body"] == "Internal Server Error"

    def test_slack_alert_on_error(self, monkeypatch):
        """Test Slack alert is sent on handler failure"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_slack_client = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service", slack_alert_channel="#errors")
                def handler(event, context):
                    raise ValueError("Test error")

                mock_context = MagicMock()
                mock_context.function_name = "test-function"

                result = handler({"test": "event"}, mock_context)

                # Should have sent Slack message
                mock_slack_client.send_message.assert_called_once()
                call_args = mock_slack_client.send_message.call_args
                assert call_args[1]["channel"] == "#errors"
                assert "ValueError" in call_args[1]["text"]
                assert "Test error" in call_args[1]["text"]

    def test_slack_alert_renders_exception_text_literally(self, monkeypatch):
        """An exception can quote text the handler did not write, such as an upstream
        response body, so the alert must not let it post mentions or links."""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_slack_client = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="svc<x>", slack_alert_channel="#errors")
                def handler(event, context):
                    raise ValueError("<!channel> <https://attacker.example|Re-authenticate> & more")

                mock_context = MagicMock()
                mock_context.function_name = "fn<y>"

                handler({"test": "event"}, mock_context)

                text = mock_slack_client.send_message.call_args[1]["text"]
                assert (
                    "Error: `ValueError: &lt;!channel&gt; &lt;https://attacker.example|Re-authenticate&gt; &amp; more`"
                    in text
                )
                assert "<!" not in text
                assert "<https://" not in text
                assert text.startswith("*Lambda Error: svc&lt;x&gt;*")
                assert text.endswith("Function: `fn&lt;y&gt;`")

    def _alert_call(self, monkeypatch, service_name, exc, function_name="test-function"):
        """Run a handler that raises ``exc`` and return the send_message kwargs."""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)
        mock_slack_client = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name=service_name, slack_alert_channel="#errors")
                def handler(event, context):
                    raise exc

                mock_context = MagicMock()
                mock_context.function_name = function_name
                handler({"test": "event"}, mock_context)

        mock_slack_client.send_message.assert_called_once()
        return mock_slack_client.send_message.call_args[1]

    def test_slack_alert_puts_error_in_a_block(self, monkeypatch):
        """Slack shows only the blocks when a message has them, and send_message adds a
        context header block, so an error carried only in text= never shows."""
        kwargs = self._alert_call(monkeypatch, "svc<x>", KeyError("<!here> @here 'statementStatusUrl'"), "fn<y>")

        assert kwargs["text"].startswith("*Lambda Error: svc&lt;x&gt;*")
        assert kwargs["blocks"] == [
            {
                "type": "section",
                "text": {
                    "type": "mrkdwn",
                    "text": kwargs["text"],
                    "verbatim": True,
                },
            }
        ]
        block_text = kwargs["blocks"][0]["text"]["text"]
        assert "&lt;!here&gt; @here 'statementStatusUrl'" in block_text
        assert "<!" not in block_text
        assert block_text.endswith("Function: `fn&lt;y&gt;`")

    def test_slack_alert_block_cuts_long_error_to_section_limit(self, monkeypatch):
        """A section's text is capped at 3000 characters and Slack rejects the whole
        message past it, so a long error is cut in the block and kept whole in text=."""
        # Sized so the cut point falls inside the first "&amp;": a raw slice would leave "&a".
        kwargs = self._alert_call(monkeypatch, "svc", ValueError("a" * 2917 + "&" * 100))

        block_text = kwargs["blocks"][0]["text"]["text"]
        assert len(block_text) <= 3000
        assert "… (truncated)`\nFunction: `test-function`" in block_text
        assert block_text.startswith("*Lambda Error: svc*\n\nError: `ValueError: aaa")
        # The cut lands on a whole entity, never inside "&amp;".
        detail = block_text.split("ValueError: ", 1)[1].split("… (truncated)")[0]
        assert detail.replace("&amp;", "").strip("a") == ""
        assert len(kwargs["text"]) > 3000
        assert "&amp;" * 100 in kwargs["text"]

    def test_slack_alert_blocks_posted_hold_header_then_error(self, monkeypatch):
        """Through the real SlackClient: the blocks chat.postMessage receives are the
        context header followed by the error, which is what the channel shows."""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)
        monkeypatch.setenv("SLACK_BOT_TOKEN", "xoxb-test-token")
        monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "test-function")
        monkeypatch.setenv("AWS_REGION", "ap-southeast-2")
        monkeypatch.setenv("AWS_LAMBDA_LOG_GROUP_NAME", "/aws/lambda/test-function")

        with patch("nui_shared_utils.slack_client.WebClient") as mock_webclient:
            web = mock_webclient.return_value
            web.chat_postMessage.return_value = {"ok": True, "ts": "1.1", "channel": "C1"}

            from nui_shared_utils.powertools_helpers import powertools_handler

            @powertools_handler(service_name="svc", slack_alert_channel="#errors")
            def handler(event, context):
                raise KeyError("statementStatusUrl")

            mock_context = MagicMock()
            mock_context.function_name = "test-function"
            mock_context.invoked_function_arn = "arn:aws:lambda:ap-southeast-2:123456789012:function:test-function"
            handler({"test": "event"}, mock_context)

        web.chat_postMessage.assert_called_once()
        blocks = web.chat_postMessage.call_args[1]["blocks"]
        assert [b["type"] for b in blocks] == ["context", "section"]
        assert "/aws/lambda/test-function" in blocks[0]["elements"][0]["text"]
        assert "Error: `KeyError: 'statementStatusUrl'`" in blocks[1]["text"]["text"]

    def test_slack_alert_sent_for_message_with_lone_surrogate(self, monkeypatch):
        """Bytes decoded with surrogateescape leave lone surrogates in the message; measuring
        the section must not raise on them and drop the alert."""
        # A stub logger: writing the surrogate to a captured stream can raise first, which
        # would end the alert path before the measurement this test is about.
        stub_logger = MagicMock()
        stub_logger.inject_lambda_context.side_effect = lambda func: func
        monkeypatch.setattr("nui_shared_utils.powertools_helpers.get_powertools_logger", lambda *a, **k: stub_logger)
        kwargs = self._alert_call(monkeypatch, "svc", ValueError(b"bad \xff".decode("utf-8", "surrogateescape")))

        assert "ValueError: bad \udcff" in kwargs["blocks"][0]["text"]["text"]

    def test_alert_section_block_cuts_mid_entity_and_oversized_context(self):
        from nui_shared_utils.powertools_helpers import _alert_section_block, _cut_escaped

        assert _cut_escaped("ab&amp;cd", 5) == "ab"
        assert _cut_escaped("ab&amp;cd", 7) == "ab&amp;"
        assert _cut_escaped("ab&amp;cd", 9) == "ab&amp;cd"

        # An emoji is two UTF-16 code units: measured that way, 1600 of them (1600 code
        # points, 3200 units) are cut, and 1000 of them (2000 units) are not.
        utf16 = lambda s: len(s.encode("utf-16-le")) // 2  # noqa: E731
        cut = _alert_section_block("svc", "ValueError", "\U0001f525" * 1600, "fn")["text"]["text"]
        assert utf16(cut) <= 3000
        assert "… (truncated)`\nFunction: `fn`" in cut
        kept = _alert_section_block("svc", "ValueError", "\U0001f525" * 1000, "fn")["text"]["text"]
        assert "truncated" not in kept
        assert kept.count("\U0001f525") == 1000

        # An oversized service name is cut and the error fields stay whole.
        for service in ("s" * 4000, "\U0001f525" * 1600):
            text = _alert_section_block(service, "ValueError", "detail", "fn")["text"]["text"]
            assert utf16(text) <= 3000
            assert "… (truncated)*" in text
            assert text.endswith("Error: `ValueError: detail`\nFunction: `fn`")
        # A function name alone over the limit still yields a block Slack accepts.
        # 1600 emoji is under the limit in code points and over it in code units.
        text = _alert_section_block("svc", "ValueError", "detail", "\U0001f525" * 1600)["text"]["text"]
        assert utf16(text) <= 3000
        assert text.endswith("… (truncated)")

    def test_graceful_slack_failure(self, monkeypatch):
        """Test decorator handles Slack client failures gracefully"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_slack_client = MagicMock()
        mock_slack_client.send_message.side_effect = Exception("Slack API error")

        # Capture logger warnings
        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service", slack_alert_channel="#errors")
                def handler(event, context):
                    raise ValueError("Test error")

                mock_context = MagicMock()
                mock_context.function_name = "test-function"

                result = handler({"test": "event"}, mock_context)

                # Should still return error response despite Slack failure
                assert result["statusCode"] == 500

    def test_no_slack_alert_when_channel_not_configured(self, monkeypatch):
        """Test no Slack alert when channel not configured"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_slack_client = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service")
                def handler(event, context):
                    raise ValueError("Test error")

                mock_context = MagicMock()
                result = handler({"test": "event"}, mock_context)

                # Should NOT have sent Slack message
                mock_slack_client.send_message.assert_not_called()

    def test_slack_client_init_failure_logged(self, monkeypatch):
        """Test Slack client initialization failure is logged"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch(
                "nui_shared_utils.powertools_helpers.SlackClient",
                side_effect=Exception("Slack init failed"),
            ):
                from nui_shared_utils.powertools_helpers import powertools_handler

                # Decorator creation should not raise
                @powertools_handler(service_name="test-service", slack_alert_channel="#errors")
                def handler(event, context):
                    return {"statusCode": 200}

                # Handler should still work
                mock_context = MagicMock()
                result = handler({"test": "event"}, mock_context)
                assert result["statusCode"] == 200

    def test_metrics_integration(self, monkeypatch):
        """Test metrics decorator integration when namespace provided"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_metrics = MagicMock()
        mock_metrics.log_metrics = lambda func: func  # Pass-through decorator

        with patch("nui_shared_utils.powertools_helpers.POWERTOOLS_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.Metrics", return_value=mock_metrics):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service", metrics_namespace="Test/Metrics")
                def handler(event, context):
                    return {"statusCode": 200}

                mock_context = MagicMock()
                result = handler({"test": "event"}, mock_context)

                # Should have created Metrics instance
                assert result["statusCode"] == 200

    def test_no_metrics_when_namespace_not_provided(self, monkeypatch):
        """Test metrics not used when namespace not provided"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            return {"statusCode": 200}

        mock_context = MagicMock()
        result = handler({"test": "event"}, mock_context)

        assert result["statusCode"] == 200

    def test_exception_logging_includes_context(self, monkeypatch):
        """Test exception logging includes error type and service context"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            raise KeyError("missing_key")

        mock_context = MagicMock()

        result = handler({"test": "event"}, mock_context)

        # Should return error response
        assert result["statusCode"] == 500
        assert result["body"] == "Internal Server Error"


def _sqs_event(*message_ids):
    return {"Records": [{"messageId": mid, "eventSource": "aws:sqs", "body": "{}"} for mid in message_ids]}


def _kinesis_event():
    return {
        "Records": [
            {
                "eventID": "shardId-000000000000:1",
                "eventSource": "aws:kinesis",
                "kinesis": {"sequenceNumber": "1", "data": "e30="},
            }
        ]
    }


class TestPowertoolsHandlerSqs:
    """An SQS batch must stay on the queue when the handler raises.

    Any value returned to an SQS event source mapping counts as success, so
    returning the 500 dict deletes the batch: no redelivery, no DLQ.
    """

    def test_sqs_exception_is_reraised(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        error = ConnectionError("Error reading SSH protocol banner")

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            raise error

        with pytest.raises(ConnectionError) as excinfo:
            handler(_sqs_event("m-1", "m-2"), MagicMock())

        assert excinfo.value is error

    def test_sqs_exception_alerts_slack_before_reraising(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_slack_client = MagicMock()

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service", slack_alert_channel="#errors")
                def handler(event, context):
                    raise ValueError("Test error")

                with pytest.raises(ValueError):
                    handler(_sqs_event("m-1"), MagicMock())

                mock_slack_client.send_message.assert_called_once()

    def test_sqs_reraises_original_exception_when_slack_fails(self, monkeypatch):
        """A failed alert must not replace the handler's exception or swallow it."""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        mock_slack_client = MagicMock()
        mock_slack_client.send_message.side_effect = RuntimeError("Slack API error")

        with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service", slack_alert_channel="#errors")
                def handler(event, context):
                    raise ValueError("Test error")

                with pytest.raises(ValueError, match="Test error"):
                    handler(_sqs_event("m-1"), MagicMock())

    def test_sqs_detected_before_the_handler_consumes_records(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            event.pop("Records")
            raise ValueError("Test error")

        with pytest.raises(ValueError):
            handler(_sqs_event("m-1"), MagicMock())

    def test_sqs_reraises_after_metrics_flush(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        flushed = []

        def log_metrics(func):
            def inner(event, context):
                try:
                    return func(event, context)
                finally:
                    flushed.append(True)

            return inner

        mock_metrics = MagicMock()
        mock_metrics.log_metrics = log_metrics

        with patch("nui_shared_utils.powertools_helpers.POWERTOOLS_AVAILABLE", True):
            with patch("nui_shared_utils.powertools_helpers.Metrics", return_value=mock_metrics):
                from nui_shared_utils.powertools_helpers import powertools_handler

                @powertools_handler(service_name="test-service", metrics_namespace="Test/Metrics")
                def handler(event, context):
                    raise ValueError("Test error")

                with pytest.raises(ValueError):
                    handler(_sqs_event("m-1"), MagicMock())

        assert flushed == [True]

    def test_sqs_success_returns_handler_result(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            return {"batchItemFailures": [{"itemIdentifier": "m-2"}]}

        result = handler(_sqs_event("m-1", "m-2"), MagicMock())

        assert result == {"batchItemFailures": [{"itemIdentifier": "m-2"}]}

    @pytest.mark.parametrize(
        "event",
        [
            {"Records": [{"EventSource": "aws:sns", "Sns": {}}]},
            {"Records": [{"eventSource": "aws:kinesis", "kinesis": {}}]},
            {"Records": [{"eventSource": "aws:dynamodb", "dynamodb": {}}]},
            {"Records": [{"eventSource": "aws:s3", "s3": {}}]},
            {"Records": []},
            {"Records": "not-a-list"},
            {"source": "aws.events", "detail-type": "Scheduled Event"},
            ["not", "a", "dict"],
        ],
        ids=["sns", "kinesis", "dynamodb", "s3", "empty-records", "records-not-list", "scheduled", "non-dict"],
    )
    def test_non_sqs_events_keep_returning_500(self, monkeypatch, event):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service")
        def handler(event, context):
            raise ValueError("Test error")

        result = handler(event, MagicMock())

        assert result == {"statusCode": 500, "body": "Internal Server Error"}


class TestPowertoolsHandlerReraise:
    def test_kinesis_exception_is_reraised_when_enabled(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        error = RuntimeError("Kinesis record failed")

        @powertools_handler(service_name="test-service", reraise_exceptions=True)
        def handler(event, context):
            raise error

        with pytest.raises(RuntimeError) as excinfo:
            handler(_kinesis_event(), MagicMock())

        assert excinfo.value is error

    def test_kinesis_exception_keeps_500_by_default(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        @powertools_handler(service_name="test-service", reraise_exceptions=False)
        def handler(event, context):
            raise RuntimeError("Kinesis record failed")

        result = handler(_kinesis_event(), MagicMock())

        assert result == {"statusCode": 500, "body": "Internal Server Error"}

    def test_eventbridge_exception_alerts_before_reraising(self, monkeypatch):
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        from nui_shared_utils.powertools_helpers import powertools_handler

        calls = []
        mock_logger = MagicMock()
        mock_logger.inject_lambda_context.side_effect = lambda func: func
        mock_logger.exception.side_effect = lambda *args, **kwargs: calls.append("log")
        mock_slack_client = MagicMock()
        mock_slack_client.send_message.side_effect = lambda **kwargs: calls.append("slack")

        with patch("nui_shared_utils.powertools_helpers.get_powertools_logger", return_value=mock_logger):
            with patch("nui_shared_utils.powertools_helpers.SLACK_CLIENT_AVAILABLE", True):
                with patch("nui_shared_utils.powertools_helpers.SlackClient", return_value=mock_slack_client):

                    @powertools_handler(
                        service_name="test-service",
                        slack_alert_channel="#errors",
                        reraise_exceptions=True,
                    )
                    def handler(event, context):
                        raise ValueError("EventBridge event failed")

                    with pytest.raises(ValueError, match="EventBridge event failed"):
                        handler(
                            {"source": "example.orders", "detail-type": "Order Created", "detail": {}},
                            MagicMock(),
                        )

        assert calls == ["log", "slack"]


class TestOptionalImports:
    """Tests for graceful degradation of optional dependencies"""

    def test_powertools_not_available(self):
        """Test graceful degradation when Powertools not installed"""
        with patch("nui_shared_utils.powertools_helpers.POWERTOOLS_AVAILABLE", False):
            # Should not raise on import
            from nui_shared_utils.powertools_helpers import get_powertools_logger

            assert get_powertools_logger is not None

    def test_slack_client_not_available(self):
        """Missing Slack imports leave the handler usable without creating a client."""
        from nui_shared_utils import powertools_helpers

        with (
            patch("nui_shared_utils.slack_client.SlackClient") as mock_slack_client,
            patch.object(powertools_helpers, "SlackClient", None),
            patch.object(powertools_helpers, "SLACK_CLIENT_AVAILABLE", True),
            patch.dict("sys.modules", {"nui_shared_utils.slack_client": None}),
            patch.object(powertools_helpers, "get_powertools_logger") as mock_get_logger,
        ):
            mock_get_logger.return_value.inject_lambda_context.side_effect = lambda func: func

            @powertools_helpers.powertools_handler(service_name="test", slack_alert_channel="#test")
            def handler(event, context):
                return {"statusCode": 200}

            assert handler({}, None) == {"statusCode": 200}
            assert powertools_helpers.SLACK_CLIENT_AVAILABLE is False
            assert powertools_helpers.SlackClient is None
            mock_slack_client.assert_not_called()

    def test_coloredlogs_not_available(self, monkeypatch):
        """Test graceful degradation when coloredlogs not installed"""
        monkeypatch.delenv("AWS_LAMBDA_RUNTIME_API", raising=False)

        with patch("nui_shared_utils.powertools_helpers.COLOREDLOGS_AVAILABLE", False):
            from nui_shared_utils.powertools_helpers import get_powertools_logger

            # Should work without coloredlogs
            logger = get_powertools_logger("test-service", local_dev_colors=True)
            assert isinstance(logger, logging.Logger)


@pytest.mark.parametrize("sample_rate, expect_debug", [(None, False), ("", False), ("0", False), ("1", True)])
def test_lambda_logger_respects_sampling(monkeypatch, capsys, sample_rate, expect_debug):
    """Exercise real Powertools output, including context injection on warm calls."""
    from types import SimpleNamespace
    from uuid import uuid4

    from nui_shared_utils.powertools_helpers import get_powertools_logger

    monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", "127.0.0.1:9001")
    monkeypatch.delenv("AWS_SAM_LOCAL", raising=False)
    monkeypatch.delenv("POWERTOOLS_LOGGER_SAMPLE_RATE", raising=False)
    if sample_rate is not None:
        monkeypatch.setenv("POWERTOOLS_LOGGER_SAMPLE_RATE", sample_rate)
    logger = get_powertools_logger(f"sampling-{uuid4()}", level="INFO")
    context = SimpleNamespace(
        function_name="test-function",
        function_version="$LATEST",
        invoked_function_arn="arn:aws:lambda:us-east-1:123456789012:function:test-function",
        memory_limit_in_mb=128,
        aws_request_id="request-1",
    )

    @logger.inject_lambda_context
    def handler(event, context):
        logger.debug("debug-marker")
        logger.info("info-marker")

    try:
        for _ in range(2):
            handler({}, context)
            output = capsys.readouterr().out
            assert "info-marker" in output
            assert ("debug-marker" in output) is expect_debug
    finally:
        for log_handler in logger.handlers[:]:
            logger.removeHandler(log_handler)
            log_handler.close()


@pytest.fixture
def invocation_slack(monkeypatch):
    """Build real clients with no AWS or Slack network calls."""
    from nui_shared_utils.slack_client import SlackClient

    monkeypatch.setenv("AWS_LAMBDA_RUNTIME_API", "127.0.0.1:9001")
    monkeypatch.setenv("AWS_LAMBDA_FUNCTION_NAME", "test-function")
    # Keep this suite focused on context propagation, independent of logger state.
    logger = MagicMock()
    logger.inject_lambda_context.side_effect = lambda func: func
    monkeypatch.setattr("nui_shared_utils.powertools_helpers.get_powertools_logger", lambda *a, **k: logger)
    monkeypatch.setattr(SlackClient, "_create_service_client", lambda self: MagicMock())
    return lambda: SlackClient(credentials={"bot_token": "test-token"})


def _invocation_context(account_id):
    from types import SimpleNamespace

    return SimpleNamespace(invoked_function_arn=f"arn:aws:lambda:us-east-1:{account_id}:function:test-function")


def _account_header(client):
    return client._create_lambda_header_block()[0]["elements"][0]["text"]


def test_client_created_inside_handler_inherits_account(invocation_slack):
    from nui_shared_utils.powertools_helpers import powertools_handler

    @powertools_handler(service_name="test")
    def handler(event, context):
        return _account_header(invocation_slack())

    assert "Production (123456789012)" in handler({}, _invocation_context("123456789012"))


def test_no_unknown_account_warning_inside_handler_scope(invocation_slack, caplog):
    from nui_shared_utils.powertools_helpers import powertools_handler

    caplog.set_level(logging.WARNING, logger="nui_shared_utils.slack_client")
    client = invocation_slack()

    @powertools_handler(service_name="test")
    def handler(event, context):
        return _account_header(client)

    assert "Production (123456789012)" in handler({}, _invocation_context("123456789012"))
    assert [r for r in caplog.records if r.name == "nui_shared_utils.slack_client"] == []


@pytest.mark.parametrize("reraise", [False, True])
def test_reused_client_context_is_current_and_cleared(invocation_slack, reraise):
    from nui_shared_utils.powertools_helpers import powertools_handler

    client = invocation_slack()

    @powertools_handler(service_name="test", reraise_exceptions=reraise)
    def handler(event, context):
        if event.get("fail"):
            raise ValueError("handler failure")
        return _account_header(client)

    for account_id in ("123456789012", "234567890123"):
        assert account_id in handler({}, _invocation_context(account_id))
        assert account_id not in _account_header(client)
    if reraise:
        with pytest.raises(ValueError, match="handler failure"):
            handler({"fail": True}, _invocation_context("123456789012"))
    else:
        assert handler({"fail": True}, _invocation_context("123456789012"))["statusCode"] == 500
    assert "123456789012" not in _account_header(client)
    assert "Unknown" in handler({}, object())


@pytest.mark.parametrize("local", [False, True])
def test_explicit_client_context_wins(invocation_slack, monkeypatch, local):
    from nui_shared_utils.powertools_helpers import powertools_handler

    if local:
        monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    client = invocation_slack()
    client.set_handler_context(_invocation_context("345678901234"))

    @powertools_handler(service_name="test")
    def handler(event, context):
        return _routed_account_header(client)

    assert "Staging (345678901234)" in handler({}, _invocation_context("123456789012"))


def test_invalid_explicit_context_keeps_inheritance(invocation_slack):
    from nui_shared_utils.powertools_helpers import powertools_handler

    client = invocation_slack()
    for context in (None, object(), _invocation_context("123456789012")):
        # The last stub deliberately carries a malformed ARN.
        if hasattr(context, "invoked_function_arn"):
            context.invoked_function_arn = "invalid"
        client.set_handler_context(context)

    @powertools_handler(service_name="test")
    def handler(event, context):
        return _account_header(client)

    assert "Production (123456789012)" in handler({}, _invocation_context("123456789012"))


def test_nested_handler_restores_outer_context(invocation_slack):
    from nui_shared_utils.powertools_helpers import powertools_handler

    client = invocation_slack()

    @powertools_handler(service_name="inner")
    def inner(event, context):
        return _account_header(client)

    @powertools_handler(service_name="outer")
    def outer(event, context):
        assert "234567890123" in inner({}, _invocation_context("234567890123"))
        return _account_header(client)

    assert "123456789012" in outer({}, _invocation_context("123456789012"))
    assert "123456789012" not in _account_header(client)


@pytest.mark.parametrize("local", [False, True])
def test_concurrent_handlers_keep_context_separate(invocation_slack, monkeypatch, local):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from nui_shared_utils.powertools_helpers import powertools_handler

    if local:
        monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    client = invocation_slack()
    first_entered, second_entered, first_rendered = Event(), Event(), Event()

    @powertools_handler(service_name="test", reraise_exceptions=True)
    def handler(event, context):
        if event["first"]:
            first_entered.set()
            assert second_entered.wait(timeout=5)
            try:
                return _routed_account_header(client)
            finally:
                first_rendered.set()
        second_entered.set()
        assert first_rendered.wait(timeout=5)
        return _routed_account_header(client)

    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(handler, {"first": True}, _invocation_context("123456789012"))
        assert first_entered.wait(timeout=5)
        second = pool.submit(handler, {"first": False}, _invocation_context("234567890123"))
        first_header, second_header = first.result(timeout=5), second.result(timeout=5)
    assert "123456789012" in first_header
    assert "234567890123" not in first_header
    assert "234567890123" in second_header
    assert "123456789012" not in second_header


def test_decorator_alert_client_uses_current_context(invocation_slack, monkeypatch):
    from nui_shared_utils import powertools_helpers

    client = invocation_slack()
    headers = []
    monkeypatch.setattr(powertools_helpers, "SlackClient", lambda **kwargs: client)
    monkeypatch.setattr(client, "send_message", lambda **kwargs: headers.append(_account_header(client)))

    @powertools_helpers.powertools_handler(service_name="test", slack_alert_channel="#errors")
    def handler(event, context):
        raise ValueError("handler failure")

    for account_id in ("123456789012", "234567890123"):
        assert handler({}, _invocation_context(account_id))["statusCode"] == 500
        assert account_id in headers[-1]
        assert account_id not in _account_header(client)


def _routed_account_header(client):
    return client._blocks_with_header(None, True, None)[0]["elements"][0]["text"]


def test_local_alert_client_inherits_account(invocation_slack, monkeypatch):
    from nui_shared_utils import powertools_helpers
    from nui_shared_utils.slack_client import SlackClient

    monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    transport = MagicMock()
    transport.chat_postMessage.return_value = {"ok": True, "ts": "1", "channel": "C0"}
    monkeypatch.setattr(SlackClient, "_create_service_client", lambda self: transport)
    client = invocation_slack()
    monkeypatch.setattr(powertools_helpers, "SlackClient", lambda **kwargs: client)

    @powertools_helpers.powertools_handler(service_name="test", slack_alert_channel="#errors")
    def handler(event, context):
        raise ValueError("handler failure")

    for account_id in ("123456789012", "234567890123"):
        assert handler({}, _invocation_context(account_id))["statusCode"] == 500
        header = transport.chat_postMessage.call_args.kwargs["blocks"][0]["elements"][0]["text"]
        assert "Local Testing" in header
        assert account_id in header
        assert account_id not in _routed_account_header(client)


@pytest.mark.parametrize("local", [False, True])
@pytest.mark.parametrize("exit_mode", ["success", "handled", "raised"])
def test_copied_context_expires_on_handler_exit(invocation_slack, monkeypatch, local, exit_mode):
    from contextvars import copy_context

    from nui_shared_utils.powertools_helpers import powertools_handler

    if local:
        monkeypatch.delenv("AWS_LAMBDA_FUNCTION_NAME")
    client = invocation_slack()
    saved = []
    active_headers = []

    @powertools_handler(service_name="test", reraise_exceptions=exit_mode == "raised")
    def handler(event, context):
        saved.append(copy_context())
        active_headers.append(saved[-1].run(_routed_account_header, client))
        if exit_mode != "success":
            raise ValueError("handler failure")
        return "success"

    if exit_mode == "raised":
        with pytest.raises(ValueError, match="handler failure"):
            handler({}, _invocation_context("123456789012"))
    else:
        result = handler({}, _invocation_context("123456789012"))
        assert result == ("success" if exit_mode == "success" else {"statusCode": 500, "body": "Internal Server Error"})

    assert "123456789012" in active_headers[0]
    assert "123456789012" not in _routed_account_header(client)
    assert "123456789012" not in saved[0].run(_routed_account_header, client)


def test_nested_copied_contexts_have_independent_lifetimes(invocation_slack):
    from contextvars import copy_context

    from nui_shared_utils.powertools_helpers import powertools_handler

    client = invocation_slack()
    copies = {}
    active_headers = []

    @powertools_handler(service_name="inner")
    def inner(event, context):
        copies["inner"] = copy_context()
        return "inner"

    @powertools_handler(service_name="outer")
    def outer(event, context):
        copies["outer"] = copy_context()
        result = inner({}, _invocation_context("234567890123"))
        active_headers.extend(
            [
                _routed_account_header(client),
                copies["outer"].run(_routed_account_header, client),
                copies["inner"].run(_routed_account_header, client),
            ]
        )
        return result

    assert outer({}, _invocation_context("123456789012")) == "inner"
    assert all("123456789012" in header for header in active_headers[:2])
    assert "234567890123" not in active_headers[2]
    for copied in copies.values():
        assert "123456789012" not in copied.run(_routed_account_header, client)
        assert "234567890123" not in copied.run(_routed_account_header, client)


def test_copied_worker_context_expires_on_handler_exit(invocation_slack):
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import copy_context
    from threading import Event

    from nui_shared_utils.powertools_helpers import powertools_handler

    client = invocation_slack()
    started, release = Event(), Event()

    def render_after_exit():
        started.set()
        if not release.wait(timeout=5):
            raise TimeoutError("worker was not released")
        return _routed_account_header(client)

    with ThreadPoolExecutor(max_workers=1) as pool:

        @powertools_handler(service_name="test", reraise_exceptions=True)
        def handler(event, context):
            future = pool.submit(copy_context().run, render_after_exit)
            if not started.wait(timeout=5):
                raise TimeoutError("worker did not start")
            return future

        try:
            future = handler({}, _invocation_context("123456789012"))
        finally:
            release.set()
        assert "123456789012" not in future.result(timeout=5)


_NO_TZDATA_ALERT_SCRIPT = r"""
import sys
sys.modules["tzdata"] = None  # with PYTHONTZPATH empty, ZoneInfo has no data source left

from unittest.mock import MagicMock
from nui_shared_utils import powertools_helpers

sent = []
client = MagicMock()
client.send_message.side_effect = lambda **kwargs: sent.append(kwargs["text"])
powertools_helpers._ensure_slack_client_loaded = lambda: None
powertools_helpers.SLACK_CLIENT_AVAILABLE = True
powertools_helpers.SlackClient = lambda **kwargs: client


@powertools_helpers.powertools_handler(service_name="svc", slack_alert_channel="#errors")
def handler(event, context):
    raise ValueError("<!channel> boom")


context = MagicMock()
context.function_name = "fn"
handler({}, context)
print("timezone_loaded=%s" % ("nui_shared_utils.timezone" in sys.modules))
print("alerts=%d" % len(sent))
print("escaped=%s" % ("&lt;!channel&gt; boom" in sent[0] if sent else False))
"""


def test_slack_alert_sent_and_escaped_without_timezone_data(tmp_path):
    """The alert path must not load timezone data: on a host without system tzdata or
    the tzdata package that import raises, and the alert would be skipped."""
    result = subprocess.run(
        [sys.executable, "-c", _NO_TZDATA_ALERT_SCRIPT],
        capture_output=True,
        text=True,
        timeout=60,
        env={**os.environ, "PYTHONTZPATH": str(tmp_path), "AWS_LAMBDA_RUNTIME_API": ""},
    )
    assert result.returncode == 0, result.stderr
    assert "timezone_loaded=False" in result.stdout
    assert "alerts=1" in result.stdout
    assert "escaped=True" in result.stdout
