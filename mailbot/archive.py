"""월간 보관: 오래된 서버 메일을 PC 보관 파일(PST)의 월별 폴더로 옮긴다.

서버 안의 다른 폴더로 옮기면 회사 메일 용량이 줄지 않으므로, 반드시 PST 로 옮긴다.
보관 파일 구조:  메일보관 / 2026-11 / 받은 편지함 · 보낸 편지함 ...
"""
import collections
import datetime
import time

from . import config, index, outlook


def _cutoff(cfg):
    d = datetime.datetime.now() - datetime.timedelta(days=int(cfg["keep_days"]))
    return d.strftime("%Y-%m-%d %H:%M:%S")


def server_usage():
    """서버에 남아 있는 메일 용량 (아웃룩이 보는 크기 기준, 대략값)."""
    cfg = config.load()
    app, ns = outlook.connect()
    total = 0
    count = 0
    per = []
    for st in outlook.server_stores(ns):
        # 지운 편지함 등도 서버 용량을 차지하므로 여기서는 전부 센다
        def walk(f, path):
            nonlocal total, count
            for sub in f.Folders:
                try:
                    if "(이 컴퓨터만 해당)" in sub.Name:
                        continue
                    s = c = 0
                    for row in outlook.table_rows(sub):
                        s += row["size"]
                        c += 1
                    p = f"{path}/{sub.Name}" if path else sub.Name
                    if c:
                        per.append({"folder": p, "count": c, "mb": round(s / 1048576, 1)})
                    total += s
                    count += c
                    walk(sub, p)
                except Exception:
                    continue
        walk(st.GetRootFolder(), "")
    mb = total / 1048576
    return {
        "used_mb": round(mb, 1), "quota_mb": cfg["quota_mb"], "count": count,
        "percent": round(mb / cfg["quota_mb"] * 100, 1) if cfg["quota_mb"] else 0,
        "folders": sorted(per, key=lambda x: -x["mb"]),
    }


def _candidates(ns, cfg):
    cutoff = _cutoff(cfg)
    out = []
    for st in outlook.server_stores(ns):
        for folder, path in outlook.mail_folders(st, cfg):
            for row in outlook.table_rows(folder):
                if row["received"] and row["received"] < cutoff:
                    row["store_id"] = st.StoreID
                    row["path"] = path
                    out.append(row)
    return out, cutoff


def preview():
    cfg = config.load()
    app, ns = outlook.connect()
    rows, cutoff = _candidates(ns, cfg)
    groups = collections.OrderedDict()
    for r in sorted(rows, key=lambda r: r["received"]):
        month = r["received"][:7]
        dest = month + " / " + " / ".join(outlook.display_folder_name(r["path"]))
        g = groups.setdefault(dest, {"dest": dest, "count": 0, "mb": 0.0})
        g["count"] += 1
        g["mb"] += r["size"] / 1048576
    for g in groups.values():
        g["mb"] = round(g["mb"], 1)
    total_mb = round(sum(r["size"] for r in rows) / 1048576, 1)
    return {"cutoff": cutoff[:10], "keep_days": cfg["keep_days"], "count": len(rows), "mb": total_mb,
            "groups": list(groups.values()), "pst_path": config.expand(cfg["pst_path"])}


def run(progress=None):
    cfg = config.load()
    app, ns = outlook.connect()
    rows, cutoff = _candidates(ns, cfg)
    if not rows:
        msg = f"옮길 메일이 없습니다 ({cutoff[:10]} 이전 메일 없음)."
        config.log("보관: " + msg)
        con = index.db()
        index.meta_set(con, "last_archive", time.strftime("%Y-%m-%d %H:%M") + " · 0통")
        con.close()
        return {"moved": 0, "failed": 0, "message": msg}

    arc = outlook.find_archive_store(ns, create=True)
    root = arc.GetRootFolder()
    arc_id = arc.StoreID
    con = index.db()
    folders = {}
    moved = failed = 0
    moved_bytes = 0
    errors = []
    for i, r in enumerate(rows, 1):
        parts = [r["received"][:7]] + outlook.display_folder_name(r["path"])
        key = "/".join(parts)
        try:
            if key not in folders:
                folders[key] = outlook.ensure_path(root, parts)
            item = ns.GetItemFromID(r["entry_id"], r["store_id"])
            new = item.Move(folders[key])
            new_id = new.EntryID
            con.execute("UPDATE mails SET entry_id=?, store_id=?, folder_path=?, on_server=0 WHERE entry_id=?",
                        (new_id, arc_id, cfg["archive_root_name"] + "/" + key, r["entry_id"]))
            moved += 1
            moved_bytes += r["size"]
        except Exception as e:
            failed += 1
            errors.append(f"{r['subject'][:40]}: {e}")
        if i % 20 == 0:
            con.commit()
            if progress:
                progress(f"보관 파일로 옮기는 중… {i}/{len(rows)}")
    con.commit()
    summary = f"{moved}통 ({moved_bytes / 1048576:.1f}MB)"
    index.meta_set(con, "last_archive", time.strftime("%Y-%m-%d %H:%M") + " · " + summary)
    con.close()
    msg = f"보관 완료: {summary}을 PC 보관 파일로 옮겼습니다." + (f" 실패 {failed}통." if failed else "")
    config.log(msg + (" 첫 오류: " + errors[0] if errors else ""))
    return {"moved": moved, "failed": failed, "mb": round(moved_bytes / 1048576, 1), "errors": errors[:10], "message": msg}
