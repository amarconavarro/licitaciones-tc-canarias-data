"""Actualiza el índice JAE con los archivos ATOM mensuales de PLACSP."""
import gzip, shutil, time, zlib
import collections, datetime as dt, json, math, os, re, subprocess, sys, tempfile, zipfile
from pathlib import Path
from xml.etree import ElementTree as ET

ORG = "jefatura de asuntos económicos del mando de canarias"
ROOT = "https://contrataciondelsectorpublico.gob.es/sindicacion/"
FEEDS = ["sindicacion_643/licitacionesPerfilesContratanteCompleto3", "sindicacion_1143/contratosMenoresPerfilesContratantes"]
TYPES = {"1":"Suministros","2":"Servicios","3":"Obras"}
STATE = {"PUB":"Publicada","EV":"Evaluación","ADJ":"Adjudicada","RES":"Resuelta","ANUL":"Anulada","PRE":"Anuncio previo"}
def t(e,path):
    return (e.findtext(path) or "").strip()
def timestamp(s):
    d=dt.datetime.fromisoformat(s.replace("Z","+00:00"))
    if not d.tzinfo: raise ValueError("Fecha ATOM sin zona: "+s)
    return d.astimezone(dt.timezone.utc)

def stamp(s):
    return timestamp(s).isoformat()
def put(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    published = path.read_text(encoding="utf-8") if path.exists() else None
    contents = json.dumps(obj, ensure_ascii=False, indent=1, allow_nan=False)
    if contents == published:
        return
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False
    ) as stream:
        candidate = Path(stream.name)
        try:
            stream.write(contents)
            stream.close()
            if path.exists():
                candidate.chmod(path.stat().st_mode & 0o777)
            candidate.replace(path)
        finally:
            candidate.unlink(missing_ok=True)

def first_text(node, *paths):
    return next((value for path in paths if (value := t(node, path))), None)

def validate(doc):
    stamp(doc["cursor"])
    stamp(doc["generatedAt"])
    rows = doc["data"]
    if not isinstance(rows, list) or not rows:
        raise ValueError("Falta una base de licitaciones no vacía")
    ids = set()
    for row in rows:
        if not all(isinstance(row.get(k), str) and row[k] for k in
                   ("id", "expediente", "atomId")):
            raise ValueError("Fila sin identificadores válidos")
        if row["id"] in ids or not re.match(r"^\d{4}/", row["expediente"]):
            raise ValueError("Identificador de fila duplicado o expediente inválido")
        stamp(row["actualizado"])
        amount = row.get("importe")
        if amount is not None and (type(amount) not in (int, float) or not math.isfinite(amount)):
            raise ValueError("Importe de licitación inválido")
        ids.add(row["id"])

def parse(e,minor):
    s=e.find("{*}ContractFolderStatus")
    if s is None: return
    org=t(s,"{*}LocatedContractingParty/{*}Party/{*}PartyName/{*}Name")
    if " ".join(org.casefold().split())!=ORG: return
    exp=t(s,"{*}ContractFolderID")
    if not re.match(r"^\d{4}/", exp) or int(exp[:4]) not in YEARS: return
    p=s.find("{*}ProcurementProject")
    if p is None: raise ValueError("Sin proyecto: "+exp)
    typ=t(p,"{*}TypeCode"); state=t(s,"{*}ContractFolderStatusCode")
    amt=t(p,"{*}BudgetAmount/{*}TaxExclusiveAmount")
    lots={t(l,"{*}ID"):t(l,"{*}ProcurementProject/{*}Name") for l in s.findall("{*}ProcurementProjectLot") if t(l,"{*}ID")}
    result=[]
    for tr in s.findall("{*}TenderResult"):
        lot=t(tr,".//{*}ProcurementProjectLotID") or t(tr,".//{*}ProcurementProjectLot/{*}ID") or None
        code=t(tr,"{*}ResultCode"); el=tr.find("{*}ResultCode")
        label=el.get("name") if el is not None else None
        for party in tr.findall("{*}WinningParty") or [None]:
            result.append(dict(
                lote=lot, resultadoCodigo=code,
                resultado=label or {"8":"Adjudicado","9":"Formalizado","3":"Desierto","4":"Desistimiento"}.get(code,code or None),
                adjudicatario=t(party,"{*}PartyName/{*}Name") if party is not None else None,
                fechaFormalizacion=first_text(tr, "{*}Contract/{*}FormalizationDate", "{*}Contract/{*}IssueDate"),
                fechaAcuerdoAdjudicacion=first_text(tr, "{*}AwardDate", "{*}DecisionDate"),
                fechaEntradaVigor=first_text(tr, "{*}Contract/{*}EffectiveDate", "{*}Contract/{*}StartDate"),
                importeAdjudicacionSinIVA=first_text(tr, ".//{*}LegalMonetaryTotal/{*}TaxExclusiveAmount"),
                importeAdjudicacionConIVA=first_text(tr, ".//{*}LegalMonetaryTotal/{*}PayableAmount", ".//{*}LegalMonetaryTotal/{*}TaxInclusiveAmount"),
                numeroOfertasRecibidas=first_text(tr, "{*}ReceivedTenderQuantity"),
            ))
    awarded_lots = {r["lote"] for r in result}
    for lot in lots:
        if lot not in awarded_lots:
            result.append(dict(lote=lot))
    link=e.find("{*}link[@rel='alternate']")
    if link is None: link=e.find("{*}link")
    return dict(expediente=exp,atomId=t(e,"{*}id"),actualizado=stamp(t(e,"{*}updated")),tipoCodigo=typ,tipo=TYPES.get(typ,"Otro ("+typ+")"),objeto=t(p,"{*}Name"),importe=float(amt) if amt else None,estadoCodigo=state,estado=STATE.get(state,state),menor=minor,enlace=link.get("href") if link is not None else None,lotes=lots,resultados=result)

from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo
NOW=dt.datetime.now(dt.timezone.utc)
YEAR=NOW.astimezone(ZoneInfo("Atlantic/Canary")).year
YEARS={y for y in [YEAR-1,YEAR] if y>=2026}
ATOM="{http://www.w3.org/2005/Atom}"
SLOTS={"23 6 * * *","0 8 * * *"}
HOSTS={"contrataciondelsectorpublico.gob.es","contrataciondelestado.es"}
MAX_PAGE=80_000_000

def reject_html(sample, source):
    prefix = sample[:1024].strip().lower()
    if b"<html" in prefix or prefix.startswith(b"<!doctype html"):
        reason = "Request Rejected" if b"request rejected" in prefix else "página HTML"
        raise ValueError(f"PLACSP devolvió {reason} al descargar {source}")

def event_time(e):
    if e.tag == ATOM+"entry":
        if not t(e,ATOM+"id"):
            raise ValueError("Entrada ATOM sin id")
        return timestamp(t(e,ATOM+"updated"))
    if e.tag.endswith("}deleted-entry"):
        if not e.get("ref"):
            raise ValueError("Baja ATOM sin referencia")
        return timestamp(e.attrib["when"])

def validate_page(raw, source):
    reject_html(raw, source)
    root = ET.fromstring(raw)
    if root.tag != ATOM+"feed":
        raise ValueError(f"{source}: fichero distinto de ATOM")
    identity = root.find(ATOM+"link[@rel='self']")
    if identity is not None:
        declared = Path(urlsplit(identity.get("href", "")).path).name
        if declared != Path(urlsplit(source).path).name:
            raise ValueError(f"{source}: página inesperada {declared}")
    times = [at for e in root if (at := event_time(e)) is not None]
    if not times:
        raise ValueError(f"{source}: página ATOM vacía")
    return root, min(times), max(times)

def download(url, dest, archive=False):
    # PLACSP reinicia HEAD y puede ignorar Range. GET completo en un provisional.
    start = time.monotonic()
    print("GET", url, flush=True)
    try:
        subprocess.run([
            "curl", "-fsSL", "--proto-redir", "=https", "--compressed",
            "--connect-timeout", "20", "--max-time", "2550" if archive else "420",
            "--speed-limit", "1024", "--speed-time", "120",
            "--retry", "1", "--retry-max-time", "45",
            "--max-filesize", "2500000000" if archive else str(MAX_PAGE),
            "-o", str(dest), url,
        ], check=True)
    finally:
        print("Fin GET", url, round(time.monotonic()-start, 2), "s",
              dest.stat().st_size if dest.exists() else 0, "bytes", flush=True)

def validate_archive(path):
    with path.open("rb") as stream:
        reject_html(stream.read(1024), path.name)
    with zipfile.ZipFile(path) as z:
        names = set()
        for item in z.infolist():
            if item.is_dir():
                continue
            if item.file_size > MAX_PAGE or item.filename in names:
                raise ValueError("Miembro ZIP inválido: "+item.filename)
            raw = z.read(item)  # también comprueba el CRC
            if item.filename.lower().endswith(".atom"):
                validate_page(raw, item.filename)
                names.add(item.filename)
        if not names:
            raise ValueError("ZIP sin entradas")
        print("ZIP validado", path.name, len(names), "páginas", flush=True)
        return names

def cache_path(index):
    base = os.environ.get("STATE_DIRECTORY")
    return Path(base)/"progreso"/str(index) if base else None

class Pages:
    """Solo las páginas fechadas son reutilizables. La cabecera es mutable."""
    def __init__(self, index, directory):
        self.index = index
        self.feed = FEEDS[index]
        self.stem = self.feed.split("/")[-1]
        self.directory = directory
        directory.mkdir(parents=True, exist_ok=True)
        self.replay = os.environ.get("LICITACIONES_REPLAY")
        self.archives = {}
        self.today = NOW.astimezone(ZoneInfo("Europe/Madrid")).date()
        for path in sorted(directory.glob("*.zip")):
            try:
                with zipfile.ZipFile(path) as z:
                    self.archives.update(dict.fromkeys(z.namelist(), path))
            except zipfile.BadZipFile:
                path.unlink()

    def archive(self, month):
        # El ZIP abierto se renueva cada día. Los meses cerrados son estables.
        suffix = self.today.isoformat() if month == self.today.strftime("%Y%m") else "final"
        path = self.directory/f"{month}-{suffix}.zip"
        if not path.exists():
            temp = path.with_suffix(".part")
            if self.replay:
                shutil.copyfile(Path(self.replay)/f"{self.index}-{month}.zip", temp)
            else:
                download(ROOT+self.feed+"_"+month+".zip", temp, archive=True)
            names = validate_archive(temp)
            temp.replace(path)
        else:
            with zipfile.ZipFile(path) as z:
                names = {name for name in z.namelist() if name.endswith(".atom")}
        self.archives.update(dict.fromkeys(names, path))
        return names

    def read(self, url, number, mode, overlap):
        name = Path(urlsplit(url).path).name
        if mode == "zip" and number == 1:
            names = self.archive(self.today.strftime("%Y%m"))
            if name not in names:
                raise ValueError("ZIP sin primera página")
        # Tras cruzar el cursor basta confirmar la página anterior por GET.
        if number > 1 and mode == "zip" and not overlap and name not in self.archives:
            match = re.fullmatch(re.escape(self.stem)+r"_(\d{6})\d{2}_\d{6}(?:_\d+)?\.atom", name)
            if not match:
                raise ValueError("Enlace ZIP no válido: "+name)
            self.archive(match[1])
            if name not in self.archives:
                raise ValueError("Falta página ZIP: "+name)
        if (number > 1 or mode == "zip") and name in self.archives:
            path = self.archives[name]
            try:
                with zipfile.ZipFile(path) as z:
                    return z.read(name), path.name
            except zipfile.BadZipFile:
                path.unlink(missing_ok=True)
                raise
        cache = self.directory/(name+".gz")
        if number > 1 and cache.exists():
            try:
                return gzip.decompress(cache.read_bytes()), "caché"
            except (OSError, EOFError, zlib.error):
                cache.unlink()
        if self.replay:
            return (Path(self.replay)/f"{self.index}-{number}.atom").read_bytes(), "replay"
        tmp = self.directory/"pagina.part"
        download(url, tmp)
        return tmp.read_bytes(), "GET"

    def save(self, url, raw):
        cache = self.directory/(Path(urlsplit(url).path).name+".gz")
        tmp = cache.with_suffix(".part")
        tmp.write_bytes(gzip.compress(raw, compresslevel=1))
        tmp.replace(cache)

def collect(index, cursor, fingerprint, mode):
    import hashlib
    updates, deleted = {}, {}
    newest = cursor
    cursor_at = timestamp(cursor)
    feed = FEEDS[index]

    def visit(e):
        nonlocal newest
        instant = event_time(e)
        if instant is None:
            return
        at = instant.isoformat()
        if e.tag == ATOM+"entry":
            if instant >= cursor_at:
                row = parse(e,bool(index))
                if row and (row["expediente"] not in updates or
                            timestamp(at) > timestamp(updates[row["expediente"]]["actualizado"])):
                    updates[row["expediente"]] = row
        elif e.tag.endswith("}deleted-entry"):
            if instant >= cursor_at:
                ref = e.attrib["ref"]
                deleted[ref] = max(deleted.get(ref, at), at, key=timestamp)
        newest = max(newest, at, key=timestamp)

    digest = ""
    url = ROOT+feed+".atom"
    seen = set()
    overlap = False
    with tempfile.TemporaryDirectory() as tmp:
        pages = Pages(index, cache_path(index) or Path(tmp))
        while True:
            parts = urlsplit(url)
            name = Path(parts.path).name
            if (name in seen or parts.scheme != "https" or parts.hostname not in HOSTS
                    or not parts.path.startswith("/sindicacion/"+feed.split("/")[0]+"/")
                    or not re.fullmatch(r"[a-zA-Z0-9_-]+\.atom", name)):
                raise ValueError("Paginación ATOM no válida: "+url)
            seen.add(name)
            number = len(seen)
            start = time.monotonic()
            print(feed, mode, "página", number, url, flush=True)
            raw, source = pages.read(url, number, mode, overlap)
            root, low, high = validate_page(raw, url)
            overlap = low < cursor_at
            if number == 1 and mode == "atom":
                digest = hashlib.sha256(raw).hexdigest()
                if digest == fingerprint and high <= cursor_at:
                    print(feed, "cabecera sin cambios", high.isoformat(), flush=True)
                    break
            for event in root:
                visit(event)
            link = root.find(ATOM+"link[@rel='next']")
            print(source, number, low.isoformat(), high.isoformat(),
                  round(time.monotonic()-start, 2), "s", flush=True)
            if high < cursor_at:
                if number == 1:
                    raise ValueError("Cabecera anterior al cursor: "+url)
                break
            if link is None or not link.get("href"):
                if low < cursor_at:
                    break
                raise ValueError("Intervalo incompleto, falta next en "+url)
            if number > 1 and source in ("GET", "replay"):
                pages.save(url, raw)
            url = urljoin(url, link.attrib["href"])
    return dict(updates=updates,deleted=deleted,cursor=newest,fingerprint=digest)

def run_collector(index, cursor, fingerprint, mode, limit, output):
    # Al agotar el turno debe terminar también el curl que escribe el provisional.
    import signal
    args = [sys.executable, __file__, str(index), cursor, fingerprint, mode, str(output)]
    with subprocess.Popen(args, start_new_session=True) as process:
        try:
            status = process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            raise
        if status:
            raise subprocess.CalledProcessError(status, args)
    return json.loads(output.read_text())


def run():
    from concurrent.futures import ThreadPoolExecutor
    path=Path("data/jae.json")
    state_path=Path("data/jae-sync.json")
    doc=json.loads(path.read_text())
    validate(doc)
    state=json.loads(state_path.read_text()) if state_path.exists() else {}
    old=collections.defaultdict(list)
    for row in doc["data"]:
        old[row["expediente"]].append(row)
    today=NOW.astimezone(ZoneInfo("Atlantic/Canary")).date().isoformat()
    slot=os.environ.get("ATOM_SLOT","")
    def fetch(index):
        feed=FEEDS[index]
        previous=state.get(feed,{})
        cursor=previous.get("cursor",stamp(doc["cursor"]))
        failures=dict(previous.get("failures",{}))
        recovery=any(day<today and SLOTS.issubset(slots) for day,slots in failures.items())
        limits = {"atom": 1800, "zip": 2700} if cache_path(index) else {"atom": 600, "zip": 2100}
        for mode in (["atom","zip"] if recovery and previous.get("zipDay")!=today else ["atom"]):
            if mode=="zip": previous={**previous,"zipDay":today}
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    output=Path(tmp)/"result.json"
                    result = run_collector(index, cursor, previous.get("fingerprint",""),
                                           mode, limits[mode], output)
                return {**previous,"cursor":result["cursor"],"fingerprint":result["fingerprint"],"failures":{},"lastSuccess":dt.datetime.now(dt.timezone.utc).isoformat()},result
            except (OSError,ValueError,subprocess.SubprocessError) as exc:
                print(feed,mode,"falló:",exc,flush=True)
        if slot in SLOTS:
            failures[today]=sorted(set(failures.get(today,[]))|{slot})
        return {**previous,"cursor":cursor,"failures":failures},None

    updates,deleted={},{}
    failed=False
    completed=set()
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        for feed,(checkpoint,result) in zip(FEEDS,pool.map(fetch,range(len(FEEDS)))):
            state[feed]=checkpoint
            if result is None:
                failed=True
                continue
            completed.add(feed)
            for exp,row in result["updates"].items():
                if exp not in updates or timestamp(row["actualizado"]) > timestamp(updates[exp]["actualizado"]):
                    updates[exp] = row
            for ref,at in result["deleted"].items():
                deleted[ref] = max(deleted.get(ref, at), at, key=timestamp)
    heads=[state[feed]["cursor"] for feed in FEEDS]
    for exp,r in updates.items():
        prev=old.get(exp,[])
        if prev and timestamp(r["actualizado"]) <= max(timestamp(x["actualizado"]) for x in prev):
            continue
        new=[{**{k:v for k,v in r.items() if k not in ("resultados","lotes")},**s,"objetoLote":r["lotes"].get(s.get("lote")),"id":exp+"#"+str(i)} for i,s in enumerate(r["resultados"] or [{}])]
        for x in new:
            same_lot = [p for p in prev if p.get("lote") == x.get("lote")]
            last = next((p for p in same_lot if p.get("adjudicatario") == x.get("adjudicatario")), None)
            if last is None:
                last = next(iter(same_lot), {})
                if len(prev) == 1 and prev[0].get("lote") is None:
                    last = prev[0]
            fields = {
                "objeto": "Objeto", "estado": "Estado", "resultado": "Resultado",
                "adjudicatario": "Adjudicatario", "importe": "Importe",
                "fechaFormalizacion": "Formalización", "fechaAcuerdoAdjudicacion": "Adjudicación",
                "importeAdjudicacionSinIVA": "Adjudicación sin IVA",
                "importeAdjudicacionConIVA": "Adjudicación con IVA",
                "fechaEntradaVigor": "Entrada en vigor", "numeroOfertasRecibidas": "Ofertas",
                "objetoLote": "Objeto del lote",
            }
            changes = []
            for field, label in fields.items():
                before, after = last.get(field), x.get(field)
                if before != after:
                    before = "—" if before is None else before
                    after = "—" if after is None else after
                    changes.append(f"{label}: {before} → {after}")
            if not prev or changes: x["marca"]={"tipo":"Actualizado" if prev else "Nuevo","fecha":NOW.isoformat(),"detalle":"; ".join(changes) if prev else "Nuevo expediente"}
            elif last.get("marca"): x["marca"]=last["marca"]
        old[exp]=new
    data=doc["data"]
    if updates or deleted:
        data = [
            row for exp in sorted(old, reverse=True) for row in old[exp]
            if int(exp[:4]) not in YEARS or row["atomId"] not in deleted
            or timestamp(deleted[row["atomId"]]) < timestamp(row["actualizado"])
        ]
    cursor=max(doc["cursor"], min(heads, key=timestamp), key=timestamp)
    if data!=doc["data"] or cursor!=doc["cursor"]:
        candidate = {**doc, "data": data, "cursor": cursor, "generatedAt": NOW.isoformat()}
        validate(candidate)
        put(path,candidate)
    print("Expedientes:",len({x["expediente"] for x in data}),"filas:",len(data))
    put(state_path,state)
    for index, feed in enumerate(FEEDS):
        cache = cache_path(index)
        if cache and cache.exists() and feed in completed:
            Path(f"completa-{index}").touch()
    if failed: raise SystemExit(2)

if __name__=="__main__":
    if len(sys.argv)==1: run()
    else: put(Path(sys.argv[5]),collect(int(sys.argv[1]),*sys.argv[2:5]))
