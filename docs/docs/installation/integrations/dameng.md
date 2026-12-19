# 达梦 DM8 数据源

适用于 NEU-BI 0.8.2。达梦作为业务数据源接入，使用 `dmPython` 和
`dmSQLAlchemy` 2.0 方言执行查询。

## 安装

在原有依赖安装选项后增加 `--extra datasource_dameng`。例如在 Windows 中执行：

```powershell
uv sync --frozen --all-packages --no-dev --extra base --extra proxy_openai --extra rag --extra storage_chromadb --extra dbgpts --extra datasource_dameng
```

## 页面配置

在数据源页面选择“达梦 DM8”。主机和端口填写 NEU-BI 后端能够访问的地址。
默认端口为 `5236`。登录用户、密码和业务 Schema 分别填写，例如登录用户
`TPCDS_RO`，Schema `TPCDS`。Schema 留空时使用登录用户的默认模式。
Schema 按数据库中实际存储的大小写填写。

“数据源名称”是 NEU-BI 中唯一的连接名称，例如 `dameng_tpcds`。
连接池参数、连接超时和 Schema 会随连接配置保存，重启服务后恢复。

如果 NEU-BI 在本机、数据库在远程服务器的 Docker 内网，可通过 SSH 隧道
转发达梦端口，在页面中填写本机隧道地址。

## 元数据与智能问数

连接器通过可访问的数据字典视图读取业务 Schema 的字段、注释、主键和外键，
保留标识符的原始大小写。多列外键按约束列顺序描述。
RAG 表摘要和直接 SQL 智能体均可获取关联信息。
数据库中未声明的外键关系需要在业务描述中明确提供。

SQL 提示包含达梦的日期字面量、`EXTRACT`、`FETCH FIRST` 和
`OFFSET ... FETCH NEXT` 语法。执行结果沿用原有表格及图表处理流程。

## 前端开发与发布

开发时在 `web` 目录使用 Node.js 运行 Next.js，Windows 示例：

```powershell
$env:API_BASE_URL = 'http://127.0.0.1:5670'
node --max-old-space-size=4096 node_modules/next/dist/bin/next dev
```

后端自带的静态页面需要重新编译 `web`，再把导出的 `web/out` 内容复制到
`packages/dbgpt-app/src/dbgpt_app/static/web`。Linux 可使用项目现有的
`scripts/build_web_static.sh`。
