"""모아 창에 끌어다 놓은(또는 붙여 넣은) 파일을 받아서 읽고, 그 파일에 대해 묻고 답한다.

- 파일은 data/uploads/<날짜>/ 에 저장 (이 PC 안).
- 글이 있는 파일(PDF·워드·엑셀·파워포인트·한글·텍스트)은 여기서 글을 뽑아 AI 에게 보낸다.
- 그림(사진·캡처)과 글이 거의 없는 PDF(스캔본)는 AI 가 파일을 직접 보게 한다 (Claude 읽기 도구).
"""
import base64
import os
import re
import subprocess
import json
import time
import zipfile
from datetime import datetime

from . import ai, config

ROOT = os.path.join(config.DATA_DIR, "uploads")
MAX_BYTES = 30 * 1024 * 1024
TEXT_EXT = {".txt", ".md", ".csv", ".tsv", ".json", ".log", ".xml", ".html", ".htm", ".py", ".js", ".ini", ".yaml", ".yml", ".sql"}
IMG_EXT = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
_index = {}   # id → info


def _safe(name):
    name = os.path.basename(name or "file")
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip(" .") or "file"
    return name[-120:]


def save(name, data_b64):
    raw = base64.b64decode(data_b64.split(",", 1)[-1])
    if len(raw) > MAX_BYTES:
        raise ValueError(f"파일이 너무 커요 ({len(raw) // 1048576}MB). 30MB까지 돼요.")
    day = datetime.now().strftime("%Y%m%d")
    d = os.path.join(ROOT, day)
    os.makedirs(d, exist_ok=True)
    fid = datetime.now().strftime("%H%M%S") + f"{int(time.time() * 1000) % 1000:03d}"
    path = os.path.join(d, f"{fid}_{_safe(name)}")
    with open(path, "wb") as f:
        f.write(raw)
    info = {"id": f"{day}/{fid}", "name": _safe(name), "path": path, "size": len(raw)}
    try:
        text, kind = extract(path)
    except Exception as e:
        text, kind = "", f"읽기 실패: {e}"
    info.update(kind=kind, chars=len(text))
    if text:
        with open(path + ".txt", "w", encoding="utf-8") as f:
            f.write(text)
    _index[info["id"]] = info
    config.log(f"파일 받음: {info['name']} ({len(raw) // 1024}KB, {kind}, 글자 {len(text)})")
    return {k: info[k] for k in ("id", "name", "size", "kind", "chars")}


def get(fid):
    if fid in _index:
        return _index[fid]
    m = re.fullmatch(r"([0-9]{8})/([0-9]{9})", fid or "")
    if not m:
        return None
    d = os.path.join(ROOT, m.group(1))
    for n in os.listdir(d) if os.path.isdir(d) else []:
        if n.startswith(m.group(2) + "_") and not n.endswith(".txt") and "_변환." not in n:
            p = os.path.join(d, n)
            info = {"id": fid, "name": n.split("_", 1)[1], "path": p, "size": os.path.getsize(p),
                    "chars": os.path.getsize(p + ".txt") if os.path.exists(p + ".txt") else 0}
            _index[fid] = info
            return info
    return None


# ───────── 글 뽑기 ─────────
def extract(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMG_EXT:
        return "", "그림"
    if ext == ".pdf":
        import fitz
        doc = fitz.open(path)
        parts = [f"[{i + 1}쪽]\n{p.get_text()}" for i, p in enumerate(doc)]
        text = "\n".join(parts)
        kind = f"PDF {len(doc)}쪽"
        if len(re.sub(r"\s|\[\d+쪽\]", "", text)) < 50 * max(1, len(doc)) * 0.3:
            kind += " (스캔본 — 그림으로 봄)"
            return "", kind
        return text, kind
    if ext == ".docx":
        import docx
        d = docx.Document(path)
        out = [p.text for p in d.paragraphs]
        for t in d.tables:
            for r in t.rows:
                out.append(" | ".join(c.text.strip() for c in r.cells))
        return "\n".join(out), "워드"
    if ext in (".xlsx", ".xlsm"):
        import openpyxl
        wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
        out = []
        for ws in wb.worksheets:
            out.append(f"[시트: {ws.title}]")
            n = 0
            for row in ws.iter_rows(values_only=True):
                if any(v is not None for v in row):
                    out.append(" | ".join("" if v is None else str(v) for v in row))
                    n += 1
                    if n > 3000:
                        out.append("…(이하 생략)")
                        break
        return "\n".join(out), f"엑셀 {len(wb.worksheets)}시트"
    if ext == ".pptx":
        from pptx import Presentation
        pr = Presentation(path)
        out = []
        for i, s in enumerate(pr.slides, 1):
            out.append(f"[슬라이드 {i}]")
            for sh in s.shapes:
                if sh.has_text_frame:
                    out.append(sh.text_frame.text)
                if getattr(sh, "has_table", False) and sh.has_table:
                    for r in sh.table.rows:
                        out.append(" | ".join(c.text for c in r.cells))
        return "\n".join(out), f"PPT {len(pr.slides)}장"
    if ext == ".hwp":
        try:   # 한글 프로그램이 있으면 hwpx 로 바꿔 전체 글을 읽는다
            conv = os.path.splitext(path)[0] + "_변환.hwpx"
            if not os.path.exists(conv):
                _hwp_convert(path, conv, "HWPX")
            text, _ = extract(conv)
            if text.strip():
                return text, "한글(hwp)"
        except Exception:
            pass
    if ext == ".hwpx":
        z = zipfile.ZipFile(path)
        out = []
        for n in sorted(x for x in z.namelist() if re.match(r"Contents/section\d+\.xml", x)):
            xml = z.read(n).decode("utf-8", "ignore")
            for para in re.findall(r"<hp:p[ >].*?</hp:p>", xml, re.S):
                t = "".join(re.findall(r"<hp:t[^>]*>(.*?)</hp:t>", para, re.S))
                t = re.sub(r"<[^>]+>", "", t)
                if t.strip():
                    out.append(t)
        return _unescape("\n".join(out)), "한글(hwpx)"
    if ext == ".hwp":
        import olefile
        o = olefile.OleFileIO(path)
        text = o.openstream("PrvText").read().decode("utf-16-le", "ignore") if o.exists("PrvText") else ""
        return text, "한글(hwp, 미리보기 글만)"
    if ext in (".xls", ".doc", ".ppt"):
        try:   # 오피스 프로그램으로 새 형식 사본을 만들어 읽는다
            text, kind = extract(_office_upgrade(path))
            return text, kind + f" ({ext[1:]})"
        except Exception:
            return "", "옛 오피스 파일 (글을 못 뽑음 — xlsx/docx/pptx 로 저장해서 주세요)"
    if ext in TEXT_EXT or _looks_text(path):
        with open(path, "rb") as f:
            raw = f.read()
        for enc in ("utf-8-sig", "cp949", "utf-16"):
            try:
                return raw.decode(enc), "텍스트"
            except Exception:
                continue
    return "", "읽을 수 없는 형식"


def _unescape(s):
    import html
    return html.unescape(s)


def _looks_text(path):
    b = open(path, "rb").read(2000)
    return b and b.count(b"\x00") == 0


# ───────── 묻고 답하기 ─────────
FILE_SYS = """너는 %%WHO%%의 비서 '모아'다.
사용자가 준 파일을 읽고 부탁에 답한다. 해요체로, 위젯 대화창에 맞게 짧고 읽기 쉽게(소제목·글머리표) 쓴다.
- 파일에 있는 내용만 근거로 하고, 숫자·이름은 파일 그대로 옮긴다. 파일에서 찾을 수 없으면 없다고 말한다.
- 부탁이 없으면: 무슨 파일인지 한 줄 + 핵심 3~6가지 + 내가 챙길 점(기한·금액·요청사항)을 정리한다.
- 메일 답장·보고서 문장을 부탁하면 그대로 붙여 쓸 수 있게 ```text 블록으로 준다."""


def ask(message, file_ids, history=None):
    infos = [i for i in (get(f) for f in file_ids or []) if i]
    if not infos:
        return {"reply": "파일을 찾지 못했어요. 다시 끌어다 놓아 주세요."}
    if wants_fill(message, infos):   # 양식(워드·한글·엑셀·PPT)을 실제로 채워서 새 파일로
        return fill_form(message, infos, history)
    blocks, view = [], []
    budget = 150000
    for i in infos:
        tp = i["path"] + ".txt"
        text = open(tp, encoding="utf-8").read() if os.path.exists(tp) else ""
        if text:
            if len(text) > budget:
                text = text[:budget] + "\n…(파일이 길어 뒷부분 생략)"
            budget = max(5000, budget - len(text))
            blocks.append(f"=== 파일: {i['name']} ===\n{text}")
        else:
            view.append(i)
            blocks.append(f"=== 파일: {i['name']} === (글이 없는 파일 — 아래 경로의 파일을 읽기 도구로 직접 열어 보세요)\n경로: {i['path']}")
    hist = "\n".join(f"{'나' if h.get('role') == 'user' else '모아'}: {str(h.get('text', ''))[:300]}" for h in (history or [])[-6:])
    prompt = (f"오늘: {ai.today_str()}\n" + (f"[앞선 대화]\n{hist}\n\n" if hist else "")
              + "\n\n".join(blocks) + f"\n\n[부탁]\n{message or '이 파일 내용 정리해 줘'}")
    if view:
        text = _call_with_read(FILE_SYS, prompt, [os.path.dirname(v["path"]) for v in view])
    else:
        text = ai.call(FILE_SYS, prompt, timeout=300)
    return {"reply": text}


def _call_with_read(system, prompt, dirs, timeout=300):
    """그림·스캔 PDF: Claude 가 파일을 직접 읽게 한다 (읽기 도구만, 넘겨준 폴더 안만).

    읽기 도구를 통째로 허용(--allowedTools Read)하면 PC 의 어느 파일이든 읽을 수 있어서, 파일 속에 숨긴 지시문이
    다른 파일을 읽어 답에 넣게 만들 수 있다. 그래서 허용 규칙을 주지 않고 '묻지 않고 거절'(dontAsk) 모드로 돌린다:
    작업 폴더(cwd)와 --add-dir 로 넘긴 폴더 안의 읽기만 되고 그 밖은 Claude Code 가 거절한다."""
    cfg = config.load()
    if not cfg["ai_enabled"]:
        raise ai.AIError("설정에서 AI 비서가 꺼져 있습니다.")
    exe = config.claude_exe(cfg)
    from . import memory
    system = config.fill(system, cfg) + memory.text()
    cmd = [exe, "-p", "--model", cfg["ai_model"]]
    if cfg.get("ai_effort"):
        cmd += ["--effort", cfg["ai_effort"]]
    cmd += ["--tools", "Read", "--permission-mode", "dontAsk", "--strict-mcp-config", "--setting-sources", "",
            "--no-session-persistence", "--output-format", "json", "--system-prompt", system]
    for d in sorted(set(dirs)):
        cmd += ["--add-dir", d]
    try:
        p = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", timeout=timeout,
                           cwd=sorted(set(dirs))[0], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:      # 그대로 두면 오류 글에 명령줄(지시문·기억)이 통째로 실린다
        raise ai.AIError("AI 응답이 너무 늦습니다.")
    try:
        data = json.loads((p.stdout or "").strip())
    except Exception:
        ai.check_limit(cfg["ai_model"], p.stderr or p.stdout or "")
        raise ai.AIError("AI 호출 실패: " + (p.stderr or p.stdout or "")[:300])
    if data.get("is_error") or str(data.get("api_error_status")) == "429":
        ai.check_limit(cfg["ai_model"], data.get("result") or data.get("errors"), data.get("api_error_status"))
        raise ai.AIError("AI 오류: " + str(data.get("result"))[:300])
    return data.get("result", "")


ABOUT = re.compile(r"파일|문서|계약서|양식|서류|첨부|채워|채우|작성|기입|적어|넣어|맞춰|고쳐|수정|이거|그거|저거|여기|거기|어떤|어디|왜|안\s*(돼|됐|되|채)|\?\?|위에|방금|다시|보여|열어|저장")


def about_files(message):
    """앞서 준 파일에 대해 이어 묻는 말 같으면 True (짧은 되물음 포함)."""
    m = (message or "").strip()
    return bool(ABOUT.search(m)) or len(m) <= 12


# ───────── 채운 파일 저장: 비서\output\날짜(내용)\ ─────────
OUT_ROOT = os.path.join(os.path.dirname(config.DATA_DIR), "output")


def _out_path(form_name, label, ext=None):
    """output\2026-12-17(비밀유지계약서 우리회사칸)\원래이름_작성.확장자 — 같은 이름이 있으면 _작성2…"""
    base, ext0 = os.path.splitext(form_name)
    ext = ext or ext0
    label = re.sub(r'[\\/:*?"<>|\x00-\x1f]', " ", str(label or base)).strip(" .")[:40] or base[:40]
    d = os.path.join(OUT_ROOT, f"{datetime.now():%Y-%m-%d}({label})")
    os.makedirs(d, exist_ok=True)
    out = os.path.join(d, f"{base}_작성{ext}")
    n = 2
    while os.path.exists(out):
        out = os.path.join(d, f"{base}_작성{n}{ext}")
        n += 1
    return out


def _done(out, plan, note=""):
    config.log(f"양식 채움: {out}")
    chk = plan.get("check") or []
    folder = os.path.basename(os.path.dirname(out))
    reply = (f"✅ **{os.path.basename(out)}** 로 채워서 저장했어요.\n📁 `output\\{folder}`\n\n" + (plan.get("summary") or "")
             + ("\n\n💡 확인할 점\n" + "\n".join(f"- {c}" for c in chk) if chk else "") + note)
    return {"reply": reply, "actions": [{"label": "📄 채운 파일 열기", "do": "open_upload", "params": {"path": out}},
                                        {"label": "📁 폴더 열기", "do": "open_upload", "params": {"path": out, "folder": True}}]}


FOLDER_RULE = '\n "folder":"결과 폴더 이름에 붙일 짧은 내용 10~20자 (예: 비밀유지계약서 %%COMPANY%%칸)",'


# ───────── 워드 양식 채우기 ─────────
FILL_WORDS = re.compile(r"채워|채우|작성|기입|적어|넣어|맞춰|빈\s*칸|양식|고쳐|수정")

FILL_SYS = """너는 %%WHO_SHORT%%의 비서 '모아'다. 워드 양식(계약서 등)의 칸을 채운다.
입력: 워드 문서의 문단(p번호)과 표 칸(t표-행-열) 목록, 참고 파일 글, 사용자 부탁.
할 일: 부탁대로 채워야 할 칸·문단만 골라 새 글을 정한다.
- 이미 채워진 상대편 칸(예: 상대 회사 칸)과 같은 형식·순서로 쓴다. 예: 상대 칸이 회사명/주소/사업자등록번호/대표자 순이면 똑같이.
- 숫자·주소·이름은 참고 파일에 있는 그대로 옮긴다. 근거가 없으면 지어내지 말고 그 칸은 비워 둔다.
- 부탁하지 않은 다른 문장은 바꾸지 않는다. 부탁에 '고쳐/수정'이 있을 때만 해당 문단을 고친다(문단 전체 글을 새로 준다).
- '(인)' 같은 표시는 남긴다(예: "박은수" 칸 옆에 (인) 칸이 따로 있으면 그 칸은 그대로).
- style_from: 빈 칸을 채울 때 글꼴을 따라 할 이미 채워진 칸 id(보통 상대편의 같은 줄 칸).
JSON만 답한다:
{"edits":[{"id":"t0-3-4","text":"%%COMPANY_FULL%%","style_from":"t0-3-0"}],
 "summary":"무엇을 어디에 채웠는지 해요체 2~4줄",
 "folder":"결과 폴더 이름에 붙일 짧은 내용 10~20자 (예: 비밀유지계약서 %%COMPANY%%칸)",
 "check":["사람이 확인할 점(없으면 빈 목록)"]}"""


def _docx_slots(d):
    """문단과 표 칸(합쳐진 칸은 하나로)에 id를 붙인다."""
    slots, seen = {}, set()
    for i, p in enumerate(d.paragraphs):
        slots[f"p{i}"] = p
    for ti, t in enumerate(d.tables):
        for ri, r in enumerate(t.rows):
            for ci, c in enumerate(r.cells):
                if id(c._tc) in seen:
                    continue
                seen.add(id(c._tc))
                slots[f"t{ti}-{ri}-{ci}"] = c
    return slots


def _set_text(target, text, style_src=None):
    """칸/문단 글을 바꾸되 원래(없으면 style_src의) 글꼴은 살린다."""
    import copy
    paras = target.paragraphs if hasattr(target, "paragraphs") else [target]
    p0 = paras[0]
    for extra in paras[1:]:          # 칸 안의 둘째 문단부터는 지운다
        extra._element.getparent().remove(extra._element)
    runs = p0.runs
    if runs:
        runs[0].text = text
        for r in runs[1:]:
            r._element.getparent().remove(r._element)
        return
    run = p0.add_run(text)
    src_p = None
    if style_src is not None:
        sp = style_src.paragraphs if hasattr(style_src, "paragraphs") else [style_src]
        src_p = next((x for x in sp if x.runs), None)
    if src_p is not None:
        rpr = src_p.runs[0]._element.rPr
        if rpr is not None:
            run._element.insert(0, copy.deepcopy(rpr))
        if src_p._element.pPr is not None and p0._element.pPr is None:
            p0._element.insert(0, copy.deepcopy(src_p._element.pPr))


FORM_EXT = (".docx", ".hwpx", ".hwp", ".xlsx", ".xlsm", ".pptx", ".doc", ".xls", ".ppt")


def wants_fill(message, infos):
    return bool(FILL_WORDS.search(message or "")) and any(i["path"].lower().endswith(FORM_EXT) for i in infos)


def fill_docx(message, infos, history=None):
    import docx
    form = next(i for i in infos if i["path"].lower().endswith(".docx"))
    d = docx.Document(form["path"])
    slots = _docx_slots(d)
    lines = []
    for k, v in slots.items():
        t = (v.text or "").strip().replace("\n", " / ")
        if k.startswith("p") and not t:
            continue
        lines.append(f"{k}: {t[:200] if t else '(빈 칸)'}")
    refs = []
    for i in infos:
        if i is form:
            continue
        tp = i["path"] + ".txt"
        txt = open(tp, encoding="utf-8").read()[:30000] if os.path.exists(tp) else ""
        refs.append(f"=== 참고 파일: {i['name']} ===\n" + (txt or f"(글이 없는 파일 — 아래 경로의 파일을 읽기 도구로 직접 열어 보세요)\n경로: {i['path']}"))
    hist = "\n".join(f"{'나' if h.get('role') == 'user' else '모아'}: {str(h.get('text', ''))[:600]}" for h in (history or [])[-6:])
    prompt = (f"오늘: {ai.today_str()}\n" + (f"[앞선 대화]\n{hist}\n\n" if hist else "")
              + f"=== 양식: {form['name']} ===\n" + "\n".join(lines) + "\n\n" + "\n\n".join(refs)
              + f"\n\n[부탁]\n{message}")
    view = [i for i in infos if i is not form and not os.path.exists(i["path"] + ".txt")]
    raw = (_call_with_read(FILL_SYS, prompt, [os.path.dirname(v["path"]) for v in view]) if view
           else ai.call(FILL_SYS, prompt, timeout=300))
    plan = ai.parse_json(raw)
    done = []
    for e in plan.get("edits") or []:
        tgt = slots.get(str(e.get("id")))
        if tgt is None or e.get("text") is None:
            continue
        _set_text(tgt, str(e["text"]), slots.get(str(e.get("style_from") or "")))
        done.append(f"{e['id']}: {e['text']}")
    if not done:
        return {"reply": (plan.get("summary") or "채울 칸을 찾지 못했어요.") + "\n\n(파일은 바꾸지 않았어요)"}
    out = _out_path(form["name"], plan.get("folder"), ".docx")
    d.save(out)
    return _done(out, plan, form.get("note", ""))


# ───────── 한글 양식 채우기 (hwpx 직접, hwp 는 한글 프로그램으로 hwpx 로 바꿔서) ─────────
HP = "{http://www.hancom.co.kr/hwpml/2011/paragraph}"
import threading as _th
_HWP_LOCK = _th.Lock()


def _hwp_convert(src, dst, fmt):
    """한글 프로그램(설치돼 있을 때)으로 형식 바꾸기. fmt: 'HWPX' | 'HWP' | 'PDF'."""
    import pythoncom
    import win32com.client
    with _HWP_LOCK:
        pythoncom.CoInitialize()
        h = win32com.client.DispatchEx("HWPFrame.HwpObject")
        try:
            try:
                h.RegisterModule("FilePathCheckDLL", "FilePathCheckerModule")
            except Exception:
                pass
            try:
                h.XHwpWindows.Item(0).Visible = False
            except Exception:
                pass
            if not h.Open(os.path.abspath(src), "", "forceopen:true"):
                raise RuntimeError("한글에서 파일을 열지 못했어요")
            if not h.SaveAs(os.path.abspath(dst), fmt, ""):
                raise RuntimeError("한글에서 저장하지 못했어요")
        finally:
            try:
                h.Clear(1)
                h.Quit()
            except Exception:
                pass
    return dst


def _hwpx_sections(z):
    return sorted((n for n in z.namelist() if re.match(r"Contents/section\d+\.xml$", n)),
                  key=lambda n: int(re.search(r"(\d+)", n.rsplit("/", 1)[1]).group(1)))


def _ns_register(xml_bytes):
    from xml.etree import ElementTree as ET
    head = xml_bytes[:6000].decode("utf-8", "ignore")
    for m in re.finditer(r'xmlns:([A-Za-z0-9_]+)="([^"]+)"', head):
        ET.register_namespace(m.group(1), m.group(2))


def _hp_text(el):
    return "".join((t.text or "") for t in el.iter(HP + "t"))


def _hp_para_text(p):
    out = []
    for run in p.findall(HP + "run"):
        if run.find(HP + "tbl") is not None:
            continue
        out += [(t.text or "") for t in run.iter(HP + "t")]
    return "".join(out)


def _hwpx_slots(roots):
    """{id: ("cell"|"para", 요소, 섹션번호)}. 칸 id = s섹션-t표-행-열, 문단 id = s섹션-p번호."""
    slots = {}
    for si, root in enumerate(roots):
        parent = {c: p for p in root.iter() for c in p}
        tbls = list(root.iter(HP + "tbl"))
        tix = {id(t): i for i, t in enumerate(tbls)}
        pi = 0
        for el in root.iter():
            if el.tag == HP + "tc":
                a = el.find(HP + "cellAddr")
                node, t = el, None
                while node is not None and t is None:
                    node = parent.get(node)
                    if node is not None and node.tag == HP + "tbl":
                        t = node
                if a is not None and t is not None:
                    slots[f"s{si}-t{tix[id(t)]}-{a.get('rowAddr')}-{a.get('colAddr')}"] = ("cell", el, si)
            elif el.tag == HP + "p":
                node, in_tc = parent.get(el), False
                while node is not None:
                    if node.tag == HP + "tc":
                        in_tc = True
                        break
                    node = parent.get(node)
                if not in_tc:
                    slots[f"s{si}-p{pi}"] = ("para", el, si)
                    pi += 1
    return slots


def _hwpx_layout(slots):
    """AI 에게 보여 줄 양식 모습: 문단은 한 줄씩, 표는 행마다 칸(열 번호·합친 칸 표시)을 나란히."""
    out, tables = [], {}
    for k, (kind, el, _) in slots.items():
        if kind == "para":
            t = _hp_para_text(el).strip()
            if t:
                out.append(f"{k}: {t[:200]}")
            continue
        tk, r, c = k.rsplit("-", 2)
        if tk not in tables:
            tables[tk] = {}
            out.append(f"@@{tk}")
        sp = el.find(HP + "cellSpan")
        cs, rs = (int(sp.get("colSpan", 1)), int(sp.get("rowSpan", 1))) if sp is not None else (1, 1)
        span = ("" if cs == 1 else f" 가로{cs}칸") + ("" if rs == 1 else f" 세로{rs}줄")
        t = _hp_text(el).strip().replace("\n", " / ")
        tables[tk].setdefault(int(r), []).append(f"[{k} 열{c}{span}] {t[:120] if t else '(빈 칸)'}")
    res = []
    for line in out:
        if line.startswith("@@"):
            tk = line[2:]
            rows = tables[tk]
            res.append(f"<표 {tk}> (칸 id = {tk}-행-열. 같은 열 번호는 위아래로 같은 세로줄이에요. 머리글 행의 열 번호로 무슨 칸인지 판단하세요)")
            for r in sorted(rows):
                res.append(f"  행{r}: " + "  ".join(rows[r]))
        else:
            res.append(line)
    return res


def _hp_drop_lineseg(p):
    for ls in list(p.findall(HP + "linesegarray")):
        p.remove(ls)


def _hp_set_para(p, text, char_ref=None):
    """문단 글 바꾸기 (첫 글 run 의 서식 유지, 표가 든 run 은 그대로)."""
    from xml.etree import ElementTree as ET
    _hp_drop_lineseg(p)
    runs = [r for r in p.findall(HP + "run") if r.find(HP + "tbl") is None]
    if not runs:
        r = ET.Element(HP + "run", {"charPrIDRef": char_ref or "0"})
        idx = next((i for i, c in enumerate(list(p)) if c.tag == HP + "linesegarray"), len(list(p)))
        p.insert(idx, r)
        runs = [r]
    target = next((r for r in runs if r.find(HP + "t") is not None), runs[0])
    if char_ref and target.find(HP + "t") is None:
        target.set("charPrIDRef", char_ref)
    ts = target.findall(HP + "t")
    if ts:
        ts[0].text = text
        for x in ts[0].findall("*"):   # 글 사이 탭 같은 표시 지움
            ts[0].remove(x)
        for x in ts[1:]:
            target.remove(x)
    else:
        ET.SubElement(target, HP + "t").text = text
    for r in runs:
        if r is not target:
            for t in r.findall(HP + "t"):
                r.remove(t)


def _hp_first_char_ref(el):
    for r in el.iter(HP + "run"):
        if r.find(HP + "t") is not None and _hp_text(r).strip():
            return r.get("charPrIDRef")
    return None


def _hp_set_cell(tc, text, style_src=None):
    """칸 글 바꾸기. 줄바꿈(\\n)은 문단을 나눠 넣는다(모자라면 마지막 문단을 복사)."""
    import copy
    sub = tc.find(HP + "subList")
    if sub is None:
        return
    paras = sub.findall(HP + "p")
    if not paras:
        return
    lines = str(text).split("\n")
    ref = _hp_first_char_ref(style_src) if style_src is not None else None
    for i, ln in enumerate(lines):
        if i < len(paras):
            p = paras[i]
        else:
            p = copy.deepcopy(paras[-1])
            sub.insert(list(sub).index(paras[-1]) + 1, p)
            paras.append(p)
        own = _hp_first_char_ref(p)
        _hp_set_para(p, ln, None if own else ref)
    for p in paras[len(lines):]:   # 남는 문단은 비움
        _hp_set_para(p, "")


def _hp_replace(roots, find, text):
    n = 0
    for root in roots:
        parent = {c: p for p in root.iter() for c in p}
        for t in root.iter(HP + "t"):
            if t.text and find in t.text:
                t.text = t.text.replace(find, text)
                n += 1
                node = parent.get(t)
                while node is not None and node.tag != HP + "p":
                    node = parent.get(node)
                if node is not None:
                    _hp_drop_lineseg(node)
    return n


def _hwpx_save(src_zip, roots, names, out):
    from xml.etree import ElementTree as ET
    new = {n: b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + ET.tostring(r, encoding="utf-8")
           for n, r in zip(names, roots)}
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zo:
        allnames = src_zip.namelist()
        if "mimetype" in allnames:
            zi = zipfile.ZipInfo("mimetype")
            zi.compress_type = zipfile.ZIP_STORED
            zo.writestr(zi, src_zip.read("mimetype"))
        for n in allnames:
            if n != "mimetype":
                zo.writestr(n, new.get(n) or src_zip.read(n))


HWP_FILL_SYS = FILL_SYS.replace(
    "입력: 워드 문서의 문단(p번호)과 표 칸(t표-행-열) 목록",
    "입력: 한글 문서의 문단(s섹션-p번호)과 표 칸(s섹션-t표-행-열) 목록").replace(
    '{"edits":[{"id":"t0-3-4","text":"%%COMPANY_FULL%%","style_from":"t0-3-0"}],',
    '{"edits":[{"id":"s0-t1-2-2","text":"%%NAME%%","style_from":"s0-t1-2-1"}],\n'
    ' "replace":[{"find":"○○주식회사","text":"%%COMPANY_FULL%%"}],') + """
- 한 칸에 여러 줄을 넣으려면 text 안에 \\n 을 쓴다. 칸에 '한글:'·'영문:' 같은 안내 글이 있으면 그 글은 살려서 '한글: 내용' 처럼 쓴다.
- 양식 곳곳의 '○○주식회사' 같은 자리표시 글은 replace(찾을 글→바꿀 글)로 한꺼번에 바꾼다. replace 는 문서 전체에 적용된다."""


def fill_hwp(message, form, infos, history=None):
    from xml.etree import ElementTree as ET
    src = form["path"]
    is_hwp = src.lower().endswith(".hwp")
    work = src
    if is_hwp:
        work = os.path.splitext(src)[0] + "_변환.hwpx"
        if not os.path.exists(work):
            _hwp_convert(src, work, "HWPX")
    z = zipfile.ZipFile(work)
    names = _hwpx_sections(z)
    roots = []
    for n in names:
        b = z.read(n)
        _ns_register(b)
        roots.append(ET.fromstring(b))
    slots = _hwpx_slots(roots)
    lines = _hwpx_layout(slots)
    refs = []
    for i in infos:
        if i is form:
            continue
        tp = i["path"] + ".txt"
        txt = open(tp, encoding="utf-8").read()[:30000] if os.path.exists(tp) else ""
        refs.append(f"=== 참고 파일: {i['name']} ===\n" + (txt or f"(글이 없는 파일 — 아래 경로의 파일을 읽기 도구로 직접 열어 보세요)\n경로: {i['path']}"))
    hist = "\n".join(f"{'나' if h.get('role') == 'user' else '모아'}: {str(h.get('text', ''))[:600]}" for h in (history or [])[-6:])
    prompt = (f"오늘: {ai.today_str()}\n" + (f"[앞선 대화]\n{hist}\n\n" if hist else "")
              + f"=== 양식: {form['name']} ===\n" + "\n".join(lines) + "\n\n" + "\n\n".join(refs)
              + f"\n\n[부탁]\n{message}")
    view = [i for i in infos if i is not form and not os.path.exists(i["path"] + ".txt")]
    raw = (_call_with_read(HWP_FILL_SYS, prompt, [os.path.dirname(v["path"]) for v in view]) if view
           else ai.call(HWP_FILL_SYS, prompt, timeout=300))
    plan = ai.parse_json(raw)
    done = 0
    for e in plan.get("edits") or []:
        s = slots.get(str(e.get("id")))
        if s is None or e.get("text") is None:
            continue
        src_el = (slots.get(str(e.get("style_from") or "")) or (None, None, None))[1]
        if s[0] == "cell":
            _hp_set_cell(s[1], str(e["text"]), src_el)
        else:
            _hp_set_para(s[1], str(e["text"]), _hp_first_char_ref(src_el) if src_el is not None else None)
        done += 1
    for r in plan.get("replace") or []:
        if r.get("find"):
            done += _hp_replace(roots, str(r["find"]), str(r.get("text", "")))
    if not done:
        return {"reply": (plan.get("summary") or "채울 칸을 찾지 못했어요.") + "\n\n(파일은 바꾸지 않았어요)"}
    out = _out_path(form["name"], plan.get("folder"), ".hwp" if is_hwp else ".hwpx")
    if is_hwp:
        out = out[:-4] + ".hwpx"   # 먼저 hwpx 로 저장했다가 hwp 로 바꾼다
    _hwpx_save(z, roots, names, out)
    z.close()
    note = ""
    if is_hwp:   # 원래 hwp 였으면 hwp 로 돌려 저장
        try:
            hwp_out = out[:-1]
            _hwp_convert(out, hwp_out, "HWP")
            os.remove(out)
            out = hwp_out
        except Exception as ex:
            note = f"\n\n(hwp 로 되돌려 저장하지 못해 hwpx 로 드려요: {ex})"
    return _done(out, plan, note)


# ───────── 엑셀 양식 채우기 (읽기는 openpyxl, 쓰기는 엑셀 프로그램 → 그림·차트·서식 그대로) ─────────
XL_FILL_SYS = FILL_SYS.replace(
    "입력: 워드 문서의 문단(p번호)과 표 칸(t표-행-열) 목록",
    "입력: 엑셀 시트의 칸 목록 (id = 시트이름!A1 주소, 합친 칸은 왼쪽 위 주소로 표시)").replace(
    '{"edits":[{"id":"t0-3-4","text":"%%COMPANY_FULL%%","style_from":"t0-3-0"}],',
    '{"edits":[{"id":"견적서!C5","text":"%%COMPANY_FULL%%"},{"id":"견적서!F12","text":"=D12*E12"}],') + """
- 엑셀은 칸 서식이 그대로 남으니 style_from 은 필요 없다.
- 숫자는 숫자만(쉼표·원 없이) 쓴다. 합계 같은 칸에 이미 수식이 있으면 건드리지 않는다. 필요하면 '='로 시작하는 수식을 넣어도 된다.
- 빈 칸 옆(왼쪽·위)의 이름표 글을 보고 그 칸이 무엇을 넣는 칸인지 판단한다."""


def _xl_layout(path):
    import openpyxl
    from openpyxl.utils import get_column_letter
    wb = openpyxl.load_workbook(path)   # 합친 칸 정보가 필요해서 일반 모드
    out = []
    for ws in wb.worksheets:
        if ws.sheet_state != "visible":
            continue
        merged = {}
        for mr in ws.merged_cells.ranges:
            merged[(mr.min_row, mr.min_col)] = f"{get_column_letter(mr.min_col)}{mr.min_row}:{get_column_letter(mr.max_col)}{mr.max_row}"
            for rr in range(mr.min_row, mr.max_row + 1):
                for cc in range(mr.min_col, mr.max_col + 1):
                    if (rr, cc) != (mr.min_row, mr.min_col):
                        merged[(rr, cc)] = None
        maxr = min(ws.max_row, 200)
        maxc = min(ws.max_column, 30)
        out.append(f"<시트 {ws.title}> ({ws.max_row}행 × {ws.max_column}열, 앞 {maxr}행만)")
        for r in range(1, maxr + 1):
            cells = []
            for c in range(1, maxc + 1):
                if merged.get((r, c), "") is None:
                    continue
                v = ws.cell(r, c).value
                addr = f"{get_column_letter(c)}{r}"
                sp = f"({merged[(r, c)]})" if (r, c) in merged else ""
                has_border = any(getattr(ws.cell(r, c).border, x).style for x in ("left", "right", "top", "bottom"))
                if v is None and not sp and not has_border:
                    continue   # 테두리도 없는 빈 칸은 생략
                cells.append(f"[{ws.title}!{addr}{sp}] {str(v)[:80] if v is not None else '(빈 칸)'}")
            if cells:
                out.append(f"  {r}행: " + "  ".join(cells))
    return out


def _office(app_name):
    import pythoncom
    import win32com.client
    pythoncom.CoInitialize()
    a = win32com.client.DispatchEx(app_name)
    # 남이 보낸 파일을 열 수 있다: 매크로는 무조건 끄고(3 = 강제로 끔), 열릴 때 도는 이벤트도 끈다.
    for name, value in (("AutomationSecurity", 3), ("DisplayAlerts", False), ("EnableEvents", False)):
        try:
            setattr(a, name, value)
        except Exception:
            pass        # 프로그램마다 없는 설정이 있다 (EnableEvents 는 엑셀에만)
    return a


def _xl_write(src, out, edits):
    """엑셀 프로그램으로 열어 칸만 바꾸고 다른 이름으로 저장 (원본은 그대로)."""
    with _HWP_LOCK:
        xl = _office("Excel.Application")
        try:
            wb = xl.Workbooks.Open(os.path.abspath(src), UpdateLinks=0, ReadOnly=True)
            issues, written = [], {}
            for sheet, addr, text in edits:
                label = f"{sheet}!{addr}"
                try:
                    ws = wb.Worksheets(sheet)
                    cell = ws.Range(addr).MergeArea.Cells(1, 1)
                    key = (sheet.casefold(), cell.Address)
                    if key in written or cell.HasFormula:
                        issues.append(label + (" 중복 지정" if key in written else " 기존 수식 유지"))
                        continue
                    t = str(text)
                    if t.startswith("="):
                        cell.Formula = t
                        expected = ("Formula", t)
                    else:
                        try:
                            num = float(t.replace(",", "")) if re.fullmatch(r"-?[\d,]+(\.\d+)?", t) else None
                        except Exception:
                            num = None
                        if re.fullmatch(r"0\d+|\d{16,}", t):
                            cell.NumberFormat = "@"
                            num = None
                        cell.Value = num if num is not None else t
                        expected = ("Value2", num if num is not None else t)
                    written[key] = (cell, expected, label)
                except Exception:
                    issues.append(label + " 입력 실패")
            fmt = {".xlsx": 51, ".xlsm": 52, ".xls": 56}.get(os.path.splitext(out)[1].lower(), 51)
            wb.SaveAs(os.path.abspath(out), fmt)
            for cell, (prop, expected), label in written.values():
                try:
                    if getattr(cell, prop) != expected:
                        issues.append(label + " 저장값 불일치")
                except Exception:
                    issues.append(label + " 확인 실패")
            wb.Close(False)
            return issues
        finally:
            xl.Quit()


def fill_xlsx(message, form, infos, history=None):
    lines = _xl_layout(form["work"])
    plan = _ask_fill(XL_FILL_SYS, message, form, infos, history, lines)
    edits = []
    for e in plan.get("edits") or []:
        m = re.fullmatch(r"(.+)!\$?([A-Z]{1,3})\$?(\d+)", str(e.get("id") or ""))
        if m and e.get("text") is not None:
            edits.append((m.group(1).strip("'"), m.group(2) + m.group(3), e["text"]))
    if not edits:
        return {"reply": (plan.get("summary") or "채울 칸을 찾지 못했어요.") + "\n\n(파일은 바꾸지 않았어요)"}
    ext = os.path.splitext(form["work"])[1].lower()
    out = _out_path(form["name"], plan.get("folder"), ".xlsm" if ext == ".xlsm" else ".xlsx")
    issues = _xl_write(form["work"], out, edits)
    invalid = len(plan["edits"]) - len(edits)
    if invalid:
        issues.append(f"입력 위치 또는 값 누락 {invalid}건")
    result = _done(out, plan, form.get("note", ""))
    if issues:
        result["reply"] = ("⚠️ 엑셀 검토 필요 · " + ", ".join(issues) + "\n\n" +
                           result["reply"].replace("✅", "📄", 1))
    return result


# ───────── PPT 양식 채우기 ─────────
PPT_FILL_SYS = FILL_SYS.replace(
    "입력: 워드 문서의 문단(p번호)과 표 칸(t표-행-열) 목록",
    "입력: PPT 슬라이드의 글상자(sl슬라이드-sh도형번호)와 표 칸(sl슬라이드-sh도형번호-행-열) 목록").replace(
    '{"edits":[{"id":"t0-3-4","text":"%%COMPANY_FULL%%","style_from":"t0-3-0"}],',
    '{"edits":[{"id":"sl1-sh3","text":"2026년 연구 성과 보고"},{"id":"sl2-sh5-1-2","text":"%%COMPANY%%"}],') + """
- 글상자 안에 여러 줄을 넣으려면 \\n 을 쓴다. 글꼴은 원래 글상자 것이 그대로 남는다.
- 자리표시 글('제목을 입력하세요', 'XXX' 등)은 알맞은 내용으로 바꾼다."""


def _ppt_slots(pr):
    slots = {}
    for si, sl in enumerate(pr.slides, 1):
        for sh in sl.shapes:
            if sh.has_text_frame:
                slots[f"sl{si}-sh{sh.shape_id}"] = sh.text_frame
            if getattr(sh, "has_table", False) and sh.has_table:
                for ri, row in enumerate(sh.table.rows):
                    for ci, c in enumerate(row.cells):
                        if not c.is_spanned:
                            slots[f"sl{si}-sh{sh.shape_id}-{ri}-{ci}"] = c.text_frame
    return slots


def _ppt_set(tf, text):
    import copy
    lines = str(text).split("\n")
    paras = list(tf.paragraphs)
    for i, ln in enumerate(lines):
        if i < len(paras):
            p = paras[i]
        else:
            el = copy.deepcopy(paras[-1]._p)
            paras[-1]._p.addnext(el)
            p = [x for x in tf.paragraphs if x._p is el][0]
            paras.append(p)
        runs = p.runs
        if runs:
            runs[0].text = ln
            for r in runs[1:]:
                r._r.getparent().remove(r._r)
        else:
            p.add_run().text = ln
    for p in paras[len(lines):]:
        p._p.getparent().remove(p._p)


def fill_pptx(message, form, infos, history=None):
    from pptx import Presentation
    pr = Presentation(form["work"])
    slots = _ppt_slots(pr)
    lines = [f"{k}: {tf.text.strip().replace(chr(10), ' / ')[:200] or '(빈 칸)'}" for k, tf in slots.items()]
    plan = _ask_fill(PPT_FILL_SYS, message, form, infos, history, lines)
    done = 0
    for e in plan.get("edits") or []:
        tf = slots.get(str(e.get("id")))
        if tf is not None and e.get("text") is not None:
            _ppt_set(tf, e["text"])
            done += 1
    if not done:
        return {"reply": (plan.get("summary") or "채울 칸을 찾지 못했어요.") + "\n\n(파일은 바꾸지 않았어요)"}
    out = _out_path(form["name"], plan.get("folder"), ".pptx")
    pr.save(out)
    return _done(out, plan, form.get("note", ""))


# ───────── 공통: AI 에게 채울 곳 묻기, 옛 형식 바꾸기, 형식별로 보내기 ─────────
def _ask_fill(system, message, form, infos, history, lines):
    refs = []
    for i in infos:
        if i is form:
            continue
        tp = i["path"] + ".txt"
        txt = open(tp, encoding="utf-8").read()[:30000] if os.path.exists(tp) else ""
        refs.append(f"=== 참고 파일: {i['name']} ===\n" + (txt or f"(글이 없는 파일 — 아래 경로의 파일을 읽기 도구로 직접 열어 보세요)\n경로: {i['path']}"))
    hist = "\n".join(f"{'나' if h.get('role') == 'user' else '모아'}: {str(h.get('text', ''))[:600]}" for h in (history or [])[-6:])
    prompt = (f"오늘: {ai.today_str()}\n" + (f"[앞선 대화]\n{hist}\n\n" if hist else "")
              + f"=== 양식: {form['name']} ===\n" + "\n".join(lines) + "\n\n" + "\n\n".join(refs)
              + f"\n\n[부탁]\n{message}")
    view = [i for i in infos if i is not form and not os.path.exists(i["path"] + ".txt")]
    raw = (_call_with_read(system, prompt, [os.path.dirname(v["path"]) for v in view]) if view
           else ai.call(system, prompt, timeout=300))
    return ai.parse_json(raw)


OLD_OFFICE = {".doc": ("Word.Application", ".docx", 16), ".xls": ("Excel.Application", ".xlsx", 51),
              ".ppt": ("PowerPoint.Application", ".pptx", 24)}


def _office_upgrade(src):
    """옛 오피스 파일(doc·xls·ppt)을 새 형식으로 바꾼 사본 경로."""
    app_name, ext, fmt = OLD_OFFICE[os.path.splitext(src)[1].lower()]
    dst = os.path.splitext(src)[0] + "_변환" + ext
    if os.path.exists(dst):
        return dst
    with _HWP_LOCK:
        a = _office(app_name)
        try:
            if app_name.startswith("Word"):
                d = a.Documents.Open(os.path.abspath(src), ReadOnly=True)
                d.SaveAs2(os.path.abspath(dst), fmt)
                d.Close(False)
            elif app_name.startswith("Excel"):
                wb = a.Workbooks.Open(os.path.abspath(src), UpdateLinks=0, ReadOnly=True)
                wb.SaveAs(os.path.abspath(dst), fmt)
                wb.Close(False)
            else:
                pr = a.Presentations.Open(os.path.abspath(src), True, False, False)
                pr.SaveAs(os.path.abspath(dst), fmt)
                pr.Close()
        finally:
            a.Quit()
    return dst


def fill_form(message, infos, history=None):
    """양식 파일 종류에 맞게 채우기: 워드·한글·엑셀·PPT (옛 형식은 새 형식으로 바꿔서)."""
    form = dict(next(i for i in infos if i["path"].lower().endswith(FORM_EXT)))
    infos = [form if i["path"] == form["path"] else i for i in infos]
    ext = os.path.splitext(form["path"])[1].lower()
    form["work"], form["note"] = form["path"], ""
    if ext in OLD_OFFICE:
        form["work"] = _office_upgrade(form["path"])
        form["note"] = f"\n\n(옛 형식 {ext} 를 {OLD_OFFICE[ext][1]} 로 바꿔서 채웠어요)"
        form["name"] = os.path.splitext(form["name"])[0] + OLD_OFFICE[ext][1]
        ext = OLD_OFFICE[ext][1]
    if ext in (".hwp", ".hwpx"):
        return fill_hwp(message, form, infos, history)
    if ext in (".xlsx", ".xlsm"):
        return fill_xlsx(message, form, infos, history)
    if ext == ".pptx":
        return fill_pptx(message, form, infos, history)
    form["path"] = form["work"]
    return fill_docx(message, [form if i is form else i for i in infos], history)
