"""DM reflection using dictionary views accessible to business accounts."""

import re

from dmSQLAlchemy.dmpython import DMDialect_dmPython
from sqlalchemy import text
from sqlalchemy.engine.default import DefaultDialect
from sqlalchemy.sql import sqltypes


class DamengDialect(DMDialect_dmPython):
    """Avoid DM's privileged SYSOBJECTS/SYSCOLUMNS vector reflection queries."""

    supports_statement_cache = True

    def get_columns(self, connection, table_name, schema=None, **kwargs):
        owner = schema or self.default_schema_name
        rows = connection.execute(
            text("""
                SELECT C.COLUMN_NAME, C.DATA_TYPE, C.CHAR_LENGTH,
                       C.DATA_PRECISION, C.DATA_SCALE, C.NULLABLE, C.DATA_DEFAULT
                FROM ALL_TAB_COLUMNS C
                WHERE C.OWNER = :owner AND C.TABLE_NAME = :table_name
                ORDER BY C.COLUMN_ID
            """),
            {"owner": owner, "table_name": table_name},
        )
        rows = rows.all()
        comments = dict(
            connection.execute(
                text(
                    "SELECT COLUMN_NAME, COMMENTS FROM ALL_COL_COMMENTS "
                    "WHERE SCHEMA_NAME = :owner AND TABLE_NAME = :table_name"
                ),
                {"owner": owner, "table_name": table_name},
            ).all()
        )
        columns = []
        for name, kind, length, precision, scale, nullable, default in rows:
            type_class = self.ischema_names.get(kind, sqltypes.NullType)
            if kind in ("NUMBER", "NUMERIC", "DECIMAL", "DEC"):
                column_type = sqltypes.Numeric(precision=precision, scale=scale)
            elif isinstance(type_class, sqltypes.TypeEngine):
                column_type = type_class.copy()
            elif issubclass(type_class, sqltypes.TIMESTAMP):
                column_type = type_class(timezone=kind == "TIMESTAMP WITH TIME ZONE")
            elif issubclass(type_class, sqltypes.String):
                column_type = type_class(length=length)
            else:
                column_type = type_class()
            columns.append(
                {
                    "name": self.normalize_name(name),
                    "type": column_type,
                    "nullable": nullable == "Y",
                    "default": default,
                    "comment": comments.get(name),
                }
            )
        return columns

    # SQLAlchemy 2 uses the bulk reflection entry point during MetaData.reflect.
    # Its standard implementation dispatches to the safe per-table method above.
    get_multi_columns = DefaultDialect.get_multi_columns
    get_table_options = DefaultDialect.get_table_options
    get_multi_table_options = DefaultDialect.get_multi_table_options

    def get_pk_constraint(self, connection, table_name, schema=None, **kwargs):
        rows = connection.execute(
            text("""
                SELECT K.CONSTRAINT_NAME, C.COLUMN_NAME
                FROM ALL_CONSTRAINTS K JOIN ALL_CONS_COLUMNS C
                  ON C.OWNER = K.OWNER AND C.CONSTRAINT_NAME = K.CONSTRAINT_NAME
                WHERE K.OWNER = :owner AND K.TABLE_NAME = :table_name
                  AND K.CONSTRAINT_TYPE = 'P'
                ORDER BY C.POSITION
            """),
            {"owner": schema or self.default_schema_name, "table_name": table_name},
        ).all()
        return {
            "name": rows[0][0] if rows else None,
            "constrained_columns": [row[1] for row in rows],
        }

    get_multi_pk_constraint = DefaultDialect.get_multi_pk_constraint

    def get_foreign_keys(self, connection, table_name, schema=None, **kwargs):
        rows = connection.execute(
            text("""
                SELECT K.CONSTRAINT_NAME, L.COLUMN_NAME, R.OWNER,
                       R.TABLE_NAME, R.COLUMN_NAME
                FROM ALL_CONSTRAINTS K
                JOIN ALL_CONS_COLUMNS L
                  ON L.OWNER = K.OWNER AND L.CONSTRAINT_NAME = K.CONSTRAINT_NAME
                JOIN ALL_CONS_COLUMNS R
                  ON R.OWNER = K.R_OWNER AND R.CONSTRAINT_NAME = K.R_CONSTRAINT_NAME
                 AND R.POSITION = L.POSITION
                WHERE K.OWNER = :owner AND K.TABLE_NAME = :table_name
                  AND K.CONSTRAINT_TYPE = 'R'
                ORDER BY K.CONSTRAINT_NAME, L.POSITION
            """),
            {"owner": schema or self.default_schema_name, "table_name": table_name},
        )
        keys = {}
        for name, local, owner, table, remote in rows:
            key = keys.setdefault(
                name,
                {
                    "name": name,
                    "constrained_columns": [],
                    "referred_schema": owner,
                    "referred_table": table,
                    "referred_columns": [],
                    "options": {},
                },
            )
            key["constrained_columns"].append(local)
            key["referred_columns"].append(remote)
        return list(keys.values())

    get_multi_foreign_keys = DefaultDialect.get_multi_foreign_keys

    def get_check_constraints(self, connection, table_name, schema=None, **kwargs):
        rows = connection.execute(
            text("""
                SELECT CONSTRAINT_NAME, SEARCH_CONDITION
                FROM ALL_CONSTRAINTS
                WHERE OWNER = :owner AND TABLE_NAME = :table_name
                  AND CONSTRAINT_TYPE = 'C'
                ORDER BY CONSTRAINT_NAME
            """),
            {"owner": schema or self.default_schema_name, "table_name": table_name},
        ).all()
        # Column nullability is reflected separately. Read rows positionally to
        # avoid the driver's uppercase aliases when add_quote_all is enabled.
        not_null = re.compile(
            r'\s*(?:"(?:[^"]|"")+"|[\w$#]+)\s+IS\s+NOT\s+NULL\s*', re.I
        )
        return [
            {"name": self.normalize_name(name), "sqltext": condition}
            for name, condition in rows
            if name
            and condition
            and (kwargs.get("include_all", False) or not not_null.fullmatch(condition))
        ]

    get_multi_check_constraints = DefaultDialect.get_multi_check_constraints

    def get_schema_names(self, connection, **kwargs):
        rows = connection.execute(text("SELECT DISTINCT OWNER FROM ALL_TABLES"))
        return [self.normalize_name(row[0]) for row in rows]
