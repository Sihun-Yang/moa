"""아웃룩 서명(명함) 넣기.

아웃룩에 만들어 둔 서명(%APPDATA%\\Microsoft\\Signatures\\*.htm)을 그대로 가져와
모아가 여는 답장·새 메일·회의록 메일 창 맨 아래에 붙인다.
설정 mail_signature: "auto"(한글 메일=국문, 영어 메일=영문) | "none" | 서명 이름
"""
import hashlib
import html as _html
import os
import re
import urllib.parse

from . import config

DIR = os.path.join(os.environ.get("APPDATA", ""), "Microsoft", "Signatures")
# 서명 그림을 받아 둔 곳: 인터넷 주소 그림은 아웃룩 쓰는 창에서 안 보여서(흰 칸) 메일 안에 직접 넣는다
IMG_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "signature_img")


def _img_key(url):
    return hashlib.sha1(urllib.parse.unquote(url).encode()).hexdigest()[:10]


def _local_img(url):
    """받아 둔 그림이 있으면 그 경로."""
    p = os.path.join(IMG_DIR, _img_key(url) + ".jpg")
    return p if os.path.exists(p) else None


def _localize(body):
    """인터넷 그림 → cid:sig_xxx (메일에 붙일 그림). 가로 크기에 맞춰 세로를 원본 비율로."""
    def fix(m):
        tag = m.group(0)
        src = re.search(r'src="([^"]+)"', tag)
        if not src or not re.match(r"https?://", src.group(1)):
            return tag
        path = _local_img(src.group(1))
        if not path:
            return tag
        tag = tag.replace(src.group(0), f'src="cid:sig_{_img_key(src.group(1))}"')
        try:
            from PIL import Image
            w0, h0 = Image.open(path).size
            w = re.search(r"\bwidth=\"?(\d+)", tag)
            w = int(w.group(1)) if w else min(w0, 640)
            h = round(w * h0 / w0)
            tag = re.sub(r'\s(width|height)="?[\d.]+"?', "", tag)
            tag = re.sub(r'\sstyle="[^"]*"', "", tag)
            tag = tag.replace("<img", f'<img width={w} height={h} style="width:{w/96:.3f}in;height:{h/96:.3f}in"', 1)
        except Exception:
            pass
        return tag
    return re.sub(r"<img\b[^>]*>", fix, body, flags=re.I)


def embed(item):
    """메일 본문에 있는 cid:sig_xxx 그림을 메일에 숨은 첨부로 넣는다. HTMLBody를 넣은 뒤 부른다."""
    try:
        keys = sorted(set(re.findall(r"cid:sig_([0-9a-f]{10})", item.HTMLBody or "")))
    except Exception:
        return
    for k in keys:
        p = os.path.join(IMG_DIR, k + ".jpg")
        if not os.path.exists(p):
            continue
        a = item.Attachments.Add(p, 1, 0)
        pa = a.PropertyAccessor
        pa.SetProperty("http://schemas.microsoft.com/mapi/proptag/0x3712001F", f"sig_{k}")   # 그림 이름(cid)
        try:
            pa.SetProperty("http://schemas.microsoft.com/mapi/proptag/0x7FFE000B", True)       # 첨부 목록에 안 보이게
        except Exception:
            pass


def names():
    try:
        return sorted(f[:-4] for f in os.listdir(DIR) if f.lower().endswith(".htm"))
    except Exception:
        return []


def _read(name):
    p = os.path.join(DIR, name + ".htm")
    raw = open(p, "rb").read()
    m = re.search(rb'charset=["\']?([\w-]+)', raw[:3000])
    enc = (m.group(1).decode() if m else "utf-8").lower()
    enc = {"ks_c_5601-1987": "cp949", "euc-kr": "cp949", "unicode": "utf-16"}.get(enc, enc)
    try:
        return raw.decode(enc)
    except Exception:
        return raw.decode("utf-8", "ignore")


def pick(text=""):
    """설정과 메일 내용(한글/영어)으로 쓸 서명 이름을 고른다. 없으면 None."""
    want = config.load().get("mail_signature", "auto")
    all_ = names()
    if want == "none" or not all_:
        return None
    if want != "auto":
        return want if want in all_ else None
    hangul = len(re.findall(r"[가-힣]", text or ""))
    latin = len(re.findall(r"[A-Za-z]", text or ""))
    english = text and latin > 40 and hangul < latin * 0.1
    ko = [n for n in all_ if re.search(r"국문|한글|korean", n, re.I)]
    en = [n for n in all_ if re.search(r"영문|english", n, re.I)]
    if english and en:
        return en[0]
    return (ko or [n for n in all_ if n not in en] or all_)[0]


def html_of(name):
    """서명의 <body> 안쪽 HTML (그림은 파일 경로로 바꿈)."""
    h = _read(name)
    m = re.search(r"<body[^>]*>(.*)</body>", h, re.S | re.I)
    body = m.group(1) if m else h
    # 그림 경로를 절대 경로로
    body = re.sub(r'src="([^"]+)"', lambda mm: f'src="{os.path.join(DIR, mm.group(1)) if not re.match(r"[a-z]+:", mm.group(1)) else mm.group(1)}"', body)
    return _localize(body)


def text_of(name):
    p = os.path.join(DIR, name + ".txt")
    try:
        raw = open(p, "rb").read()
        return raw.decode("utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else raw.decode("cp949", "ignore")
    except Exception:
        return re.sub(r"<[^>]+>", "", html_of(name))


def body_html(draft="", sig_for=None):
    """초안 글(일반 글) + 서명 → 메일 본문에 넣을 HTML 조각."""
    part = ""
    if draft:
        part += ("<div style='font-family:맑은 고딕,sans-serif;font-size:10pt'>"
                 + _html.escape(draft).replace("\n", "<br>") + "</div>")
    name = pick(sig_for if sig_for is not None else draft)
    if name:
        part += "<br>" + html_of(name)
    return part


def has_signature(htmlbody):
    """이미 서명이 들어 있으면 (아웃룩이 자동으로 넣은 경우) 또 넣지 않으려고."""
    return bool(re.search(r'id="?Signature|name="?_MailAutoSig', htmlbody or "", re.I))
