from __future__ import annotations

import base64
import subprocess
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape


@dataclass(frozen=True)
class NotificationSendResult:
    """Outcome of dispatching a Windows native system toast notification."""

    delivered: bool
    backend: str
    detail: str = ""
    report_path: Path | None = None


_POWERSHELL_WINRT_TOAST_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null

$xmlString = [System.Text.Encoding]::UTF8.GetString([System.Convert]::FromBase64String('{B64_XML}'))
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml($xmlString)
$toast = [Windows.UI.Notifications.ToastNotification]::new($xml)
$appId = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($appId).Show($toast)
"""


def build_toast_xml(title: str, body: str, *, silent: bool = False) -> str:
    """Build valid Windows 10/11 WinRT ToastGeneric XML payload (up to 3 body lines)."""
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()][:3]
    text_nodes = [f"<text>{escape(title.strip())}</text>"]
    for ln in lines:
        text_nodes.append(f"<text>{escape(ln)}</text>")
    audio_node = '<audio silent="true"/>' if silent else '<audio src="ms-winsoundevent:Notification.Default"/>'
    joined_texts = "".join(text_nodes)
    return (
        '<toast scenario="reminder">'
        '<visual><binding template="ToastGeneric">'
        '<text placement="attribution">CherryTale Auto · 任务战报</text>'
        f"{joined_texts}"
        "</binding></visual>"
        f"{audio_node}"
        "</toast>"
    )


def save_markdown_report(markdown_text: str, logs_dir: Path, *, prefix: str = "report") -> Path:
    """Persist structured MAA-style execution report to `logs/reports/<prefix>_<ts>.md`."""
    reports_dir = logs_dir / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = reports_dir / f"{prefix}_{ts}.md"
    dest.write_text(markdown_text, encoding="utf-8")
    return dest


def send_windows_toast(
    title: str,
    body: str,
    *,
    play_sound: bool = True,
    timeout_sec: float = 6.0,
) -> NotificationSendResult:
    """Dispatch a native Windows 10/11 Toast notification into Action Center without pip bloat."""
    xml_payload = build_toast_xml(title, body, silent=not play_sound)
    b64_xml = base64.b64encode(xml_payload.encode("utf-8")).decode("ascii")
    ps_code = _POWERSHELL_WINRT_TOAST_SCRIPT.replace("{B64_XML}", b64_xml)
    encoded_cmd = base64.b64encode(ps_code.encode("utf-16le")).decode("ascii")

    try:
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        proc = subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-EncodedCommand",
                encoded_cmd,
            ],
            capture_output=True,
            timeout=timeout_sec,
            creationflags=creationflags,
            check=False,
        )
        if proc.returncode == 0:
            return NotificationSendResult(delivered=True, backend="winrt_toast", detail="Windows 原生通知已发送")
        out_txt = (proc.stderr or proc.stdout or b"").decode("gbk", errors="replace").strip()
        err_msg = out_txt or f"exit={proc.returncode}"
    except Exception as exc:
        err_msg = str(exc)

    # Fallback: play system asterisk chime if WinRT toast is disabled by group policy
    if play_sound:
        try:
            import winsound

            winsound.MessageBeep(winsound.MB_ICONASTERISK)
        except Exception:
            pass
    return NotificationSendResult(
        delivered=False,
        backend="winsound_fallback",
        detail=f"WinRT 系统通知不可用（已在工具战报面板展示）：{err_msg[:160]}",
    )
