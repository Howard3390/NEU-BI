"""Regressions for DM schemas, persisted parameters and SQL context."""

import json
from unittest.mock import Mock

import pytest
from sqlalchemy import MetaData, create_engine
from sqlalchemy.engine import make_url

from dbgpt_ext.datasource.rdbms.conn_dameng import DamengConnector, DamengParameters
from dbgpt_ext.rag.summary.rdbms_db_summary import (
    _parse_table_summary,
    _parse_table_summary_with_metadata,
)


def parameters():
    return DamengParameters(
        host="localhost",
        port=15236,
        user="TPCDS_RO",
        password="test@:/?# %",
        database="reporting",
        schema="TPCDS",
        pool_size=2,
        connection_timeout=7,
    )


def test_credentials_and_datasource_name_are_not_confused_with_schema():
    params = parameters()
    url = make_url(params.db_url())
    assert url.password == params.password
    assert url.username == "TPCDS_RO"
    assert url.port == 15236
    assert url.database is None
    assert params.engine_args()["connect_args"]["schema"] == "TPCDS"
    assert params.engine_args()["connect_args"]["add_quote_all"] is True


@pytest.mark.parametrize("schema", [None, "TPCDS"])
def test_close_after_failed_connection_initialization(monkeypatch, schema):
    from dbgpt.datasource.rdbms import base
    from dbgpt_ext.datasource.rdbms import conn_dameng

    failure = Mock(side_effect=RuntimeError("Connection failed"))
    monkeypatch.setattr(conn_dameng, "inspect", failure)
    monkeypatch.setattr(base, "inspect", failure)
    engine = Mock()
    connector = object.__new__(DamengConnector)

    with pytest.raises(RuntimeError, match="Connection failed"):
        connector.__init__(engine, schema=schema)

    connector.close()
    connector.close()
    if schema:
        engine.dispose.assert_called_once_with()
    else:
        engine.dispose.assert_not_called()


def test_saved_connection_restores_schema_and_options(monkeypatch):
    from dbgpt import SystemApp
    from dbgpt_serve.datasource.manages.connector_manager import ConnectorManager

    params = parameters()
    state = params.persisted_state()
    state["ext_config"] = json.dumps(state["ext_config"])
    manager = ConnectorManager(SystemApp())
    manager.storage = Mock()
    manager.storage.get_db_config.return_value = state
    monkeypatch.setattr(manager, "get_cls_by_dbtype", lambda _: DamengConnector)
    captured = []
    monkeypatch.setattr(manager, "create_connector", lambda p: captured.append(p))
    manager._build_connector("reporting")
    assert captured[0] == params


def test_legacy_connection_without_extra_settings(monkeypatch):
    from dbgpt import SystemApp
    from dbgpt_serve.datasource.manages.connector_manager import ConnectorManager

    state = parameters().persisted_state()
    state.pop("ext_config")
    manager = ConnectorManager(SystemApp())
    manager.storage = Mock()
    manager.storage.get_db_config.return_value = state
    monkeypatch.setattr(manager, "get_cls_by_dbtype", lambda _: DamengConnector)
    monkeypatch.setattr(manager, "create_connector", lambda p: p)
    restored = manager._build_connector("reporting")
    assert restored.schema == ""
    assert restored.database == "reporting"
    assert restored.port == 15236


def test_relation_context_preserves_composite_key_order_and_case():
    connector = object.__new__(DamengConnector)
    connector._is_closed = True
    connector._schema = "TPCDS"
    connector._engine = Mock()
    connector._engine.dialect.identifier_preparer.quote_identifier.side_effect = (
        lambda name: '"' + name.replace('"', '""') + '"'
    )
    connector._inspector = Mock()
    connector._inspector.get_pk_constraint.return_value = {
        "constrained_columns": ["Ticket", "Item"]
    }
    connector._inspector.get_foreign_keys.return_value = [
        {
            "constrained_columns": ["Ticket", "Item"],
            "referred_schema": "Sales",
            "referred_table": "Lines",
            "referred_columns": ["OrderNo", "ProductNo"],
        }
    ]
    context = connector.get_table_sql_context("ReturnLines")
    assert '"TPCDS"."ReturnLines"' in context
    assert 'PRIMARY KEY ("Ticket", "Item")' in context
    assert 'FOREIGN KEY ("Ticket", "Item") REFERENCES "Sales"."Lines" ' in context
    assert '("OrderNo", "ProductNo")' in context
    connector._inspector.get_foreign_keys.assert_called_once_with(
        "ReturnLines", schema="TPCDS"
    )


def test_relations_reach_both_schema_summary_formats():
    connector = Mock()
    connector.get_columns.return_value = [{"name": "ID", "type": "INTEGER"}]
    connector.get_indexes.return_value = []
    connector.get_table_comment.return_value = {"text": "订单"}
    connector.get_table_sql_context.return_value = 'PRIMARY KEY ("ID")'
    simple = _parse_table_summary(connector, "{table_name}({columns})", "ORDERS")
    detailed, metadata = _parse_table_summary_with_metadata(
        connector, "{table_name} {table_comment} {index_keys}", "--fields--", "ORDERS"
    )
    assert 'PRIMARY KEY ("ID")' in simple
    assert 'PRIMARY KEY ("ID")' in detailed
    assert metadata["table_name"] == "ORDERS"


def test_unknown_table_is_rejected_before_building_sql():
    connector = object.__new__(DamengConnector)
    connector._is_closed = True
    connector._all_tables = {"ORDERS"}
    connector._include_tables = set()
    connector._ignore_tables = set()
    with pytest.raises(ValueError, match="Unknown table"):
        connector.query_table_schema('ORDERS"; DROP TABLE ORDERS')


def test_readonly_reflection_keeps_decimal_precision_and_comments():
    pytest.importorskip("dmSQLAlchemy")
    from dbgpt_ext.datasource.rdbms.dialect.dameng import DamengDialect

    dialect = DamengDialect()
    connection = Mock()
    columns = Mock()
    columns.all.return_value = [
        ("TOTAL", "DECIMAL", None, 18, 2, "Y", None),
        ("MixedName", "VARCHAR", 30, None, None, "N", None),
    ]
    comments = Mock()
    comments.all.return_value = [("TOTAL", "实付金额")]
    connection.execute.side_effect = [columns, comments]
    result = dialect.get_columns(connection, "Orders", schema="TPCDS")
    assert result[0]["type"].precision == 18
    assert result[0]["type"].scale == 2
    assert result[0]["comment"] == "实付金额"
    assert result[1]["name"] == "MixedName"
    assert result[1]["type"].length == 30
    for call in connection.execute.call_args_list:
        assert call.args[1] == {"owner": "TPCDS", "table_name": "Orders"}
        assert "SYSOBJECTS" not in str(call.args[0])
        assert "SYSCOLUMNS" not in str(call.args[0])


def test_driver_uses_all_constraints_for_cross_user_primary_key():
    pytest.importorskip("dmSQLAlchemy")
    from dbgpt_ext.datasource.rdbms.dialect.dameng import DamengDialect

    connection = Mock()
    connection.execute.return_value.all.return_value = [
        ("PK_LINES", "TICKET"),
        ("PK_LINES", "ITEM"),
    ]
    key = DamengDialect().get_pk_constraint(connection, "LINES", schema="TPCDS")
    assert key["constrained_columns"] == ["TICKET", "ITEM"]
    assert "ALL_CONSTRAINTS" in str(connection.execute.call_args.args[0])
    assert connection.execute.call_args.args[1]["owner"] == "TPCDS"


def test_check_constraint_reflection_uses_positional_columns():
    pytest.importorskip("dmSQLAlchemy")
    from dbgpt_ext.datasource.rdbms.dialect.dameng import DamengDialect

    connection = Mock()
    connection.execute.return_value.all.return_value = [
        ("NN_ID", '"ID" IS NOT NULL'),
        ("CK_QTY", '"QTY" >= 0'),
    ]
    dialect = DamengDialect()
    checks = dialect.get_check_constraints(connection, "ORDERS", schema="OPS")
    assert checks == [
        {"name": dialect.normalize_name("CK_QTY"), "sqltext": '"QTY" >= 0'}
    ]
    all_checks = dialect.get_check_constraints(
        connection, "ORDERS", schema="OPS", include_all=True
    )
    assert len(all_checks) == 2
    assert connection.execute.call_args.args[1] == {
        "owner": "OPS", "table_name": "ORDERS"
    }


@pytest.mark.parametrize(
    "kind, timezone, local_timezone",
    [
        ("TIMESTAMP", False, False),
        ("TIMESTAMP WITH TIME ZONE", True, False),
        ("TIMESTAMP WITH LOCAL TIME ZONE", False, True),
    ],
)
def test_timestamp_reflection_retains_timezone(kind, timezone, local_timezone):
    pytest.importorskip("dmSQLAlchemy")
    from dbgpt_ext.datasource.rdbms.dialect.dameng import DamengDialect

    dialect = DamengDialect()
    connection = Mock()
    rows, comments = Mock(), Mock()
    rows.all.return_value = [("EVENT_AT", kind, None, None, None, "Y", None)]
    comments.all.return_value = []
    connection.execute.side_effect = [rows, comments]
    column = dialect.get_columns(connection, "EVENTS", schema="OPS")[0]
    assert column["type"].timezone is timezone
    assert column["type"].local_timezone is local_timezone
    if local_timezone:
        assert column["type"] is not dialect.ischema_names[kind]


@pytest.mark.parametrize("custom_metadata", [False, True])
def test_default_schema_keeps_reflected_table_keys_consistent(custom_metadata):
    # SQLite exercises SQLAlchemy's real default-schema reflection and DDL
    # compilation without requiring a running DM server.
    engine = create_engine("sqlite://")
    with engine.begin() as connection:
        connection.exec_driver_sql("CREATE TABLE ORDERS (ID INTEGER PRIMARY KEY)")
    metadata = MetaData() if custom_metadata else None
    connector = DamengConnector(
        engine, metadata=metadata, sample_rows_in_table_info=0
    )
    try:
        assert connector.get_current_db_name() == "main"
        assert "ORDERS" in connector.get_show_create_table("ORDERS")
        assert "PRIMARY KEY" in connector.get_table_info(["ORDERS"])
    finally:
        connector.close()
