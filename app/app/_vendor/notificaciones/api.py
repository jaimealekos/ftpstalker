"""API JSON sin framework del módulo `nucleo`."""

from __future__ import annotations

import logging
from typing import Any

from .service import ChannelError


def _invalid(message: str) -> ValueError:
    return ValueError(message)


def _body_dict(body: Any) -> dict:
    if body is None:
        return {}
    if not isinstance(body, dict):
        raise _invalid("El cuerpo debe ser un objeto JSON.")
    return body


def _bool_field(body: dict, name: str, *, required: bool = True) -> bool | None:
    if name not in body:
        if required:
            raise _invalid(f"Falta el campo «{name}».")
        return None
    value = body[name]
    if not isinstance(value, bool):
        raise _invalid(f"El campo «{name}» debe ser verdadero o falso.")
    return value


def _method_check(method: str, allowed: str) -> tuple[int, dict] | None:
    if method.upper() != allowed:
        return 405, {"error": "Método no permitido."}
    return None


def handle(
    notifier: Any, method: str, path: str, body: dict | None
) -> tuple[int, dict]:
    """Atiende una petición de la API y devuelve (estado, respuesta)."""
    try:
        if not isinstance(method, str):
            return 405, {"error": "Método no permitido."}
        if not isinstance(path, str):
            return 404, {"error": "Ruta no encontrada."}
        clean_path = path.split("?", 1)[0]
        parts = tuple(segment for segment in clean_path.split("/") if segment)
        verb = method.upper()

        if parts == ("state",):
            error = _method_check(verb, "GET")
            if error:
                return error
            return 200, notifier._state()

        if parts == ("inbox",):
            error = _method_check(verb, "GET")
            if error:
                return error
            return 200, notifier._inbox()

        if parts == ("inbox", "read"):
            error = _method_check(verb, "POST")
            if error:
                return error
            data = _body_dict(body)
            if "up_to" not in data:
                raise _invalid("Falta el campo «up_to».")
            up_to = data["up_to"]
            if not isinstance(up_to, int) or isinstance(up_to, bool) or up_to < 0:
                raise _invalid("«up_to» debe ser un entero mayor o igual que cero.")
            return 200, notifier._mark_inbox_read(up_to)

        if parts == ("inbox", "test"):
            error = _method_check(verb, "POST")
            if error:
                return error
            _body_dict(body)
            return 200, notifier._inbox_test()

        if parts == ("preferences",):
            error = _method_check(verb, "POST")
            if error:
                return error
            data = _body_dict(body)
            notifier._set_preferences(data)
            return 200, notifier._state()

        if parts == ("channels", "telegram", "connect"):
            error = _method_check(verb, "POST")
            if error:
                return error
            if "telegram" not in getattr(notifier, "_channels", {}):
                return 404, {"error": "Canal no encontrado."}
            data = _body_dict(body)
            token = data.get("token")
            if not isinstance(token, str) or not token:
                raise _invalid("Falta la clave del bot.")
            notifier._telegram_connect(token)
            return 200, notifier._state()

        if parts == ("channels", "telegram", "poll"):
            error = _method_check(verb, "POST")
            if error:
                return error
            if "telegram" not in getattr(notifier, "_channels", {}):
                return 404, {"error": "Canal no encontrado."}
            _body_dict(body)
            notifier._telegram_poll()
            return 200, notifier._state()

        if len(parts) == 3 and parts[0] == "channels" and parts[2] == "test":
            error = _method_check(verb, "POST")
            if error:
                return error
            channel_id = parts[1]
            channels = getattr(notifier, "_channels", {})
            if channel_id not in channels:
                return 404, {"error": "Canal no encontrado."}
            data = _body_dict(body)
            values = data.get("values", {})
            if not isinstance(values, dict):
                raise _invalid("«values» debe ser un objeto.")
            for key, value in values.items():
                if not isinstance(key, str) or not isinstance(value, str):
                    raise _invalid("Los valores de los campos deben ser texto.")
            notifier._channel_test(channel_id, values)
            return 200, notifier._state()

        if len(parts) == 2 and parts[0] == "channels":
            error = _method_check(verb, "POST")
            if error:
                return error
            channel_id = parts[1]
            channels = getattr(notifier, "_channels", {})
            if channel_id != "app" and channel_id not in channels:
                return 404, {"error": "Canal no encontrado."}
            data = _body_dict(body)
            on = _bool_field(data, "on")
            popup = None
            if channel_id == "app":
                popup = _bool_field(data, "popup", required=False)
            notifier._channel_toggle(channel_id, bool(on), popup)
            return 200, notifier._state()

        return 404, {"error": "Ruta no encontrada."}
    except ChannelError as err:
        return 422, {
            "error": str(err),
            "field": getattr(err, "field", None),
        }
    except (ValueError, TypeError, KeyError) as err:
        return 422, {"error": str(err) or "La petición no es válida."}
    except Exception:
        logging.getLogger(__name__).exception("Falló la petición %s %s", method, path)
        return 500, {"error": "Error interno del módulo; mira el registro del programa."}
