"""모아 답장 초안을 아웃룩에 넘기기 전에 확인한다."""
import datetime
import re

from . import ai

DATE = re.compile(r"(?<!\d)(?:(\d{2}|\d{4})[년./-]\s*)?(\d{1,2})[월./-]\s*(\d{1,2})일?\s*(?:\(\s*([월화수목금토일])(?:요일)?\s*\)|([월화수목금토일])요일)")
VALUE = re.compile(r"(?<![\d.])(\d+(?:,\d{3})*(?:\.\d+)?)\s*(만원|원|세트|개|대|수량|kg|mm|pcs|sets?|USD)(?![a-z])", re.I)


def figures(text):
    out = {}
    for n, unit in VALUE.findall(text):
        out.setdefault(unit.lower(),set()).add(n.replace(",",""))
    return out


def inspect(mail, draft, today=None):
    today = today or datetime.date.today()
    original = ai.QUOTE_START.split((mail.get("body") or "")[:8000], maxsplit=1)[0]
    notes = []
    if not draft.strip():
        notes.append("답장 내용이 비어 있어요.")
    if re.search(r"첨부|별첨|동봉|붙임|\battach(?:ed|ment|ments)?\b", draft, re.I):
        notes.append("첨부를 언급했어요. 모아는 답장에 업무 파일을 넣지 않으니 아웃룩에서 첨부해 주세요.")
    if re.search(r"\[[^\]\n]{0,50}\]|\{\{.*?\}\}|○○|□□|\b(?:TBD|XXX|TODO)\b", draft, re.I):
        notes.append("대괄호나 임시 표시가 있어요. 비워 둔 항목이 있는지 확인하세요.")
    if mail.get("folder_kind") == "sent":
        notes.append("보낸 메일에 답장하면 본인이 수신자가 될 수 있어요.")
    if re.search(r"no[-_.]?reply|do[-_.]?not[-_.]?reply", mail.get("sender_email") or "", re.I):
        notes.append("회신을 받지 않는 주소일 수 있어요.")
    for m in DATE.finditer(draft):
        y, mo, d, short, long = m.groups()
        year = int(y) if y else today.year
        try:
            dt = datetime.date(year+2000 if year < 100 else year, int(mo), int(d))
            if not y:   # 연도를 안 쓴 날짜는 가장 그럴듯한 해로 (12월에 쓴 '1월 6일'은 다음 해)
                from . import tasks
                dt = tasks.guess_year(int(mo), int(d), today) or dt
        except ValueError:
            notes.append(f"{m[0]} 날짜가 달력에 없어요.")
            continue
        day = "월화수목금토일"[dt.weekday()]
        if day != (short or long):
            notes.append(f"{m[0]} 확인 필요 · {dt.isoformat()}은 {day}요일이에요.")
    before, after = figures(original), figures(draft)
    for unit, values in after.items():
        if unit in before and values.isdisjoint(before[unit]):
            notes.append(f"{unit} 단위 숫자가 달라요. 원문 {', '.join(sorted(before[unit])[:4])} / 답장 {', '.join(sorted(values)[:4])}")
    return {"warnings":list(dict.fromkeys(notes))[:15],
            "target":mail.get("sender_email") or mail.get("sender_name") or "아웃룩에서 확인",
            "subject":mail.get("subject") or "(제목 없음)"}
