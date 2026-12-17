import datetime as dt
import json
import os
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from zoneinfo import ZoneInfo


ROOT = Path(__file__).resolve().parents[1]
REGULAR = "sindicacion_643/licitacionesPerfilesContratanteCompleto3"
MINOR = "sindicacion_1143/contratosMenoresPerfilesContratantes"
TODAY = dt.datetime.now(ZoneInfo("Atlantic/Canary")).date()
YESTERDAY = TODAY - dt.timedelta(days=1)
CURSOR = f"{TODAY}T01:00:00+00:00"
UPDATED = f"{TODAY}T02:00:00.000001+00:00"


def feed(expediente, atom_id, org="Jefatura de Asuntos Económicos del Mando de Canarias"):
    payload = f"""<feed xmlns="http://www.w3.org/2005/Atom" xmlns:c="urn:test:codice">
      <entry><id /><updated>{UPDATED}</updated><c:ContractFolderStatus>
      <c:ContractFolderID /><c:ContractFolderStatusCode>ADJ</c:ContractFolderStatusCode>
      <c:LocatedContractingParty><c:Party><c:PartyName><c:Name /></c:PartyName></c:Party></c:LocatedContractingParty>
      <c:ProcurementProject><c:TypeCode>3</c:TypeCode><c:Name>Obras TC de prueba</c:Name>
      <c:BudgetAmount><c:TaxExclusiveAmount>47500.00</c:TaxExclusiveAmount></c:BudgetAmount></c:ProcurementProject>
      <c:ProcurementProjectLot><c:ID>1</c:ID><c:ProcurementProject><c:Name>Primer lote</c:Name></c:ProcurementProject></c:ProcurementProjectLot>
      <c:TenderResult><c:ResultCode name="Adjudicado">8</c:ResultCode>
      <c:ProcurementProjectLotID>1</c:ProcurementProjectLotID><c:ReceivedTenderQuantity>3</c:ReceivedTenderQuantity>
      <c:WinningParty><c:PartyName><c:Name>Adjudicatario de prueba</c:Name></c:PartyName></c:WinningParty>
      <c:AwardDate>{TODAY}</c:AwardDate>
      <c:AwardedTenderedProject><c:LegalMonetaryTotal><c:TaxExclusiveAmount>40000</c:TaxExclusiveAmount>
      <c:PayableAmount>48400</c:PayableAmount></c:LegalMonetaryTotal></c:AwardedTenderedProject>
      </c:TenderResult></c:ContractFolderStatus></entry></feed>"""
    root = ET.fromstring(payload)
    root.find("{*}entry/{*}id").text = atom_id
    folder = root.find("{*}entry/{*}ContractFolderStatus")
    folder.find("{*}ContractFolderID").text = expediente
    folder.find("{*}LocatedContractingParty/{*}Party/{*}PartyName/{*}Name").text = org
    # La última página acredita el cruce del cursor, también en las pruebas.
    ET.SubElement(root, "{http://purl.org/atompub/tombstones/1.0}deleted-entry",
                  ref="urn:anterior", when=f"{YESTERDAY}T00:00:00Z")
    return ET.tostring(root, encoding="utf-8")


class VpsPipelineTests(unittest.TestCase):
    def git(self, repo, *args):
        return subprocess.check_output(["git", "-C", str(repo), *args], text=True)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.source = base / "source"
        self.source.mkdir()
        self.bare = base / "test.git"
        self.inputs = base / "inputs"
        self.inputs.mkdir()
        self.state_dir = base / "state"
        self.state_dir.mkdir()
        self.public = base / "public"
        self.public.mkdir()
        self.git(self.source, "init", "-q", "-b", "main")
        data = self.source / "data"
        data.mkdir()
        self.base_doc = json.loads((ROOT / "data/jae.json").read_text())
        self.base_doc["cursor"] = CURSOR
        self.exp = f"{TODAY.year}/TEST/EXISTING"
        self.new_exp = f"{TODAY.year}/TEST/NEW"
        self.base_doc["data"].append({
            **self.base_doc["data"][0], "id": self.exp + "#0", "expediente": self.exp,
            "actualizado": CURSOR, "atomId": "urn:existing", "estado": "Evaluación", "lote": None,
        })
        self.seed_data = json.dumps(self.base_doc)
        (data / "jae.json").write_text(self.seed_data)
        (data / "jae-sync.json").write_text(json.dumps({
            REGULAR: {"cursor": CURSOR},
            MINOR: {"cursor": CURSOR, "failures": {
                YESTERDAY.isoformat(): ["23 6 * * *", "0 8 * * *"],
            }},
        }))
        self.git(self.source, "add", "data")
        self.git(self.source, "-c", "user.name=Pruebas", "-c", "user.email=pruebas@example.invalid",
                 "commit", "-qm", "Base válida de pruebas")
        subprocess.run(["git", "clone", "-q", "--bare", str(self.source), str(self.bare)], check=True)

    def replay(self, expected):
        proc = subprocess.run(
            [str(ROOT / "scripts/actualizar-vps.sh"), "0623", "--replay", str(self.inputs), str(self.bare)],
            capture_output=True, text=True,
            env={**os.environ, "STATE_DIRECTORY": str(self.state_dir),
                 "LICITACIONES_PUBLIC_DIR": str(self.public)},
            timeout=60,
        )
        self.assertEqual(proc.returncode, expected, proc.stdout + proc.stderr)
        return proc.stdout + proc.stderr

    def test_atom_paginado_respaldo_zip_y_publicacion(self):
        unrelated = feed(f"{TODAY.year}/TEST/EXCLUIDO", "urn:other", "Otro organismo")
        page = ET.fromstring(unrelated)
        ET.SubElement(page, "{http://www.w3.org/2005/Atom}link", rel="next", href="page-2.atom")
        (self.inputs / "0-1.atom").write_bytes(ET.tostring(page))
        (self.inputs / "0-2.atom").write_bytes(feed(self.exp, "urn:existing"))
        (self.inputs / "1-1.atom").write_text("<html>Request Rejected</html>")
        with zipfile.ZipFile(self.inputs / f"1-{TODAY:%Y%m}.zip", "w") as archive:
            archive.writestr(MINOR.split("/")[-1]+".atom", feed(self.new_exp, "urn:new"))

        log = self.replay(0)
        self.assertIn("Request Rejected", log)
        docs = json.loads(self.git(self.bare, "show", "main:data/jae.json"))
        sync = json.loads(self.git(self.bare, "show", "main:data/jae-sync.json"))
        by_id = {row["id"]: row for row in docs["data"]}
        self.assertTrue(all(by_id[row["id"]] == row for row in self.base_doc["data"][:-1]))
        self.assertEqual(len(by_id), len(self.base_doc["data"]) + 1)
        changed = by_id[self.exp + "#0"]
        self.assertEqual(changed["marca"]["tipo"], "Actualizado")
        self.assertIn("Evaluación → Adjudicada", changed["marca"]["detalle"])
        self.assertEqual(changed["lote"], "1")
        self.assertEqual(changed["objetoLote"], "Primer lote")
        self.assertEqual(changed["adjudicatario"], "Adjudicatario de prueba")
        self.assertEqual(changed["importeAdjudicacionConIVA"], "48400")
        self.assertEqual(changed["numeroOfertasRecibidas"], "3")
        self.assertEqual(by_id[self.new_exp + "#0"]["marca"]["tipo"], "Nuevo")
        self.assertTrue(by_id[self.new_exp + "#0"]["menor"])
        self.assertEqual(docs["cursor"], UPDATED)
        self.assertEqual(sync[REGULAR]["cursor"], UPDATED)
        self.assertEqual(sync[MINOR]["cursor"], UPDATED)
        self.assertIn("lastSuccess", sync[MINOR])

    def test_atom_rechazado_y_zip_invalido_conservan_json(self):
        for index in range(2):
            (self.inputs / f"{index}-1.atom").write_text("<html>Request Rejected</html>")
        with zipfile.ZipFile(self.inputs / f"1-{TODAY:%Y%m}.zip", "w") as archive:
            archive.writestr("comentario.atom", "<otro/>")

        log = self.replay(2)
        self.assertIn("fichero distinto de ATOM", log)
        self.assertEqual(self.git(self.bare, "show", "main:data/jae.json"), self.seed_data)
        self.assertEqual(self.git(self.bare, "diff-tree", "--no-commit-id", "--name-only", "-r", "main").strip(),
                         "data/jae-sync.json")
        sync = json.loads(self.git(self.bare, "show", "main:data/jae-sync.json"))
        self.assertEqual(sync[REGULAR]["cursor"], CURSOR)
        self.assertEqual(sync[MINOR]["cursor"], CURSOR)
        self.assertNotIn("lastSuccess", sync[MINOR])


    def test_publicacion_local_durante_caida_y_reintento(self):
        (self.inputs / "0-1.atom").write_bytes(feed(self.exp, "urn:existing"))
        (self.inputs / "1-1.atom").write_bytes(feed(self.exp, "urn:existing"))
        self.replay(0)

        outage = self.bare.with_name("off.git")
        self.bare.rename(outage)
        (self.inputs / "0-1.atom").write_bytes(feed(self.new_exp, "urn:new"))
        self.assertIn("Publicación en GitHub pendiente", self.replay(75))
        live = (self.public / "jae.json").read_text()
        self.assertIn(self.new_exp, live)
        self.assertNotIn(self.new_exp, self.git(outage, "show", "main:data/jae.json"))
        outage.rename(self.bare)

        self.replay(0)
        self.assertEqual(self.git(self.bare, "show", "main:data/jae.json"), live)

    def test_publicacion_remota_concurrente_se_conserva(self):
        (self.inputs / "0-1.atom").write_bytes(feed(self.exp, "urn:existing"))
        (self.inputs / "1-1.atom").write_bytes(feed(self.exp, "urn:existing"))
        self.replay(0)
        outage = self.bare.with_name("off.git")
        self.bare.rename(outage)
        (self.inputs / "0-1.atom").write_bytes(feed(self.new_exp, "urn:new"))
        self.replay(75)
        outage.rename(self.bare)

        concurrent = self.source.parent / "other"
        self.git(self.source, "clone", "-q", str(self.bare), str(concurrent))
        sync = concurrent / "data/jae-sync.json"
        sync.write_text(sync.read_text() + "\n")
        self.git(concurrent, "add", "data/jae-sync.json")
        self.git(concurrent, "-c", "user.name=Pruebas", "-c", "user.email=pruebas@example.invalid",
                 "commit", "-qm", "Actualización concurrente")
        self.git(concurrent, "push", "-q", "origin", "main")
        main = self.git(self.bare, "rev-parse", "main")
        self.assertIn("main cambió los datos en paralelo", self.replay(75))
        self.assertEqual(self.git(self.bare, "rev-parse", "main"), main)
        self.assertIn(self.new_exp, (self.public / "jae.json").read_text())


    def test_interrupcion_reanuda_sin_publicar_parcial_ni_duplicar(self):
        def pagina(numero, exp, ref, siguiente=None):
            root = ET.fromstring(feed(exp, ref))
            if siguiente:
                ET.SubElement(root, "{http://www.w3.org/2005/Atom}link",
                              rel="next", href=siguiente)
            (self.inputs / f"0-{numero}.atom").write_bytes(ET.tostring(root))

        pagina(1, self.new_exp, "urn:new", "page-2.atom")
        pagina(2, self.exp, "urn:existing", "page-3.atom")
        (self.inputs / "0-3.atom").write_bytes(b"<feed")
        (self.inputs / "1-1.atom").write_bytes(feed("other", "urn:other", "Otro"))
        self.assertIn("ParseError", self.replay(2))
        sync = json.loads((self.public / "jae-sync.json").read_text())
        self.assertEqual(sync[REGULAR]["cursor"], CURSOR)
        self.assertNotIn("fingerprint", sync[REGULAR])
        self.assertEqual(sync[MINOR]["cursor"], UPDATED)
        self.assertEqual((self.public / "jae.json").read_text(), self.seed_data)
        self.assertEqual(self.git(self.bare, "show", "main:data/jae.json"), self.seed_data)
        self.assertTrue((self.state_dir / "progreso/0/page-2.atom.gz").exists())

        pagina(3, f"{TODAY.year}/TEST/LAST", "urn:last")
        (self.inputs / "0-2.atom").rename(self.inputs / "saved")
        self.assertIn("caché", self.replay(0))
        result = json.loads((self.public / "jae.json").read_text())
        sync = json.loads((self.public / "jae-sync.json").read_text())
        self.assertEqual(sync[REGULAR]["cursor"], UPDATED)
        self.assertEqual(sync[REGULAR]["failures"], {})
        self.assertEqual(len(result["data"]), len(self.base_doc["data"]) + 2)
        self.assertEqual(len({r["id"] for r in result["data"]}), len(result["data"]))
        self.assertFalse((self.state_dir / "progreso/0").exists())
        # Forzar el recorrido aunque el contenido sea idéntico.
        (self.inputs / "saved").rename(self.inputs / "0-2.atom")
        with (self.inputs / "0-1.atom").open("ab") as page:
            page.write(b"\n")
        self.replay(0)
        self.assertEqual(json.loads((self.public / "jae.json").read_text()), result)

    def test_zip_truncado_y_pagina_sin_solape_no_avanzan(self):
        page = ET.fromstring(feed(self.new_exp, "urn:new"))
        page.remove(page.find("{*}deleted-entry"))
        (self.inputs / "0-1.atom").write_bytes(ET.tostring(page))
        (self.inputs / "1-1.atom").write_text("<html>Request Rejected</html>")
        path = self.inputs / f"1-{TODAY:%Y%m}.zip"
        with zipfile.ZipFile(path, "w") as archive:
            archive.writestr(MINOR.split("/")[-1]+".atom", feed(self.new_exp, "urn:new"))
        path.write_bytes(path.read_bytes()[:-20])
        log = self.replay(2)
        self.assertIn("BadZipFile", log)
        self.assertIn("falta next", log)
        self.assertEqual((self.public / "jae.json").read_text(), self.seed_data)
        self.assertFalse(list((self.state_dir / "progreso").rglob("*.zip")))

    def test_baja_oficial_durante_recuperacion(self):
        page = ET.fromstring(feed(self.new_exp, "urn:new"))
        ET.SubElement(page, "{http://purl.org/atompub/tombstones/1.0}deleted-entry",
                      ref="urn:existing", when=UPDATED)
        (self.inputs / "0-1.atom").write_bytes(ET.tostring(page))
        (self.inputs / "1-1.atom").write_bytes(feed("other", "urn:other", "Otro"))
        self.replay(0)
        data = json.loads((self.public / "jae.json").read_text())["data"]
        self.assertFalse(any(row["atomId"] == "urn:existing" for row in data))
        self.assertEqual(len(data), len(self.base_doc["data"]))


if __name__ == "__main__":
    unittest.main()
