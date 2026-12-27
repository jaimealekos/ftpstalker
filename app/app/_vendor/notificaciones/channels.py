"""Vías externas de notificación: correo, Telegram, ntfy y webhook."""

from __future__ import annotations

import html
import io
import http.client
import json
import re
import secrets
import smtplib
import socket
import ssl
import urllib.error
import urllib.request
from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from typing import Callable, Mapping
from urllib.parse import urlparse

TIMEOUT = 15
MAX_RESPONSE_BYTES = 1024 * 1024
MAX_TELEGRAM_CHARS = 4096
MAX_NTFY_BYTES = 4096
MAX_DISCORD_CHARS = 2000
TELEGRAM_TOKEN_RE = re.compile(r"\d+:[\w-]{30,}", re.ASCII)
EMAIL_RE = re.compile(r"[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+", re.ASCII)
NTFY_TOPIC_ALPHABET = "abcdefghijkmnpqrstuvwxyz23456789"
NTFY_DEFAULT_SERVER = "https://ntfy.sh"
GMAIL_DEFAULT_HOST = "smtp.gmail.com"
STARTTLS_ERROR = (
    "El servidor no ofrece STARTTLS; usa un servidor cifrado o el puerto 465."
)
SMTP_AUTH_ERROR = (
    "El servidor no admite autenticación con contraseña; revisa el servidor o elige otro."
)


@dataclass(frozen=True)
class Message:
    title: str
    body: str
    url: str | None = None
    html: str | None = None
    level: str = "normal"  # urgent|normal|info


class ChannelError(Exception):
    """Error de configuración o de envío de un canal."""

    def __init__(
        self,
        message: str,
        *,
        field: str | None = None,
        permanent: bool = False,
        retry_after: int | None = None,
    ) -> None:
        super().__init__(message)
        self.field = field
        self.permanent = permanent
        self.retry_after = retry_after


@dataclass(frozen=True)
class Field:
    name: str
    label: str
    secret: bool = False
    required: str = ""
    placeholder: str = ""
    hint: str = ""
    hint_url: str = ""
    hint_url_text: str = ""
    advanced: bool = False


@dataclass(frozen=True)
class Channel:
    id: str
    name: str
    short_name: str
    description: str
    max_text: int
    fields: tuple[Field, ...]
    check: Callable[[dict[str, str]], dict[str, str]]
    send: Callable[[dict[str, str], Message], None]
    initial: Callable[[], dict[str, str]]


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _request(
    url: str,
    *,
    data: bytes | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, bytes, Mapping]:
    """Costura HTTP: una petición sin redirecciones, con límite de tiempo y tamaño."""
    request = urllib.request.Request(url, data=data, headers=dict(headers or {}))
    opener = urllib.request.build_opener(_NoRedirectHandler)
    try:
        with opener.open(request, timeout=TIMEOUT) as response:
            body = response.read(MAX_RESPONSE_BYTES)
            return response.status, body, response.headers
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read(MAX_RESPONSE_BYTES)
        finally:
            exc.close()
        return exc.code, body, exc.headers


def _tls_context() -> ssl.SSLContext:
    return ssl.create_default_context()


def _smtp(host: str, port: int, timeout: int):
    """Costura SMTP: SSL en 465 y SMTP normal con STARTTLS en el resto."""
    if port == 465:
        return smtplib.SMTP_SSL(
            host, port, timeout=timeout, context=_tls_context()
        )
    return smtplib.SMTP(host, port, timeout=timeout)


def _send_request(
    url: str,
    *,
    data: bytes | None = None,
    headers: Mapping[str, str] | None = None,
) -> tuple[int, bytes, Mapping]:
    try:
        return _request(url, data=data, headers=headers)
    except ChannelError:
        raise
    except (TimeoutError, socket.timeout):
        raise ChannelError(
            "Se agotó el tiempo de espera al conectar con el servidor; se reintentará.",
            permanent=False,
        ) from None
    except http.client.HTTPException:
        raise ChannelError(
            "El servidor ha devuelto una respuesta no válida; se reintentará.",
            permanent=False,
        ) from None
    except ValueError:
        raise ChannelError(
            "La petición contiene caracteres o datos no válidos; revisa la configuración del canal.",
            permanent=True,
        ) from None
    except OSError:
        raise ChannelError(
            "No se pudo conectar con el servidor; revisa la conexión y se reintentará.",
            permanent=False,
        ) from None


def _header(headers: Mapping | None, name: str) -> str | None:
    if not headers:
        return None
    value = headers.get(name)
    if value is not None:
        return value
    lowered = name.lower()
    for key, item in headers.items():
        if key.lower() == lowered:
            return item
    return None


def _retry_after(headers: Mapping | None) -> int | None:
    raw = _header(headers, "Retry-After")
    if raw is None:
        return None
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        return None
    return value if value >= 0 else None


def _json_object(body: bytes) -> dict:
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _raise_http_error(status: int, headers: Mapping | None) -> None:
    if 300 <= status < 400:
        raise ChannelError(
            "La dirección redirige a otra; configura la dirección final.",
            permanent=True,
        )
    if status == 429:
        raise ChannelError(
            "Demasiadas peticiones; se reintentará más tarde.",
            permanent=False,
            retry_after=_retry_after(headers),
        )
    if status == 408:
        raise ChannelError(
            "El servidor ha agotado el tiempo de espera; se reintentará.",
            permanent=False,
        )
    if 400 <= status < 500:
        raise ChannelError(
            "El servidor ha rechazado la configuración del canal; revisa los datos.",
            permanent=True,
        )
    if 500 <= status < 600:
        raise ChannelError(
            "El servidor del canal ha fallado; se reintentará.",
            permanent=False,
        )
    raise ChannelError(
        f"Respuesta inesperada del servidor ({status}); revisa la configuración.",
        permanent=False,
    )


def _check_http(status: int, headers: Mapping | None) -> None:
    if 200 <= status < 300:
        return
    _raise_http_error(status, headers)


def _escape_text(value: str) -> str:
    return html.escape(value, quote=True)


def _clip_utf8(value: str, limit: int) -> str:
    encoded = value.encode("utf-8")
    if len(encoded) <= limit:
        return value
    return encoded[:limit].decode("utf-8", errors="ignore")


def _is_ascii_printable(value: str, *, allow_space: bool = False) -> bool:
    lowest = 0x20 if allow_space else 0x21
    return all(lowest <= ord(char) <= 0x7E for char in value)


def _validate_http_url(value: str, field: str):
    if not _is_ascii_printable(value):
        raise ChannelError(
            "La dirección solo puede tener caracteres ASCII imprimibles y sin espacios.",
            field=field,
            permanent=True,
        )
    try:
        parsed = urlparse(value)
        hostname = parsed.hostname
        port = parsed.port
    except ValueError:
        raise ChannelError(
            "La dirección no es válida; revisa el formato y el puerto.",
            field=field,
            permanent=True,
        ) from None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise ChannelError(
            "La dirección debe empezar por http:// o https://.",
            field=field,
            permanent=True,
        )
    if (
        "@" in parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise ChannelError(
            "La dirección no puede incluir usuario ni contraseña.",
            field=field,
            permanent=True,
        )
    if not hostname:
        raise ChannelError(
            "La dirección no tiene un servidor válido.",
            field=field,
            permanent=True,
        )
    if port is not None and not 1 <= port <= 65535:
        raise ChannelError(
            "El puerto de la dirección debe estar entre 1 y 65535.",
            field=field,
            permanent=True,
        )
    return parsed


def _parse_smtp_host(raw: str) -> tuple[str, int]:
    if not raw:
        return GMAIL_DEFAULT_HOST, 465
    if not _is_ascii_printable(raw) or "://" in raw or "/" in raw:
        raise ChannelError(
            "Escribe el servidor con el formato servidor o servidor:puerto.",
            field="host",
            permanent=True,
        )
    host = raw
    port = 465
    if ":" in raw:
        host, port_text = raw.rsplit(":", 1)
        if not host or not port_text.isdigit():
            raise ChannelError(
                "Escribe el servidor con el formato servidor o servidor:puerto.",
                field="host",
                permanent=True,
            )
        port = int(port_text)
        if not 1 <= port <= 65535:
            raise ChannelError(
                "El puerto del servidor debe estar entre 1 y 65535.",
                field="host",
                permanent=True,
            )
    if not host:
        raise ChannelError(
            "Escribe el servidor con el formato servidor o servidor:puerto.",
            field="host",
            permanent=True,
        )
    return host, port


def _check_email_address(value: str, field: str, *, required: str | None = None) -> None:
    if not value:
        if required is not None:
            raise ChannelError(required, field=field, permanent=True)
        return
    if not EMAIL_RE.fullmatch(value) or not _is_ascii_printable(value):
        raise ChannelError(
            "Escribe una dirección de correo válida y sin saltos de línea.",
            field=field,
            permanent=True,
        )


def _check_email_password(password: str, *, required: str | None = None) -> None:
    if not password:
        if required is not None:
            raise ChannelError(required, field="password", permanent=True)
        return
    if not _is_ascii_printable(password, allow_space=True):
        raise ChannelError(
            "La contraseña solo puede tener caracteres ASCII imprimibles.",
            field="password",
            permanent=True,
        )


def _check_email(values: dict[str, str]) -> dict[str, str]:
    user = values.get("user", "").strip()
    password = values.get("password", "").strip()
    recipient = values.get("to", "").strip()
    host = values.get("host", "").strip()
    _check_email_address(user, "user", required="Escribe tu dirección de Gmail.")
    _check_email_password(password, required="Pega la contraseña de aplicación.")
    _check_email_address(recipient, "to")
    host_name, _port = _parse_smtp_host(host)
    if not host or host_name.casefold() == GMAIL_DEFAULT_HOST:
        password = password.replace(" ", "")
    return {
        "user": user,
        "password": password,
        "to": recipient,
        "host": host,
    }


def _email_initial() -> dict[str, str]:
    return {}


def _html_body(message: Message) -> str:
    if message.html is not None:
        return message.html
    parts = [
        f"<p><strong>{_escape_text(message.title)}</strong></p>",
        f"<p>{_escape_text(message.body)}</p>",
    ]
    if message.url:
        url = _escape_text(message.url)
        parts.append(f'<p><a href="{url}">{url}</a></p>')
    return "<html><body>" + "".join(parts) + "</body></html>"


def _send_email(values: dict[str, str], message: Message) -> None:
    user = values.get("user", "").strip()
    password = values.get("password", "").strip()
    recipient = values.get("to", "").strip() or user
    _check_email_address(user, "user", required="Escribe tu dirección de Gmail.")
    _check_email_password(password, required="Pega la contraseña de aplicación.")
    if recipient != user:
        _check_email_address(recipient, "to")
    host, port = _parse_smtp_host(values.get("host", "").strip())
    is_gmail = host.casefold() == GMAIL_DEFAULT_HOST
    plain = message.body
    if message.url:
        plain = f"{message.body}\n\n{message.url}"
    mail = EmailMessage()
    subject = " ".join(message.title.splitlines())
    mail["Subject"] = subject
    mail["From"] = user
    mail["To"] = recipient
    mail["Date"] = formatdate(localtime=True)
    domain = user.rsplit("@", 1)[-1] if "@" in user else None
    mail["Message-ID"] = make_msgid(domain=domain)
    mail.set_content(plain)
    mail.add_alternative(_html_body(message), subtype="html")

    smtp = None
    try:
        smtp = _smtp(host, port, TIMEOUT)
        smtp.ehlo()
        if port != 465:
            if not smtp.has_extn("starttls"):
                raise ChannelError(
                    STARTTLS_ERROR, field="host", permanent=True
                )
            try:
                smtp.starttls(context=_tls_context())
            except smtplib.SMTPNotSupportedError:
                raise ChannelError(
                    STARTTLS_ERROR, field="host", permanent=True
                ) from None
            smtp.ehlo()
        smtp.login(user, password)
        smtp.send_message(mail)
    except ChannelError:
        raise
    except smtplib.SMTPAuthenticationError as exc:
        if 400 <= exc.smtp_code < 500:
            raise ChannelError(
                "El servidor de correo no deja entrar ahora mismo; se reintentará.",
                permanent=False,
            ) from None
        if is_gmail:
            text = (
                "Gmail ha rechazado la contraseña de aplicación. "
                "Crea una nueva en Google y pégala aquí."
            )
        else:
            text = (
                "El servidor ha rechazado la contraseña. "
                "Revísala y pégala de nuevo."
            )
        raise ChannelError(text, field="password", permanent=True) from None
    except smtplib.SMTPRecipientsRefused as exc:
        codes = [code for code, _message in exc.recipients.values()]
        if any(500 <= code < 600 for code in codes):
            raise ChannelError(
                "El servidor de correo ha rechazado el destinatario; revisa la dirección.",
                field="to",
                permanent=True,
            ) from None
        if any(400 <= code < 500 for code in codes):
            raise ChannelError(
                "El servidor de correo no ha aceptado el destinatario ahora; se reintentará.",
                permanent=False,
            ) from None
        raise ChannelError(
            "El servidor de correo ha rechazado el destinatario; revisa la dirección.",
            field="to",
            permanent=True,
        ) from None
    except smtplib.SMTPNotSupportedError:
        raise ChannelError(
            SMTP_AUTH_ERROR, field="host", permanent=True
        ) from None
    except (TimeoutError, socket.timeout):
        raise ChannelError(
            "Se agotó el tiempo de espera al conectar con el correo; se reintentará.",
            permanent=False,
        ) from None
    except smtplib.SMTPResponseException as exc:
        code = getattr(exc, "smtp_code", 0)
        if 400 <= code < 500:
            raise ChannelError(
                "El servidor de correo no ha aceptado el envío ahora; se reintentará.",
                permanent=False,
            ) from None
        raise ChannelError(
            "El servidor de correo ha rechazado el envío; revisa la configuración.",
            permanent=True,
        ) from None
    except (smtplib.SMTPException, OSError):
        raise ChannelError(
            "No se pudo enviar el correo; revisa el servidor y se reintentará.",
            permanent=False,
        ) from None
    finally:
        if smtp is not None:
            try:
                smtp.quit()
            except (smtplib.SMTPException, OSError):
                pass


def _validate_telegram_token(token: str) -> str:
    clean = token.strip()
    if not clean:
        raise ChannelError(
            "Pega la clave que te ha dado @BotFather.",
            field="token",
            permanent=True,
        )
    if not TELEGRAM_TOKEN_RE.fullmatch(clean):
        raise ChannelError(
            "La clave del bot no tiene el formato que da @BotFather.",
            field="token",
            permanent=True,
        )
    return clean


def _check_telegram(values: dict[str, str]) -> dict[str, str]:
    token = _validate_telegram_token(values.get("token", ""))
    return {
        "token": token,
        "chat_id": values.get("chat_id", "").strip(),
        "chat_name": values.get("chat_name", "").strip(),
        "bot": values.get("bot", "").strip(),
    }


def _telegram_initial() -> dict[str, str]:
    return {"token": "", "chat_id": "", "chat_name": "", "bot": ""}


def _telegram_api(token: str, method: str) -> str:
    return f"https://api.telegram.org/bot{token}/{method}"


def _check_telegram_status(status: int, headers: Mapping | None, body: bytes) -> None:
    if 200 <= status < 300:
        return
    if 300 <= status < 400:
        raise ChannelError(
            "La dirección de Telegram redirige a otra; revisa la configuración.",
            permanent=True,
        )
    if status == 401:
        raise ChannelError(
            "La clave del bot no es válida. Copia de nuevo la que da @BotFather.",
            field="token",
            permanent=True,
        )
    if status == 403:
        raise ChannelError(
            "Has bloqueado el bot. Desbloquéalo en Telegram y vuelve a probar.",
            permanent=True,
        )
    if status == 409:
        raise ChannelError(
            "Otro programa está usando este bot. Crea otro bot con @BotFather o para el otro programa.",
            permanent=True,
        )
    if status == 429:
        retry = _retry_after(headers)
        if retry is None:
            parameters = _json_object(body).get("parameters")
            if isinstance(parameters, dict):
                try:
                    retry = int(parameters.get("retry_after"))
                except (TypeError, ValueError):
                    retry = None
        raise ChannelError(
            "Telegram pide esperar antes de reenviar; se reintentará.",
            permanent=False,
            retry_after=retry,
        )
    if status == 408:
        raise ChannelError(
            "Telegram ha agotado el tiempo de espera; se reintentará.",
            permanent=False,
        )
    if 400 <= status < 500:
        raise ChannelError(
            "Telegram ha rechazado la petición; revisa el chat y la clave del bot.",
            permanent=True,
        )
    if 500 <= status < 600:
        raise ChannelError(
            "Telegram ha fallado; se reintentará.",
            permanent=False,
        )
    raise ChannelError(
        f"Respuesta inesperada de Telegram ({status}); revisa la configuración.",
        permanent=False,
    )


def _telegram_html(message: Message) -> str:
    segments: list[tuple[str, str, str]] = [
        ("<b>", message.title, "</b>"),
        ("", "\n\n", ""),
        ("", message.body, ""),
    ]
    if message.url:
        escaped_url = _escape_text(message.url)
        segments.append(("", "\n\n", ""))
        segments.append(
            (f'<a href="{escaped_url}">', message.url, "</a>")
        )
    remaining = MAX_TELEGRAM_CHARS
    pieces: list[str] = []
    for prefix, raw, suffix in segments:
        if remaining <= 0:
            break
        if len(raw) <= remaining:
            pieces.append(prefix + _escape_text(raw) + suffix)
            remaining -= len(raw)
        else:
            clipped = raw[:remaining]
            if clipped:
                pieces.append(prefix + _escape_text(clipped) + suffix)
            remaining = 0
            break
    return "".join(pieces)


def _send_telegram(values: dict[str, str], message: Message) -> None:
    token = _validate_telegram_token(values.get("token", ""))
    chat_id = values.get("chat_id", "").strip()
    if not chat_id:
        raise ChannelError(
            "El bot no está vinculado a ningún chat. Pulsa /start en el bot y vuelve a comprobarlo.",
            field="chat_id",
            permanent=True,
        )
    payload = {
        "chat_id": chat_id,
        "text": _telegram_html(message),
        "parse_mode": "HTML",
        "disable_notification": message.level == "info",
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    status, body, headers = _send_request(
        _telegram_api(token, "sendMessage"),
        data=data,
        headers={"Content-Type": "application/json"},
    )
    _check_telegram_status(status, headers, body)


def telegram_bot(token: str) -> str:
    clean = _validate_telegram_token(token)
    status, body, headers = _send_request(_telegram_api(clean, "getMe"))
    _check_telegram_status(status, headers, body)
    result = _json_object(body).get("result")
    username = result.get("username") if isinstance(result, dict) else None
    if not isinstance(username, str) or not username:
        raise ChannelError(
            "Telegram no ha devuelto el nombre del bot; se reintentará.",
            permanent=False,
        )
    return username


def _chat_display_name(chat: dict) -> str:
    parts = [
        part
        for part in (chat.get("first_name"), chat.get("last_name"))
        if isinstance(part, str) and part
    ]
    if parts:
        return " ".join(parts)
    username = chat.get("username")
    if isinstance(username, str) and username:
        return username
    return str(chat.get("id", ""))


def telegram_find_chat(token: str, code: str) -> tuple[str, str] | None:
    clean = _validate_telegram_token(token)
    # Los últimos 100: sin `offset`, Telegram da los más antiguos y el código no saldría.
    data = json.dumps({"timeout": 0, "offset": -100}).encode("utf-8")
    status, body, headers = _send_request(
        _telegram_api(clean, "getUpdates"),
        data=data,
        headers={"Content-Type": "application/json"},
    )
    _check_telegram_status(status, headers, body)
    try:
        parsed = json.loads(body.decode("utf-8"))
    except (UnicodeDecodeError, ValueError):
        raise ChannelError(
            "Telegram ha devuelto una respuesta no válida; se reintentará.",
            permanent=False,
        ) from None
    if not isinstance(parsed, dict) or not isinstance(parsed.get("result"), list):
        raise ChannelError(
            "Telegram ha devuelto una respuesta no válida; se reintentará.",
            permanent=False,
        )
    result = parsed["result"]
    expected = str(code).strip().casefold()
    commands = {expected, f"/start {expected}"}
    for update in result:
        if not isinstance(update, dict):
            continue
        chat_message = update.get("message")
        if not isinstance(chat_message, dict):
            continue
        chat = chat_message.get("chat")
        if not isinstance(chat, dict) or chat.get("type") != "private":
            continue
        text = chat_message.get("text")
        if not isinstance(text, str):
            continue
        if text.strip().casefold() not in commands:
            continue
        chat_id = chat.get("id")
        if chat_id is None:
            continue
        return str(chat_id), _chat_display_name(chat)
    return None


def _ntfy_default_topic() -> str:
    suffix = "".join(
        secrets.choice(NTFY_TOPIC_ALPHABET) for _ in range(16)
    )
    return f"avisos-{suffix}"


def _check_ntfy(values: dict[str, str]) -> dict[str, str]:
    server = values.get("server", "").strip()
    if server:
        _validate_http_url(server, "server")
        server = server.rstrip("/")
    access_token = values.get("access_token", "").strip()
    if access_token and not _is_ascii_printable(access_token):
        raise ChannelError(
            "La clave de acceso solo puede tener caracteres ASCII imprimibles.",
            field="access_token",
            permanent=True,
        )
    return {
        "topic": values.get("topic", "").strip(),
        "server": server,
        "access_token": access_token,
    }


def _ntfy_initial() -> dict[str, str]:
    return {"topic": _ntfy_default_topic(), "server": "", "access_token": ""}


def _send_ntfy(values: dict[str, str], message: Message) -> None:
    server = values.get("server", "").strip().rstrip("/") or NTFY_DEFAULT_SERVER
    _validate_http_url(server, "server")
    topic = values.get("topic", "").strip()
    if not topic:
        raise ChannelError(
            "Falta el tema del canal ntfy; desactiva y vuelve a activar el canal.",
            field="topic",
            permanent=True,
        )
    token = values.get("access_token", "").strip()
    if token and not _is_ascii_printable(token):
        raise ChannelError(
            "La clave de acceso solo puede tener caracteres ASCII imprimibles.",
            field="access_token",
            permanent=True,
        )
    prio = {"urgent": 5, "normal": 3, "info": 2}.get(message.level, 3)
    payload: dict = {
        "topic": topic,
        "title": message.title,
        "message": _clip_utf8(message.body, MAX_NTFY_BYTES),
        "priority": prio,
    }
    if message.url:
        try:
            parsed_url = urlparse(message.url)
        except ValueError:
            parsed_url = None
        if (
            parsed_url is not None
            and parsed_url.scheme in {"http", "https"}
            and parsed_url.netloc
        ):
            payload["click"] = message.url
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    status, body, response_headers = _send_request(
        f"{server}/", data=data, headers=headers
    )
    _check_http(status, response_headers)


def ntfy_qr(values: dict[str, str]) -> str | None:
    try:
        import segno
    except ImportError:
        return None
    topic = values.get("topic", "").strip()
    if not topic:
        return None
    server = values.get("server", "").strip() or NTFY_DEFAULT_SERVER
    if not _is_ascii_printable(server):
        return None
    try:
        parsed = urlparse(server)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not host:
        return None
    if ":" in host:
        host = f"[{host}]"
    if port:
        host = f"{host}:{port}"
    link = f"ntfy://{host}/{topic}"
    if parsed.scheme == "http":
        link += "?secure=false"
    buffer = io.BytesIO()
    # Con su espacio de nombres y su fondo: la interfaz lo enseña como imagen suelta.
    segno.make(link, micro=False).save(
        buffer, kind="svg", xmldecl=False, omitsize=True, light="white"
    )
    return buffer.getvalue().decode("utf-8").strip()


def _check_webhook(values: dict[str, str]) -> dict[str, str]:
    url = values.get("url", "").strip()
    if not url:
        raise ChannelError(
            "Pega la dirección que te da el otro servicio.",
            field="url",
            permanent=True,
        )
    _validate_http_url(url, "url")
    return {"url": url}


def _webhook_initial() -> dict[str, str]:
    return {}


def _escape_slack(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _join_message(message: Message) -> str:
    text = f"{message.title}\n\n{message.body}" if message.title else message.body
    if message.url:
        text = f"{text}\n{message.url}" if text else message.url
    return text


def _send_webhook(values: dict[str, str], message: Message) -> None:
    url = values.get("url", "").strip()
    if not url:
        raise ChannelError(
            "Falta la dirección del webhook; vuelve a configurar el canal.",
            field="url",
            permanent=True,
        )
    parsed = _validate_http_url(url, "url")
    host = (parsed.hostname or "").casefold()
    is_discord = (
        host in {"discord.com", "www.discord.com", "discordapp.com", "www.discordapp.com"}
        or host.endswith(".discord.com")
        or host.endswith(".discordapp.com")
    ) and parsed.path.startswith("/api/webhooks/")
    if is_discord:
        content = _join_message(message)[:MAX_DISCORD_CHARS]
        payload = {"content": content, "allowed_mentions": {"parse": []}}
    elif host == "hooks.slack.com":
        payload = {"text": _escape_slack(_join_message(message))}
    else:
        payload = {
            "title": message.title,
            "message": message.body,
            "url": message.url,
            "level": message.level,
        }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    status, _body, headers = _send_request(
        url, data=data, headers={"Content-Type": "application/json"}
    )
    _check_http(status, headers)


CHANNELS: dict[str, Channel] = {
    "email": Channel(
        id="email",
        name="Correo",
        short_name="Correo",
        description="Gmail u otro servidor",
        max_text=100000,
        fields=(
            Field(
                name="user",
                label="Tu Gmail",
                required="Escribe tu dirección de Gmail.",
                placeholder="nombre@gmail.com",
            ),
            Field(
                name="password",
                label="Contraseña de aplicación",
                secret=True,
                required="Pega la contraseña de aplicación.",
                hint="Son 16 letras y no es la de tu cuenta.",
                hint_url="https://myaccount.google.com/apppasswords",
                hint_url_text="Crear una en Google",
            ),
            Field(
                name="to",
                label="Enviar a otra dirección",
                placeholder="La misma",
                advanced=True,
            ),
            Field(
                name="host",
                label="Otro servidor de correo",
                placeholder="smtp.gmail.com:465",
                advanced=True,
            ),
        ),
        check=_check_email,
        send=_send_email,
        initial=_email_initial,
    ),
    "telegram": Channel(
        id="telegram",
        name="Telegram",
        short_name="Telegram",
        description="Mensajes de un bot tuyo, gratis",
        max_text=3500,
        fields=(
            Field(
                name="token",
                label="Clave del bot",
                secret=True,
                required="Pega la clave que te ha dado @BotFather.",
                placeholder="123456789:AAH…",
            ),
        ),
        check=_check_telegram,
        send=_send_telegram,
        initial=_telegram_initial,
    ),
    "ntfy": Channel(
        id="ntfy",
        name="Móvil (ntfy)",
        short_name="Móvil",
        description="Notificación en el teléfono, sin crear cuenta",
        max_text=1200,
        fields=(
            Field(
                name="server",
                label="Servidor propio",
                placeholder="https://ntfy.sh",
                advanced=True,
            ),
            Field(
                name="access_token",
                label="Clave de acceso",
                secret=True,
                hint="Solo si tu servidor la pide.",
                advanced=True,
            ),
        ),
        check=_check_ntfy,
        send=_send_ntfy,
        initial=_ntfy_initial,
    ),
    "webhook": Channel(
        id="webhook",
        name="Otro servicio (webhook)",
        short_name="Webhook",
        description="Home Assistant, Discord, Slack…",
        max_text=1800,
        fields=(
            Field(
                name="url",
                label="Dirección",
                secret=True,
                required="Pega la dirección que te da el otro servicio.",
                placeholder="https://…",
                hint="Si es de Discord o Slack, el formato se ajusta solo.",
            ),
        ),
        check=_check_webhook,
        send=_send_webhook,
        initial=_webhook_initial,
    ),
}
