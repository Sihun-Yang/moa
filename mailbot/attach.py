"""메일 첨부파일: 목록 · 바로 열기 · 다운로드 폴더에 저장 · 전부 저장.

Outlook 에서 직접 꺼내므로 서버 메일이든 PC 보관(PST) 메일이든 된다.
"""
import os
import re
import subprocess

from . import config, index, outlook, safe_open

CACHE = os.path.join(config.DATA_DIR, "attach_cache")      # 바로 열기용 임시 사본
DOWNLOADS = os.path.join(os.environ.get("USERPROFILE", ""), "Downloads")
BAD = re.compile(r'[\\/:*?"<>|\r\n\t]')


def _item(mail_id):
    m = index.get_mail(int(mail_id))
    if not m:
        raise ValueError("메일을 찾지 못했어요.")
    _, ns = outlook.connect()
    return m, ns.GetItemFromID(m["entry_id"], m["store_id"])


def _atts(item):
    """[(번호, Attachment, 파일 이름)] — 본문 속 서명 그림(image001.png 등)은 뺀다."""
    out = []
    for i in range(1, item.Attachments.Count + 1):
        a = item.Attachments.Item(i)
        try:
            n = a.FileName or a.DisplayName or ""
        except Exception:
            n = ""
        if not n or outlook.INLINE_IMG.match(n):
            continue
        out.append((i, a, n))
    return out


def _safe(name):
    name = BAD.sub("_", name).strip(" .") or "첨부파일"
    return name[:150]


def _unique(folder, name):
    base, ext = os.path.splitext(name)
    p, k = os.path.join(folder, name), 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{base} ({k}){ext}")
        k += 1
    return p


def listing(mail_id):
    _, item = _item(mail_id)
    res = []
    for i, a, n in _atts(item):
        try:
            size = int(a.Size or 0)
        except Exception:
            size = 0
        res.append({"idx": i, "name": n, "size": size})
    return {"files": res}


def _pick(item, idx):
    for i, a, n in _atts(item):
        if i == int(idx):
            return a, n
    raise ValueError("첨부파일을 찾지 못했어요.")


def open_file(mail_id, idx):
    """임시 폴더에 저장해서 연결된 프로그램으로 연다. 눌러서 실행되는 종류(.exe·.js·.lnk 등)는 열지 않고 폴더만 보여 준다."""
    _, item = _item(mail_id)
    a, n = _pick(item, idx)
    folder = os.path.join(CACHE, str(int(mail_id)))
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, _safe(n))
    a.SaveAsFile(path)
    if not safe_open.open_file(path):
        return {"ok": True, "path": path, "blocked": True, "msg": safe_open.BLOCKED_MSG}
    return {"ok": True, "path": path}


def save_file(mail_id, idx, folder=None):
    """다운로드 폴더에 저장하고 탐색기에서 그 파일을 보여 준다."""
    _, item = _item(mail_id)
    a, n = _pick(item, idx)
    folder = folder or DOWNLOADS
    os.makedirs(folder, exist_ok=True)
    path = _unique(folder, _safe(n))
    a.SaveAsFile(path)
    subprocess.Popen(["explorer", "/select,", path])
    return {"ok": True, "path": path}


def save_all(mail_id):
    """다운로드\\모아_첨부\\날짜_제목 폴더에 전부 저장하고 폴더를 연다."""
    m, item = _item(mail_id)
    atts = _atts(item)
    if not atts:
        return {"ok": False, "msg": "첨부파일이 없어요."}
    subj = re.sub(r"^\s*((re|fw|fwd|회신|전달)\s*:\s*)+", "", m.get("subject") or "", flags=re.I)
    day = (m.get("received") or "")[:10]
    folder = os.path.join(DOWNLOADS, "모아_첨부", _safe(f"{day}_{subj}")[:80])
    os.makedirs(folder, exist_ok=True)
    paths = []
    for i, a, n in atts:
        p = _unique(folder, _safe(n))
        a.SaveAsFile(p)
        paths.append(p)
    os.startfile(folder)
    return {"ok": True, "folder": folder, "count": len(paths)}
