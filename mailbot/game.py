"""모아 키우기: 별사탕(🍬) 모으기 · 친해진 정도(레벨) · 상점 · 옷장 · 기록.

별사탕은 모아와 같이 일하고 놀면 쌓인다 (하루 한도 있음).
별사탕과 경험치는 따로 쌓인다. 레벨이 오르면 상점 물건이 풀린다.
저장: data/moa_game.json
"""
import ctypes
import datetime
import json
import os
import secrets
import threading

from . import config

PATH = os.path.join(config.DATA_DIR, "moa_game.json")
SHOP = os.path.join(config.APP_DIR, "web", "shop.json")
_LOCK = threading.Lock()

# 이유: (별사탕, 하루 최대 횟수, 기록 이름, 설명, 경험치)
REWARDS = {
    "time": (1, 6, "minutes", "활동 5분", 1),
    "ask": (1, 5, "asks", "모아에게 부탁", 2),
    "mail": (1, 4, "mails", "메일 확인", 1),
    "followup": (2, 3, "followups", "미회신 처리", 3),
    "brief": (2, 1, "briefs", "아침 브리핑", 3),
    "pet": (1, 3, "pets", "쓰다듬기", 1),
    "game": (1, 4, "games", "같이 놀기", 1),
    "win": (1, 3, "wins", "놀이 승리", 2),
    "fortune": (1, 1, "fortunes", "오늘의 운세", 1),
    "talk": (1, 2, "talks", "수다", 1),
    "pair": (2, 3, "pairs", "짝 맞추기 성공", 3),
    "echo": (1, 3, "echoes", "모아 따라 하기 성공", 3),
    "picnic": (2, 2, "picnics", "간식 소풍 성공", 2),
}
MISSIONS = [
    ("아침 파트너", {"brief":1,"mail":2}),
    ("한 판 더", {"pair":1,"echo":1}),
    ("다정한 동료", {"ask":1,"pet":1,"picnic":1}),
]
DRAW_COST = 28
# 별빛: 상점에 없고 별빛 캡슐에서만 나오는 한정 물건 (shop.json "gacha": true)
WEIGHTS = {"일반":58, "희귀":25, "별빛":12, "전설":5}
TITLES = ["처음 만난 사이", "인사하는 사이", "친한 동료", "점심 메이트", "단짝", "베프", "소울메이트", "가족 같은 사이",
          "전설의 콤비", "영원한 파트너"]


def _need(lv):
    """lv → lv+1 에 필요한 경험치."""
    return 120 + (lv - 1) * 70


def level_of(xp):
    lv, rest = 1, int(xp)
    while rest >= _need(lv):
        rest -= _need(lv)
        lv += 1
    return lv, rest, _need(lv)


def catalog():
    with open(SHOP, encoding="utf-8") as f:
        return json.load(f)


def _today():
    return datetime.date.today().isoformat()


def _blank():
    return {"coins": 0, "xp": 0, "owned": ["skin_purple", "set_navy", "form_mochi"], "equip": {"skin": "skin_purple", "set": "set_navy"},
            "stats": {}, "daily": {"date": "", "counts": {}}, "last_day": "", "streak": 0, "best_streak": 0,
            "first_day": _today(), "migrated": False, "log": [], "economy":2,
            "draws":0, "pity":0, "recent":[]}


def _load():
    try:
        with open(PATH, encoding="utf-8") as f:
            st = json.load(f)
        base = _blank()
        base.update(st)
        if "form_mochi" not in base["owned"]:
            base["owned"].append("form_mochi")
        if st.get("economy", 1) < 2:
            lv, rest = 1, int(st["xp"])
            while rest >= 50 + (lv-1)*30:
                rest -= 50 + (lv-1)*30
                lv += 1
            base["xp"] = sum(_need(i) for i in range(1,lv)) + rest*_need(lv)//(50+(lv-1)*30)
            base["economy"] = 2
        return base
    except FileNotFoundError:
        return _blank()


def _save(st):
    tmp = PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, PATH)


def _add(st, n, why, xp=None):
    xp = n if xp is None else xp
    st["coins"] += n
    st["xp"] += xp
    st["log"] = ([{"at": datetime.datetime.now().strftime("%m-%d %H:%M"), "n": n, "xp":xp, "why": why}] + st.get("log", []))[:30]


def _attend(st):
    """오늘 처음이면 출석 보상 (연속 출석 보너스)."""
    today = _today()
    if st["daily"].get("date") != today:
        st["daily"] = {"date": today, "counts": {}}
    if st["last_day"] == today:
        return 0
    yday = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
    st["streak"] = st["streak"] + 1 if st["last_day"] == yday else 1
    st["best_streak"] = max(st["best_streak"], st["streak"])
    st["last_day"] = today
    st["stats"]["days"] = st["stats"].get("days", 0) + 1
    n = 4 + min((st["streak"] - 1)//3, 2)
    _add(st, n, f"출석 ({st['streak']}일 연속)", 4)
    return n


def _idle_seconds():
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    try:
        li = LII()
        li.cbSize = ctypes.sizeof(LII)
        ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li))
        return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000
    except Exception:
        return 0


def _pools(st):
    pools = {k:[] for k in WEIGHTS}
    for i in catalog()["items"]:
        if (i["price"] or i.get("gacha")) and i["id"] not in st["owned"]:
            pools["별빛" if i.get("gacha") else i.get("tier", "전설" if i["lv"]>=8 else "희귀" if i["lv"]>=4 else "일반")].append(i)
    return pools


def _weights(pools, pity):
    weights = {k:w for k,w in WEIGHTS.items() if pools[k]}
    if pity >= 9 and pools["전설"]:
        return {"전설":1}
    return weights


def draw(count, previous):
    with _LOCK:
        st = _load()
        pools = _pools(st)
        if type(count) is not int or count not in (1,5) or previous != st["draws"]:
            return view(st, {"ok":False,"msg":"뽑기 기록이 바뀌었어요. 다시 확인해 주세요."})
        if sum(map(len,pools.values())) < count or st["coins"] < DRAW_COST*count:
            return view(st, {"ok":False,"msg":"별사탕이나 남은 물건이 부족해요."})
        won = []
        for _ in range(count):
            weights = _weights(pools,st["pity"])
            roll = secrets.randbelow(sum(weights.values()))
            for tier,w in weights.items():
                roll -= w
                if roll < 0:
                    break
            item = pools[tier].pop(secrets.randbelow(len(pools[tier])))
            won.append(item["id"])
            st["owned"].append(item["id"])
            st["draws"] += 1
            st["pity"] = 0 if tier=="전설" else min(9,st["pity"]+1)
        st["recent"] = won
        cost = DRAW_COST*count
        st["stats"]["spent"] = st["stats"].get("spent",0)+cost
        _add(st, -cost, f"별빛 캡슐 {count}개", 0)
        _save(st)
        return view(st, {"ok":True,"won":won})


def view(st=None, extra=None):
    st = st or _load()
    lv, have, need = level_of(st["xp"])
    out = {k: st[k] for k in ("coins", "xp", "owned", "equip", "stats", "streak", "best_streak", "first_day", "log")}
    out.update({"lv": lv, "lv_have": have, "lv_need": need, "title": TITLES[min(lv, len(TITLES)) - 1],
                "today": st["daily"].get("counts", {}), "rewards": {k: {"n": v[0], "cap": v[1], "what": v[3], "xp":v[4]} for k, v in REWARDS.items()},
                "migrated": st.get("migrated", False)})
    pools = _pools(st)
    out.update(draws=st["draws"], recent=st["recent"], pity=st["pity"], cost=DRAW_COST,
               remaining={k:len(v) for k,v in pools.items()}, weights=_weights(pools,st["pity"]),
               missions=[{"name":name,"needs":needs,"done":name in st["daily"].get("done",[])} for name,needs in MISSIONS])
    if extra:
        out.update(extra)
    return out


def get():
    with _LOCK:
        st = _load()
        got = _attend(st)
        if got:
            _save(st)
        return view(st, {"earned": got, "why": "출석" if got else ""})


def earn(reason, amount=0):
    with _LOCK:
        st = _load()
        start = st["xp"]
        before = level_of(st["xp"])[0]
        got = _attend(st)
        why = "출석" if got else ""
        if reason == "migrate":   # 예전(위젯 안) 친밀도 옮기기, 한 번만
            if not st.get("migrated"):
                st["migrated"] = True
                n = max(0, min(int(amount or 0), 300))
                if n:
                    _add(st, n, "예전 친해진 정도")
                    got += n
        elif reason in REWARDS:
            n, cap, stat, what, xp = REWARDS[reason]
            cnt = st["daily"]["counts"].get(reason, 0)
            ok = cnt < cap and not (reason == "time" and _idle_seconds() > 300)
            if reason == "time" and _idle_seconds() <= 300:
                st["stats"]["minutes"] = st["stats"].get("minutes", 0) + 5
            elif reason != "time":
                st["stats"][stat] = st["stats"].get(stat, 0) + 1
            if ok:
                st["daily"]["counts"][reason] = cnt + 1
                _add(st, n, what, xp)
                got += n
                why = what
                done = st["daily"].setdefault("done", [])
                for name,needs in MISSIONS:
                    if name not in done and all(st["daily"]["counts"].get(k,0)>=v for k,v in needs.items()):
                        done.append(name)
                        _add(st, 2, name, 4)
                        got += 2
                        why = name
        _save(st)
        after = level_of(st["xp"])[0]
        return view(st, {"earned": got, "xp_gain":st["xp"]-start, "why": why, "level_up": after > before})


def buy(item_id):
    with _LOCK:
        st = _load()
        item = next((i for i in catalog()["items"] if i["id"] == item_id), None)
        if not item:
            return view(st, {"ok": False, "msg": "없는 물건이에요."})
        if item_id in st["owned"]:
            return view(st, {"ok": False, "msg": "이미 갖고 있어요."})
        if item.get("gacha"):
            return view(st, {"ok": False, "msg": "별빛 캡슐에서만 나와요."})
        if level_of(st["xp"])[0] < item["lv"]:
            return view(st, {"ok": False, "msg": f"Lv.{item['lv']} 부터 살 수 있어요."})
        if st["coins"] < item["price"]:
            return view(st, {"ok": False, "msg": f"별사탕이 {item['price'] - st['coins']}개 모자라요."})
        st["coins"] -= item["price"]
        st["owned"].append(item_id)
        st["equip"][item["slot"]] = item_id     # 사면 바로 입혀 보기
        st["stats"]["bought"] = st["stats"].get("bought", 0) + 1
        st["stats"]["spent"] = st["stats"].get("spent", 0) + item["price"]
        st["log"] = ([{"at": datetime.datetime.now().strftime("%m-%d %H:%M"), "n": -item["price"], "why": f"{item['name']} 구매"}] + st["log"])[:30]
        _save(st)
        return view(st, {"ok": True, "msg": f"{item['name']}을(를) 샀어요!"})


def equip(slot, item_id):
    with _LOCK:
        st = _load()
        if slot == "set" and item_id=="off":
            st["equip"][slot]="off"
        elif item_id:
            item = next((i for i in catalog()["items"] if i["id"] == item_id), None)
            if not item or item_id not in st["owned"] or item["slot"] != slot:
                return view(st, {"ok": False})
            st["equip"][slot] = item_id
        elif slot in ("skin", "set"):
            st["equip"][slot] = "skin_purple" if slot == "skin" else "set_navy"
        else:
            st["equip"].pop(slot, None)
        _save(st)
        return view(st, {"ok": True})
