## 1.0.4
- Rectified per review comments: create service group and user in postinst so the service starts on a clean install.

# app-doctor CHANGELOG

## 1.0.3 (2026-12-20)

- feat: scan history snapshots (`history.json`, retained per `history_limit`) + regression diff (score drops, fails delta, average delta)
- feat: regression alerts to Notify Hub webhook (`doctor-regression`) with optional webhook token; manual `POST /api/notify` summary (`doctor-summary`)
- feat: scheduled inspection thread (`interval_minutes`, 0=off) reusing scan+history+alert pipeline
- feat: `GET /api/history`, `GET/POST /api/config`, `POST /api/notify`; UI adds trend table, notify button and config editor


## 1.0.2 (2026-12-19)

- chore: point help/official to the dedicated repository https://github.com/yv-meng/app-doctor


## 1.0.1 (2026-12-17)

- fix: webui.bz2 改为 tar.bz2 归档（平台 postinst 用 tar -xjf 解压）
- fix: postinst 增加解压与 systemctl enable/start；prerm 区分 remove/upgrade；新增 postrm
- fix: 以单包 .deb 资产直接提交（此前 tar.gz 被平台按双包解析，审核 K04）


## 1.0.0 (2026-12-14)

- 初始发布：只读扫描已安装应用的运行时契约。
- 检查项 v1：D001–D003、S001–S008、W001–W003、K001–K003、P001–P002、R001、L001、X001。
- API：`/api/health`、`/api/scan`、`/api/report`（Markdown）。
- 边界：只读公开元数据；不修改应用、不访问业务数据、不联网。
- 测试：本地双应用对比 8/8。
