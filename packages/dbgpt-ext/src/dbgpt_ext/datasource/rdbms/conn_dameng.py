"""DM8 connector with explicit schema and case-preserving reflection."""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Type

from sqlalchemy import MetaData, create_engine, event, inspect, text
from sqlalchemy.dialects import registry
from sqlalchemy.engine import URL
from sqlalchemy.schema import CreateTable

from dbgpt.core.awel.flow import (
    TAGS_ORDER_HIGH,
    ResourceCategory,
    auto_register_resource,
)
from dbgpt.datasource.rdbms.base import RDBMSConnector, RDBMSDatasourceParameters


@auto_register_resource(
    label="达梦 DM8",
    category=ResourceCategory.DATABASE,
    tags={"order": TAGS_ORDER_HIGH},
    description="达梦数据库，支持指定业务模式及跨用户只读连接。",
)
@dataclass
class DamengParameters(RDBMSDatasourceParameters):
    """The database field is NEU-BI's datasource name, not a DM service name."""

    __type__ = "dameng"

    database: str = field(metadata={"help": "数据源名称，在 NEU-BI 中唯一标识此连接"})
    port: int = field(
        default=5236, kw_only=True, metadata={"help": "达梦端口，默认 5236"}
    )
    driver: str = field(
        default="dameng+dmPython",
        metadata={"help": "达梦 SQLAlchemy 驱动", "tags": "fixed"},
    )
    schema: str = field(
        default="",
        metadata={"help": "业务 Schema，如 TPCDS。留空使用登录用户的默认模式"},
    )
    connection_timeout: int = field(
        default=15, metadata={"help": "建立数据库连接的超时秒数"}
    )

    def db_url(self, ssl: bool = False, charset: Optional[str] = None) -> str:
        """Encode credentials without placing the datasource name in the URL."""
        return URL.create(
            self.driver,
            username=self.user,
            password=self.password,
            host=self.host,
            port=self.port,
        ).render_as_string(hide_password=False)

    def engine_args(self) -> Dict[str, Any]:
        args = super().engine_args()
        # Keep DM's real names, including quoted lowercase and mixed-case names.
        args["connect_args"] = {
            "local_code": 1,
            "connection_timeout": self.connection_timeout,
            "add_quote_all": True,
        }
        if self.schema:
            args["connect_args"]["schema"] = self.schema
        return args

    def create_connector(self) -> "DamengConnector":
        return DamengConnector.from_parameters(self)


class DamengConnector(RDBMSConnector):
    """Use DM's dialect for execution, reflection and result conversion."""

    db_type = "dameng"
    db_dialect = "dm"
    driver = "dameng+dmPython"

    def __init__(self, engine, schema=None, metadata=None, **kwargs):
        schema = schema or inspect(engine).default_schema_name
        if metadata is None:
            metadata = MetaData(schema=schema)
        super().__init__(engine, schema=schema, metadata=metadata, **kwargs)

    @classmethod
    def param_class(cls) -> Type[DamengParameters]:
        return DamengParameters

    @classmethod
    def from_parameters(cls, parameters: DamengParameters) -> "DamengConnector":
        return cls.from_uri_db(
            host=parameters.host,
            port=parameters.port,
            user=parameters.user,
            pwd=parameters.password,
            db_name=parameters.database,
            schema=parameters.schema or None,
            engine_args=parameters.engine_args(),
        )

    @classmethod
    def from_uri_db(
        cls,
        host: str,
        port: int,
        user: str,
        pwd: str,
        db_name: str,
        engine_args: Optional[dict] = None,
        schema: Optional[str] = None,
        **kwargs: Any,
    ) -> "DamengConnector":
        parameters = DamengParameters(
            host=host,
            port=port,
            user=user,
            password=pwd,
            database=db_name,
            schema=schema or "",
        )
        args = parameters.engine_args()
        overrides = dict(engine_args or {})
        args["connect_args"].update(overrides.pop("connect_args", {}))
        args.update(overrides)
        try:
            registry.register(
                "dameng.dmPython",
                "dbgpt_ext.datasource.rdbms.dialect.dameng",
                "DamengDialect",
            )
            engine = create_engine(parameters.db_url(), **args)
        except (ImportError, ModuleNotFoundError) as exc:
            raise ImportError(
                "请安装达梦驱动依赖 datasource_dameng（dmPython 和 dmSQLAlchemy）"
            ) from exc

        try:
            # Every pooled connection must use the same schema, including after a
            # previous caller changed its session schema.
            if schema:
                quoted = engine.dialect.identifier_preparer.quote_identifier(schema)

                @event.listens_for(engine, "checkout")
                def set_schema(dbapi_connection, connection_record, connection_proxy):
                    cursor = dbapi_connection.cursor()
                    try:
                        cursor.execute(f"SET SCHEMA {quoted}")
                    finally:
                        cursor.close()

            return cls(engine, schema=schema, **kwargs)
        except Exception:
            engine.dispose()
            raise

    def _sync_tables_from_db(self):
        self._schema = self._schema or self._inspector.default_schema_name
        names = self._inspector.get_table_names(schema=self._schema)
        if self.view_support:
            names += self._inspector.get_view_names(schema=self._schema)
            self._metadata.reflect(bind=self._engine, schema=self._schema, views=True)
        return set(names)

    @property
    def sql_dialect_prompt(self) -> str:
        return (
            f"达梦 DM8，当前 Schema 为 {self._schema}。"
            "使用给定的真实表名和列名，双引号标识符保持原始大小写，字符串使用单引号。"
            "日期使用 DATE '2001-01-01'，年份月份使用 EXTRACT(YEAR FROM 列)"
            "和 EXTRACT(MONTH FROM 列)。"
            "Top-N 在 ORDER BY 后使用 FETCH FIRST n ROWS ONLY。"
            "分页使用 OFFSET n ROWS FETCH NEXT m ROWS ONLY。"
            "聚合查询中非聚合字段必须包含在 GROUP BY 中，分组筛选使用 HAVING。"
            "仅根据提供的表关联生成 JOIN，不推断不存在的外键。"
        )

    def get_columns(self, table_name: str) -> List[Dict]:
        columns = self._inspector.get_columns(table_name, schema=self._schema)
        primary_key = self._inspector.get_pk_constraint(table_name, schema=self._schema)
        primary_columns = set(primary_key.get("constrained_columns") or [])
        return [
            dict(column, is_in_primary_key=column["name"] in primary_columns)
            for column in columns
        ]

    def get_indexes(self, table_name: str) -> List[Dict]:
        return self._inspector.get_indexes(table_name, schema=self._schema)

    def get_table_comment(self, table_name: str) -> Dict:
        return self._inspector.get_table_comment(table_name, schema=self._schema)

    def get_table_comments(self, db_name: str):
        return [
            (name, self.get_table_comment(name).get("text"))
            for name in sorted(self.get_table_names())
        ]

    def get_column_comments(self, db_name: str, table_name: str):
        return [
            (column["name"], column.get("comment"))
            for column in self.get_columns(table_name)
        ]

    def get_fields(self, table_name: str, db_name=None):
        return [
            (
                column["name"],
                str(column["type"]),
                column.get("default"),
                "YES" if column.get("nullable") else "NO",
                column.get("comment"),
            )
            for column in self.get_columns(table_name)
        ]

    def get_simple_fields(self, table_name: str):
        return self.get_fields(table_name)

    def get_current_db_name(self) -> str:
        return self._schema

    def get_database_names(self) -> List[str]:
        return self._inspector.get_schema_names()

    def get_table_sql_context(self, table_name: str) -> str:
        quote = self._engine.dialect.identifier_preparer.quote_identifier
        table = f"{quote(self._schema)}.{quote(table_name)}"
        keys = self._inspector.get_pk_constraint(table_name, schema=self._schema)
        lines = [f"Qualified table: {table}"]
        primary_columns = keys.get("constrained_columns") or []
        if primary_columns:
            lines.append("PRIMARY KEY (" + ", ".join(map(quote, primary_columns)) + ")")
        for key in self._inspector.get_foreign_keys(table_name, schema=self._schema):
            target_schema = key.get("referred_schema") or self._schema
            target = f"{quote(target_schema)}.{quote(key['referred_table'])}"
            source_columns = ", ".join(map(quote, key["constrained_columns"]))
            target_columns = ", ".join(map(quote, key["referred_columns"]))
            lines.append(
                f"FOREIGN KEY ({source_columns}) REFERENCES {target} ({target_columns})"
            )
        return "\n".join(lines)

    def table_simple_info(self):
        return [self.get_table_info([name]) for name in sorted(self.get_table_names())]

    def get_show_create_table(self, table_name):
        key = (
            f"{self._metadata.schema}.{table_name}"
            if self._metadata.schema
            else table_name
        )
        table = self._metadata.tables[key]
        return str(CreateTable(table).compile(self._engine))

    def query_table_schema(self, table_name: str):
        if table_name not in self.get_usable_table_names():
            raise ValueError(f"Unknown table: {table_name}")
        quote = self._engine.dialect.identifier_preparer.quote_identifier
        return self._query(
            f"SELECT * FROM {quote(self._schema)}.{quote(table_name)} "
            "FETCH FIRST 1 ROWS ONLY"
        )

    def get_users(self):
        with self.session_scope() as session:
            return [(session.execute(text("SELECT USER FROM DUAL")).scalar(), None)]

    def get_grants(self):
        with self.session_scope() as session:
            return session.execute(text("SELECT PRIVILEGE FROM USER_SYS_PRIVS")).all()

    def get_charset(self) -> str:
        with self._engine.connect() as connection:
            return str(connection.connection.driver_connection.server_code)

    def get_collation(self) -> str:
        # DM exposes case sensitivity rather than MySQL's collation variable.
        with self.session_scope() as session:
            flag = session.execute(
                text("SELECT SF_GET_CASE_SENSITIVE_FLAG() FROM DUAL")
            ).scalar()
            return f"CASE_SENSITIVE={flag}"
