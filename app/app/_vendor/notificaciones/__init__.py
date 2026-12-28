"""Notificaciones al usuario: correo, Telegram, ntfy, webhook y campana."""

from __future__ import annotations

from .api import handle
from .service import EmailContent, Notice, Notifier

__version__ = "1.1.1"

__all__ = ["Notifier", "Notice", "EmailContent", "handle", "__version__"]
