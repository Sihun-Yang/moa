"""설정 파일 읽기/쓰기. data/config.json 에 저장된다."""
import json
import os
import re
import threading

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(APP_DIR, "data")
CONFIG_PATH = os.path.join(DATA_DIR, "config.json")
DB_PATH = os.path.join(DATA_DIR, "mail.db")
LOG_PATH = os.path.join(DATA_DIR, "log.txt")

DEFAULTS = {
    # 서버(회사 메일)에 남겨 둘 기간. 이보다 오래된 메일은 PC 보관 파일로 옮긴다.
    "keep_days": 31,
    # PC 보관 파일(PST) 위치. 이 파일에 들어간 메일은 회사 서버 용량을 쓰지 않는다.
    "pst_path": r"%USERPROFILE%\Documents\Outlook 파일\메일비서_보관.pst",
    "archive_root_name": "메일보관",
    "quota_mb": 1024,
    "warn_percent": 50,          # 이만큼 차면 알려 줌
    # AI 비서 (Claude 구독 연결: claude.exe)
    "ai_enabled": True,
    "ai_model": "opus",            # 부탁 알아듣기·검색·메일 한 통 (opus·sonnet 은 설치된 Claude Code 가 아는 가장 새 모델로 이어진다)
    "ai_effort": "medium",         # 생각하는 정도: low / medium / high
    "work_auto_enter": True,       # Claude 작업 대화에 글을 넣고 바로 보내기(Enter)
    "auto_drafts": False,
    "mail_signature": "auto",      # 모아가 여는 메일 창에 넣을 아웃룩 서명: auto | none | 서명 이름
    "widget_size": None,           # 위젯 크기 (가장자리를 끌어 바꾸면 기억, 실제 화면 픽셀)           # 답장할 메일에 내 말투 초안을 미리 써 두기 (보내지는 않음)
    "analysis_model": "opus",      # 여러 메일 분석·보고서용 (정밀)
    # 생각 단계: 메일·일정·첨부·지난 대화·인터넷을 직접 찾아보며 답하기
    "agent_model": "opus",
    "agent_effort": "medium",      # low(빠름) / medium / high(깊게)
    "agent_web": True,             # 인터넷 검색도 쓰기
    "agent_timeout": 420,
    "auto_memory": True,           # 대화에서 알아서 기억하기
    "voice_hotkey": "ctrl+shift+space",  # 말로 시키기 단축키 (어느 프로그램에 있든)
    "voice_auto_send": False,      # 받아 쓴 글을 바로 보내기 (기본: 입력칸에 넣고 Enter 로 확인 — 사무실 옆 사람 말이 섞일 수 있어서)
    "memory_model": "sonnet",      # 알아서 기억할 것 고르기 (가벼운 일이라 빠른 모델)
    "assistant_name": "모아",
    "theme": "light",              # 화면 색: light(밝게) | dark(어둡게) | system(윈도우 설정 따라가기)
    # 위젯에 보일 바로가기 (이름, 아이콘, 파일 경로)
    "shortcuts": [],
    "widget_on_top": False,
    # 아침 브리핑: 이 시각에 시작해서 뉴스 브리핑 메일(제목에 '브리핑', 내가 나에게 보낸 메일)을 기다렸다가 작성
    "morning_enabled": True,
    "morning_time": "07:00",
    "morning_wait_until": "08:30",   # 뉴스 메일이 이때까지 안 오면 그냥 작성
    "morning_weekdays_only": True,
    "news_keywords": ["브리핑"],
    "outlook_contacts_sync": False,  # 주소록을 아웃룩 '연락처 > 모아 주소록'에도 넣기
    # 자동 점검: 서버 용량이 이만큼 차면 오래된 메일을 자동으로 PC 보관 파일로 옮김
    "auto_archive": False,
    "auto_archive_percent": 80,
    # 자동 점검 때 AI로 새 메일 우선순위·회의 일정까지 볼지 (끄면 AI는 부탁할 때만 씀)
    "auto_triage": True,         # 새 메일이 오면 AI가 중요도·회의 소집 여부를 봄
    "claude_path": r"%USERPROFILE%\.local\bin\claude.exe",
    # 회의 소집 메일을 찾으면 아웃룩 일정에 자동으로 넣을지
    "meeting_auto_add": False,
    "meeting_reminder_minutes": 30,
    # 회의 녹음: 받아쓰기 모델 설치 안내를 처음 켤 때 한 번 보여 줬는지, Word 가 없다는 경고를 한 번 했는지
    "meeting_model_asked": False,
    "meeting_word_warned": False,
    # 긴급 메일이 오면 윈도우 알림
    "notify_urgent": True,
    # 검색·보관에서 뺄 폴더 이름
    "exclude_folders": [
        "Trash", "지운 편지함", "Deleted Items", "Junk", "정크 메일", "Junk Email",
        "보낼 편지함", "Outbox", "Drafts", "임시 보관함", "대화 내용",
        "동기화 문제", "RSS 피드", "대화 동작 설정", "빠른 단계 설정",
    ],
    "port": 8765,
    # 처음 설정: 끝내기 전에는 메일함을 읽지도 건드리지도 않는다
    "setup_done": False,
    # 내 정보 (AI에게 "누구의 비서인지" 알려 줄 때 쓴다. 비워 두면 그냥 '회사원')
    "user_name": "",
    "user_company": "",
    "user_title": "",
    "user_field": "",              # 회사가 하는 일 (예: 금속 가공, 소프트웨어 개발)
    "user_terms": [],              # 자주 쓰는 용어·약칭 (받아쓰기·분류가 더 잘 알아듣게)
}

_lock = threading.Lock()


def load(*, strict=False):
    os.makedirs(DATA_DIR, exist_ok=True)
    cfg = dict(DEFAULTS)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                stored = json.load(f)
            if not isinstance(stored, dict) or any(
                    isinstance(DEFAULTS.get(k), bool) and not isinstance(v, bool) for k, v in stored.items()):
                raise ValueError("설정 형식 오류")
            cfg.update(stored)
        except (OSError, ValueError, TypeError):
            if strict:
                raise ValueError("기존 설정을 읽을 수 없어 덮어쓰지 않았어요. 설정 파일을 확인해 주세요.")
            # 손상된 설정을 기본값으로 덮거나, 꺼 둔 자동 작업을 다시 켜지 않는다.
            cfg = dict(DEFAULTS)
            for key in ("ai_enabled", "agent_web", "auto_memory", "auto_triage", "auto_archive",
                        "meeting_auto_add", "outlook_contacts_sync", "work_auto_enter", "auto_drafts"):
                cfg[key] = False
    return cfg


def save(updates):
    with _lock:
        cfg = load(strict=True)
        for k, v in updates.items():
            if k in DEFAULTS:
                if isinstance(DEFAULTS[k], bool) and not isinstance(v, bool):
                    raise ValueError("설정의 켜기·끄기 값을 확인해 주세요.")
                cfg[k] = v
        # 점검 스레드가 저장 도중 빈 파일을 읽어 자동 기능을 다시 켜지 않도록 한다.
        tmp = CONFIG_PATH + f".{os.getpid()}.tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(cfg, f, ensure_ascii=False, indent=2)
            os.replace(tmp, CONFIG_PATH)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        return cfg


# ───────── 설정 화면에서 온 값 ─────────
# 화면이 바꿀 수 있는 것만 받는다. Claude 실행 파일 위치·포트처럼 화면에 없는 것은 요청으로 바꿀 수 없다
# (바꿀 수 있으면, 요청 한 번으로 다음 AI 호출 때 아무 프로그램이나 실행시킬 수 있다).
_PAGE_BOOL = ("ai_enabled", "auto_archive", "auto_triage", "meeting_auto_add", "notify_urgent", "agent_web", "auto_memory",
              "voice_auto_send")
_PAGE_NUM = {   # 이름: (가장 작은 값, 가장 큰 값, 화면에 보이는 말)
    "keep_days": (7, 3650, "서버에 남길 기간(일)"),
    "quota_mb": (10, 10_000_000, "회사 메일 용량 한도(MB)"),
    "warn_percent": (1, 100, "용량 알림(%)"),
    "auto_archive_percent": (10, 100, "자동 정리 기준(%)"),
    "meeting_reminder_minutes": (0, 10080, "회의 알림(분)"),
}
_PAGE_MODEL = ("ai_model", "analysis_model")
THEMES = ("light", "dark", "system")
_PAGE_EFFORT = ("ai_effort", "agent_effort")
_NAME_BAD = re.compile(r"[\\/:*?\"<>|'`$\x00-\x1f]")


def page_settings(updates):
    """설정 화면이 보낸 값에서 받아도 되는 것만 골라, 값이 말이 되는지 확인해서 돌려준다. 이상하면 ValueError(화면에 보일 말)."""
    if not isinstance(updates, dict):
        raise ValueError("설정 값을 읽지 못했어요.")
    out = {}
    for k in _PAGE_BOOL:
        if k in updates:
            if not isinstance(updates[k], bool):
                raise ValueError("설정의 켜기·끄기 값을 확인해 주세요.")
            out[k] = updates[k]
    for k, (lo, hi, label) in _PAGE_NUM.items():
        if k in updates:
            v = updates[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or v != v or v != int(v) or not lo <= v <= hi:
                raise ValueError(f"{label}: {lo}에서 {hi} 사이의 숫자로 적어 주세요.")
            out[k] = int(v)
    for k in _PAGE_MODEL:
        if k in updates:
            if not (isinstance(updates[k], str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._\[\]-]{0,59}", updates[k])):
                raise ValueError("AI 모델 이름을 확인해 주세요.")
            out[k] = updates[k]
    for k in _PAGE_EFFORT:
        if k in updates:
            if updates[k] not in ("low", "medium", "high", "xhigh", "max"):
                raise ValueError("생각하는 정도 값을 확인해 주세요.")
            out[k] = updates[k]
    if "theme" in updates:
        if updates["theme"] not in THEMES:
            raise ValueError("화면 색 값을 확인해 주세요.")
        out["theme"] = updates["theme"]
    if "assistant_name" in updates:
        name = str(updates["assistant_name"] or "").strip()
        if not 1 <= len(name) <= 20 or _NAME_BAD.search(name) or name.endswith("."):
            raise ValueError("비서 이름은 20자까지, 기호( \\ / : * ? \" < > | ' ` $ ) 없이 적어 주세요.")
        out["assistant_name"] = name
    if "pst_path" in updates:
        p = str(updates["pst_path"] or "").strip().strip('"')
        full = expand(p)
        if (not re.match(r"[A-Za-z]:[\\/]", full) or not full.lower().endswith(".pst") or len(p) > 400
                or re.search(r"[\x00-\x1f]", p)):
            raise ValueError("보관 파일 위치는 이 PC의 드라이브(C:\\… 처럼)에 있는 .pst 파일로 적어 주세요.")
        out["pst_path"] = p
    if "mail_signature" in updates:
        s = str(updates["mail_signature"] or "auto")
        if len(s) > 120 or re.search(r"[\x00-\x1f]", s):
            raise ValueError("메일 서명 이름을 확인해 주세요.")
        out["mail_signature"] = s
    return out


def expand(path):
    return os.path.expandvars(path)


def system_dark():
    """윈도우가 어두운 테마인지 (알 수 없으면 밝은 것으로)."""
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize")
        return winreg.QueryValueEx(k, "AppsUseLightTheme")[0] == 0
    except Exception:
        return False


def theme(cfg=None):
    t = (cfg or load()).get("theme")
    return t if t in THEMES else "light"


def dark(cfg=None):
    """지금 모아 화면이 어두운 색이어야 하나."""
    t = theme(cfg)
    return t == "dark" or (t == "system" and system_dark())


_DARK_QUERY = b"(prefers-color-scheme: dark)"


def themed(data, cfg=None):
    """화면 파일(html·css·js)을 설정한 색으로 보이게 바꿔 준다.

    화면들은 어두운 색을 '@media (prefers-color-scheme: dark)' 로 적어 두었다(윈도우 설정 따라가기).
    밝게로 정했으면 그 조건을 '절대 아님(not all)'으로, 어둡게면 '언제나(all)'로 바꿔 보낸다. 따라가기면 그대로 둔다."""
    t = theme(cfg)
    if t == "system" or _DARK_QUERY not in data:
        return data
    return data.replace(_DARK_QUERY, b"all" if t == "dark" else b"not all")


# ───────── 내 정보 ─────────

def _me(cfg=None):
    cfg = cfg or load()
    one = lambda k: " ".join(str(cfg.get(k) or "").split())[:60]
    terms = [" ".join(str(t).split())[:30] for t in (cfg.get("user_terms") or []) if str(t).strip()][:20]
    return one("user_name"), one("user_company"), one("user_title"), one("user_field"), terms


def fill(text, cfg=None):
    """AI 지시문 속 %%WHO%% 같은 자리를 내 정보로 바꾼다. 정보가 없으면 누구에게나 맞는 말로."""
    if "%%" not in (text or ""):
        return text
    name, comp, title, field, terms = _me(cfg)
    person = " ".join(x for x in (name, title) if x)
    full = " ".join(x for x in (f"{field} 회사" if field else "", f"'{comp}'" if comp else "", person) if x)
    short = " ".join(x for x in (comp, person) if x)
    staff = " ".join(x for x in (f"{field} 회사" if field else "", f"'{comp}'" if comp else "") if x)
    corp = comp if (not comp or any(k in comp for k in ("주식회사", "㈜", "(주)"))) else "주식회사 " + comp
    table = {
        "%%WHO%%": f"회사원({full})" if full else "회사원",
        "%%WHO_SHORT%%": f"회사원({short})" if short else "회사원",
        "%%STAFF%%": f"한 회사원({staff} 직원)" if staff else "한 회사원",
        "%%COMPANY%%": comp or "우리회사",
        "%%COMPANY_FULL%%": corp or "주식회사 ○○",
        "%%NAME%%": name or "홍길동",
        "%%TERMS%%": ("\n- 이 회사에서 자주 쓰는 말·약칭: " + ", ".join(terms)) if terms else "",
    }
    for k, v in table.items():
        text = text.replace(k, v)
    return text


def hint_words(cfg=None):
    """받아쓰기가 더 잘 알아듣게 할 낱말: 회사 이름과 자주 쓰는 용어."""
    _, comp, _, _, terms = _me(cfg)
    return [w for w in [comp] + terms if w]


# ───────── Claude Code 찾기 ─────────

# 처음 설정에서 꼭 하나 고르는 AI 모델 묶음 (사용량이 적은 것부터)
MODEL_TIERS = {
    "light": {"ai_model": "sonnet", "analysis_model": "sonnet", "agent_model": "sonnet"},
    "balanced": {"ai_model": "sonnet", "analysis_model": "opus", "agent_model": "sonnet"},
    "precise": {"ai_model": "opus", "analysis_model": "opus", "agent_model": "opus"},
}


def model_tier(cfg=None):
    """지금 설정이 어느 묶음인지. 설정 화면에서 따로따로 바꿔 어느 것과도 다르면 빈 글."""
    cfg = cfg or load()
    for name, models in MODEL_TIERS.items():
        if all(cfg.get(k) == v for k, v in models.items()):
            return name
    return ""


def claude_exe(cfg=None):
    """claude.exe 위치. 설정한 곳에 없으면 흔한 설치 위치와 PATH 에서 찾는다. 없으면 설정값 그대로."""
    import shutil
    cfg = cfg or load()
    first = expand(cfg.get("claude_path") or "")
    cands = [first,
             expand(r"%USERPROFILE%\.local\bin\claude.exe"),
             shutil.which("claude.exe") or "",
             expand(r"%LOCALAPPDATA%\Microsoft\WinGet\Links\claude.exe"),
             expand(r"%LOCALAPPDATA%\Programs\claude\claude.exe")]
    for c in cands:
        if c and c.lower().endswith(".exe") and os.path.isfile(c):
            return c
    return first


def log(msg):
    import datetime
    os.makedirs(DATA_DIR, exist_ok=True)
    line = f"[{datetime.datetime.now():%Y-%m-%d %H:%M:%S}] {msg}"
    with open(LOG_PATH, "a", encoding="utf-8") as f:
        f.write(line + "\n")
    return line
