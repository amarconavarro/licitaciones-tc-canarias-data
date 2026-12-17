import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

from scripts import actualizar_jae as jae
from test_vps_pipeline import CURSOR, TODAY, UPDATED, feed


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        env = patch.dict(os.environ, {"STATE_DIRECTORY": temp.name, "LICITACIONES_REPLAY": ""})
        env.start()
        self.addCleanup(env.stop)
        self.stem = jae.FEEDS[0].split("/")[-1]
        self.head = self.stem+".atom"
        self.month = jae.NOW.astimezone(jae.ZoneInfo("Europe/Madrid")).strftime("%Y%m")
        self.middle = self.stem+"_"+self.month+"01_120000.atom"
        self.last = self.stem+"_"+self.month+"01_120000_1.atom"
        self.exp = f"{TODAY.year}/TEST/A"

    def page(self, name, following=None):
        root = ET.fromstring(feed(self.exp, "urn:"+name))
        if following:
            root.remove(root.find("{*}deleted-entry"))
            ET.SubElement(root, jae.ATOM+"link", rel="next", href=following)
        return ET.tostring(root)

    def test_curl_28_reutiliza_pagina_validada_y_relee_cabecera(self):
        calls = []

        def curl(args, check):
            url = args[-1]
            name = url.split("/")[-1]
            calls.append(name)
            dest = Path(args[args.index("-o")+1])
            self.assertGreater(int(args[args.index("--max-time")+1]), 150)
            if name == self.last and calls.count(name) == 1:
                dest.write_bytes(b"<feed")
                raise subprocess.CalledProcessError(28, args)
            dest.write_bytes(self.page(name, {self.head:self.middle, self.middle:self.last}.get(name)))

        with patch.object(subprocess, "run", curl):
            with self.assertRaises(subprocess.CalledProcessError):
                jae.collect(0, CURSOR, "", "atom")
            result = jae.collect(0, CURSOR, "", "atom")
        self.assertEqual(calls, [self.head, self.middle, self.last, self.head, self.last])
        self.assertEqual(result["cursor"], UPDATED)
        self.assertEqual(list(result["updates"]), [self.exp])

    def test_zip_get_sin_head_y_cadena_con_solape(self):
        def curl(args, check):
            self.assertNotIn("HEAD", args)
            self.assertTrue(args[-1].endswith("_"+self.month+".zip"))
            with zipfile.ZipFile(args[args.index("-o")+1], "w") as archive:
                archive.writestr(self.head, self.page(self.head, self.middle))
                archive.writestr(self.middle, self.page(self.middle))

        with patch.object(subprocess, "run", side_effect=curl) as get:
            result = jae.collect(0, CURSOR, "", "zip")
            self.assertEqual(result["cursor"], UPDATED)
            self.assertEqual(jae.collect(0, CURSOR, "", "zip"), result)
            get.assert_called_once()

    def test_zip_con_miembro_ausente_no_entrega_resultado(self):
        def curl(args, check):
            with zipfile.ZipFile(args[args.index("-o")+1], "w") as archive:
                archive.writestr(self.head, self.page(self.head, self.middle))
        with patch.object(subprocess, "run", side_effect=curl):
            with self.assertRaisesRegex(ValueError, "Falta página ZIP"):
                jae.collect(0, CURSOR, "", "zip")
