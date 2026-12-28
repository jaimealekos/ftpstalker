"""Reglas y servicio del módulo `nucleo`."""

from __future__ import annotations

import html
import logging
import secrets
from collections.abc import Callable, Mapping
from datetime import datetime, time, timedelta, timezone, tzinfo
from pathlib import Path
from threading import Event, Lock, RLock, Thread
from typing import Any
from urllib.parse import urlparse

from .store import Delivery, EmailContent, Notice, Store

from .channels import (
    CHANNELS,
    NTFY_DEFAULT_SERVER,
    ChannelError,
    Message,
    ntfy_qr,
    telegram_bot,
    telegram_find_chat,
)

LEVELS = ("urgent", "normal", "info")
RHYTHMS = ("now", "daily", "weekly", "off")
DIGEST_MODES = ("daily", "weekly")
DEFAULT_QUIET = {"on": False, "from": "23:00", "to": "08:00", "urgent_passes": True}
DEFAULT_BELL = {"on": False, "popup": True}
DEFAULT_DIGEST_TIME = "09:00"
DEFAULT_FALLBACK = "auto"
RETRY_DELAYS = (60, 300, 900, 3600)
PERMANENT_RETRY = 6 * 3600
BATCH_WAIT = 60
ABANDON_AGE = timedelta(days=7)
PURGE_AGE = timedelta(days=30)
TELEGRAM_CODE_TTL = timedelta(minutes=15)
# Consultas seguidas que pueden fallar antes de cortar la espera del enlace:
# Telegram rechaza dos a la vez, y basta con tener abiertas dos pestañas.
TELEGRAM_POLL_TOLERANCE = 5
TELEGRAM_CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
POLL_SECONDS = 5.0
DEFAULT_MAX_TEXT = 1200
# En un mensaje agrupado cada aviso ocupa una línea; así ninguna llena el mensaje.
LINE_TITLE_CHARS = 200
LINE_BODY_CHARS = 300

MONTHS = ("ene", "feb", "mar", "abr", "may", "jun",
          "jul", "ago", "sep", "oct", "nov", "dic")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def _parse_iso(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def _validate_level(level: Any) -> str:
    if level not in LEVELS:
        raise ValueError(
            "El nivel debe ser «urgent», «normal» o «info»."
        )
    return level


def _validate_url(url: Any) -> str | None:
    if url is None:
        return None
    if not isinstance(url, str):
        return None
    try:
        parsed = urlparse(url)
    except ValueError:
        return None
    if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
        return None
    return url


def _parse_hhmm(value: Any, field: str = "hora") -> tuple[int, int]:
    if not isinstance(value, str) or len(value) != 5 or value[2] != ":":
        raise ValueError(f"La {field} debe tener el formato HH:MM.")
    hour_s, minute_s = value[:2], value[3:]
    if not (hour_s.isdigit() and minute_s.isdigit()):
        raise ValueError(f"La {field} debe tener el formato HH:MM.")
    hour, minute = int(hour_s), int(minute_s)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"La {field} no es una hora válida.")
    return hour, minute


def _retry_delay(attempt: int, err: ChannelError) -> timedelta:
    if err.permanent:
        delay = PERMANENT_RETRY
    else:
        delay = RETRY_DELAYS[min(max(attempt, 1), len(RETRY_DELAYS)) - 1]
    asked = min(err.retry_after or 0, ABANDON_AGE.total_seconds())
    return timedelta(seconds=max(delay, asked))


def _clip(text: str, limit: int) -> str:
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _config_rev(cfg: dict | None) -> int:
    """Cambia solo cuando el usuario toca la vía, no con cada envío."""
    return int(cfg.get("rev", 0)) if cfg else 0


def _top_level(notices: list[Notice]) -> str:
    return min((n.level for n in notices), key=LEVELS.index)


def _format_duration(delta: timedelta) -> str:
    seconds = max(0, int(delta.total_seconds()))
    if seconds < 60:
        return f"{seconds} s"
    if seconds < 3600:
        return f"{seconds // 60} min"
    if seconds < 86400:
        return f"{seconds // 3600} h"
    days = seconds // 86400
    return "1 día" if days == 1 else f"{days} días"


class Notifier:
    """Guarda avisos y decide cuándo y por qué vía salen."""

    def __init__(
        self,
        path: str | Path,
        *,
        app_name: str,
        tz: tzinfo,
        app_url: str | None = None,
        email_renderers: Mapping[
            str, Callable[[list[Notice]], EmailContent | None]
        ] | None = None,
        clock: Callable[[], datetime] = _now_utc,
        channels: Mapping[str, Any] = CHANNELS,
        on_event: Callable[[str, str], None] | None = None,
        cipher: Any = None,
    ):
        if not isinstance(app_name, str) or not app_name:
            raise ValueError("El nombre de la aplicación es obligatorio.")
        if not isinstance(tz, tzinfo):
            raise ValueError("La zona horaria debe ser un objeto tzinfo.")
        self._app_name = app_name
        self._tz = tz
        self._app_url = _validate_url(app_url)
        self._renderers = dict(email_renderers or {})
        self._clock = clock
        self._channels = dict(channels)
        self._on_event = on_event
        self._store = Store(path, cipher=cipher)
        self._meta_lock = RLock()
        self._tick_lock = Lock()
        self._thread_lock = Lock()
        self._stop_event = Event()
        self._thread: Thread | None = None

    # --- utilidades internas ---

    def _now(self) -> datetime:
        try:
            value = self._clock()
        except Exception as exc:
            raise ValueError("El reloj falló al dar la hora.") from exc
        if not isinstance(value, datetime) or value.tzinfo is None:
            raise ValueError("El reloj debe devolver una fecha con zona horaria.")
        return value.astimezone(timezone.utc)

    def _event(self, level: str, text: str) -> None:
        if self._on_event is None:
            return
        try:
            self._on_event(level, text)
        except Exception:
            logging.getLogger(__name__).exception(
                "El manejador de eventos falló al registrar: %s", text
            )

    def _channel_key(self, channel_id: str) -> str:
        return f"channel:{channel_id}"

    def _get_channel_cfg(self, channel_id: str) -> dict | None:
        return self._store.get_config(self._channel_key(channel_id))

    def _save_channel_cfg(self, channel_id: str, cfg: dict) -> None:
        self._store.set_config(self._channel_key(channel_id), cfg)

    def _channel_name(self, channel_id: str) -> str:
        channel = self._channels.get(channel_id)
        if channel is not None:
            name = getattr(channel, "name", None)
            if name:
                return str(name)
        return channel_id

    def _has_other_working_channel(self, channel_id: str) -> bool:
        for other in self._channels:
            if other == channel_id:
                continue
            cfg = self._get_channel_cfg(other)
            if (
                cfg
                and cfg.get("on")
                and cfg.get("verified")
                and not cfg.get("failing")
            ):
                return True
        return False

    def _default_rhythm(self, channel_id: str) -> dict[str, str]:
        if channel_id == "email" and self._has_other_working_channel(channel_id):
            return {"urgent": "now", "normal": "daily", "info": "daily"}
        return {"urgent": "now", "normal": "now", "info": "now"}

    def _new_channel_cfg(self, channel_id: str, values: dict) -> dict:
        return {
            "on": False,
            "verified": False,
            "initialized": False,
            "failing": False,
            "error": None,
            "values": dict(values or {}),
            "rhythm": self._default_rhythm(channel_id),
            "rev": 0,
            "fail_streak": 0,
            "retry_at": None,
            "failed_since": None,
            "last_sent": None,
        }

    def _bell(self) -> dict:
        value = self._store.get_config("bell", None)
        if not isinstance(value, dict):
            return dict(DEFAULT_BELL)
        merged = dict(DEFAULT_BELL)
        merged.update(value)
        return merged

    def _quiet(self) -> dict:
        value = self._store.get_config("quiet", None)
        if not isinstance(value, dict):
            return dict(DEFAULT_QUIET)
        merged = dict(DEFAULT_QUIET)
        merged.update(value)
        return merged

    def _digest_time(self) -> str:
        value = self._store.get_config("digest_time", DEFAULT_DIGEST_TIME)
        if not isinstance(value, str):
            return DEFAULT_DIGEST_TIME
        return value

    def _fallback_setting(self) -> str:
        value = self._store.get_config("fallback", DEFAULT_FALLBACK)
        if not isinstance(value, str):
            return DEFAULT_FALLBACK
        return value

    def _next_daily(self, now: datetime, digest_time: str) -> datetime:
        hour, minute = _parse_hhmm(digest_time, "hora del resumen")
        local = now.astimezone(self._tz)
        target_time = time(hour, minute)
        candidate_date = local.date()
        if local.time() > target_time:
            candidate_date = candidate_date + timedelta(days=1)
        target = datetime.combine(candidate_date, target_time, tzinfo=self._tz)
        return target.astimezone(timezone.utc)

    def _next_weekly(self, now: datetime, digest_time: str) -> datetime:
        hour, minute = _parse_hhmm(digest_time, "hora del resumen")
        local = now.astimezone(self._tz)
        target_time = time(hour, minute)
        days_ahead = (0 - local.weekday()) % 7
        candidate_date = local.date() + timedelta(days=days_ahead)
        if candidate_date == local.date() and local.time() > target_time:
            candidate_date = candidate_date + timedelta(days=7)
        target = datetime.combine(candidate_date, target_time, tzinfo=self._tz)
        return target.astimezone(timezone.utc)

    def _due_for_new(
        self, channel_id: str, level: str, rhythm: str, now: datetime
    ) -> datetime:
        if rhythm == "now":
            if level == "urgent":
                return now
            existing = self._store.earliest_pending_due(
                channel_id, "now", ("normal", "info")
            )
            if existing is not None:
                # Nunca en el pasado: el plazo de abandono cuenta desde aquí.
                return max(existing, now)
            return now + timedelta(seconds=BATCH_WAIT)
        if rhythm == "daily":
            return self._next_daily(now, self._digest_time())
        if rhythm == "weekly":
            return self._next_weekly(now, self._digest_time())
        raise ValueError(f"Ritmo desconocido: «{rhythm}».")

    def _in_quiet_hours(self, now: datetime, quiet: dict) -> bool:
        if not quiet.get("on"):
            return False
        start = quiet.get("from", "23:00")
        end = quiet.get("to", "08:00")
        start_min = _parse_hhmm(start, "hora de inicio")[0] * 60 + _parse_hhmm(
            start, "hora de inicio"
        )[1]
        end_min = _parse_hhmm(end, "hora de fin")[0] * 60 + _parse_hhmm(
            end, "hora de fin"
        )[1]
        if start_min == end_min:
            return False
        local = now.astimezone(self._tz)
        current = local.hour * 60 + local.minute
        if start_min < end_min:
            return start_min <= current < end_min
        return current >= start_min or current < end_min

    def _held_by_quiet(self, delivery: Delivery, now: datetime) -> bool:
        quiet = self._quiet()
        if not self._in_quiet_hours(now, quiet):
            return False
        if delivery.rhythm in DIGEST_MODES:
            return True
        if delivery.notice.level == "urgent" and quiet.get("urgent_passes", True):
            return False
        return True

    # --- interfaz pública ---

    def notify(
        self,
        title: str,
        body: str = "",
        *,
        level: str = "normal",
        url: str | None = None,
        kind: str = "",
        data: dict | None = None,
        html: str | None = None,
        dedupe_key: str | None = None,
        expires_at: datetime | None = None,
    ) -> int | None:
        _validate_level(level)
        if not isinstance(title, str):
            raise ValueError("El título debe ser texto.")
        if not isinstance(body, str):
            raise ValueError("El cuerpo debe ser texto.")
        if not isinstance(kind, str):
            raise ValueError("El tipo debe ser texto.")
        if data is not None and not isinstance(data, dict):
            raise ValueError("Los datos deben ser un objeto.")
        if html is not None and not isinstance(html, str):
            raise ValueError("El HTML debe ser texto.")
        if dedupe_key is not None and not isinstance(dedupe_key, str):
            raise ValueError("La clave de deduplicación debe ser texto.")
        clean_url = _validate_url(url)
        if expires_at is not None:
            if not isinstance(expires_at, datetime) or expires_at.tzinfo is None:
                raise ValueError("La caducidad debe ser una fecha con zona horaria.")
            expires_at = expires_at.astimezone(timezone.utc)
        with self._meta_lock:
            now = self._now()
            if dedupe_key is not None:
                existing = self._store.find_notice_by_dedupe(dedupe_key)
                if existing is not None:
                    return None
            bell = self._bell()
            deliveries: list[tuple[str, str, datetime]] = []
            for channel_id in self._channels:
                cfg = self._get_channel_cfg(channel_id)
                if not cfg:
                    continue
                if not (cfg.get("on") and cfg.get("verified")):
                    continue
                rhythm_map = dict(cfg.get("rhythm") or {})
                rhythm = rhythm_map.get(level, "now")
                if rhythm not in RHYTHMS:
                    rhythm = "now"
                if rhythm == "off":
                    continue
                due = self._due_for_new(channel_id, level, rhythm, now)
                deliveries.append((channel_id, rhythm, due))
            notice_id = self._store.add_notice(
                created_at=now,
                level=level,
                kind=kind,
                title=title,
                body=body,
                url=clean_url,
                data=dict(data or {}),
                html=html,
                in_app=bool(bell.get("on")),
                dedupe_key=dedupe_key,
                expires_at=expires_at,
                deliveries=deliveries,
            )
            return notice_id

    def problem(
        self,
        key: str,
        title: str,
        body: str = "",
        *,
        level: str = "normal",
        url: str | None = None,
    ) -> bool:
        if not isinstance(key, str) or not key:
            raise ValueError("La clave de la avería es obligatoria.")
        _validate_level(level)
        if not isinstance(title, str):
            raise ValueError("El título debe ser texto.")
        if not isinstance(body, str):
            raise ValueError("El cuerpo debe ser texto.")
        clean_url = _validate_url(url)
        with self._meta_lock, self._store.transaction():
            now = self._now()
            if not self._store.open_incident(key, now):
                return False
            notice_id = self.notify(
                title, body, level=level, url=clean_url
            )
            return notice_id is not None

    def solved(self, key: str, title: str, body: str = "") -> bool:
        if not isinstance(key, str) or not key:
            raise ValueError("La clave de la avería es obligatoria.")
        if not isinstance(title, str):
            raise ValueError("El título debe ser texto.")
        if not isinstance(body, str):
            raise ValueError("El cuerpo debe ser texto.")
        with self._meta_lock, self._store.transaction():
            opened_at = self._store.close_incident(key)
            if opened_at is None:
                return False
            now = self._now()
            duration = _format_duration(now - opened_at)
            extra = f"Duró {duration}"
            final_body = f"{body}\n{extra}" if body else extra
            notice_id = self.notify(title, final_body)
            return notice_id is not None

    def is_active(self) -> bool:
        with self._meta_lock:
            if self._bell().get("on"):
                return True
            for channel_id in self._channels:
                cfg = self._get_channel_cfg(channel_id)
                if cfg and cfg.get("on") and cfg.get("verified"):
                    return True
            return False

    def import_channel(
        self,
        channel_id: str,
        values: dict[str, str],
        rhythm: dict[str, str] | None = None,
    ) -> bool:
        if channel_id not in self._channels:
            raise ValueError(f"Canal desconocido: «{channel_id}».")
        if not isinstance(values, Mapping):
            raise ValueError("Los valores del canal deben ser un objeto.")
        if rhythm is not None:
            if not isinstance(rhythm, Mapping):
                raise ValueError("El ritmo debe ser un objeto.")
            for lvl, value in rhythm.items():
                if lvl not in LEVELS:
                    raise ValueError(f"Nivel desconocido en el ritmo: «{lvl}».")
                if value not in RHYTHMS:
                    raise ValueError(f"Ritmo desconocido: «{value}».")
        channel = self._channels[channel_id]
        with self._meta_lock:
            if self._store.config_exists(self._channel_key(channel_id)):
                return False
            try:
                checked = channel.check(dict(values))
            except ChannelError:
                raise
            except Exception:
                raise ChannelError(
                    "No se pudieron validar los datos de la vía.",
                    permanent=True,
                ) from None
            if not isinstance(checked, dict):
                checked = dict(checked)
            cfg = self._new_channel_cfg(channel_id, checked)
            if rhythm is not None:
                cfg["rhythm"].update(dict(rhythm))
            cfg["on"] = True
            cfg["verified"] = True
            cfg["initialized"] = True
            cfg["failing"] = False
            cfg["error"] = None
            cfg["rev"] = 1
            self._save_channel_cfg(channel_id, cfg)
            return True

    def set_digest_time(self, value: str) -> None:
        _parse_hhmm(value, "hora del resumen")
        with self._meta_lock:
            old = self._digest_time()
            self._store.set_config("digest_time", value)
            if old != value:
                self._recalc_summary_deliveries(self._now())

    def tick(self) -> int:
        if not self._tick_lock.acquire(blocking=False):
            return 0
        try:
            now = self._now()
            self._cleanup(now)
            sent = 0
            with self._meta_lock:
                order = list(self._channels.keys())
            for channel_id in order:
                sent += self._process_channel(channel_id, now)
            return sent
        finally:
            self._tick_lock.release()

    def start(self) -> None:
        with self._thread_lock:
            if self._thread is not None and self._thread.is_alive():
                return
            self._stop_event.clear()
            self._thread = Thread(
                target=self._run_loop,
                name="notificaciones",
                daemon=True,
            )
            self._thread.start()

    def stop(self) -> None:
        with self._thread_lock:
            thread = self._thread
            if thread is None:
                return
            self._stop_event.set()
        thread.join(timeout=20)
        with self._thread_lock:
            if self._thread is thread and not thread.is_alive():
                self._thread = None

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                self.tick()
            except Exception:
                logging.getLogger(__name__).exception(
                    "Falló un ciclo de envío de notificaciones"
                )
            self._stop_event.wait(POLL_SECONDS)

    # --- limpieza y entregas ---

    def _cleanup(self, now: datetime) -> None:
        pending = self._store.list_pending_deliveries()
        to_drop: list[int] = []
        for delivery in pending:
            expired = (
                delivery.expires_at is not None and now >= delivery.expires_at
            )
            too_old = now - delivery.first_due_at >= ABANDON_AGE
            if expired or too_old:
                to_drop.append(delivery.id)
        if to_drop:
            self._store.drop_deliveries(to_drop)
        self._store.purge_notices(now - PURGE_AGE)

    def _process_channel(self, channel_id: str, now: datetime) -> int:
        total = 0
        while True:
            cfg = self._get_channel_cfg(channel_id)
            if not cfg or not (cfg.get("on") and cfg.get("verified")):
                return total
            allowed = [
                d
                for d in self._store.list_pending_deliveries(channel_id)
                if d.due_at <= now and not self._held_by_quiet(d, now)
            ]
            if not allowed:
                return total
            paused = self._is_paused(cfg, now)
            if cfg.get("failing"):
                if not paused:
                    probe = [min(allowed, key=lambda d: d.id)]
                    sent, recovered = self._send_batch(channel_id, cfg, probe, now)
                    total += sent
                    if recovered:
                        continue
                return total + self._divert_due(channel_id, now)
            if paused:
                return total
            sent, ok = self._send_batch(
                channel_id, cfg, self._choose_batch(allowed), now
            )
            total += sent
            if ok:
                continue
            after = self._get_channel_cfg(channel_id)
            if not after or not after.get("failing"):
                return total

    def _is_paused(self, cfg: dict, now: datetime) -> bool:
        """Tras un fallo la vía entera espera, no solo el aviso que falló."""
        retry_at = _parse_iso(cfg.get("retry_at"))
        return retry_at is not None and now < retry_at

    def _choose_batch(self, due: list[Delivery]) -> list[Delivery]:
        """Lo siguiente que sale: urgentes (sueltos hasta tres), al momento o resumen."""
        urgent = [
            d for d in due if d.rhythm == "now" and d.notice.level == "urgent"
        ]
        if urgent:
            return urgent if len(urgent) > 3 else urgent[:1]
        return [d for d in due if d.rhythm == "now"] or due

    def _divert_due(self, channel_id: str, now: datetime) -> int:
        by_reserve: dict[str, list[Delivery]] = {}
        for delivery in self._store.list_pending_deliveries(channel_id):
            if delivery.due_at > now or self._held_by_quiet(delivery, now):
                continue
            about = None
            if delivery.notice.kind == "channel_status":
                about = delivery.notice.data.get("about")
            reserve = self._reserve_channel_for(channel_id, extra_exclude=about)
            if reserve is None:
                continue
            state = self._store.delivery_state(delivery.notice_id, reserve)
            if state == "sent":
                self._store.update_delivery(delivery.id, state="sent")
            if state in ("sent", "pending"):
                continue  # pendiente: se cierra cuando la reserva lo mande por su cuenta
            by_reserve.setdefault(reserve, []).append(delivery)
        sent = 0
        for reserve, waiting in by_reserve.items():
            while waiting:
                cfg = self._get_channel_cfg(reserve)
                if not cfg or self._is_paused(cfg, now):
                    break
                batch = self._choose_batch(waiting)
                messages, ok = self._send_batch(reserve, cfg, batch, now)
                sent += messages
                if not ok:
                    break
                done = {d.id for d in batch}
                waiting = [d for d in waiting if d.id not in done]
        return sent

    def _reserve_channel_for(
        self, exclude_id: str, extra_exclude: str | None = None
    ) -> str | None:
        setting = self._fallback_setting()
        if setting == "none":
            return None
        excludes = {exclude_id}
        if extra_exclude:
            excludes.add(extra_exclude)

        def usable(cid: str) -> bool:
            if cid in excludes:
                return False
            cfg = self._get_channel_cfg(cid)
            return bool(
                cfg
                and cfg.get("on")
                and cfg.get("verified")
                and not cfg.get("failing")
            )

        if setting == "auto":
            for cid in self._channels:
                if usable(cid):
                    return cid
            return None
        if setting in self._channels and usable(setting):
            return setting
        return None

    def _single_message(self, notice: Notice) -> Any:
        return Message(
            title=notice.title,
            body=notice.body,
            url=notice.url,
            html=notice.html,
            level=notice.level,
        )

    def _notice_line(self, notice: Notice, with_url: bool) -> str:
        line = f"• {_clip(notice.title, LINE_TITLE_CHARS)}"
        summary = _clip(" ".join(notice.body.split()), LINE_BODY_CHARS)
        if summary:
            line += f": {summary}"
        if with_url and notice.url:
            line += f" — {notice.url}"
        return line

    def _notice_item(self, notice: Notice) -> str:
        item = f"<li><strong>{html.escape(notice.title)}</strong>"
        summary = _clip(" ".join(notice.body.split()), LINE_BODY_CHARS)
        if summary:
            item += f": {html.escape(summary)}"
        if notice.url:
            url = html.escape(notice.url)
            item += f' — <a href="{url}">{url}</a>'
        return item + "</li>"

    def _grouped_message(self, channel_id: str, notices: list[Notice]) -> Message:
        is_email = channel_id == "email"
        return Message(
            title=f"{len(notices)} avisos de {self._app_name}",
            body="\n".join(self._notice_line(n, is_email) for n in notices),
            url=None if is_email else self._app_url,
            html=(
                "<ul>" + "".join(self._notice_item(n) for n in notices) + "</ul>"
                if is_email
                else None
            ),
            level=_top_level(notices),
        )

    def _split_to_fit(
        self, channel_id: str, deliveries: list[Delivery]
    ) -> list[list[Delivery]]:
        """Trocea para que ningún mensaje pase de `max_text` y nada se quede fuera.

        Cuenta octetos: es como limita ntfy, y en las demás vías solo sobra margen.
        """
        limit = getattr(self._channels[channel_id], "max_text", DEFAULT_MAX_TEXT)
        chunks: list[list[Delivery]] = [[]]
        size = 0
        for delivery in deliveries:
            text = self._notice_line(delivery.notice, channel_id == "email")
            line = len(text.encode("utf-8", "replace")) + 1
            if chunks[-1] and size + line > limit:
                chunks.append([])
                size = 0
            chunks[-1].append(delivery)
            size += line
        return chunks

    def _render_email(
        self, kind: str, deliveries: list[Delivery]
    ) -> tuple[bool, Message | None]:
        """(vale, mensaje). Si el programa falla al dibujarlo, se usa el formato común."""
        notices = [d.notice for d in deliveries]
        try:
            content = self._renderers[kind](notices)
            if content is None:
                return True, None
            return True, Message(
                title=content.subject,
                body=content.text,
                url=None,
                html=content.html,
                level=_top_level(notices),
            )
        except Exception as exc:
            self._event(
                "error", f"No se pudo dar formato al correo de «{kind}»: {exc}"
            )
            return False, None

    def _build_messages(
        self, channel_id: str, deliveries: list[Delivery]
    ) -> list[tuple[Message | None, list[Delivery]]]:
        """Mensajes que cubren todas las entregas; None = darlas por entregadas."""
        results: list[tuple[Message | None, list[Delivery]]] = []
        by_kind: dict[str, list[Delivery]] = {}
        common: list[Delivery] = []
        for delivery in deliveries:
            kind = delivery.notice.kind
            if channel_id == "email" and kind in self._renderers:
                by_kind.setdefault(kind, []).append(delivery)
            else:
                common.append(delivery)
        for kind, subset in by_kind.items():
            valid, message = self._render_email(kind, subset)
            if valid:
                results.append((message, subset))
            else:
                common.extend(subset)
        for chunk in self._split_to_fit(channel_id, common) if common else []:
            notices = [d.notice for d in chunk]
            if len(notices) == 1:
                results.append((self._single_message(notices[0]), chunk))
            else:
                results.append((self._grouped_message(channel_id, notices), chunk))
        return results

    def _try_send(
        self, channel_id: str, values: dict, message: Message
    ) -> ChannelError | None:
        try:
            self._channels[channel_id].send(dict(values), message)
        except ChannelError as err:
            return err
        except Exception as exc:
            # Solo el tipo: el texto de un error ajeno podría llevar una clave.
            logging.getLogger(__name__).error(
                "Error inesperado al enviar por %s: %s", channel_id, type(exc).__name__
            )
            return ChannelError("La vía falló de forma inesperada.", permanent=False)
        return None

    def _send_batch(
        self, channel_id: str, cfg: dict, batch: list[Delivery], now: datetime
    ) -> tuple[int, bool]:
        """Envía y anota mensaje a mensaje; se para en el primer fallo."""
        sent = 0
        for message, deliveries in self._build_messages(channel_id, batch):
            if message is not None:
                current = self._get_channel_cfg(channel_id)
                if _config_rev(current) != _config_rev(cfg):
                    return sent, False
                failure = self._try_send(channel_id, cfg.get("values") or {}, message)
                if failure is not None:
                    self._record_failure(channel_id, cfg, deliveries, failure, now)
                    return sent, False
                sent += 1
                self._record_success(channel_id, cfg, now)
            for delivery in deliveries:
                self._mark_sent(delivery, channel_id, now)
        return sent, True

    def _mark_sent(self, delivery: Delivery, channel_id: str, now: datetime) -> None:
        with self._store.transaction():
            self._store.update_delivery(delivery.id, state="sent")
            if delivery.channel != channel_id:
                # Salió por la reserva: así otra vía caída no lo repite por ella.
                self._store.add_sent_delivery(delivery.notice_id, channel_id, now)

    def _mark_healthy(self, channel_id: str, cfg: dict, now: datetime) -> None:
        """Guarda `cfg` como sana y, si venía de una avería, lo cuenta."""
        failed_since = _parse_iso(cfg.get("failed_since"))
        was_failing = bool(cfg.get("failing"))
        cfg.update(
            failing=False,
            error=None,
            fail_streak=0,
            retry_at=None,
            failed_since=None,
            last_sent=_iso(now),
        )
        name = self._channel_name(channel_id)
        with self._store.transaction():
            self._save_channel_cfg(channel_id, cfg)
            if was_failing:
                duration = _format_duration(now - (failed_since or now))
                self._emit_internal(
                    f"{name} vuelve a funcionar", f"Duró {duration}", channel_id, now
                )
        if was_failing:
            self._event("info", f"{name} vuelve a funcionar")

    def _record_success(self, channel_id: str, used: dict, now: datetime) -> None:
        with self._meta_lock:
            cfg = self._get_channel_cfg(channel_id)
            if cfg is not None and _config_rev(cfg) == _config_rev(used):
                self._mark_healthy(channel_id, cfg, now)

    def _record_failure(
        self,
        channel_id: str,
        used: dict,
        deliveries: list[Delivery],
        err: ChannelError,
        now: datetime,
    ) -> None:
        name = self._channel_name(channel_id)
        broke = False
        with self._meta_lock:
            cfg = self._get_channel_cfg(channel_id)
            if cfg is None or _config_rev(cfg) != _config_rev(used):
                return  # el usuario ha cambiado la vía: ese fallo ya no dice nada
            streak = int(cfg.get("fail_streak", 0)) + 1
            broke = not cfg.get("failing") and (err.permanent or streak >= 3)
            cfg["fail_streak"] = streak
            cfg["error"] = str(err)
            cfg["retry_at"] = _iso(now + _retry_delay(streak, err))
            if broke:
                cfg["failing"] = True
                cfg["failed_since"] = _iso(now)
            with self._store.transaction():
                self._save_channel_cfg(channel_id, cfg)
                for delivery in deliveries:
                    attempts = delivery.attempts + 1
                    # Con la vía averiada sigue vencida, para que salga por la reserva.
                    self._store.update_delivery(
                        delivery.id,
                        attempts=attempts,
                        due_at=None
                        if cfg["failing"]
                        else now + _retry_delay(attempts, err),
                    )
                if broke:
                    self._emit_internal(f"{name} no funciona", str(err), channel_id, now)
        if broke:
            self._event("warning", f"{name} no funciona: {err}")

    def _emit_internal(
        self,
        title: str,
        body: str,
        about_channel: str,
        now: datetime,
    ) -> None:
        with self._meta_lock:
            bell = self._bell()
            reserve = self._reserve_channel_for(about_channel)
            deliveries: list[tuple[str, str, datetime]] = []
            if reserve is not None:
                deliveries.append((reserve, "now", now))
            self._store.add_notice(
                created_at=now,
                level="urgent",
                kind="channel_status",
                title=title,
                body=body,
                url=None,
                data={"about": about_channel},
                html=None,
                in_app=bool(bell.get("on")),
                dedupe_key=None,
                expires_at=None,
                deliveries=deliveries,
            )

    # --- preferencias y canales ---

    def _recalc_pending_for_rhythm(
        self, channel_id: str, level: str, new_rhythm: str, now: datetime
    ) -> None:
        deliveries = self._store.pending_for_channel_level(channel_id, level)
        if not deliveries:
            return
        if new_rhythm == "off":
            for delivery in deliveries:
                self._store.update_delivery(delivery.id, state="dropped")
            return
        if new_rhythm == "now":
            if level == "urgent":
                due = now
            else:
                existing = self._store.earliest_pending_due(
                    channel_id, "now", ("normal", "info")
                )
                due = max(existing, now) if existing is not None else (
                    now + timedelta(seconds=BATCH_WAIT)
                )
        elif new_rhythm == "daily":
            due = self._next_daily(now, self._digest_time())
        else:
            due = self._next_weekly(now, self._digest_time())
        for delivery in deliveries:
            self._store.reschedule_delivery(delivery.id, due, new_rhythm)

    def _recalc_summary_deliveries(self, now: datetime) -> None:
        digest_time = self._digest_time()
        for delivery in self._store.list_pending_deliveries():
            if delivery.first_due_at <= now:
                continue  # ya tocaba: sale en cuanto pueda, no en el resumen siguiente
            if delivery.rhythm == "daily":
                due = self._next_daily(now, digest_time)
            elif delivery.rhythm == "weekly":
                due = self._next_weekly(now, digest_time)
            else:
                continue
            self._store.reschedule_delivery(delivery.id, due)

    def _set_preferences(self, body: dict) -> None:
        if not isinstance(body, dict):
            raise ValueError("Las preferencias deben ser un objeto JSON.")
        allowed = {"rhythm", "fallback", "quiet", "digest_time"}
        for key in body:
            if key not in allowed:
                raise ValueError(f"Preferencia desconocida: «{key}».")
        rhythms: dict[str, dict[str, str]] | None = None
        if "rhythm" in body:
            raw_rhythm = body["rhythm"]
            if not isinstance(raw_rhythm, dict):
                raise ValueError("«rhythm» debe ser un objeto.")
            rhythms = {}
            for channel_id, levels in raw_rhythm.items():
                if (
                    not isinstance(channel_id, str)
                    or channel_id not in self._channels
                ):
                    raise ValueError(
                        f"Canal desconocido en «rhythm»: «{channel_id}»."
                    )
                if not isinstance(levels, dict):
                    raise ValueError(
                        f"El ritmo de «{channel_id}» debe ser un objeto."
                    )
                cleaned: dict[str, str] = {}
                for level, rhythm in levels.items():
                    if level not in LEVELS:
                        raise ValueError(
                            f"Nivel desconocido en el ritmo: «{level}»."
                        )
                    if not isinstance(rhythm, str) or rhythm not in RHYTHMS:
                        raise ValueError(
                            f"Ritmo desconocido para «{channel_id}/{level}»."
                        )
                    cleaned[level] = rhythm
                rhythms[channel_id] = cleaned
        fallback: str | None = None
        has_fallback = "fallback" in body
        if has_fallback:
            fallback = body["fallback"]
            if not isinstance(fallback, str):
                raise ValueError("«fallback» debe ser texto.")
            if fallback not in ("auto", "none") and fallback not in self._channels:
                raise ValueError(f"Reserva desconocida: «{fallback}».")
        quiet_updates: dict = {}
        if "quiet" in body:
            raw_quiet = body["quiet"]
            if not isinstance(raw_quiet, dict):
                raise ValueError("«quiet» debe ser un objeto.")
            for key in raw_quiet:
                if key not in ("on", "from", "to", "urgent_passes"):
                    raise ValueError(f"Campo desconocido en «quiet»: «{key}».")
            if "on" in raw_quiet:
                if not isinstance(raw_quiet["on"], bool):
                    raise ValueError("«quiet.on» debe ser verdadero o falso.")
                quiet_updates["on"] = raw_quiet["on"]
            if "urgent_passes" in raw_quiet:
                if not isinstance(raw_quiet["urgent_passes"], bool):
                    raise ValueError(
                        "«quiet.urgent_passes» debe ser verdadero o falso."
                    )
                quiet_updates["urgent_passes"] = raw_quiet["urgent_passes"]
            if "from" in raw_quiet:
                _parse_hhmm(raw_quiet["from"], "hora de inicio de no molestar")
                quiet_updates["from"] = raw_quiet["from"]
            if "to" in raw_quiet:
                _parse_hhmm(raw_quiet["to"], "hora de fin de no molestar")
                quiet_updates["to"] = raw_quiet["to"]
        digest_time: str | None = None
        if "digest_time" in body:
            digest_time = body["digest_time"]
            _parse_hhmm(digest_time, "hora del resumen")
        # Todo validado: ahora se guarda.
        with self._meta_lock, self._store.transaction():
            now = self._now()
            if rhythms is not None:
                for channel_id, levels in rhythms.items():
                    cfg = self._get_channel_cfg(channel_id)
                    if cfg is None:
                        cfg = self._new_channel_cfg(channel_id, {})
                    changed_levels: list[str] = []
                    for level, rhythm in levels.items():
                        if cfg["rhythm"].get(level) != rhythm:
                            changed_levels.append(level)
                            cfg["rhythm"][level] = rhythm
                    if changed_levels:
                        self._save_channel_cfg(channel_id, cfg)
                        for level in changed_levels:
                            self._recalc_pending_for_rhythm(
                                channel_id, level, levels[level], now
                            )
            if has_fallback:
                self._store.set_config("fallback", fallback)
            if quiet_updates:
                quiet = self._quiet()
                quiet.update(quiet_updates)
                self._store.set_config("quiet", quiet)
            if digest_time is not None:
                old_digest = self._digest_time()
                self._store.set_config("digest_time", digest_time)
                if old_digest != digest_time:
                    self._recalc_summary_deliveries(now)

    def _channel_toggle(
        self, channel_id: str, on: bool, popup: bool | None = None
    ) -> None:
        with self._meta_lock:
            if channel_id == "app":
                bell = self._bell()
                bell["on"] = on
                if popup is not None:
                    bell["popup"] = popup
                self._store.set_config("bell", bell)
                return
            cfg = self._get_channel_cfg(channel_id) or self._new_channel_cfg(
                channel_id, {}
            )
            if on:
                cfg["values"] = self._starting_values(channel_id, cfg)
                cfg["initialized"] = True
            if bool(cfg.get("on")) != on:
                cfg["on"] = on
                cfg["rev"] = _config_rev(cfg) + 1
                # Al volver a encender se intenta enseguida, sin la pausa del último fallo.
                cfg["retry_at"] = None
            with self._store.transaction():
                self._save_channel_cfg(channel_id, cfg)
                if not on:
                    self._store.drop_channel_deliveries(channel_id)

    def _starting_values(self, channel_id: str, cfg: dict | None) -> dict:
        """Valores guardados, más los de fábrica si la vía se estrena."""
        saved = dict(cfg.get("values") or {}) if cfg else {}
        if cfg and cfg.get("initialized"):
            return saved
        return {**self._channels[channel_id].initial(), **saved}

    def _effective_email_host(self, values: dict) -> str:
        host = str(values.get("host") or "").strip().lower()
        if host in ("", "smtp.gmail.com", "smtp.gmail.com:465"):
            return "smtp.gmail.com"
        return host

    def _effective_ntfy_server(self, values: dict) -> str:
        server = str(values.get("server") or "").strip().rstrip("/")
        if not server:
            return NTFY_DEFAULT_SERVER
        return server.lower()

    def _check_server_change(
        self,
        channel_id: str,
        saved_values: dict,
        checked: dict,
        provided: dict,
    ) -> None:
        if channel_id == "email":
            secret_name = "password"
            if (
                not provided.get(secret_name)
                and saved_values.get(secret_name)
            ):
                if self._effective_email_host(saved_values) != self._effective_email_host(checked):
                    raise ChannelError(
                        "Vuelve a escribir la contraseña para cambiar de servidor.",
                        field=secret_name,
                        permanent=True,
                    )
        elif channel_id == "ntfy":
            secret_name = "access_token"
            if (
                not provided.get(secret_name)
                and saved_values.get(secret_name)
            ):
                server = self._effective_ntfy_server(checked)
                if server == self._effective_ntfy_server(saved_values):
                    return
                if server == NTFY_DEFAULT_SERVER:
                    checked[secret_name] = ""  # la clave era del otro servidor
                else:
                    raise ChannelError(
                        "Vuelve a escribir la clave de acceso para cambiar de servidor.",
                        field=secret_name,
                        permanent=True,
                    )

    def _channel_test(self, channel_id: str, values: dict) -> None:
        if not isinstance(values, dict):
            raise ValueError("«values» debe ser un objeto.")
        for key, value in values.items():
            if not isinstance(key, str) or not isinstance(value, str):
                raise ValueError("Los valores de los campos deben ser texto.")
        channel = self._channels[channel_id]
        fields = tuple(getattr(channel, "fields", ()) or ())
        with self._meta_lock:
            cfg = self._get_channel_cfg(channel_id)
            saved_values = dict(cfg.get("values") or {}) if cfg else {}
            candidate = self._starting_values(channel_id, cfg)
            field_map = {getattr(f, "name", None): f for f in fields}
            for key, value in values.items():
                field_def = field_map.get(key)
                if field_def is not None and getattr(field_def, "secret", False):
                    if value != "":
                        candidate[key] = value
                else:
                    candidate[key] = value
            expected_rev = _config_rev(cfg)
        try:
            checked = channel.check(candidate)
        except ChannelError:
            raise
        except Exception:
            raise ChannelError(
                "No se pudieron validar los datos de la vía.",
                permanent=True,
            ) from None
        if not isinstance(checked, dict):
            checked = dict(checked)
        self._check_server_change(
            channel_id, saved_values, checked, values
        )
        self._send_test_and_save(channel_id, checked, expected_rev)

    def _send_test_and_save(
        self,
        channel_id: str,
        checked: dict,
        expected_rev: int,
        telegram_code: str | None = None,
    ) -> None:
        """Prueba valores nuevos y los guarda si salen, o si nunca hubo unos buenos.

        Con `telegram_code`, además, cierra esa vinculación pendiente."""
        message = Message(
            title=f"Prueba de {self._app_name}",
            body="Prueba de notificaciones: la vía funciona.",
            url=self._app_url,
            level="normal",
        )
        failure = self._try_send(channel_id, checked, message)
        with self._meta_lock:
            pending = self._store.get_config("telegram_pending", None) or {}
            cfg = self._get_channel_cfg(channel_id)
            if telegram_code is not None and pending.get("code") != telegram_code:
                return  # se ha pedido otro código mientras tanto: manda el nuevo
            if _config_rev(cfg) != expected_rev:
                raise ChannelError(
                    "La vía ha cambiado mientras se probaba. Vuelve a probarla."
                )
            if failure is not None and cfg and cfg.get("verified"):
                raise failure
            cfg = cfg or self._new_channel_cfg(channel_id, checked)
            cfg["values"] = checked
            cfg["initialized"] = True
            cfg["rev"] = _config_rev(cfg) + 1
            if failure is not None:
                cfg["error"] = str(failure)
                self._save_channel_cfg(channel_id, cfg)
                raise failure
            cfg["verified"] = True
            with self._store.transaction():
                if telegram_code is not None:
                    self._store.set_config("telegram_pending", None)
                self._mark_healthy(channel_id, cfg, self._now())

    def _telegram_pending_valid(self, pending: Any, now: datetime) -> bool:
        if not isinstance(pending, dict):
            return False
        expires = _parse_iso(pending.get("expires_at"))
        return expires is not None and now < expires

    def _telegram_connect(self, token: str) -> None:
        if not isinstance(token, str) or not token:
            raise ChannelError("Pega la clave del bot.", field="token")
        bot = telegram_bot(token)
        with self._meta_lock:
            now = self._now()
            code = "".join(
                secrets.choice(TELEGRAM_CODE_CHARS) for _ in range(8)
            )
            pending = {
                "token": token,
                "bot": bot,
                "code": code,
                "expires_at": _iso(now + TELEGRAM_CODE_TTL),
            }
            self._store.set_config("telegram_pending", pending)

    def _telegram_poll(self) -> None:
        with self._meta_lock:
            now = self._now()
            pending = self._store.get_config("telegram_pending", None)
            if not isinstance(pending, dict):
                raise ChannelError(
                    "No hay conexión pendiente. Conecta el bot primero.",
                    field="token",
                    permanent=True,
                )
            if not self._telegram_pending_valid(pending, now):
                self._store.set_config("telegram_pending", None)
                raise ChannelError(
                    "El código ha caducado. Vuelve a conectar el bot.",
                    field="token",
                    permanent=True,
                )
            token = pending.get("token")
            code = pending.get("code")
            bot = pending.get("bot")
            cfg = self._get_channel_cfg("telegram")
            expected_rev = _config_rev(cfg)
        try:
            found = telegram_find_chat(token, code)
        except ChannelError as err:
            if err.field == "token" or self._telegram_poll_failed(code):
                raise
            return
        self._telegram_poll_answered(code)
        if found is None:
            return
        chat_id, chat_name = found
        candidate = {
            "token": token,
            "chat_id": chat_id,
            "chat_name": chat_name,
            "bot": bot,
        }
        checked = dict(self._channels["telegram"].check(candidate))
        self._send_test_and_save("telegram", checked, expected_rev, code)

    def _telegram_poll_failed(self, code: str) -> bool:
        """Anota una consulta fallida; dice si ya son demasiadas seguidas."""
        with self._meta_lock:
            pending = self._store.get_config("telegram_pending", None) or {}
            if pending.get("code") != code:
                return False
            failures = pending.get("failures", 0) + 1
            exhausted = failures >= TELEGRAM_POLL_TOLERANCE
            pending["failures"] = 0 if exhausted else failures
            self._store.set_config("telegram_pending", pending)
            return exhausted

    def _telegram_poll_answered(self, code: str) -> None:
        with self._meta_lock:
            pending = self._store.get_config("telegram_pending", None) or {}
            if pending.get("code") == code and pending.get("failures"):
                pending["failures"] = 0
                self._store.set_config("telegram_pending", pending)

    # --- campana, estado e inbox ---

    def _relative_when(self, moment: datetime, now: datetime) -> str:
        delta = now - moment
        seconds = delta.total_seconds()
        if seconds < 60:
            return "ahora"
        if seconds < 3600:
            return f"hace {int(seconds // 60)} min"
        local_now = now.astimezone(self._tz)
        local_moment = moment.astimezone(self._tz)
        if seconds < 86400 and local_now.date() == local_moment.date():
            return f"hace {int(seconds // 3600)} h"
        if local_moment.date() == local_now.date() - timedelta(days=1):
            return "ayer"
        if seconds < 86400:
            return f"hace {int(seconds // 3600)} h"
        return f"{local_moment.day} {MONTHS[local_moment.month - 1]}"

    def _inbox(self) -> dict:
        with self._meta_lock:
            now = self._now()
            cutoff = now - PURGE_AGE
            read_id = int(self._store.get_config("inbox_read_id", 0) or 0)
            notices = self._store.list_in_app_since(cutoff, 100)
            unread = self._store.count_unread_in_app_since(cutoff, read_id)
            items = []
            for notice in notices:
                items.append({
                    "id": notice.id,
                    "title": notice.title,
                    "body": notice.body,
                    "url": notice.url,
                    "level": notice.level,
                    "created_at": notice.created_at.astimezone(
                        timezone.utc
                    ).isoformat(),
                    "when": self._relative_when(notice.created_at, now),
                    "unread": notice.id > read_id,
                })
            return {"unread": unread, "items": items}

    def _mark_inbox_read(self, up_to: int) -> dict:
        if not isinstance(up_to, int) or isinstance(up_to, bool) or up_to < 0:
            raise ValueError("«up_to» debe ser un entero mayor o igual que cero.")
        with self._meta_lock:
            current = int(self._store.get_config("inbox_read_id", 0) or 0)
            max_id = self._store.max_notice_id()
            target = min(up_to, max_id)
            if target > current:
                self._store.set_config("inbox_read_id", target)
        return self._inbox()

    def _inbox_test(self) -> dict:
        with self._meta_lock:
            now = self._now()
            self._store.add_notice(
                created_at=now,
                level="normal",
                kind="",
                title="Notificación de prueba",
                body="Así se verán los avisos en la campana.",
                url=None,
                data={},
                html=None,
                in_app=True,
                dedupe_key=None,
                expires_at=None,
                deliveries=[],
            )
        return self._inbox()

    def _channel_status(self, channel_id: str, cfg: dict | None, now: datetime) -> str:
        channel = self._channels[channel_id]
        description = getattr(channel, "description", "")
        if not cfg or not cfg.get("on"):
            return description
        if not cfg.get("verified"):
            return "Falta probarla: todavía no envía nada"
        if cfg.get("failing"):
            failed_since = _parse_iso(cfg.get("failed_since")) or now
            label = self._relative_when(failed_since, now)
            if label == "ayer":
                phrase = "Falla desde ayer."
            elif label == "ahora":
                phrase = "Falla ahora."
            elif label.startswith("hace "):
                phrase = f"Falla desde {label}."
            else:
                phrase = f"Falla desde el {label}."
            reserve = self._reserve_channel_for(channel_id)
            if reserve is not None:
                return (
                    f"{phrase} Los avisos salen por "
                    f"{self._channel_name(reserve)}"
                )
            return f"{phrase} Los avisos esperan"
        last_sent = _parse_iso(cfg.get("last_sent"))
        if last_sent is None:
            return "Funciona. Todavía no ha enviado nada"
        label = self._relative_when(last_sent, now)
        if label == "ahora":
            return "Funciona. Último aviso ahora"
        if label == "ayer":
            return "Funciona. Último aviso ayer"
        if label.startswith("hace "):
            return f"Funciona. Último aviso {label}"
        return f"Funciona. Último aviso el {label}"

    def _channel_state(self, channel_id: str, now: datetime) -> dict:
        channel = self._channels[channel_id]
        cfg = self._get_channel_cfg(channel_id)
        values = dict(cfg.get("values") or {}) if cfg else {}
        fields_state = []
        for field_def in getattr(channel, "fields", ()) or ():
            name = getattr(field_def, "name", "")
            secret = bool(getattr(field_def, "secret", False))
            raw_value = values.get(name, "")
            fields_state.append({
                "name": name,
                "label": getattr(field_def, "label", ""),
                "secret": secret,
                "required": getattr(field_def, "required", ""),
                "placeholder": getattr(field_def, "placeholder", ""),
                "hint": getattr(field_def, "hint", ""),
                "hint_url": getattr(field_def, "hint_url", ""),
                "hint_url_text": getattr(field_def, "hint_url_text", ""),
                "advanced": bool(getattr(field_def, "advanced", False)),
                "value": "" if secret else str(raw_value or ""),
                "saved": bool(raw_value),
            })
        rhythm = {"urgent": "now", "normal": "now", "info": "now"}
        if cfg and isinstance(cfg.get("rhythm"), dict):
            rhythm.update(cfg["rhythm"])
        entry = {
            "id": channel_id,
            "name": getattr(channel, "name", channel_id),
            "short_name": getattr(channel, "short_name", channel_id),
            "description": getattr(channel, "description", ""),
            "on": bool(cfg and cfg.get("on")),
            "verified": bool(cfg and cfg.get("verified")),
            "failing": bool(cfg and cfg.get("failing")),
            "error": cfg.get("error") if cfg else None,
            "status": self._channel_status(channel_id, cfg, now),
            "fields": fields_state,
            "rhythm": rhythm,
        }
        if channel_id == "ntfy":
            topic = values.get("topic")
            if topic:
                entry["topic"] = topic
            try:
                qr = ntfy_qr(values)
            except Exception as exc:
                logging.getLogger(__name__).error(
                    "No se pudo dibujar el QR de ntfy: %s", type(exc).__name__
                )
                qr = None
            if qr is not None:
                entry["qr"] = qr
        if channel_id == "telegram":
            pending = self._store.get_config("telegram_pending", None)
            valid = self._telegram_pending_valid(pending, now)
            bot = values.get("bot")
            code = None
            link = None
            if valid:
                bot = pending.get("bot") or bot
                code = pending.get("code")
                if bot and code:
                    link = f"https://t.me/{bot}?start={code}"
            entry["telegram"] = {
                "bot": bot,
                "chat_name": values.get("chat_name"),
                "link": link,
                "code": code,
                "waiting": bool(valid),
            }
        return entry

    def _state(self) -> dict:
        with self._meta_lock:
            now = self._now()
            bell = self._bell()
            inbox = self._inbox()
            channels = [
                self._channel_state(channel_id, now)
                for channel_id in self._channels
            ]
            return {
                "app_name": self._app_name,
                "bell": {
                    "on": bool(bell.get("on")),
                    "popup": bool(bell.get("popup")),
                    "unread": inbox["unread"],
                },
                "channels": channels,
                "fallback": self._fallback_setting(),
                "quiet": self._quiet(),
                "digest_time": self._digest_time(),
            }
