"""
Escaping for text placed in Slack ``mrkdwn``.

Imports nothing from the package, so the error path in ``powertools_handler`` can use it without
loading timezone data, which a host without system tzdata or the ``tzdata`` package
cannot provide.
"""

from typing import Any


def escape_mrkdwn(value: Any) -> str:
    """Escape Slack's angle-bracket control syntax in a value placed in ``mrkdwn``.

    Slack reads ``<...>`` in message text as control syntax: ``<!channel>`` and
    ``<!here>`` notify everyone, ``<@U123>`` and ``<#C123>`` reference a user or
    channel, and ``<https://host|label>`` is a link whose label can hide its target.
    Escaping ``&``, ``<`` and ``>`` makes text the caller does not control (an
    exception message, a request header, a name a customer typed) display those
    characters as typed.

    Escape only the interpolated value, never markup the caller adds around it::

        f"*Tender*\\n{escape_mrkdwn(tender_name)}"
        f"<{url}|{escape_mrkdwn(label)}>"

    Two things it does not do. ``*``, ``_``, ``~`` and backticks still format. And in
    a block's ``mrkdwn`` text object Slack also turns a bare ``@here`` or
    ``@everyone`` into a mention unless the object sets ``"verbatim": True``, so
    untrusted text in a block needs that as well (or a ``plain_text`` object for
    fully literal text). The top-level ``text`` of ``chat.postMessage`` is not
    auto-parsed unless ``link_names`` is set.

    Non-string values are converted with ``str()`` first.
    """
    return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
