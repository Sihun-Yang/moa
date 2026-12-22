"""출장 비서 · 판독과 검수 (Claude 담당 부분).

출장 보관함(Codex 담당)이 넣어 준 원본 파일을 읽어 '근거가 붙은 값'으로 바꾸고,
정산 전에 중복·취소·누락 후보와 확정 합계를 계산한다. 저장·화면·문서 출력은 하지 않는다.

원칙
- 금액·날짜·승인번호는 AI가 '보이는 글자 그대로 옮긴 원문' 안에 실제로 있을 때만 믿는다. 없으면 '확인 필요'.
- 합계는 사용자가 확정한 줄만 프로그램이 더한다. AI는 더하지 않는다.
- 카드번호는 끝 4자리만 남긴다. 사진 위치는 이 PC 안에서만 쓴다(외부 주소 조회 없음).
- 촬영 정보가 없는 사진의 시각을 파일 시각으로 추정하지 않는다(복사한 시각일 수 있음).
"""
import datetime
import hashlib
import math
import os
import re
from concurrent.futures import ThreadPoolExecutor

from . import ai, files

READ_WORKERS = 4
READ_TIMEOUT = 240
LODGING = re.compile(r"호텔|모텔|숙박|리조트|여관|게스트하우스|레지던스|스테이|hotel|inn|resort|motel|stay", re.I)

# ───────── 사진: 촬영 시각·위치 ─────────

def _ratio(v):
    try:
        return float(v.numerator) / float(v.denominator)
    except AttributeError:
        try:
            return float(v[0]) / float(v[1]) if isinstance(v, tuple) else float(v)
        except Exception:
            return None
    except ZeroDivisionError:
        return None


def _deg(dms, ref):
    try:
        d, m, s = (_ratio(x) for x in dms)
    except Exception:
        return None
    if None in (d, m, s):
        return None
    v = d + m / 60 + s / 3600
    return -v if str(ref).upper() in ("S", "W") else v


def photo_info(path):
    """{'taken': 'YYYY-MM-DD HH:MM:SS'|None, 'lat':..., 'lon':..., 'source': 'exif'|'없음'}"""
    from PIL import Image
    out = {"taken": None, "lat": None, "lon": None, "source": "없음"}
    try:
        with Image.open(path) as im:
            ex = im.getexif()
    except Exception:
        return out
    if not ex:
        return out
    sub = ex.get_ifd(0x8769) or {}
    raw = sub.get(36867) or sub.get(36868) or ex.get(306)   # 원본 촬영 → 디지털화 → 수정 시각
    if raw:
        try:
            out["taken"] = datetime.datetime.strptime(str(raw).strip("\x00 ")[:19], "%Y:%m:%d %H:%M:%S").strftime("%Y-%m-%d %H:%M:%S")
        except ValueError:
            pass
    gps = ex.get_ifd(0x8825) or {}
    if 2 in gps and 4 in gps:
        lat, lon = _deg(gps[2], gps.get(1, "N")), _deg(gps[4], gps.get(3, "E"))
        if lat is not None and lon is not None and not (lat == 0 and lon == 0) and abs(lat) <= 90 and abs(lon) <= 180:
            out["lat"], out["lon"] = round(lat, 6), round(lon, 6)
    if out["taken"] or out["lat"] is not None:
        out["source"] = "exif"
    return out


def meters(a, b):
    """두 (위도, 경도) 사이 거리(m)."""
    r = 6371000
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def places(photos, radius=300):
    """위치 있는 사진을 촬영 순서대로 보고, 반경 안이면 같은 장소로 묶는다. 위치 없는 사진은 '장소 모름'.
    photos: [{'id':..,'taken':..,'lat':..,'lon':..}] → [{'n':1,'first':..,'last':..,'ids':[..],'lat':..,'lon':..}]"""
    seq = sorted([p for p in photos if p.get("lat") is not None and p.get("taken")], key=lambda p: p["taken"])
    groups = []
    for p in seq:
        g = groups[-1] if groups else None
        if g and meters((g["lat"], g["lon"]), (p["lat"], p["lon"])) <= radius:
            g["ids"].append(p["id"])
            g["last"] = p["taken"]
        else:
            groups.append({"n": len(groups) + 1, "first": p["taken"], "last": p["taken"], "ids": [p["id"]],
                           "lat": p["lat"], "lon": p["lon"]})
    unknown = [p["id"] for p in photos if p.get("lat") is None or not p.get("taken")]
    return {"stops": groups, "unknown": unknown}


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

# ───────── 카드번호 가리기 ─────────

CARD = re.compile(r"(?<![\d*])(?:[\d*Xx#]{4}[\s-]?){3}([\d*Xx#]{2,4})(?![\d*])")


def mask(text):
    """카드번호처럼 보이는 16자리(가려진 자리 포함)는 끝 4자리만 남긴다."""
    def sub(m):
        whole = re.sub(r"[\s-]", "", m.group(0))
        if sum(c.isdigit() for c in whole) < 4 or len(whole) < 14:
            return m.group(0)
        tail = m.group(1)
        return "****-****-****-" + (tail if tail.isdigit() else "****")
    return CARD.sub(sub, text or "")

# ───────── 영수증·승차권 읽기 ─────────

READ_SYS = """너는 출장 증빙(영수증·카드 결제 캡처·승차권·숙박 확인서)을 판독한다.
반드시 파일에 보이는 글자만 쓴다. 추측·계산·보정하지 않는다. 안 보이면 null.
JSON 하나만 답한다:
{"items":[{"kind":"영수증|카드|승차권|숙박|기타",
 "text":"이 증빙에 보이는 글자를 줄바꿈 포함 그대로 옮긴 것(가게 이름·날짜·금액·승인번호 줄은 빠짐없이)",
 "date":"YYYY-MM-DD(연도까지 보일 때만)", "md":"MM-DD(연도 없이 월·일만 보이면 여기에, date는 null)", "time":"HH:MM", "merchant":"상호", "amount":숫자(최종 결제 금액, 원), "currency":"KRW",
 "pay":"카드|현금|계좌|기타", "card4":"카드번호 끝 4자리(보일 때만)", "approval":"승인번호(취소 증빙은 원승인번호)",
 "cancel":true/false(취소·환불 영수증이면 true), "category":"교통|숙박|식비|기타",
 "from":"출발지", "to":"도착지", "train":"열차·편명", "depart":"YYYY-MM-DD HH:MM"}]}
한 파일에 증빙이 여러 장 찍혀 있으면 items에 각각 넣는다. 증빙이 아니면 items는 빈 목록."""

FIELDS = ("kind", "text", "date", "md", "time", "merchant", "amount", "currency", "pay", "card4", "approval",
          "cancel", "category", "from", "to", "train", "depart")


def _digits(s):
    return re.sub(r"\D", "", str(s or ""))


def _date_found(date, text):
    try:
        d = datetime.date.fromisoformat(str(date))
    except ValueError:
        return False
    flat = re.sub(r"\s", "", text)
    nums = re.findall(r"\d+", text)   # 공백을 지운 글에서 찾으면 '26/12/10 12:31'의 10과 12가 붙는다
    y, m, dd = d.year, d.month, d.day
    seqs = [(str(y), m, dd), (str(y % 100).zfill(2), m, dd)]
    for i in range(len(nums) - 2):
        a, b, c = nums[i], nums[i + 1], nums[i + 2]
        for ys, mm, ddd in seqs:
            if a == ys and b.isdigit() and c.isdigit() and int(b) == mm and int(c) == ddd:
                return True
    joined = _digits(flat)
    return f"{y}{m:02d}{dd:02d}" in joined or re.search(rf"(?<!\d){m}월{dd}일", flat) is not None


def _md(v):
    m = re.fullmatch(r"\s*(\d{1,2})\D+(\d{1,2})\s*", str(v or ""))
    return (int(m.group(1)), int(m.group(2))) if m and 1 <= int(m.group(1)) <= 12 and 1 <= int(m.group(2)) <= 31 else None


def _md_found(md, text):
    m, d = md
    return (re.search(rf"(?<!\d)0?{m}\s*[./\-]\s*0?{d}(?!\d)", text) is not None   # 공백을 지우면 '12/10 12:31'이 붙어 버림
            or re.search(rf"(?<!\d)0?{m}월0?{d}일", re.sub(r"\s", "", text)) is not None)


def fill_year(item, start, end, before=45):
    """연도 없이 월·일만 보이는 증빙(카드 캡처 등)에 출장 기간으로 연도를 채운다.
    출장 시작 45일 전 ~ 끝 사이에 들어가는 날짜가 하나뿐일 때만 채우고 'year_filled'로 표시한다."""
    md = _md(item.get("md"))
    if item.get("date") or not md:
        return item
    a = datetime.date.fromisoformat(start) - datetime.timedelta(days=before)
    b = datetime.date.fromisoformat(end)
    hits = []
    for y in {a.year, b.year}:
        try:
            d = datetime.date(y, *md)
        except ValueError:
            continue
        if a <= d <= b:
            hits.append(d)
    if len(hits) == 1:
        item["date"] = hits[0].isoformat()
        item["year_filled"] = True
        text = item.get("text") or ""
        verify(item)
        item["text"] = text
    return item


def _amount_found(amount, text):
    try:
        n = int(round(float(amount)))
    except (TypeError, ValueError):
        return False
    for tok in re.findall(r"\d(?:[\d,]|\.(?=\d)| (?=\d{3}(?!\d)))*", text):   # 줄을 넘지 않는 숫자 덩어리
        clean = re.sub(r"[,\s]", "", tok)
        clean = re.sub(r"\.0+$", "", clean)
        if clean == str(n):
            return True
    return False


def verify(item):
    """AI가 뽑은 값이 그 증빙 원문 글자 안에 실제로 있는지 다시 본다. item에 'check'(확인할 항목 목록)를 채운다."""
    text = item.get("text") or ""
    check = []
    if not text.strip():
        check.append("원문 글자 없음")
    if item.get("amount") is not None and not _amount_found(item["amount"], text):
        check.append("금액")
    if item.get("amount") is None and item.get("kind") in ("영수증", "카드", "승차권", "숙박"):
        check.append("금액 못 읽음")
    md = _md(item.get("md")) if item.get("md") else None
    if item.get("date") and item.get("year_filled"):
        if not (md and _md_found(md, text)):
            check.append("날짜")
    elif item.get("date") and not _date_found(item["date"], text):
        check.append("날짜")
    if not item.get("date") and md:
        check.append("연도 없음" if _md_found(md, text) else "날짜")
    elif not item.get("date") and item.get("kind") in ("영수증", "카드", "승차권", "숙박"):
        check.append("날짜 못 읽음")
    if item.get("approval") and _digits(item["approval"]) and _digits(item["approval"]) not in _digits(text):
        check.append("승인번호")
    if item.get("card4") and not re.search(re.escape(str(item["card4"])) + r"(?!\d)", text):
        check.append("카드 끝자리")
    item["check"] = check
    item["status"] = "확인 필요" if check else "판독"
    return item


def _clean(raw, source):
    items = raw.get("items") if isinstance(raw, dict) else raw if isinstance(raw, list) else None
    out = []
    for r in items or []:
        if not isinstance(r, dict):
            continue
        it = {k: r.get(k) for k in FIELDS}
        if it["amount"] is not None:
            try:
                it["amount"] = int(round(float(str(it["amount"]).replace(",", ""))))
            except ValueError:
                it["amount"] = None
        if it["card4"] is not None:
            d = _digits(it["card4"])
            it["card4"] = d[-4:] if len(d) >= 4 else None
        it["cancel"] = bool(it["cancel"])
        verify(it)   # 가리기 전에 대조한다 (원문 카드번호 끝자리 확인용)
        it["text"] = mask(it["text"] or "")
        it["source"] = source
        out.append(it)
    return out


def read_one(path):
    """증빙 파일 하나 → [판독 항목]. 실패하면 [{'status':'읽지 못함', ...}]."""
    name = os.path.basename(path)
    src = {"file": path, "name": name}
    try:
        text, kind = files.extract(path)
        if text.strip():
            raw = ai.call(READ_SYS, f"파일: {name} ({kind})\n\n[파일 글자]\n{text[:20000]}",
                          timeout=READ_TIMEOUT, effort="low", with_memory=False)
        else:
            raw = files._call_with_read(READ_SYS, f"이 파일을 읽기 도구로 열어 판독해 주세요.\n경로: {path}",
                                        [os.path.dirname(os.path.abspath(path))], timeout=READ_TIMEOUT)
        items = _clean(ai.parse_json(raw), src)
        return items or [{"status": "증빙 아님", "check": [], "source": src}]
    except Exception as e:
        return [{"status": "읽지 못함", "check": ["읽지 못함"], "error": str(e)[:200], "source": src}]


def read_many(paths, progress=None):
    """여러 파일을 나란히 읽는다. 결과 순서는 넣은 순서."""
    with ThreadPoolExecutor(max_workers=READ_WORKERS) as ex:
        futs = [ex.submit(read_one, p) for p in paths]
        out = []
        for i, f in enumerate(futs):
            out.extend(f.result())
            if progress:
                progress(f"증빙 {i + 1}/{len(paths)} 읽음")
    return out

# ───────── 중복·취소·누락·합계 ─────────
# 아래 함수의 줄(row)은 보관함이 만든 dict: id, kind, date, time, merchant, amount, approval, card4,
# cancel, category, from, to, sha256, status('확정'|'확인 필요'|'제외'|...). 사용자가 고친 값이 있으면 그 값을 넣어 부른다.

def _merchant_key(s):
    s = re.sub(r"\(주\)|주식회사|㈜|\s|[^\w가-힣]", "", str(s or "")).lower()
    return s


def _similar(a, b):
    a, b = _merchant_key(a), _merchant_key(b)
    if not a or not b:
        return True   # 카드 캡처는 상호가 줄어 보이는 일이 많다 → 날짜·금액이 같으면 후보로 둔다
    return a in b or b in a or len(set(a) & set(b)) / max(len(set(a) | set(b)), 1) >= .5


def duplicates(rows):
    """같은 지출로 보이는 묶음 후보. 자동으로 지우지 않는다. [{'ids':[..], 'why':'..'}]"""
    groups, seen = [], set()

    def add(ids, why):
        key = tuple(sorted(ids))
        if len(key) > 1 and key not in seen:
            seen.add(key)
            groups.append({"ids": list(key), "why": why})

    live = [r for r in rows if r.get("status") != "제외"]
    by = {}
    for r in live:
        if r.get("sha256"):
            by.setdefault(("file", r["sha256"]), []).append(r["id"])
    for (_, _), ids in by.items():
        add(ids, "같은 파일")
    by = {}
    for r in live:
        d = _digits(r.get("approval"))
        if r.get("cancel"):
            # 동일 승인번호의 서로 다른 부분 취소를 허용하되 같은 날 같은 금액은 검토.
            key = d if len(d) >= 4 else _merchant_key(r.get("merchant"))
            by.setdefault(("취소", key, r.get("date"), str(r.get("amount"))), []).append(r["id"])
        elif len(d) >= 4:
            by.setdefault(("결제", d), []).append(r["id"])
    explicit = {r["id"]:r.get("original_id") for r in live if r.get("cancel")}
    for key, ids in by.items():
        if key[0] == "취소" and all(explicit[i] for i in ids):
            links = {}
            for i in ids:
                links.setdefault(explicit[i], []).append(i)
            for linked in links.values():
                add(linked, "같은 원결제·같은 날·같은 취소 금액")
            continue
        add(ids, "같은 날 같은 취소 금액" if key[0] == "취소" else "같은 승인번호")
    pay = [r for r in live if r.get("amount") and r.get("date") and not r.get("cancel")]
    for i, a in enumerate(pay):
        for b in pay[i + 1:]:
            if a["date"] == b["date"] and int(a["amount"]) == int(b["amount"]) and _similar(a.get("merchant"), b.get("merchant")):
                if a.get("approval") and b.get("approval") and _digits(a["approval"]) != _digits(b["approval"]):
                    continue   # 승인번호가 서로 다르면 다른 결제
                add([a["id"], b["id"]], "같은 날 같은 금액" + ("" if a.get("kind") == b.get("kind") else f" ({a.get('kind')}·{b.get('kind')})"))
    return groups


def cancels(rows):
    """취소 줄을 원결제와 짝짓는다. [{'cancel':id,'original':id|None,'net':원결제-취소 금액|None}]"""
    live = [r for r in rows if r.get("status") != "제외"]
    pays = [r for r in live if not r.get("cancel")]
    out, balances = [], {}
    for c in [r for r in live if r.get("cancel")]:
        match = None
        ca = _digits(c.get("approval"))
        eligible = [p for p in pays if p.get("amount") and c.get("amount")
                    and (p.get("date") or "") <= (c.get("date") or "9999")]
        candidates = [p for p in eligible if len(ca) >= 4 and ca == _digits(p.get("approval"))]
        if not candidates:
            candidates = [p for p in eligible if _merchant_key(p.get("merchant"))
                          and _merchant_key(p.get("merchant")) == _merchant_key(c.get("merchant"))
                          and (len(ca) < 4 or len(_digits(p.get("approval"))) < 4)
                          and int(c["amount"]) <= int(p["amount"])]
        if c.get("original_id"):
            # 사용자가 지목한 결제가 사라지거나 제외돼도 다른 결제로 바꾸지 않는다.
            candidates = [p for p in eligible if p["id"] == c["original_id"] and
                          (len(ca) < 4 or len(_digits(p.get("approval"))) < 4
                           or ca == _digits(p.get("approval")))]
        if len(candidates) == 1:
            match = candidates[0]
        net = None
        if match:
            key = match["id"]
            net = balances[key] = balances.get(key, int(match["amount"])) - int(c["amount"])
        out.append({"cancel": c["id"], "original": match["id"] if match else None,
                    "net": net})
    return out


def _days(start, end):
    a, b = datetime.date.fromisoformat(start), datetime.date.fromisoformat(end)
    return [(a + datetime.timedelta(days=i)).isoformat() for i in range((b - a).days + 1)]


def _when(r):
    """출장 날짜 판단용 날짜: 승차권은 출발일(미리 산 표의 결제일은 기간 밖이어도 정상), 나머지는 지출일."""
    dep = str(r.get("depart") or "")[:10]
    if r.get("kind") == "승차권" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", dep):
        return dep
    return r.get("date")


def gaps(start, end, rows, photos=()):
    """누락 후보. start/end: 'YYYY-MM-DD'. → [{'kind':..,'msg':..}]"""
    live = [r for r in rows if r.get("status") != "제외"]
    out = []
    days = _days(start, end)
    busy = {_when(r) for r in live} | {str(p.get("taken") or "")[:10] for p in photos}
    for d in days:
        if d not in busy:
            out.append({"kind": "빈 날", "date": d, "msg": f"{d}: 지출·사진이 하나도 없어요"})
    nights = len(days) - 1
    stay = [r for r in live if not r.get("cancel") and (r.get("category") == "숙박" or r.get("kind") == "숙박"
                                                         or LODGING.search(str(r.get("merchant") or "")))]
    if nights > 0 and not stay:
        out.append({"kind": "숙박", "msg": f"{nights}박인데 숙박 영수증이 없어요"})
    elif nights == 0 and stay:
        out.append({"kind": "숙박", "msg": "당일 출장인데 숙박 영수증이 있어요"})
    tickets = [r for r in live if r.get("kind") == "승차권" and not r.get("cancel") and r.get("from") and r.get("to")]
    legs = {(_merchant_key(t["from"]), _merchant_key(t["to"])) for t in tickets}
    for t in tickets:
        if (_merchant_key(t["to"]), _merchant_key(t["from"])) not in legs:
            out.append({"kind": "승차권", "id": t["id"], "msg": f"{t['from']}→{t['to']} 표만 있고 돌아오는 표가 없어요"})
    for r in live:
        w = _when(r)
        if w and not (start <= w <= end):
            what = "출발" if w != r.get("date") else "지출"
            out.append({"kind": "기간 밖", "id": r["id"], "msg": f"{w} {what}은 출장 기간({start}~{end}) 밖이에요"})
    return out


def total(rows):
    """'확정' 줄만 더한다. 취소는 짝지은 원결제에서 빼고, 짝 없는 취소는 합계에 넣지 않고 확인 대상으로 둔다.
    중복 후보 묶음 안에서 둘 이상 '확정'이거나, 금액 없는 확정 줄·짝 없는 취소가 있으면 total은 None(사용자가 먼저 정리)."""
    ok = [r for r in rows if r.get("status") == "확정"]
    ids = {r["id"] for r in ok}
    blocked = [g for g in duplicates(ok) if len(set(g["ids"]) & ids) > 1]
    pairs = cancels(ok)
    minus = {p["cancel"] for p in pairs}
    by_cat, sum_all, unmatched = {}, 0, []
    for r in ok:
        if r["id"] in minus:
            continue
        n = int(r.get("amount") or 0)
        by_cat[r.get("category") or "기타"] = by_cat.get(r.get("category") or "기타", 0) + n
        sum_all += n
    cmap = {r["id"]: r for r in ok}
    for p in pairs:
        c = cmap[p["cancel"]]
        if p["original"] is None:
            unmatched.append(p["cancel"])
            continue
        cat = cmap[p["original"]].get("category") or "기타"
        by_cat[cat] -= int(c.get("amount") or 0)
        sum_all -= int(c.get("amount") or 0)
    missing_amount = [r["id"] for r in ok if r.get("amount") in (None, "") and r["id"] not in minus]
    excess = any(p["net"] is not None and p["net"] < 0 for p in pairs)
    return {"total": None if blocked or missing_amount or unmatched or excess else sum_all, "by_category": by_cat,
            "duplicates": blocked, "unmatched_cancels": unmatched, "missing_amount": missing_amount,
            "count": len(ok)}
