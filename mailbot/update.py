"""업데이트: 공개 저장소에 새 버전이 있는지 보고, 누르면 받아서 프로그램 파일만 바꾼 뒤 다시 켠다.

- 어디서 받나: version.json 의 "repo"(GitHub '주인/이름'). 그 저장소의 version.json 과 v버전 태그의 압축 파일.
- 무엇을 바꾸나: manifest.json 에 적힌 프로그램 파일만. data/, output/, .venv/ 는 건드리지 않는다.
- 확인: 받은 파일 하나하나의 해시가 manifest.json 과 같아야 하고, 목록에 없는 파일이 섞여 있으면 멈춘다.
- 실패하면 바꾸기 전 파일로 되돌린다.
- 개발 폴더(.git 이 있는 곳)에서는 꺼져 있다. 만든 사람의 작업 파일을 덮어쓰지 않게.
- 보내는 것: 저장소에 대한 읽기 요청뿐. 사용자 정보는 보내지 않는다.
"""
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import zipfile

from . import config

APP_DIR = config.APP_DIR
VERSION_FILE = "version.json"
MANIFEST = "manifest.json"
KEEP = {"data", "output", ".venv", ".git", "dist", "__pycache__"}          # 절대 건드리지 않는 곳
EXTS = (".py", ".html", ".js", ".css", ".json", ".png", ".ico", ".svg", ".md", ".txt", ".bat", ".ps1")
IGNORE = {".gitattributes", ".gitignore"}                                  # 저장소에만 있는 파일
MAX_ZIP = 30 * 1024 * 1024
CHECK_EVERY = 6 * 3600

_lock = threading.Lock()
_BOOT = time.time()
STATE = {"busy": False, "step": "", "error": "", "checked": 0.0, "latest": None, "notes": [], "date": ""}


class UpdateError(Exception):
    pass


def _work_dir():
    return os.path.join(config.DATA_DIR, "update")


def local():
    """이 폴더의 버전 정보."""
    try:
        with open(os.path.join(APP_DIR, VERSION_FILE), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _repo():
    r = str(local().get("repo") or "")
    return r if re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9._-]{1,100}", r) else ""


def enabled():
    return bool(_repo()) and not os.path.isdir(os.path.join(APP_DIR, ".git"))


def _urls(version=""):
    base = os.environ.get("MOA_UPDATE_TEST_BASE")   # 시험 전용: 이 PC 안의 가짜 저장소
    if base and re.fullmatch(r"http://127\.0\.0\.1:\d+", base):
        return f"{base}/version.json", f"{base}/v{version}.zip"
    repo = _repo()
    return (f"https://raw.githubusercontent.com/{repo}/main/{VERSION_FILE}",
            f"https://codeload.github.com/{repo}/zip/refs/tags/v{version}")


def _get(url, limit, timeout=20):
    if not (url.startswith("https://") or re.match(r"http://127\.0\.0\.1:\d+/", url)):
        raise UpdateError("주소가 올바르지 않아요.")
    req = urllib.request.Request(url, headers={"User-Agent": "moa-updater", "Cache-Control": "no-cache"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read(limit + 1)
    except Exception as e:
        raise UpdateError(f"업데이트 서버에 연결하지 못했어요 ({type(e).__name__}).")
    if len(data) > limit:
        raise UpdateError("받은 파일이 너무 커요.")
    return data


def ver(s):
    return tuple(int(x) for x in re.findall(r"\d+", str(s or ""))[:4])


def _valid_version(s):
    return bool(re.fullmatch(r"\d+(\.\d+){1,3}", str(s or "")))


def check(force=False):
    """새 버전이 있는지 본다 (6시간에 한 번만 실제로 물어본다)."""
    if not enabled():
        return status()
    if not force and time.time() - STATE["checked"] < CHECK_EVERY:
        return status()
    try:
        d = json.loads(_get(_urls()[0], 64 * 1024, timeout=8).decode("utf-8"))
        if not isinstance(d, dict) or not _valid_version(d.get("version")):
            raise UpdateError("버전 정보를 읽지 못했어요.")
        notes = [str(n)[:200] for n in (d.get("notes") or []) if isinstance(n, str)][:10]
        STATE.update(latest=d["version"], notes=notes, date=str(d.get("date") or "")[:10], checked=time.time(), error="")
    except (UpdateError, ValueError) as e:
        STATE.update(checked=time.time(), error=str(e) if isinstance(e, UpdateError) else "버전 정보를 읽지 못했어요.")
    return status()


def status():
    cur = str(local().get("version") or "")
    latest = STATE["latest"]
    out = {"enabled": enabled(), "current": cur, "latest": latest, "notes": STATE["notes"], "date": STATE["date"],
           "available": bool(enabled() and latest and ver(latest) > ver(cur)),
           "busy": STATE["busy"], "step": STATE["step"], "error": STATE["error"],
           "dev": os.path.isdir(os.path.join(APP_DIR, ".git"))}
    mark = os.path.join(_work_dir(), "updated.json")
    # 방금 업데이트했음을 한 번만 알려 준다. 다시 켜진 새 모아가 알려야 하므로, 이 모아가 켜지기 전에 적힌 것만.
    if os.path.exists(mark) and os.path.getmtime(mark) < _BOOT:
        try:
            with open(mark, encoding="utf-8") as f:
                out["updated"] = json.load(f)
            os.remove(mark)
        except (OSError, ValueError):
            pass
    return out


# ───────── 받은 파일 확인 ─────────

def safe_rel(name):
    """압축 파일 속 이름이 프로그램 파일로 써도 되는 경로인지. 되면 '/' 로 나눈 경로, 아니면 None."""
    rel = name.replace("\\", "/")
    parts = rel.split("/")
    if (not rel or rel.startswith("/") or ":" in rel or any(p in ("", ".", "..") for p in parts)
            or parts[0].lower() in KEEP or len(parts) > 4 or not rel.lower().endswith(EXTS)):
        return None
    return rel


def _sha(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def unpack(zip_path, dest, want_version):
    """압축을 풀고 manifest 와 맞는지 확인한다. 맞으면 {경로: 해시} 를 돌려준다."""
    shutil.rmtree(dest, ignore_errors=True)
    os.makedirs(dest)
    try:
        z = zipfile.ZipFile(zip_path)
    except zipfile.BadZipFile:
        raise UpdateError("받은 파일이 깨졌어요. 다시 시도해 주세요.")
    with z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        if len(names) > 2000 or sum(i.file_size for i in z.infolist()) > 4 * MAX_ZIP:
            raise UpdateError("받은 파일이 너무 커요.")
        tops = {n.split("/", 1)[0] for n in names}
        strip = (tops.pop() + "/") if len(tops) == 1 and all("/" in n for n in names) else ""   # 저장소 압축은 맨 위 폴더가 하나
        got = []
        for n in names:
            inner = n[len(strip):]
            if inner in IGNORE:
                continue
            rel = MANIFEST if inner == MANIFEST else safe_rel(inner)
            if rel is None:
                raise UpdateError("받은 파일에 프로그램 파일이 아닌 것이 들어 있어요.")
            if z.getinfo(n).file_size > MAX_ZIP:
                raise UpdateError("받은 파일이 너무 커요.")
            out = os.path.join(dest, *rel.split("/"))
            os.makedirs(os.path.dirname(out), exist_ok=True)
            with z.open(n) as src, open(out, "wb") as dst:
                shutil.copyfileobj(src, dst)
            got.append(rel)
    try:
        with open(os.path.join(dest, MANIFEST), encoding="utf-8") as f:
            man = json.load(f)
        files = man["files"]
        assert isinstance(files, dict) and files
    except Exception:
        raise UpdateError("받은 파일에 파일 목록이 없어요.")
    if man.get("version") != want_version:
        raise UpdateError("받은 파일의 버전이 안내된 버전과 달라요.")
    if set(files) != set(got) - {MANIFEST} or any(safe_rel(r) != r for r in files):
        raise UpdateError("받은 파일이 파일 목록과 달라요.")
    for rel, digest in files.items():
        if _sha(os.path.join(dest, *rel.split("/"))) != digest:
            raise UpdateError("받은 파일이 손상됐어요. 다시 시도해 주세요.")
    for must in ("app.py", VERSION_FILE, "mailbot/update.py", "mailbot/config.py", "requirements.txt"):
        if must not in files:
            raise UpdateError("받은 파일에 꼭 있어야 할 파일이 없어요.")
    return files


def _old_files(app_dir):
    try:
        with open(os.path.join(app_dir, MANIFEST), encoding="utf-8") as f:
            files = json.load(f)["files"]
        return {r for r in files if safe_rel(r) == r}
    except Exception:
        return set()


def swap(new_dir, files, app_dir=None):
    """프로그램 파일을 새것으로 바꾼다. 도중에 실패하면 전부 되돌린다."""
    app_dir = app_dir or APP_DIR
    backup = os.path.join(_work_dir(), "backup")
    shutil.rmtree(backup, ignore_errors=True)
    path = lambda root, rel: os.path.join(root, *rel.split("/"))
    old = _old_files(app_dir)
    touched = sorted(set(files) | old | {MANIFEST})
    existed = set()
    for rel in touched:
        if os.path.isfile(path(app_dir, rel)):
            os.makedirs(os.path.dirname(path(backup, rel)), exist_ok=True)
            shutil.copy2(path(app_dir, rel), path(backup, rel))
            existed.add(rel)
    try:
        for rel in sorted(files) + [MANIFEST]:
            dst = path(app_dir, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".new"
            shutil.copyfile(path(new_dir, rel), tmp)
            os.replace(tmp, dst)
        for rel in old - set(files):          # 새 버전에서 없어진 파일
            if os.path.isfile(path(app_dir, rel)):
                os.remove(path(app_dir, rel))
    except Exception:
        failed = 0
        for rel in touched:
            try:
                if rel in existed:
                    shutil.copyfile(path(backup, rel), path(app_dir, rel))
                elif os.path.isfile(path(app_dir, rel)):
                    os.remove(path(app_dir, rel))
                if os.path.isfile(path(app_dir, rel) + ".new"):
                    os.remove(path(app_dir, rel) + ".new")
            except OSError:
                failed += 1
        if failed:      # 되돌리지 못한 파일이 있으면 그렇다고 말한다 (새것과 옛것이 섞였을 수 있다)
            config.log(f"업데이트 되돌리기 실패: 파일 {failed}개")
            raise UpdateError(f"파일을 바꾸다 실패했고, 원래대로 되돌리는 것도 파일 {failed}개에서 실패했어요. "
                              "모아를 껐다 켠 뒤 다시 업데이트해 주세요. 그래도 안 켜지면 모아를 새로 받아 같은 폴더에 덮어쓰면 돼요 "
                              "(내 설정·자료가 든 data 폴더는 그대로 남아요).")
        raise UpdateError("파일을 바꾸지 못해 원래대로 되돌렸어요. 모아를 껐다 켠 뒤 다시 시도해 주세요.")


def _pip(new_dir):
    """부품 목록이 바뀌었으면 새 목록대로 깐다 (파일을 바꾸기 전에 — 실패하면 아무것도 안 바뀐다)."""
    new_req = os.path.join(new_dir, "requirements.txt")
    old_req = os.path.join(APP_DIR, "requirements.txt")
    if os.path.isfile(old_req) and _sha(new_req) == _sha(old_req):
        return
    py = os.path.join(os.path.dirname(sys.executable), "python.exe")
    py = py if os.path.isfile(py) else sys.executable
    STATE["step"] = "부품을 새로 까는 중 (몇 분 걸릴 수 있어요)"
    try:
        p = subprocess.run([py, "-m", "pip", "install", "--disable-pip-version-check", "-r", new_req],
                           capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=1800,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except subprocess.TimeoutExpired:
        raise UpdateError("부품을 까는 데 너무 오래 걸려 멈췄어요.")
    if p.returncode != 0:
        config.log("업데이트: 부품 설치 실패 — " + (p.stderr or p.stdout or "")[-300:].replace("\n", " "))
        raise UpdateError("부품을 깔지 못했어요. 인터넷 연결을 확인하고 다시 시도해 주세요.")


def download_and_swap():
    """확인 → 받기 → 검사 → (부품) → 바꾸기. 끝나면 (예전 버전, 새 버전)."""
    if not enabled():
        raise UpdateError("이 폴더에서는 업데이트를 쓸 수 없어요.")
    STATE["step"] = "새 버전 확인 중"
    st = check(force=True)
    if STATE["error"]:
        raise UpdateError(STATE["error"])
    if not st["available"]:
        raise UpdateError("이미 최신 버전이에요.")
    latest, cur = st["latest"], st["current"]
    work = _work_dir()
    os.makedirs(work, exist_ok=True)
    zip_path, new_dir = os.path.join(work, "new.zip"), os.path.join(work, "new")
    STATE["step"] = f"새 버전 {latest} 받는 중"
    with open(zip_path, "wb") as f:
        f.write(_get(_urls(latest)[1], MAX_ZIP, timeout=120))
    STATE["step"] = "받은 파일 확인 중"
    files = unpack(zip_path, new_dir, latest)
    _pip(new_dir)
    STATE["step"] = "파일 바꾸는 중"
    swap(new_dir, files)
    with open(os.path.join(work, "updated.json"), "w", encoding="utf-8") as f:
        json.dump({"from": cur, "to": latest, "notes": STATE["notes"]}, f, ensure_ascii=False)
    shutil.rmtree(new_dir, ignore_errors=True)
    try:
        os.remove(zip_path)
    except OSError:
        pass
    config.log(f"업데이트: {cur} → {latest}")
    return cur, latest


def start(after=None):
    """업데이트를 뒤에서 시작한다. after: 성공하면 부를 함수(다시 켜기)."""
    with _lock:
        if STATE["busy"]:
            return status()
        STATE.update(busy=True, step="시작하는 중", error="")

    def run():
        try:
            download_and_swap()
            STATE["step"] = "다시 켜는 중"
            if after:
                after()
        except UpdateError as e:
            STATE.update(error=str(e), step="")
        except Exception as e:
            config.log(f"업데이트 실패: {type(e).__name__}: {e}")
            STATE.update(error="업데이트하지 못했어요. 잠시 뒤 다시 시도해 주세요.", step="")
        finally:
            STATE["busy"] = False

    threading.Thread(target=run, daemon=True).start()
    return status()
