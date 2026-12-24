"""말로 시키기: 🎤 버튼이나 단축키(기본 Ctrl+Shift+Space) → 녹음 → 말이 끝나면 저절로 멈춤 → 받아쓰기 → 위젯에 보냄.

받아쓰기는 회의 모드와 같은 모델(faster-whisper)을 이 PC 안에서 돌린다. 소리는 밖으로 나가지 않는다.
"""
import ctypes
import re
import threading
import time

import numpy as np

from . import config

SR = 16000
_lock = threading.Lock()
S = {"status": "idle", "level": 0.0, "text": "", "error": "", "seq": 0, "stop": None}


def state():
    return {**{k: S[k] for k in ("status", "level", "text", "error", "seq")}, "auto_send": config.load().get("voice_auto_send", False),
            "hotkey": HOTKEY["combo"]}


def start():
    with _lock:
        if S["status"] in ("recording", "transcribing"):
            return state()
        from . import meeting
        if not meeting.model_ready():      # 말없이 1.6GB 를 받기 시작하지 않는다. 회의 창에서 물어보고 받는다.
            S.update(status="done", level=0.0, text="", stop=None,
                     error="받아쓰기 프로그램이 아직 없어요. 위젯의 🎙 회의 시작을 눌러 한 번 내려받아 주세요.")
            S["seq"] += 1
            return state()
        S.update(status="recording", level=0.0, text="", error="", stop=threading.Event())
        S["seq"] += 1
    threading.Thread(target=_warm, daemon=True).start()   # 말하는 동안 받아쓰기 모델 미리 올리기
    threading.Thread(target=_record, args=(S["stop"],), daemon=True).start()
    return state()


def stop():
    if S["status"] == "recording" and S["stop"] is not None:
        S["stop"].set()
    return state()


def _warm():
    try:
        from . import meeting
        meeting.model()
    except Exception as e:
        config.log(f"받아쓰기 모델 준비 실패: {e}")


def _hint():
    words = ["모아", "메일", "견적", "일정", "회의", "답장"] + config.hint_words()
    try:   # 자주 연락하는 사람 이름 (고유명사를 더 잘 알아듣게)
        from . import contacts
        con = contacts._db()
        words += [r[0] for r in con.execute("SELECT name FROM contacts WHERE name != '' ORDER BY (n_from + n_to*2) DESC LIMIT 15")]
        con.close()
    except Exception:
        pass
    return ", ".join(words)[:220]


def _record(stop_ev):
    import warnings
    import soundcard as sc
    warnings.simplefilter("ignore")
    chunks, levels, spoke, quiet = [], [], 0.0, 0.0
    t0 = time.time()
    try:
        mic = sc.default_microphone()
        block = SR // 10   # 0.1초씩
        with mic.recorder(samplerate=SR, channels=1, blocksize=1024) as rec:
            while not stop_ev.is_set():
                x = rec.record(numframes=block)[:, 0].astype(np.float32)
                chunks.append(x)
                rms = float(np.sqrt(np.mean(x ** 2)))
                levels.append(rms)
                S["level"] = min(1.0, rms * 14)
                el = time.time() - t0
                noise = float(np.percentile(levels[-40:], 20))   # 최근 4초 중 조용한 쪽 = 주변 소음
                if rms > max(0.03, noise * 4):   # 주변 소음보다 확실히 큰 소리만 말로 친다
                    spoke += 0.1
                    quiet = 0.0
                else:
                    quiet += 0.1
                if spoke >= 0.5 and quiet >= 1.5:   # 말이 끝나고 1.5초 조용하면 멈춤
                    break
                if spoke < 0.5 and el > 8:          # 8초 동안 말이 없으면 멈춤
                    break
                if el > 30:
                    break
    except Exception as e:
        S.update(status="done", error=f"마이크를 못 열었어요: {e}", level=0.0)
        config.log(S["error"])
        return
    S.update(status="transcribing", level=0.0)
    audio = np.concatenate(chunks) if chunks else np.zeros(1, np.float32)
    if spoke < 0.5:
        S.update(status="done", text="", error="말소리가 안 들렸어요. 마이크 가까이에서 조금 크게 말해 주세요.")
        return
    try:
        from . import meeting
        text = transcribe(audio)
        S.update(status="done", text=text, error="" if text else "무슨 말인지 못 알아들었어요.")
        config.log(f"말로 시키기: {text[:60]}")
        if meeting.S.get("rec") is None:
            meeting._free_model_later()
    except Exception as e:
        S.update(status="done", error=f"받아쓰기 실패: {e}")
        config.log(S["error"])


def transcribe(audio):
    from . import meeting
    peak = float(np.max(np.abs(audio))) or 1.0
    audio = np.clip(audio * min(8.0, 0.9 / peak), -1, 1).astype(np.float32)   # 작은 목소리 키우기
    segs, _ = meeting.model().transcribe(audio, language="ko", beam_size=5, vad_filter=True,
                                         initial_prompt=_hint(), condition_on_previous_text=False)
    text = re.sub(r"\s+", " ", " ".join(s.text.strip() for s in segs)).strip()
    hangul = len(re.findall(r"[가-힣]", text))
    if meeting._junk(text) or hangul < 2 or len(re.findall(r"[\u4e00-\u9fff]", text)) > hangul:
        return ""   # 한글이 거의 없으면 주변 소리를 잘못 받아 쓴 것
    return text


# ───────────────────────── 단축키 (어느 프로그램에 있든) ─────────────────────────

MODS = {"alt": 0x1, "ctrl": 0x2, "shift": 0x4, "win": 0x8}
KEYS = {"space": 0x20, "f8": 0x77, "f9": 0x78, "f10": 0x79, "f12": 0x7B}


def _parse(combo):
    mods, vk = 0, 0
    for p in (combo or "").lower().replace(" ", "").split("+"):
        if p in MODS:
            mods |= MODS[p]
        elif p in KEYS:
            vk = KEYS[p]
        elif len(p) == 1:
            vk = ord(p.upper())
    return mods | 0x4000, vk   # 0x4000 = 누르고 있어도 반복 안 함


HOTKEY = {"combo": ""}


def hotkey_loop(on_press):
    """단축키를 등록하고 눌릴 때마다 on_press() (따로 스레드에서 계속 돈다).
    설정한 키를 다른 프로그램이 쓰고 있으면 다음 후보로."""
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    want = config.load().get("voice_hotkey") or "ctrl+shift+space"
    combo = None
    for c in dict.fromkeys([want, "ctrl+shift+space", "ctrl+alt+m", "ctrl+alt+f9"]):
        mods, vk = _parse(c)
        if vk and user32.RegisterHotKey(None, 0x4D4F, mods, vk):
            combo = c
            break
        config.log(f"음성 단축키 {c} 는 다른 프로그램이 쓰고 있어요")
    if not combo:
        return
    HOTKEY["combo"] = "+".join(w.capitalize() for w in combo.split("+"))
    config.log(f"음성 단축키: {HOTKEY['combo']}")
    msg = wintypes.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312:   # WM_HOTKEY
            try:
                on_press()
            except Exception as e:
                config.log(f"음성 단축키 처리 실패: {e}")
