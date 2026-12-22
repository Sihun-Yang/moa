"""로컬 메일 색인과 업무판으로 거래처 이력 구성. 본문·첨부를 열지 않는다."""
from collections import defaultdict
from contextlib import closing
from datetime import date
import json
import re

from . import contacts, index, tasks

PUBLIC = set(("gmail.com googlemail.com naver.com hanmail.net daum.net nate.com yahoo.com "
              "hotmail.com outlook.com live.com icloud.com me.com kakao.com mail.com "
              "qq.com 163.com proton.me protonmail.com korea.com").split())
ADDRESS = re.compile(r"[\w.!#$%&'*+/=?^_{}~|-]+@[\w.-]+", re.I)
DOCS = {"견적": re.compile(r"견적|quotation|\bquote\b|\brfq\b", re.I),
        "발주": re.compile(r"발주|구매주문|purchase\s*order|(?<![a-z])p\.?o\.?(?![a-z])", re.I),
        "납기": re.compile(r"납기|납품|delivery|lead\s*time", re.I)}


def norm(name):
    return " ".join((name or "").strip(" '\"").casefold().split())


def directory(con):
    groups = defaultdict(list)
    names = defaultdict(set)
    for row in con.execute("SELECT email,name,names,internal,last FROM contacts"):
        addr = norm(row["email"])
        for name in [row["name"], *(row["names"] or "").split("|")]:
            if norm(name):
                names[norm(name)].add(addr)
        if row["internal"] or not ADDRESS.fullmatch(addr):
            continue
        domain = addr.split("@")[-1]
        key = addr if domain in PUBLIC else domain
        groups[key].append(dict(email=addr, name=row["name"] or addr, last=row["last"] or ""))
    return groups, names


def sent_to(raw, names):
    for item in re.split(r";|\n", (raw or "").replace("참조:", ";")):
        addresses = ADDRESS.findall(item.casefold())
        if addresses:
            for addr in addresses:
                yield addr, "주소"
        else:
            found = names.get(norm(item), set())
            if len(found) == 1:
                yield next(iter(found)), "표시 이름"


def history(con, key, people, names, prefs):
    emails = {p["email"] for p in people}
    projects = [dict(p) for p in con.execute("SELECT * FROM moa_projects ORDER BY updated DESC")]
    linked = prefs.get("projects", {})
    for p in projects:
        p["linked"] = str(p["id"]) in linked
        p["extra"] = linked.get(str(p["id"]), "")
        p["count"] = 0
    timeline, mids = [], set()
    for m in con.execute("""SELECT id,folder_kind,sender_email,recipients,received,subject,attach_names
                            FROM mails ORDER BY received DESC,id DESC"""):
        sent = m["folder_kind"] == "sent"
        targets = sent_to(m["recipients"], names) if sent else [(norm(m["sender_email"]), "주소")]
        matches = [(a,why) for a,why in targets if a in emails or
                   ("@" not in key and a.endswith("@"+key))]
        if not matches:
            continue
        text = (m["subject"] or "")+" "+(m["attach_names"] or "")
        tags = [tag for tag, pat in DOCS.items() if pat.search(text)]
        hits = []
        for p in projects:
            words = [p["keyword"], *p["extra"].split(",")]
            if any(w.strip() and w.strip().casefold() in text.casefold() for w in words):
                hits.append(p["id"])
                p["count"] += 1
        mids.add(m["id"])
        timeline.append(dict(id=m["id"], date=(m["received"] or "")[:16], sent=sent,
                             subject=m["subject"] or "(제목 없음)", files=m["attach_names"] or "",
                             matches=matches, tags=tags, projects=hits))
    jobs = [j for j in tasks.jobs(con, date.today()) if j["mid"] in mids and j["state"] in ("new","active")]
    for j in jobs:
        j.pop("recipients", None)
    return dict(mails=timeline, jobs=jobs, projects=projects)


def handle(b):
    with closing(index.db()) as con, con:
        con.execute(contacts.SCHEMA)
        con.executescript(tasks.SCHEMA)
        if "evidence_by" not in {r[1] for r in con.execute("PRAGMA table_info(moa_jobs)")}:
            with tasks._lock:
                if "evidence_by" not in {r[1] for r in con.execute("PRAGMA table_info(moa_jobs)")}:
                    con.execute("ALTER TABLE moa_jobs ADD COLUMN evidence_by TEXT")
        groups, names = directory(con)
        key = b.get("key", "")
        if not key:
            aliases = {r["k"][8:]:json.loads(r["v"])["alias"] for r in con.execute(
                "SELECT k,v FROM meta WHERE k GLOB 'account:*'")}
            return {"groups":sorted([dict(key=k, alias=aliases.get(k,""), people=v,
                                          last=max(p["last"] for p in v))
                                     for k,v in groups.items()],key=lambda g:g["last"], reverse=True)}
        if key not in groups:
            raise ValueError
        name = "account:"+key
        if b.get("op") == "save":
            con.execute("BEGIN IMMEDIATE")
        prefs = json.loads(index.meta_get(con,name) or '{"alias":"","projects":{},"rev":0}')
        if b.get("op") == "save":
            if b.get("rev") != prefs["rev"]:
                return {"error":"다른 창에서 저장했어요. 거래처를 다시 열어 주세요."}
            alias = b["alias"].strip()
            links = b["projects"]
            valid = {str(p[0]) for p in con.execute("SELECT id FROM moa_projects")}
            if (len(alias)>80 or not isinstance(links,dict) or
                    any(k not in valid or not isinstance(v,str) or len(v)>200 for k,v in links.items())):
                raise ValueError
            prefs = dict(alias=alias, projects=links, rev=prefs["rev"]+1)
            con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES(?,?)",
                        (name,json.dumps(prefs,ensure_ascii=False)))
        return dict(key=key,alias=prefs["alias"],rev=prefs["rev"],people=groups[key],
                    **history(con,key,groups[key],names,prefs))
