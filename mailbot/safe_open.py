"""파일을 여는 일과 '한 번만 쓰는 시작 표'를 한곳에서.

- 메일 첨부·올린 파일·회의 자료는 남이 만든 파일일 수 있다. 눌렀을 때 바로 실행되는 종류는 열지 않고 폴더만 보여 준다.
- 요청으로 받은 경로가 정해진 폴더 '안'인지 확인한다 (이름 앞부분만 같은 옆 폴더는 안이 아니다).
- 창을 열면서 "이 글을 보내라"·"녹음을 시작해라"를 함께 시킬 때는 주소에 그 내용을 싣지 않고,
  모아가 만든 한 번짜리 표(key)만 싣는다. 주소만 아는 다른 웹 페이지나 메일 속 링크는 표가 없어 아무것도 못 시킨다.
"""
import os
import secrets
import subprocess
import threading
import time

# 눌렀을 때 프로그램·스크립트로 실행되거나 다른 파일을 끌어오는 종류
RISKY = {
    ".exe", ".com", ".scr", ".pif", ".bat", ".cmd", ".ps1", ".psm1", ".psd1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".wsh", ".hta",
    ".msi", ".msp", ".mst", ".msix", ".appx", ".appinstaller", ".application", ".appref-ms", ".gadget", ".jar", ".jnlp",
    ".lnk", ".url", ".scf", ".website", ".library-ms", ".search-ms", ".searchconnector-ms", ".settingcontent-ms",
    ".reg", ".inf", ".ins", ".isp", ".cpl", ".msc", ".chm", ".hlp", ".dll", ".ocx", ".sys", ".drv",
    ".py", ".pyw", ".pyc", ".pyz", ".sh", ".iso", ".img", ".vhd", ".vhdx", ".xll", ".wll", ".xlam", ".ppam", ".dotm", ".xltm",
}
BLOCKED_MSG = "눌러서 실행되는 종류의 파일이라 열지 않고 들어 있는 폴더만 열었어요."


def risky(path):
    name = os.path.basename(str(path)).rstrip(" .").lower()      # 윈도우는 끝의 점·빈칸을 떼고 연다
    return os.path.splitext(name)[1] in RISKY


def inside(path, root):
    """path 가 root 폴더 안(또는 root 자신)인가."""
    try:
        p, r = os.path.realpath(str(path)), os.path.realpath(str(root))
        return os.path.normcase(os.path.commonpath([p, r])) == os.path.normcase(r)
    except (ValueError, OSError):
        return False


def open_file(path):
    """파일을 연결된 프로그램으로 연다. 실행되는 종류면 폴더만 보여 주고 False."""
    path = os.path.abspath(str(path))
    if risky(path):
        subprocess.Popen(["explorer", "/select,", path])
        return False
    os.startfile(path)
    return True


# ───────── 한 번만 쓰는 시작 표 ─────────
_lock = threading.Lock()
_pending = {}          # key → (만든 시각, 할 일)
KEEP = 120             # 창이 뜨는 데 걸리는 시간보다 넉넉하게(초)


def launch_key(action):
    key = secrets.token_urlsafe(18)
    now = time.time()
    with _lock:
        for k in [k for k, (t, _) in _pending.items() if now - t > KEEP]:
            del _pending[k]
        _pending[key] = (now, dict(action))
    return key


def launch_take(key):
    with _lock:
        got = _pending.pop(str(key or ""), None)
    return got[1] if got and time.time() - got[0] <= KEEP else {}
