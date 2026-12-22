"""메일에서 파악한 '내 업무' (하루 한 번 새로 정리).

최근 30일 보낸 메일·중요한 받은 메일·자주 연락하는 사람을 보고 AI 가 짧게 정리한다.
모아가 생각할 때 같이 보내서, 따로 알려 주지 않아도 무슨 일을 하는지 알고 답하게 한다.
"""
import datetime
import json
import os
import re
import threading

from . import config

PATH = os.path.join(config.DATA_DIR, "profile.json")
_lock = threading.Lock()

SYS = """너는 개인 비서다. 사용자(회사원)가 최근 30일 동안 보낸 메일·받은 중요한 메일·자주 연락한 사람 목록을 보고,
비서가 앞으로 일을 도울 때 알아 둘 '사용자의 업무 상황'을 한국어로 짧게 정리한다. 마크다운, 20줄 이내.

## 하는 일
- 회사·부서·직급·담당 분야 (보이는 만큼만)
## 진행 중인 일
- 건마다 한 줄: 무슨 건 / 상대 회사·사람 / 지금 어디까지 (날짜)
## 자주 연락하는 사람
- 이름 (회사·직책·나와의 관계) — 한 줄씩, 많아야 10명

메일에 근거가 없는 내용은 쓰지 않는다. 추측이면 '(추정)'을 붙인다."""


def load():
    try:
        return json.load(open(PATH, encoding="utf-8"))
    except Exception:
        return {}


def text():
    t = load().get("text")
    return f"\n\n[메일에서 파악한 사용자의 업무 상황 — {load().get('updated', '')[:10]} 기준]\n{t}" if t else ""


def refresh(force=False, max_age_h=20):
    from . import ai, index
    if not force:
        up = load().get("updated")
        if up and datetime.datetime.now() - datetime.datetime.strptime(up, "%Y-%m-%d %H:%M") < datetime.timedelta(hours=max_age_h):
            return False
    if not ai.available() or not _lock.acquire(blocking=False):
        return False
    try:
        since = (datetime.datetime.now() - datetime.timedelta(days=30)).strftime("%Y-%m-%d %H:%M:%S")
        con = index.db()
        sent = [dict(r) for r in con.execute(
            "SELECT received, recipients, subject, substr(body,1,300) AS b FROM mails WHERE folder_kind='sent' AND received >= ? "
            "ORDER BY received DESC LIMIT 120", (since,))]
        got = [dict(r) for r in con.execute(
            "SELECT received, sender_name, sender_email, subject, priority_reason FROM mails WHERE folder_kind='inbox' AND to_me=1 "
            "AND priority IN (1,2) AND received >= ? ORDER BY received DESC LIMIT 100", (since,))]
        con.close()
        try:
            from . import contacts
            cc = contacts._db()
            people = [dict(r) for r in cc.execute(
                "SELECT name, email, company, internal, n_from, n_to, last FROM contacts ORDER BY (n_from + n_to*2) DESC LIMIT 25")]
            cc.close()
        except Exception:
            people = []
        if not sent and not got:
            return False
        clean = lambda s: re.sub(r"\s+", " ", s or "").strip()
        prompt = ("[보낸 메일 (최근 순)]\n" + "\n".join(f"- {r['received'][:10]} → {clean(r['recipients'])[:60]} | {r['subject']} | {clean(r['b'])[:120]}" for r in sent)
                  + "\n\n[받은 중요 메일]\n" + "\n".join(f"- {r['received'][:10]} {r['sender_name']} <{r['sender_email']}> | {r['subject']} | {r['priority_reason'] or ''}" for r in got)
                  + "\n\n[자주 연락하는 사람 (보낸·받은 횟수)]\n" + "\n".join(
                      f"- {p['name'] or ''} <{p['email']}> {p.get('company') or ''} {'사내' if p.get('internal') else ''} 받음 {p['n_from']} / 보냄 {p['n_to']}" for p in people))
        cfg = config.load()
        out = ai.call(SYS, prompt, timeout=300, model=cfg.get("ai_model"), effort="medium").strip()
        with open(PATH, "w", encoding="utf-8") as f:
            json.dump({"text": out, "updated": datetime.datetime.now().strftime("%Y-%m-%d %H:%M")}, f, ensure_ascii=False, indent=1)
        config.log("내 업무 정리 새로 함")
        return True
    finally:
        _lock.release()
