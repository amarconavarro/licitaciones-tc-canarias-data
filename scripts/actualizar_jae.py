"""Actualiza el índice JAE con los archivos ATOM mensuales de PLACSP."""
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
def download_archive(url, archive):
    """Download verified byte ranges, or stream once when ranges aren't supported."""
    from concurrent.futures import ThreadPoolExecutor
    import shutil
    from urllib.request import Request, urlopen

    # A strong ETag or a modification date keeps all pieces on the same version.
    with urlopen(Request(url, method="HEAD"), timeout=45) as response:
        size=int(response.headers.get("Content-Length") or 0)
        etag=response.headers.get("ETag", "")
        version=(etag if etag and not etag.startswith("W/") else response.headers.get("Last-Modified"))
    if size>2500000000: raise ValueError("ZIP demasiado grande")
    chunk=8*1024*1024
    def part(start):
        end=min(size,start+chunk)-1
        headers={"Range":f"bytes={start}-{end}", "If-Range":version}
        dest=archive.with_suffix(f".{start}")
        for attempt in range(3):
            try:
                with urlopen(Request(url,headers=headers),timeout=90) as resp:
                    if resp.status!=206: return None
                    if resp.headers.get("Content-Range")!=f"bytes {start}-{end}/{size}":
                        raise ValueError("Rango ZIP inesperado")
                    with dest.open("wb") as f: shutil.copyfileobj(resp,f)
                if dest.stat().st_size!=end-start+1: raise IOError("Descarga incompleta")
                return dest
            except OSError:
                if attempt==2: raise
    if size>chunk and version:
        first=part(0)
        if first:
            print("Descarga por bloques:",size,"bytes",flush=True)
            from itertools import chain
            with archive.open("wb") as dest, ThreadPoolExecutor(max_workers=2) as pool:
                for path in chain([first], pool.map(part,range(chunk,size,chunk))):
                    if path is None: raise ValueError("El ZIP cambió durante la descarga")
                    with path.open("rb") as f: shutil.copyfileobj(f,dest)
                    path.unlink()
            return
    print("Descarga continua:",size,"bytes anunciados",flush=True)
    subprocess.run(["curl","-fsSL","--proto-redir","=https","--connect-timeout","30","--speed-time","120",
                    "--speed-limit","1024","--max-filesize","2500000000",
                    "-o",str(archive),url],check=True)

ATOM="{http://www.w3.org/2005/Atom}"
SLOTS={"23 6 * * *","0 8 * * *"}

def reject_html(sample, source):
    prefix = sample[:1024].strip().lower()
    if b"<html" in prefix or prefix.startswith(b"<!doctype html"):
        reason = "Request Rejected" if b"request rejected" in prefix else "página HTML"
        raise ValueError(f"PLACSP devolvió {reason} al descargar {source}")

def collect(index, cursor, fingerprint, mode):
    import hashlib
    updates, deleted = {}, {}
    newest = cursor
    cursor_at = timestamp(cursor)
    feed = FEEDS[index]
    replay = os.environ.get("LICITACIONES_REPLAY")

    def visit(e):
        nonlocal newest
        if e.tag == ATOM+"entry":
            at = stamp(t(e,"{*}updated"))
            if timestamp(at) >= cursor_at:
                row = parse(e,bool(index))
                if row and (row["expediente"] not in updates or
                            timestamp(at) > timestamp(updates[row["expediente"]]["actualizado"])):
                    updates[row["expediente"]] = row
        elif e.tag.endswith("}deleted-entry"):
            at = stamp(e.attrib["when"])
            if timestamp(at) >= cursor_at:
                ref = e.attrib["ref"]
                deleted[ref] = max(deleted.get(ref, at), at, key=timestamp)
        else:
            return None
        newest = max(newest, at, key=timestamp)
        return at

    digest = ""
    if mode == "atom":
        url = ROOT+feed+".atom"
        seen = set()
        while url:
            parts = urlsplit(url)
            if url in seen or parts.scheme!="https" or parts.hostname not in {"contrataciondelsectorpublico.gob.es","contrataciondelestado.es"}:
                raise ValueError("Paginación ATOM no válida")
            seen.add(url)
            if replay:
                raw = (Path(replay)/f"{index}-{len(seen)}.atom").read_bytes()
            else:
                raw = subprocess.check_output([
                    "curl", "-fsSL", "--proto-redir", "=https", "--compressed",
                    "--retry", "1", "--retry-max-time", "40", "--connect-timeout", "20",
                    "--max-time", "150", "--max-filesize", "80000000", url,
                ])
            reject_html(raw, url)
            root = ET.fromstring(raw)
            if root.tag != ATOM+"feed": raise ValueError("Respuesta distinta de ATOM")
            if len(seen)==1:
                digest = hashlib.sha256(raw).hexdigest()
                if digest == fingerprint: break
            times = [at for e in root if (at:=visit(e)) is not None]
            if not times: raise ValueError("Página ATOM vacía")
            print(feed,"página",len(seen),min(times, key=timestamp),flush=True)
            link = root.find(ATOM+"link[@rel='next']")
            if max(map(timestamp, times)) < cursor_at or link is None: break
            url = urljoin(url,link.attrib["href"])
    else:
        month = dt.date.fromisoformat(cursor[:10]).replace(day=1)
        with tempfile.TemporaryDirectory() as tmp:
            while month <= NOW.date():
                month_id = month.strftime("%Y%m")
                archive = Path(replay)/f"{index}-{month_id}.zip" if replay else Path(tmp)/"mes.zip"
                if not replay:
                    download_archive(ROOT+feed+"_"+month_id+".zip",archive)
                count = 0
                with archive.open("rb") as stream:
                    reject_html(stream.read(1024), archive.name)
                with zipfile.ZipFile(archive) as z:
                    for name in z.namelist():
                        if not name.lower().endswith(".atom"): continue
                        with z.open(name) as stream:
                            nodes = ET.iterparse(stream, events=("start", "end"))
                            _, root = next(nodes)
                            if root.tag != ATOM+"feed":
                                raise ValueError("El ZIP contiene un fichero distinto de ATOM")
                            depth = 1
                            for event,e in nodes:
                                if event == "start":
                                    depth += 1
                                    continue
                                depth -= 1
                                if depth != 1:
                                    continue
                                if visit(e) is not None:
                                    count += 1
                                root.remove(e)
                if not count: raise ValueError("ZIP sin entradas")
                month = (month.replace(day=28)+dt.timedelta(days=4)).replace(day=1)
    return dict(updates=updates,deleted=deleted,cursor=newest,fingerprint=digest)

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
        for mode in (["atom","zip"] if recovery and previous.get("zipDay")!=today else ["atom"]):
            if mode=="zip": previous={**previous,"zipDay":today}
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    output=Path(tmp)/"result.json"
                    subprocess.run([sys.executable,__file__,str(index),cursor,previous.get("fingerprint",""),mode,str(output)],timeout=2100 if mode=="zip" else 600,check=True)
                    result=json.loads(output.read_text())
                return {**previous,"cursor":result["cursor"],"fingerprint":result["fingerprint"],"failures":{},"lastSuccess":NOW.isoformat()},result
            except (OSError,ValueError,subprocess.SubprocessError) as exc:
                print(feed,mode,"falló:",exc,flush=True)
        if slot in SLOTS:
            failures[today]=sorted(set(failures.get(today,[]))|{slot})
        return {**previous,"cursor":cursor,"failures":failures},None

    updates,deleted={},{}
    failed=False
    with ThreadPoolExecutor(max_workers=len(FEEDS)) as pool:
        for feed,(checkpoint,result) in zip(FEEDS,pool.map(fetch,range(len(FEEDS)))):
            state[feed]=checkpoint
            if result is None:
                failed=True
                continue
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
    if failed: raise SystemExit(2)

if __name__=="__main__":
    if len(sys.argv)==1: run()
    else: put(Path(sys.argv[5]),collect(int(sys.argv[1]),*sys.argv[2:5]))
