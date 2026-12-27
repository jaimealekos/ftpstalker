#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Lanzador de ftpstalker: python3 ftpstalker.py [bind] [puerto] [datadir].

Solo mete la carpeta del proyecto en sys.path (asi funciona desde cualquier
cwd, p. ej. lanzado por el script rc.d del NAS o por el lanzador de
~/.local/bin) y cede el mando a app.main, que ya lee sys.argv.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from app.main import principal  # noqa: E402  (el sys.path va primero)

if __name__ == "__main__":
    principal()
