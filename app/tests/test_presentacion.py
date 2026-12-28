"""El README lleva los mismos textos que el código y el letrero cumple su formato."""

import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

PROGRAMA = Path(__file__).resolve().parent.parent
# En el repositorio público el programa va en app/ y los documentos, un nivel más arriba.
RAIZ = PROGRAMA if (PROGRAMA / "README.md").exists() else PROGRAMA.parent


def texto_del_codigo(nombre):
    js = (PROGRAMA / "web" / "acerca.js").read_text(encoding="utf-8")
    valor = re.search(r"export const " + nombre + r" =(.*?);\n", js, re.S).group(1)
    return "".join(re.findall(r"'([^']*)'", valor))


def texto_del_readme(nombre):
    readme = (RAIZ / "README.md").read_text(encoding="utf-8")
    marca = r"<!-- " + nombre + r" -->([\s\S]*?)<!-- /" + nombre + r" -->"
    return re.search(marca, readme).group(1)


class TestPresentacion(unittest.TestCase):
    def test_sinopsis(self):
        sinopsis = texto_del_codigo("SINOPSIS_PROGRAMA")
        self.assertEqual(sinopsis, texto_del_readme("SINOPSIS_PROGRAMA"))
        self.assertLessEqual(len(sinopsis), 80)

    def test_desarrollo(self):
        desarrollo = texto_del_codigo("DESARROLLO_PROGRAMA")
        maquetado = texto_del_readme("DESARROLLO_PROGRAMA")
        plano = re.sub(r"<br/?><br/?>", ". ", maquetado) + "."
        plano = re.sub(r"<br/?>|&nbsp;", " ", plano)
        self.assertEqual(desarrollo, plano)
        self.assertLessEqual(len(desarrollo), 350)

    def test_letrero(self):
        for nombre in ("wordmark.svg", "wordmark-dark.svg"):
            with self.subTest(nombre):
                svg = ET.parse(str(RAIZ / "docs" / "assets" / nombre)).getroot()
                x, y, ancho, alto = svg.get("viewBox").split()
                self.assertEqual(("0", "-1000", "1300"), (x, y, alto))
                self.assertLessEqual(float(ancho), 10000)
                self.assertEqual((ancho, alto), (svg.get("width"), svg.get("height")))


if __name__ == "__main__":
    unittest.main()
