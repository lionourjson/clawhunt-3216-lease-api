# 租约创建接口（#3216）

FastAPI + SQLAlchemy 2 接口实现 `POST /api/space/leases`。本地演示采用虚构租户、合同和工位记录；CRM 数据通过 `TenantCompany`、`Contract` 模型适配桩提供，成功事件写入同事务 `outbox_events` 表。真实部署应将 CRM 查询替换为 S2-CRM 客户端，并由 outbox dispatcher 投递事件。

## 请求

请求头：`X-Org-Id`、`X-User-Id` 必填；`X-Site-Id` 可选，默认 `default`。租户字段取自可信请求上下文，不接受客户端自行指定组织/站点。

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

成功返回 201，包含 `id`、`tenant_id`、`contract_id`、`workstation_ids`、租期及 `status`（`reserved` 或 `active`）。租户不存在、合同不属于该租户或状态不为 `signed`/`signing`、工位不存在时返回 422；占用冲突返回 409，`detail.conflict_workstation_ids` 列出冲突工位。日期格式、UUID、列表长度（1 至 100）、唯一工位和结束日期晚于起租日均由 Pydantic 验证。

## 并发、事务和事件

PostgreSQL 下，按组织、站点和工位 ID 获取事务级 advisory lock，覆盖占用检查至提交；工位 ID 稳定排序以降低多工位死锁风险。当前租期按半开区间 `[start_date, end_date)` 判重，相邻租期可接续。创建租约、关联工位、更新状态和插入 `space.lease_created` outbox 事件在同一 SQLAlchemy 请求事务中提交/回滚。未来起租标记工位和租约为 `reserved`；当天或过去起租为 `occupied`/`active`。

外部 CRM 和消息基础设施未接入；适配表与 outbox 是本地 mock。无幂等键承诺、续签、退租、收费和合同签署工作流不在本单范围。

## 配置和运行

Python 3.11+，PostgreSQL 16。所有部署连接串通过环境变量设置：`APP_DATABASE_URL`、`APP_DATABASE_ADMIN_URL`。示例：

```sh
python -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
export APP_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@HOST:5432/DB'
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

`tests/conftest.py` 使用每用例隔离的 SQLite 数据库验证 API 行为、事件事务结果及状态更新。SQLite fixture 不模拟 PostgreSQL advisory lock 的跨进程语义。生产等价并发用例会创建随机隔离 schema，并验证同工位两请求只有一个成功。针对该并发验收用例，可设置 PostgreSQL 测试连接变量后单独运行：

```sh
APP_TEST_DATABASE_URL='postgresql+psycopg://USER:PASSWORD@<PG_HOST>:5432/DB' python -m pytest -v tests/test_items.py::test_postgres_concurrent_requests_have_one_winner
```

第 3 轮使用 PostgreSQL 实际运行上述并发用例，结果为 `1 passed`；测试断言唯一 201 成功、唯一 409 冲突及冲突工位 ID，并检查数据库中恰有一份租约、一条 outbox 事件且工位状态为 `occupied`。本轮完整套件结果为 `15 passed, 1 warning`。

`APP_TEST_DATABASE_URL` 仅用于并发集成测试；常规 SQLite 测试运行：

```sh
python -m pytest -v
```

## 验收实现位置

- API、租户/合同/工位校验、冲突清单、锁、状态更新和 outbox：`app/main.py`
- 业务/适配桩模型：`app/models/lease.py`
- 输入约束：`app/schemas.py`
- API、边界、事件和并发请求用例：`tests/test_items.py`
