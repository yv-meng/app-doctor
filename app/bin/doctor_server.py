#!/usr/bin/env python3
"""TOS App Doctor：已安装应用运行时契约体检（只读扫描 + .sock 认证 + 报告）。"""

import bz2
import json
import os
import re
import socketserver
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler
from pathlib import Path

APP_ID = "app-doctor"
SCAN_ROOT = Path(os.environ.get("SCAN_ROOT") or "/usr/local")
DATA_DIR = Path(os.environ.get("DATA_DIR") or f"/usr/local/{APP_ID}/data")
SOCKET_PATH = os.environ.get("SOCKET_PATH") or f"/var/api/{APP_ID}.sock"
AUTH_DISABLED = os.environ.get("AUTH_DISABLED") == "1"
PORT_MIN, PORT_MAX = 8000, 19999
PLACEHOLDERS = ("__APP_ID__", "__APP_NAME__", "__UPSTREAM__", "__ADAPTER__")

DATA_DIR.mkdir(parents=True, exist_ok=True)
AUDIT_PATH = DATA_DIR / "audit.log"


def audit(entry: dict) -> None:
    try:
        if AUDIT_PATH.is_file() and AUDIT_PATH.stat().st_size > 2 * 1024 * 1024:
            AUDIT_PATH.replace(AUDIT_PATH.with_suffix(".log.1"))
        with AUDIT_PATH.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except OSError:
        pass


def read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None


def service_files(app_dir: Path) -> list[Path]:
    folder = app_dir / "init.d"
    return sorted(folder.glob("*.service")) if folder.is_dir() else []


def listening_ports() -> set[int]:
    ports: set[int] = set()
    for name in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = Path(name).read_text(encoding="utf-8").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 2:
                continue
            local = parts[1].split(":")
            if len(local) == 2:
                try:
                    ports.add(int(local[1], 16))
                except ValueError:
                    continue
    return ports


def declared_ports(config: dict, app_dir: Path) -> list[int]:
    ports: list[int] = []
    path = str(config.get("path") or "")
    match = re.search(r":(\d{2,5})", path)
    if match:
        ports.append(int(match.group(1)))
    compose = app_dir / "docker-compose.yml"
    if compose.is_file():
        try:
            text = compose.read_text(encoding="utf-8")
        except OSError:
            text = ""
        for match in re.finditer(r"-\s*[\"']?(\d{2,5}):\d{2,5}", text):
            ports.append(int(match.group(1)))
    return sorted(set(ports))


def scan_app(app_dir: Path, listening: set[int]) -> dict:
    checks: list[dict] = []
    config = read_json(app_dir / "config.ini")
    app_id = str((config or {}).get("id") or app_dir.name)
    name = app_id
    version = str((config or {}).get("version") or "")
    app_type = str((config or {}).get("application_type") or "")
    user = str((config or {}).get("user") or "")

    def add(level: str, check_id: str, message: str, hint: str = "") -> None:
        checks.append({"id": check_id, "level": level, "message": message, "hint": hint})

    if config is None:
        add("fail", "D001", "config.ini 缺失或不是合法 JSON", "重新打包并确认 config.ini 为 JSON 语法")
        return {"app_id": app_id, "name": name, "version": version, "type": app_type, "score": 0, "checks": checks}

    for field in ("id", "version", "application_type", "user"):
        if not str(config.get(field) or "").strip():
            add("fail", f"D002-{field}", f"config.ini 缺少 {field}", "补齐字段后重新提交")
    if app_id.startswith("tos"):
        add("fail", "D003", "应用 ID 使用了保留前缀 tos", "创建时改名，发布后不可更改")

    services = service_files(app_dir)
    if not services:
        add("warn", "S001", "未找到 systemd service 文件", "在 init.d/ 放置 <system_id>.service")
    for svc in services:
        try:
            text = svc.read_text(encoding="utf-8", errors="replace")
        except OSError:
            add("warn", "S002", f"无法读取 {svc.name}")
            continue
        if re.search(r"^\s*PrivateTmp\s*=\s*(true|yes|1)\s*$", text, re.MULTILINE | re.IGNORECASE):
            add("fail", "S003", f"{svc.name} 启用了 PrivateTmp=true", "会导致 /var/api socket 创建失败，必须移除")
        rw = re.search(r"^\s*ReadWritePaths\s*=\s*(.+)$", text, re.MULTILINE)
        if not rw:
            add("warn", "S004", f"{svc.name} 未声明 ReadWritePaths", "ProtectSystem=strict 下需显式列出 data/logs")
        else:
            value = rw.group(1)
            if "data" not in value or "logs" not in value:
                add("warn", "S005", f"{svc.name} 的 ReadWritePaths 未覆盖 data/logs", "补充 /usr/local/<appid>/data 与 logs")
        svc_user = re.search(r"^\s*User\s*=\s*(\S+)", text, re.MULTILINE)
        if user and svc_user and svc_user.group(1) != user:
            add("warn", "S006", f"service User={svc_user.group(1)} 与 config user={user} 不一致", "保持一致，平台按 config 创建用户")
        if not re.search(r"^\s*NoNewPrivileges\s*=\s*true", text, re.MULTILINE | re.IGNORECASE):
            add("warn", "S007", f"{svc.name} 未设置 NoNewPrivileges=true", "按安全基线补充")
        if not re.search(r"^\s*ProtectSystem\s*=\s*strict", text, re.MULTILINE | re.IGNORECASE):
            add("warn", "S008", f"{svc.name} 未设置 ProtectSystem=strict", "按安全基线补充")

    webui = app_dir / "webui.bz2"
    if app_type == "deb" and str(config.get("type") or "") == "iframe":
        if not webui.is_file():
            add("fail", "W001", "iframe 应用缺少 webui.bz2", "打包 webui 目录为 bz2")
        else:
            try:
                html = bz2.decompress(webui.read_bytes()).decode("utf-8", "replace")
            except OSError:
                html = ""
            if not html:
                add("fail", "W002", "webui.bz2 无法解压或为空")
            else:
                found = [p for p in PLACEHOLDERS if p in html]
                if found:
                    add("fail", "W003", f"webui 含未替换占位符：{', '.join(found)}", "构建时完成占位符替换")

    sock = Path("/var/api") / f"{app_id}.sock"
    if app_type == "deb" and str(config.get("type") or "") == "iframe":
        if not sock.exists():
            add("fail", "K001", f"未找到 {sock}", "启动服务并确认在 /var/api 创建 socket")
        else:
            try:
                mode = sock.stat().st_mode & 0o777
                if mode != 0o660:
                    add("warn", "K002", f"socket 权限为 {mode:o}，期望 660", "启动后 chmod 660")
            except OSError:
                add("warn", "K003", f"无法读取 {sock} 权限")

    ports = declared_ports(config, app_dir)
    for port in ports:
        if not (PORT_MIN <= port <= PORT_MAX):
            add("warn", "P001", f"端口 {port} 不在推荐范围 {PORT_MIN}-{PORT_MAX}", "改用推荐区间")
        elif listening and port not in listening:
            add("warn", "P002", f"端口 {port} 未监听", "确认服务已启动且端口配置一致")

    if not (app_dir / "README.md").is_file():
        add("warn", "R001", "缺少 README.md（运行时文件清单）", "按开发指南 12.9.6 补充清单")
    logs = app_dir / "logs"
    if logs.is_dir():
        try:
            size = sum(f.stat().st_size for f in logs.rglob("*") if f.is_file())
            if size > 100 * 1024 * 1024:
                add("warn", "L001", f"日志目录超过 100MB（{size // 1024 // 1024}MB）", "配置 logrotate")
        except OSError:
            pass

    score = 100
    for check in checks:
        score -= 10 if check["level"] == "fail" else 3
    return {
        "app_id": app_id,
        "name": name,
        "version": version,
        "type": app_type or "unknown",
        "score": max(0, score),
        "checks": checks,
    }


def scan_all() -> dict:
    listening = listening_ports()
    apps: list[dict] = []
    if SCAN_ROOT.is_dir():
        for app_dir in sorted(SCAN_ROOT.iterdir()):
            if not app_dir.is_dir() or app_dir.name.startswith("."):
                continue
            if not (app_dir / "config.ini").is_file():
                continue
            try:
                apps.append(scan_app(app_dir, listening))
            except Exception as exc:  # noqa: BLE001
                apps.append({"app_id": app_dir.name, "score": 0, "checks": [{"id": "X001", "level": "fail", "message": f"扫描异常：{type(exc).__name__}", "hint": ""}]})
    fails = sum(1 for app in apps for check in app["checks"] if check["level"] == "fail")
    warns = sum(1 for app in apps for check in app["checks"] if check["level"] == "warn")
    average = round(sum(app["score"] for app in apps) / len(apps), 1) if apps else 0
    return {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "root": str(SCAN_ROOT),
        "summary": {"apps": len(apps), "fails": fails, "warns": warns, "average_score": average},
        "apps": apps,
    }


def to_markdown(report: dict) -> str:
    lines = [
        "# TOS App Doctor Report",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Scan root: `{report['root']}`",
        f"- Apps: {report['summary']['apps']}, fails: {report['summary']['fails']}, warns: {report['summary']['warns']}, average score: {report['summary']['average_score']}",
        "",
        "| App | Type | Version | Score | Fails | Warns |",
        "|---|---|---|---|---|---|",
    ]
    for app in report["apps"]:
        fails = sum(1 for c in app["checks"] if c["level"] == "fail")
        warns = sum(1 for c in app["checks"] if c["level"] == "warn")
        lines.append(f"| {app['app_id']} | {app.get('type', '')} | {app.get('version', '')} | {app['score']} | {fails} | {warns} |")
    for app in report["apps"]:
        if not app["checks"]:
            continue
        lines.extend(["", f"## {app['app_id']}", "", "| Level | Check | Message | Hint |", "|---|---|---|---|"])
        for check in app["checks"]:
            lines.append(f"| {check['level']} | {check['id']} | {check['message']} | {check.get('hint', '')} |")
    return "\n".join(lines) + "\n"


class Handler(BaseHTTPRequestHandler):
    server_version = "AppDoctor/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _send(self, status: int, payload, content_type: str = "application/json") -> None:
        body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        if content_type.startswith("text/markdown"):
            body = payload.encode("utf-8") if isinstance(payload, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        origin = self.headers.get("Origin")
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Access-Control-Allow-Credentials", "true")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type, X-Csrf-Token, Cookie")
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self) -> bool:
        if AUTH_DISABLED:
            return True
        return bool((self.headers.get("X-Csrf-Token") or "").strip()) and bool((self.headers.get("Cookie") or "").strip())

    def do_OPTIONS(self):  # noqa: N802
        self._send(204, b"")

    def do_GET(self):  # noqa: N802
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        if path in ("/", f"/{APP_ID}", f"/{APP_ID}/"):
            self._send(200, {"app": APP_ID, "status": "running"})
            return
        if not self._authorized():
            self._send(401, {"error": "unauthorized", "reason": "missing Cookie/X-Csrf-Token"})
            return
        if path.endswith("/api/health"):
            self._send(200, {"ok": True, "app": APP_ID, "root": str(SCAN_ROOT)})
        elif path.endswith("/api/scan"):
            report = scan_all()
            audit({"ts": report["generated_at"], "kind": "scan", "apps": report["summary"]["apps"]})
            self._send(200, report)
        elif path.endswith("/api/report"):
            report = scan_all()
            audit({"ts": report["generated_at"], "kind": "report", "apps": report["summary"]["apps"]})
            self._send(200, to_markdown(report), "text/markdown; charset=utf-8")
        else:
            self._send(404, {"error": "not found"})


class ThreadingUnixServer(socketserver.ThreadingMixIn, socketserver.UnixStreamServer):
    daemon_threads = True
    allow_reuse_address = True


def main() -> int:
    if os.path.exists(SOCKET_PATH):
        try:
            os.unlink(SOCKET_PATH)
        except OSError:
            pass
    os.makedirs(os.path.dirname(SOCKET_PATH), exist_ok=True)
    server = ThreadingUnixServer(SOCKET_PATH, Handler)
    try:
        os.chmod(SOCKET_PATH, 0o660)
    except OSError:
        pass
    print(f"{APP_ID} listening on {SOCKET_PATH}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        try:
            os.unlink(SOCKET_PATH)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
