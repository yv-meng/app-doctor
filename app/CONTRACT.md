# App Doctor 契约（v1）

## 1. 为什么

开发指南把运行时契约写得很细（12.9：socket、PrivateTmp、ReadWritePaths、运行时文件清单、端口、日志），但没有可执行的自检工具。App Doctor 把这些"评审时才检查"的规则变成安装后可随时运行的只读体检，减少应用因配置细节被 On-Hold。

**非目标**：不修改应用、不重启服务、不代替审核、不访问其他应用数据内容。

## 2. 是什么

Deb 单包，`.sock` 模式（TOS 登录 + 管理员授权），只读扫描 `/usr/local/*/config.ini` 等公开元数据，输出评分与修复建议，可导出 Markdown。

## 3. HTTP 契约

| 方法 | 路径 | 认证 | 返回 |
|---|---|---|---|
| GET | `/`、`/app-doctor/` | 无 | `{app, status}` |
| GET | `/api/health` | 必需 | `{ok, app, root}` |
| GET | `/api/scan` | 必需 | 扫描报告 JSON（见 §5） |
| GET | `/api/report` | 必需 | Markdown 文本（`text/markdown`） |
| OPTIONS | 任意 | 无 | 204 |

认证：缺少 `Cookie` 或 `X-Csrf-Token` → `401`。不实现写操作，因此没有 POST。

错误码：`200` 成功、`401` 未认证、`404` 未知路径。扫描内部异常写入该应用的 `checks`（`X001`），不返回 5xx。

## 4. 边界

能碰：

- 读取 `/usr/local/*/config.ini`、`init.d/*.service`、`webui.bz2`、`README.md`、`logs/`（只读）
- 读取 `/var/api/*.sock` 的 stat
- 读取 `/proc/net/tcp`、`/proc/net/tcp6`
- 写自己的 `data/audit.log`、`data/` 缓存

不能碰：

- 修改任何应用文件、服务状态、权限
- 读取应用业务数据（数据库、用户文件）
- 访问网络、docker.sock
- 提权

无权限的目录/文件跳过并在 `hint` 说明，不视为 fail。

## 5. 扫描报告 schema

```json
{
  "generated_at": "2026-12-14T03:00:00+0800",
  "root": "/usr/local",
  "summary": {"apps": 3, "fails": 1, "warns": 4, "average_score": 92.3},
  "apps": [
    {
      "app_id": "demo",
      "name": "demo",
      "version": "1.0.0",
      "type": "deb",
      "score": 87,
      "checks": [
        {"id": "S003", "level": "fail", "message": "demo.service 启用了 PrivateTmp=true", "hint": "会导致 /var/api socket 创建失败，必须移除"}
      ]
    }
  ]
}
```

`level` 只有 `fail` / `warn`。空 `checks` 表示通过。

## 6. 检查项定义（冻结 v1）

| ID | 级别 | 判定 |
|---|---|---|
| D001 | fail | config.ini 缺失或非法 JSON |
| D002-<field> | fail | `id` / `version` / `application_type` / `user` 缺失 |
| D003 | fail | 应用 ID 以保留前缀 `tos` 开头 |
| S001 | warn | 没有 `init.d/*.service` |
| S002 | warn | service 文件不可读 |
| S003 | fail | `PrivateTmp=true` |
| S004 | warn | 未声明 `ReadWritePaths` |
| S005 | warn | `ReadWritePaths` 未覆盖 `data` 与 `logs` |
| S006 | warn | service `User` 与 config `user` 不一致 |
| S007 | warn | 未设置 `NoNewPrivileges=true` |
| S008 | warn | 未设置 `ProtectSystem=strict` |
| W001 | fail | iframe 应用缺少 `webui.bz2` |
| W002 | fail | `webui.bz2` 无法解压或为空 |
| W003 | fail | webui 含未替换占位符（`__APP_ID__` 等） |
| K001 | fail | iframe 应用缺少 `/var/api/<appid>.sock` |
| K002 | warn | socket 权限不是 0660 |
| K003 | warn | socket 权限不可读 |
| P001 | warn | 声明端口不在 8000–19999 |
| P002 | warn | 声明端口未监听（仅当能读取监听表时判定） |
| R001 | warn | 缺少 README.md（运行时文件清单） |
| L001 | warn | `logs/` 超过 100 MB |
| X001 | fail | 扫描过程异常 |

新增检查项只追加 ID，不复用已占用 ID，不改语义。

## 7. 评分

`score = max(0, 100 - 10 * fail 数 - 3 * warn 数)`。评分只用于排序与概览，不作为审核结论。

## 8. 运行时清单

| 路径 | 用途 |
|---|---|
| `/var/api/app-doctor.sock` | 平台代理 socket（0660） |
| `/usr/local/app-doctor/data/audit.log` | 扫描/导出审计（2MB 轮转） |
| `/usr/local/app-doctor/logs/` | 应用日志 |
| Shared Folder: None | 不使用共享文件夹 |

## 9. 版本策略

- 应用版本 `1.0.0`；检查项 ID 集合变更 → 升 MINOR（新增）或 MAJOR（改语义）。
- 扫描根可通过 `SCAN_ROOT` 覆盖，仅用于测试；生产默认 `/usr/local`。

## 10. 测试计划（先定义，后实现）

### 10.1 单元/本地（`test_app_doctor.py`）

前置：临时目录构造 `good-app` 与 `bad-app`（bad 带 PrivateTmp、占位符、ReadWritePaths 缺 logs、User 不一致）。

| # | 断言 | 通过标准 |
|---|---|---|
| 1 | socket_ready | `/tmp/app-doctor-test.sock` 出现 |
| 2 | scan_status | 200 且 `summary.apps == 2` |
| 3 | private_tmp_detected | `bad-app.checks` 含 `S003` |
| 4 | placeholder_detected | 含 `W003` |
| 5 | readwrite_detected | 含 `S005` |
| 6 | user_mismatch_detected | 含 `S006` |
| 7 | score_order | `bad.score < good.score` |
| 8 | markdown_report | 200 且含标题与 `bad-app` |

### 10.2 真实 deb S4（`test_deb_local.py app-doctor`）

前置：root、dpkg、systemd。

| # | 断言 | 通过标准 |
|---|---|---|
| 1 | build/install/start | 全部 rc=0，服务 active |
| 2 | auth_401 / auth_200 | 无头 401，带头 200 |
| 3 | scan | `GET /api/scan` 返回 200 且含 `apps` |
| 4 | ui_bundle | 无占位符、可解压 |
| 5 | stop/uninstall/cleanup | 服务 inactive、无残留 |

### 10.3 回归

每次修改检查项或评分规则，必须重跑 10.1 + 10.2，并在 CHANGELOG 记录影响范围。
