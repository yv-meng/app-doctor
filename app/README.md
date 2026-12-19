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

## 权限与运行时清单

| 权限/路径 | 用途 |
|---|---|
| `/var/api/app-doctor.sock` | 平台代理 socket（0660） |
| `/usr/local/app-doctor/data` | 扫描缓存与审计 |
| `/usr/local/app-doctor/logs` | 应用日志 |
| `/usr/local/*/config.ini` 等 | 只读扫描 |
| Shared Folder: None | 不使用共享文件夹 |

## 限制

- 仅读取 755/644 的公开元数据；无权限的目录会跳过。
- 不修改任何应用文件，不重启服务。
