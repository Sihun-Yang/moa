"""사용자가 고른 로컬 폴더만 증분 색인한다. 외부 서비스나 Office 자동 실행 없음."""
import datetime as dt
import os
import re
import sqlite3
import stat
import threading
import time
import zipfile
from contextlib import contextmanager
from pathlib import Path

from . import config, files, index

TEXT = {".txt", ".md", ".csv", ".tsv"}
OFFICE = {".docx", ".xlsx", ".pptx", ".hwpx"}
FORMATS = TEXT | OFFICE | {".pdf", ".hwp"}
MAX_BYTES = 30 * 1024 * 1024
MAX_TEXT = 400000
LOCK = threading.RLock()
STOP = threading.Event()
STATE = dict(running=False, seen=0, changed=0, skipped=0, error="")
SCHEMA = """
CREATE TABLE IF NOT EXISTS folders(path TEXT PRIMARY KEY, excluded INTEGER);
CREATE TABLE IF NOT EXISTS stats(last INTEGER);
CREATE VIRTUAL TABLE IF NOT EXISTS docs USING fts5(
    path UNINDEXED, stamp UNINDEXED, modified UNINDEXED, notice UNINDEXED,
    title, body, tokenize='trigram');
"""


@contextmanager
def db():
    base = Path(config.DATA_DIR)
    base.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(base / "library_search.db", timeout=10)
    try:
        con.row_factory = sqlite3.Row
        con.executescript(SCHEMA)
        with con:
            yield con
    finally:
        con.close()


def inside(path, parent):
    return path == parent or parent in path.parents


def safe(path):
    # 읽거나 열기 직전에 상위 경로의 연결 지점도 다시 검사한다.
    if not path.is_absolute() or str(path).startswith("\\\\") or ".." in path.parts:
        return False
    if inside(path, Path(config.DATA_DIR).absolute()):
        return False
    try:
        for part in (path, *path.parents):
            info = part.lstat()
            flags = getattr(info, "st_file_attributes", 0)
            if stat.S_ISLNK(info.st_mode) or flags & (0x400 | 0x1000 | 0x40000 | 0x400000):
                return False
        return True
    except OSError:
        return False


def folders(con):
    roots, omitted = [], []
    for row in con.execute("SELECT * FROM folders ORDER BY path"):
        (omitted if row["excluded"] else roots).append(Path(row["path"]))
    return roots, omitted


def allowed(p, roots, omitted):
    return any(inside(p, r) for r in roots) and not any(inside(p, x) for x in omitted)


def configure(action, value):
    p = Path(value.strip().strip('"'))
    with LOCK, db() as con:
        if STATE["running"]:
            raise ValueError("색인이 끝나면 폴더를 바꿀 수 있어요.")
        roots, omitted = folders(con)
        if action == "remove":
            if p not in roots + omitted:
                raise ValueError("등록된 폴더를 다시 선택하세요.")
            con.execute("DELETE FROM folders WHERE path=?", (str(p),))
            if p in roots:
                for x in omitted:
                    if inside(x,p):
                        con.execute("DELETE FROM folders WHERE path=?", (str(x),))
        else:
            if not safe(p) or not p.is_dir() or p.parent == p or p == Path.home():
                raise ValueError("연결 폴더나 드라이브 전체 대신 이 PC의 업무 하위 폴더를 선택하세요.")
            if os.name == "nt":
                import ctypes
                if ctypes.windll.kernel32.GetDriveTypeW(p.anchor) == 4:
                    raise ValueError("네트워크 드라이브 대신 이 PC의 폴더를 선택하세요.")
            if action == "exclude":
                if not allowed(p, roots, omitted) or p in roots:
                    raise ValueError("검색 폴더 안에서 제외할 하위 폴더를 선택하세요.")
            elif any(inside(p,r) or inside(r,p) for r in roots):
                raise ValueError("이미 등록한 폴더와 겹쳐요.")
            con.execute("INSERT INTO folders VALUES(?,?)", (str(p),int(action=="exclude")))
        scope = folders(con)
        old = [(r[0],) for r in con.execute("SELECT rowid,path FROM docs")
               if not allowed(Path(r[1]), *scope)]
        con.executemany("DELETE FROM docs WHERE rowid=?", old)
        con.execute("DELETE FROM stats")


def read_text(path):
    ext = path.suffix.lower()
    if path.stat().st_size > MAX_BYTES:
        return "", "30MB 초과 · 파일명만"
    if ext in TEXT:
        with path.open("rb") as stream:
            raw = stream.read(4 * (MAX_TEXT+1))
        if raw.startswith((b"\xff\xfe",b"\xfe\xff")):
            text = raw.decode("utf16",errors="replace")
        else:
            try:
                text = raw.decode("utf-8-sig")
            except UnicodeDecodeError:
                text = raw.decode("cp949",errors="replace")
    elif ext == ".pdf":
        import fitz
        pages, length = [], 0
        with fitz.open(str(path)) as pdf:
            for i,page in enumerate(pdf,1):
                plain = page.get_text()
                if plain.strip():
                    pages.append(f"[{i}쪽] {plain}")
                length += len(plain)
                if length > MAX_TEXT:
                    break
        text = "\n".join(pages)
    elif ext == ".hwp":
        # files.extract의 HWP 변환은 원본 옆에 사본을 만들므로 미리보기만 읽는다.
        import olefile
        with olefile.OleFileIO(str(path)) as doc:
            text = doc.openstream("PrvText").read().decode("utf-16-le","ignore") if doc.exists("PrvText") else ""
        return text[:MAX_TEXT], "한글 미리보기만" if text.strip() else "파일명만"
    else:
        with zipfile.ZipFile(path) as z:
            if sum(item.file_size for item in z.infolist()) > MAX_BYTES*4:
                return "", "압축 해제 크기 초과 · 파일명만"
        if ext == ".xlsx":
            import openpyxl
            from contextlib import closing
            lines, length = [], 0
            with path.open("rb") as stream, closing(openpyxl.load_workbook(
                    stream,read_only=True,data_only=True,keep_links=False)) as book:
                for sheet in book:
                    lines.append(f"[시트: {sheet.title}]")
                    for num,row in enumerate(sheet.iter_rows(values_only=True),1):
                        line = " | ".join(str(v) for v in row if v is not None)
                        if line:
                            lines.append(line)
                            length += len(line)+1
                        if num >= 50000 or length > MAX_TEXT:
                            return "\n".join(lines)[:MAX_TEXT], "본문 일부만"
            text = "\n".join(lines)
        else:
            text, _ = files.extract(str(path))
    notice = ""
    if not text.strip():
        notice = "읽을 글자 없음 · 파일명만"
    elif len(text) > MAX_TEXT or "…(이하 생략)" in text:
        notice = "본문 일부만"
    return text[:MAX_TEXT].replace("\0"," "), notice


def stamp(info):
    return f"{info.st_mtime_ns}:{info.st_size}:{info.st_ino}"


def walk(roots, omitted):
    def failed(_):
        STATE["skipped"] += 1
    for root in roots:
        if not safe(root):
            failed(None)
            continue
        for base, dirs, names in os.walk(root, onerror=failed,followlinks=False):
            if STOP.is_set():
                return
            base = Path(base)
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules","__pycache__")
                       and allowed(base/d,roots,omitted) and safe(base/d)]
            for n in names:
                if STOP.is_set():
                    return
                if n.startswith(("~$",".")) or Path(n).suffix.lower() not in FORMATS:
                    continue
                path = base/n
                if safe(path):
                    yield path


def refresh():
    try:
        with db() as con:
            old = {Path(r["path"]):r for r in con.execute("SELECT rowid,path,stamp FROM docs")}
            for p in walk(*folders(con)):
                STATE["seen"] += 1
                try:
                    info = p.stat()
                except OSError:
                    STATE["skipped"] += 1
                    continue
                prev = old.pop(p,None)
                if prev and prev["stamp"] == stamp(info) and prev["path"] == str(p):
                    continue
                try:
                    body, note = read_text(p)
                except Exception:
                    body, note = "", "읽기 실패 · 파일명만"
                if prev:
                    con.execute("DELETE FROM docs WHERE rowid=?", (prev["rowid"],))
                con.execute("INSERT INTO docs VALUES(?,?,?,?,?,?)",
                            (str(p), stamp(info), int(info.st_mtime), note, p.name, body))
                STATE["changed"] += 1
                if STATE["changed"] % 25 == 0:
                    con.commit()
            if STOP.is_set():
                STATE["error"] = "갱신을 중지했어요. 다음 갱신 때 이어서 확인해요."
                con.execute("DELETE FROM stats")
                return
            con.executemany("DELETE FROM docs WHERE rowid=?", [(r["rowid"],) for r in old.values()])
            con.execute("DELETE FROM stats")
            con.execute("INSERT INTO stats VALUES(?)",(int(time.time()),))
    except Exception as exc:
        STATE["error"] = "목록 갱신 실패 · 폴더와 저장 공간을 확인하세요."
        config.log("자료 검색 색인 오류 "+type(exc).__name__)
    finally:
        with LOCK:
            STOP.clear()
            STATE["running"] = False


def status(start=False):
    with LOCK, db() as con:
        roots, omitted = folders(con)
        last = con.execute("SELECT max(last) FROM stats").fetchone()[0] or 0
        if start and roots and not STATE["running"]:
            STATE.update(running=True,seen=0,changed=0,skipped=0,error="")
            threading.Thread(target=refresh,daemon=True).start()
        count, limited = con.execute("SELECT count(*),count(nullif(notice,'')) FROM docs").fetchone()
        return dict(STATE,roots=list(map(str,roots)),excluded=list(map(str,omitted)),
                    count=count,limited=limited,last=last)


def document_hits(terms):
    conditions, args = [], []
    for term in terms:
        if len(term) >= 3:
            conditions.append("rowid IN (SELECT rowid FROM docs WHERE docs MATCH ?)")
            args.append('"'+term.replace('"','""')+'"')
        else:
            conditions.append("(instr(lower(title),?) OR instr(lower(body),?))")
            args.extend([term.lower()]*2)
    with db() as con:
        scope = folders(con)
        results = []
        for row in con.execute("SELECT rowid,* FROM docs WHERE rowid IN (SELECT rowid FROM docs WHERE "+
                               " AND ".join(conditions)+" ORDER BY modified DESC LIMIT 101) ORDER BY modified DESC", args):
            path = Path(row["path"])
            if not allowed(path,*scope) or not safe(path):
                continue
            results.append(dict(id=row["rowid"], title=row["title"], path=str(path),
                                date=dt.datetime.fromtimestamp(row["modified"]).strftime("%Y-%m-%d"),
                                notice=row["notice"], snippet=index.make_snippet(row["body"],terms,160)))
            if len(results) >= 101:
                break
        return results


def meeting_text(mid, folder=None):
    import json
    from . import meeting
    if not re.fullmatch(r"\d{8}-\d{6}",mid):
        raise ValueError("회의 번호를 확인하세요.")
    root = Path(config.DATA_DIR)/"meetings"
    base = root/(folder or meeting.scan_dirs(str(root)).get(mid, mid))   # 폴더 이름이 '날짜_제목'으로 바뀌었어도 찾는다
    def read(name):
        try:
            with (base/name).open(encoding="utf8") as f:
                return json.load(f)
        except (OSError,ValueError):
            return {}
    meta = read("meta.json")
    notes = "\n".join(n.get("text","") for n in read("notes.json").get("lines",[]) if isinstance(n,dict))
    minutes = read("minutes.json").get("text","")
    return dict(id=mid,title=meta.get("title") or "제목 없는 회의",date=meta.get("start") or mid,
                text="\n\n".join(s for s in (minutes, "회의 메모\n"+notes if notes else "") if s))


def search(q):
    q = q.strip()
    terms = index.split_terms(q)
    if not terms or len(terms)>10 or len(q)>200 or "\0" in q:
        raise ValueError("검색어는 1~10개, 전체 200자 이내로 입력하세요.")
    results = {"docs":document_hits(terms), "meetings":[], "mails":[]}
    meetings = Path(config.DATA_DIR)/"meetings"
    from . import meeting
    folders = meeting.scan_dirs(str(meetings))
    for mid in sorted(folders,reverse=True):
        entry = meeting_text(mid, folders[mid])
        body = entry.pop("text")
        haystack = (entry["title"]+" "+body).casefold()
        if all(t.casefold() in haystack for t in terms):
            results["meetings"].append(dict(entry,snippet=index.make_snippet(body,terms,160)))
            if len(results["meetings"]) >= 101:
                break
    if Path(config.DB_PATH).is_file():
        for m in index.search(q=q,limit=101)["results"]:
            results["mails"].append(dict(id=m["id"],title=m["subject"] or "(제목 없음)",
                                         date=m["received"],sender=m["sender_name"] or m["sender_email"],
                                         files=m["attach_names"] or "",snippet=m["snippet"]))
    return results


def handle(b):
    op = b["op"]
    if op in ("add","exclude","remove"):
        configure(op,b["path"])
        return status()
    if op in ("status","refresh"):
        return status(op=="refresh")
    if op == "stop":
        with LOCK:
            if STATE["running"]:
                STOP.set()
        return status()
    if op == "search":
        return search(b["q"])
    if op == "meeting":
        return meeting_text(b["id"])
    if op == "open":
        with LOCK, db() as con:
            row = con.execute("SELECT path,stamp FROM docs WHERE rowid=?", (int(b["id"]),)).fetchone()
            if not row or row["path"] != b["path"]:
                raise ValueError("검색 결과를 갱신하세요.")
            p = Path(row["path"])
            if (p.suffix.lower() not in FORMATS or not allowed(p,*folders(con)) or not safe(p)
                    or not p.is_file() or stamp(p.stat()) != row["stamp"]):
                raise ValueError("파일이 변경되었거나 열 수 없어요. 목록을 갱신하세요.")
            os.startfile(str(p))
            return {"ok":True}
    raise ValueError("지원하지 않는 요청이에요.")
