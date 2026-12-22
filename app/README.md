# App Doctor

只读扫描已安装 TOS 应用的运行时契约，输出评分与修复建议。

## 检查项

| ID | 检查 |
|---|---|
| D001-D003 | config.ini JSON、必需字段、tos 前缀 |
| S001-S008 | systemd：PrivateTmp、ReadWritePaths、User、NoNewPrivileges、ProtectSystem |
| W001-W003 | webui.bz2 存在、可解压、无占位符 |
| K001-K003 | `/var/api/<appid>.sock` 存在与 0660 |
| P001-P002 | 端口范围与监听 |
| R001 | README 运行时清单 |
| L001 | 日志体积 |

## 巡检历史与告警（1.0.3）

- 每次 `/api/scan`（及定时巡检）记录快照到 `data/history.json`（应用数、fails、warns、平均分与各应用分数），按 `history_limit`（10-200）保留；
- 与上一快照对比输出 diff（fails/平均分变化、分数退化的应用），出现退化/新增 fail 且配置了 `notify_url` 时自动向 Notify Hub 发送 `doctor-regression` 事件；
- `POST /api/notify` 手动发送当前摘要（`doctor-summary`）；`GET /api/history?limit=N` 查询历史；`GET/POST /api/config` 配置 `notify_url`、`webhook_token`、`interval_minutes`（定时巡检，0=关闭）、`history_limit`；
- 页面增加趋势表、手动通知按钮与配置区。

## 权限与运行时清单

| 权限/路径 | 用途 |
|---|---|
| `/var/api/app-doctor.sock` | 平台代理 socket（0660） |
| `/usr/local/app-doctor/data` | 扫描缓存、审计、`config.json`、`history.json` |
| `/usr/local/app-doctor/logs` | 应用日志 |
| `/usr/local/*/config.ini` 等 | 只读扫描 |
| Shared Folder: None | 不使用共享文件夹 |

## 限制

- 仅读取 755/644 的公开元数据；无权限的目录会跳过。
- 不修改任何应用文件，不重启服务。

Privacy Policy: https://github.com/yv-meng/tos-privacy
