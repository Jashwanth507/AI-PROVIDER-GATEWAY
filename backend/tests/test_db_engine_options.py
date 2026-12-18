"""Engine options must keep psycopg from using server-side prepared statements.

Supabase's transaction-mode pooler can hand the next transaction to a
different server connection, where a statement prepared earlier does not
exist. psycopg disables preparing only with ``prepare_threshold=None``;
``0`` would prepare every query on first use.
"""

from app.db.session import _engine_options


def test_prepared_statements_are_disabled() -> None:
    assert _engine_options()["connect_args"]["prepare_threshold"] is None
