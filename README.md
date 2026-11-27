# 租约创建接口

FastAPI + SQLAlchemy 2 实现 `POST /api/space/leases`。本仓库通过本地 CRM 表适配桩提供虚构租户和合同数据；`space.lease_created` 事件写入同一事务的 outbox 表。部署集成时，将 CRM 查询替换为 S2-CRM 适配器，并由 outbox dispatcher 投递事件。

## 请求与响应

`X-Org-Id`、`X-User-Id` 请求头必填；`X-Site-Id` 可选，默认 `default`。当前为集成适配桩，生产系统应由认证网关注入可信上下文，并替换 `tenant_context` 依赖；这些头本身不提供身份认证。

```http
POST /api/space/leases
Content-Type: application/json
X-Org-Id: org-demo
X-Site-Id: site-demo
X-User-Id: fake-user-1
```

```json
{
  "tenant_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  "contract_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  "workstation_ids": ["cccccccc-cccc-4ccc-8ccc-cccccccccccc"],
  "start_date": "2030-01-01",
  "end_date": "2030-02-01"
}
```

成功返回 201，包含租约 ID、租户/合同 ID、工位 ID、租期和状态。租户不存在、合同不属于该租户或合同状态不是 `signed`/`signing`、工位不存在时返回 422；占用冲突返回 409，`detail.conflict_workstation_ids` 列出冲突工位。工位列表必须包含 1 至 100 个唯一 UUID，结束日期必须晚于起租日。

## 并发、事务和事件

PostgreSQL 16 使用按组织、站点、工位取得的事务级 advisory lock，在占用检查和提交期间串行化同一工位的竞争请求。工位 ID 排序后加锁以降低多工位死锁概率。租期按半开区间 `[start_date, end_date)` 检查，因此相邻租期可以接续。租约、工位关联、工位状态和 `space.lease_created` outbox 事件在同一事务中提交；写入失败时全部回滚。未来起租的租约和工位状态为 `reserved`，当天或过去起租的状态分别为 `active` 和 `occupied`。

本地 CRM 与事件适配使用同一 PostgreSQL 数据库中的 mock 表和 outbox；这里不包含真实 CRM 客户端、消息基础设施投递器或认证系统。幂等键、续签、退租、计费收款和合同签署流程不属于本接口。

## 配置与运行

Python 3.11+、PostgreSQL 16。连接串从 `APP_DATABASE_URL` 环境变量读取；迁移使用同一变量。运行迁移：

```sh
alembic upgrade head
```

启动应用：

```sh
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

快速 API 测试使用隔离 SQLite 数据库；真实并发测试使用隔离 PostgreSQL schema。设置 `APP_TEST_DATABASE_URL` 后运行完整测试套件可执行并发集成测试：

```sh
python -m pytest -v
```

若只运行并发集成测试：

```sh
python -m pytest -v tests/test_items.py::test_postgres_concurrent_requests_have_one_winner
```

## 本次验证记录

运行环境：Python 3.12.14、FastAPI 0.118.0、SQLAlchemy 2.0.44、Alembic 1.16.5、Pydantic 2.12.3、pytest 8.4.2。

- `python -m pytest -v`：15 passed、1 skipped、1 warning。未设置 `APP_TEST_DATABASE_URL` 时 PostgreSQL 并发用例会跳过。
- 设置 `APP_TEST_DATABASE_URL` 后执行完整 `python -m pytest -v`：16 passed、1 warning。PostgreSQL 用例验证两个并发请求中恰有一个 201 和一个 409；冲突响应含工位 ID；数据库只有一份租约、一条事件，工位状态为 `occupied`。
- `python -m compileall -q app tests alembic`：通过。
- `python -m alembic upgrade head --sql`：通过，生成初始 PostgreSQL schema 的 SQL；未应用到持久数据库。

pytest 输出的一条 warning 是 Starlette TestClient 对 anyio BlockingPortal 别名的弃用提示。完整测试还覆盖未来起租预留、既有租赁/预留冲突、冲突清单、租户和合同归属/状态、跨组织和站点隔离、工位缺失、空/重复工位、日期和 UUID 校验、100 个上限与 101 个超限、缺少身份头、事件 outbox 写入失败回滚、相邻租期可接续。
