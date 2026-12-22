"""모아 Claude CLI의 외부 검색 직전 검사. 검색어와 주소를 기록하지 않는다."""
import json
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata
from urllib.parse import unquote, urlsplit


def clean(value):
    if not isinstance(value, str) or len(value) > 4096:
        raise ValueError
    for _ in range(3):
        value = unquote(value, errors="strict")
    value = unicodedata.normalize("NFKC", value).casefold()
    return "".join(c for c in value if unicodedata.category(c) != "Cf").strip()


def contacts(path):
    # 메일 본문, 설정, 대화는 읽지 않는다.
    con = sqlite3.connect(Path(path).resolve().as_uri()+"?mode=ro", uri=True, timeout=2)
    try:
        if not con.execute("SELECT 1 FROM sqlite_master WHERE name='contacts'").fetchone():
            raise ValueError("주소록이 아직 준비되지 않았습니다.")
        values = set()
        for name, aliases, company, internal in con.execute("SELECT name,names,company,internal FROM contacts"):
            for val in (name, *(aliases or "").split("|"), company if internal else ""):
                val = clean(val or "")
                if not val or "@" in val:
                    continue
                values.add(val)
                if re.match("[가-힣]", val):
                    m = re.match(r"^([가-힣]{2,4})(?:\s|[(/])", val)
                    if m:
                        values.add(m[1])
        return values
    finally:
        con.close()


PRIVATE = re.compile(
    r"@|[\\]|(?:\d[\s().-]*){7}|(?:사번|발주번호|계약번호|도면번호|견적번호|계좌|주민번호|비밀번호|인증번호)"
    r"|\b(?:po|rfq|dwg|emp|token|password|api[_ -]?key)[\s:#=_-]*[a-z0-9_-]*\d"
    r"|(?:₩|\$|€)\s*\d|\d[\d,.]*\s*(?:억|만|천)?\s*(?:원|달러|유로|krw|usd|eur)"
    r"|\b(?:bearer|token|secret|password|api[_ -]?key)\s*[:= ]|[a-z0-9_-]{32,}"
    r"|\.(?:xlsx?|xlsm|docx?|pptx?|hwpx?|pst|msg|eml|stp|step)(?:\b|$)")


# 띄어쓰기를 없앤 글에 다시 거는 검사 ("사 번 1234", "0 1 0 …" 같은 띄워 쓰기 대비).
# 영어 단어끼리 붙으면 긴 토큰·'po…숫자'처럼 보이므로 그 규칙은 여기서 빼고 원문에만 건다.
# (예: "laser powder bed fusion residual stress review" 가 붙여 쓰면 32자를 넘어 막히던 문제)
PRIVATE_COMPACT = re.compile(
    r"@|[\\]|(?:\d[().-]*){7}|(?:사번|발주번호|계약번호|도면번호|견적번호|계좌|주민번호|비밀번호|인증번호)"
    r"|(?:₩|\$|€)\d|\d[\d,.]*(?:억|만|천)?(?:원|달러|유로|krw|usd|eur)")


def public_host(host):
    return (bool(re.fullmatch(r"(?:[a-z0-9][a-z0-9-]{0,62}\.)+[a-z]{2,24}", host))
            and not host.endswith((".local", ".localhost", ".internal", ".lan", ".corp", ".home", ".test", ".invalid")))


def _harmless_extra(data, known):
    """Claude 가 덧붙이는 설정 칸(예: WebSearch 의 mode: "standard")은 통과.
    글을 담을 수 있는 값(긴 글·목록·객체)이 든 모르는 칸은 막는다."""
    for k, v in data.items():
        if k in known:
            continue
        if v is None or isinstance(v, (bool, int, float)):
            continue
        if isinstance(v, str) and re.fullmatch(r"[a-z][a-z_-]{0,19}", v):
            continue
        return False
    return True


def check(event, words):
    """막을 이유(짧은 종류 이름)를 돌려준다. 통과면 빈 글. 검색어·주소는 돌려주지 않는다."""
    if event.get("hook_event_name") != "PreToolUse":
        return "다른 이벤트"
    tool, data = event["tool_name"], event["tool_input"]
    fields = []
    if tool == "WebSearch":
        q = clean(data["query"])
        if not q or len(q) > 300 or "://" in q:
            return "검색어 형식"
        if not _harmless_extra(data, {"query", "allowed_domains", "blocked_domains"}):
            return "알 수 없는 항목"
        fields.append(q)
        for key in ("allowed_domains","blocked_domains"):
            domains = data.get(key, [])
            if not isinstance(domains, list) or not all(public_host(clean(d)) for d in domains):
                return "도메인"
            fields.extend(clean(d) for d in domains)
    elif tool == "WebFetch":
        if not _harmless_extra(data, {"url", "prompt"}):
            return "알 수 없는 항목"
        url = clean(data["url"])
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or not public_host(parsed.netloc)
                or any(ch in url for ch in ("?", "#", "%", "\\", ";"))):
            return "주소"
        fields.extend([url, clean(data.get("prompt", ""))])
    else:
        return "다른 도구"
    text = " ".join(fields)
    if PRIVATE.search(text) or PRIVATE_COMPACT.search(re.sub(r"\s+", "", text)):
        return "번호·금액·파일 형태"
    compact = re.sub(r"[\W_]", "", text)
    for word in words:
        key = re.sub(r"[\W_]", "", clean(word))
        if len(key) >= (2 if re.search("[가-힣]", key) else 4) and key in compact:
            return "주소록 이름"
    return ""


def allowed(event, words):
    return not check(event, words)


def _log(line):
    """막은 이유 종류만 모아 기록에 남긴다 (검색어·주소는 남기지 않는다)."""
    try:
        import datetime
        path = Path(__file__).resolve().parents[1] / "data" / "log.txt"
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {line}\n")
    except Exception:
        pass


def main():
    why = "검사 실패"
    try:
        event = json.loads(sys.stdin.buffer.read(1048576))
        db = Path(__file__).resolve().parents[1] / "data" / "mail.db"
        why = check(event, contacts(db))
    except Exception:
        pass
    ok = not why
    if not ok:
        _log(f"검색 전 검사: 외부 조회 차단 ({why})")
    reason = "검색 전 검사 통과" if ok else "모아가 외부 조회를 차단했습니다. 회사 정보 없이 일반 공개 용어만 사용하세요."
    print(json.dumps({"hookSpecificOutput":{"hookEventName":"PreToolUse",
        "permissionDecision":"allow" if ok else "deny", "permissionDecisionReason":reason}}))


def cli_options():
    exe = Path(sys.executable)
    if exe.name.lower() == "pythonw.exe":
        exe = exe.with_name("python.exe")
    script = Path(__file__).resolve()
    if not exe.is_file() or not script.is_file():
        return []
    # Windows Claude CLI의 기본 셸에서도 공백이 든 경로를 한 인수로 유지한다.
    cmd = f'"{exe.as_posix()}" -I -B "{script.as_posix()}"'
    hooks = {"hooks":{"PreToolUse":[{"matcher":"^(WebSearch|WebFetch)$",
        "hooks":[{"type":"command", "command":cmd, "timeout":8}]}]}}
    return ["--settings", json.dumps(hooks, ensure_ascii=False), "--permission-mode", "dontAsk"]


if __name__ == "__main__":
    main()
