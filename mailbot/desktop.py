"""모아 데스크톱 창: 작은 위젯(좌측 위) + 필요할 때 여는 메일 창.

브라우저가 아니라 독립된 창(pywebview, Edge WebView2)으로 뜬다.
"""
import ctypes
import json
import os
import threading
import time
import urllib.parse

import webview

from . import ai, assistant, config, index, morning, outlook, safe_open

APP_DIR = config.APP_DIR
ICON = os.path.join(APP_DIR, "assets", "moa.ico")

OPEN_SIZE = (344, 624)
MINI_SIZE = (96, 96)
MASCOT = os.path.join(APP_DIR, "assets", "moa.png")
_MASK = {}
GAP = 10   # 위젯과 메일 창 사이


def _dark():
    """모아 화면이 어두운 색인지 (설정의 화면 색: 밝게·어둡게·윈도우 따라가기)."""
    return config.dark()


def retheme():
    """화면 색 설정이 바뀌었을 때: 늘 떠 있는 위젯을 새 색으로 다시 그린다 (다른 창은 다음에 열 때 새 색)."""
    w = STATE.get("widget")
    if w is not None:
        w.evaluate_js("location.reload()")


def _round_corners(win):
    """윈도우 11 둥근 모서리 (투명 창 대신 → 흰 테두리 안 생김)."""
    try:
        from System import Action  # noqa: pythonnet
        form = win.native

        def go():
            hwnd = ctypes.c_void_p(form.Handle.ToInt64())
            pref = ctypes.c_int(2)   # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), 4)
        form.Invoke(Action(go))
    except Exception as e:
        config.log(f"둥근 모서리 설정 실패: {e}")


BOB_STEPS = 26   # 120ms × 26 ≈ 3초에 한 번 둥실


def _now():
    import time
    return time.time()


def _rand(a, b):
    import random
    return random.uniform(a, b)


def _pick(xs):
    import random
    return random.choice(xs)


class MiniIcon:
    """접었을 때 보이는 캐릭터만 있는 작은 창.

    위젯(WebView2)은 배경을 투명하게 못 해서, 접으면 위젯은 숨기고
    moa.png 를 픽셀 단위 투명(레이어드 창)으로 그린 이 창을 대신 띄운다.
    끌면 이동, 살짝 누르면 위젯 펼치기.
    """

    def __init__(self, owner_form, on_click, on_top):
        from System.Windows.Forms import Form, FormBorderStyle, FormStartPosition, MouseButtons  # noqa
        self.owner = owner_form
        self.on_click = on_click
        self.scale = float(getattr(owner_form, "_scale", 0) or owner_form.DeviceDpi / 96.0)
        self.size = int(MINI_SIZE[0] * self.scale)
        from .moa_motion import Motion
        self.motion = Motion()
        self._next_pet = 0
        self._bob_time = _now()
        self.count, self.text = 0, ""
        # 표정: 위젯 JS 가 그려 보낸 얼굴 그림들 (꾸민 옷까지 포함)
        self.faces = {}          # 이름 → Bitmap
        self.face, self.face_until = None, 0
        self.blink_until, self.next_blink = 0, _now() + 3
        self.next_idle = _now() + 20
        self.last_touch = _now()
        self.sleeping = False
        self.bob = 0             # 둥실둥실 (0..BOB_STEPS-1)
        self.say_text, self.say_until = "", 0     # 캐릭터 아래 말 한 줄
        self.parts = []          # 하트·별 같은 떠오르는 효과 [(글자, (r,g,b), x비율, 시작시각)]
        self.spin = None         # 점심 룰렛
        self._last_frame = None
        f = Form()
        f.FormBorderStyle = getattr(FormBorderStyle, "None")
        f.ShowInTaskbar = False
        f.StartPosition = FormStartPosition.Manual
        f.TopMost = bool(on_top)
        f.Text = "모아"
        self.form = f
        h = f.Handle  # 창 만들기
        user = ctypes.windll.user32
        user.GetWindowLongW.restype = ctypes.c_long
        ex = user.GetWindowLongW(ctypes.c_void_p(h.ToInt64()), -20)
        user.SetWindowLongW(ctypes.c_void_p(h.ToInt64()), -20, ex | 0x80000 | 0x80)   # LAYERED | TOOLWINDOW
        f.MouseDown += self._down
        f.MouseMove += self._move
        f.MouseUp += self._up
        f.MouseEnter += self._enter
        from System.Windows.Forms import Timer
        self.timer = Timer()
        self.timer.Interval = 120
        self.timer.Tick += self._tick
        self.timer.Start()
        self.render()

    # ── 표정 ──
    def set_faces(self, pngs):
        """{이름: base64 PNG} → 비트맵으로 들고 있기."""
        from System import Convert
        from System.Drawing import Bitmap, Image
        from System.IO import MemoryStream
        new = {}
        for name, b64 in (pngs or {}).items():
            try:
                raw = b64.split(",", 1)[-1]
                ms = MemoryStream(Convert.FromBase64String(raw))
                img = Image.FromStream(ms)
                new[name] = Bitmap(img)
                img.Dispose()
                ms.Dispose()
            except Exception as e:
                config.log(f"표정 그림 읽기 실패 {name}: {e}")
        old, self.faces = self.faces, new
        for b in old.values():
            b.Dispose()
        self._last_frame = None
        if self.form.Visible:
            self.render()

    def set_face(self, name, ms=1800):
        self.face = name
        self.face_until = _now() + ms / 1000 if ms else 0
        self._last_frame = None
        if self.form.Visible:
            self.render()

    def _enter(self, sender, e):
        self.last_touch = _now()
        if self.sleeping:
            self.sleeping = False
            self.motion.wake(self.last_touch)
            self.set_face(None, 0)
        elif not self.face:
            self.set_face(_pick(["shiny", "shiny", "happy", "cat"]), 2000)

    def _tick(self, sender, e):
        if not self.form.Visible:
            self.timer.Interval = 120
            return
        t = _now()
        if self.motion.kind == "hold" and not self.form.Capture:
            self.motion.release(t)  # 창 전환 등으로 마우스가 풀린 경우
        if self.spin:
            if t < self.spin["until"]:
                self.say_text, self.say_until = _pick(self.MENU), t + 1
            else:
                food = self.spin["final"]
                self.spin = None
                self.set_face("love", 2600)
                self.say(f"오늘은 {food} 어때요?", 5)
                self.pop("♥", (255, 160, 80), 4)
                self._earn("game")
        if self.say_text and t > self.say_until:
            self.say_text = ""
        self.parts = [p for p in self.parts if t - p[3] < 1.4]
        if self.face and self.face_until and t > self.face_until:
            self.face = "sleep" if self.sleeping else None
        if not self.sleeping and not self.motion.kind and not self.motion.work and t - self.last_touch > 6 * 60:
            self.sleeping = True
            self.face = "sleep"
            self.motion.doze(t)
        if not self.face and t > self.next_blink:          # 깜빡
            self.blink_until = t + .16
            self.next_blink = t + _rand(2.5, 6)
            if _rand(0, 1) < .2:
                self.next_blink = t + .35                   # 가끔 두 번 깜빡
        if not self.face and t > self.next_idle:           # 가끔 혼자 표정
            self.next_idle = t + _rand(18, 40)
            import datetime as _dt
            h = _dt.datetime.now().hour
            idle = ["cat", "smug", "hmm", "shiny", "wink", "squint", "happy"] + (["yawn", "yawn"] if 13 <= h < 16 else [])
            self.face, self.face_until = _pick(idle), t + _rand(1.4, 2.4)
        if t - self._bob_time >= .11:
            self._bob_time = t
            self.bob = (self.bob + 1) % BOB_STEPS
        self.render()

    def _move(self, sender, e):
        if self.motion.kind == "hold":
            self.motion.move((self.form.Left + e.X - self._press_origin) / self.size)
        elif not self.sleeping and not self.spin and not self.motion.kind:
            self.last_touch = _now()
            self.motion.follow(self.last_touch, .5 + (e.X-self.form.Width/2)/self.size, e.Y/self.size)

    def _up(self, sender, e):
        from System.Windows.Forms import MouseButtons
        if e.Button != MouseButtons.Right or self.motion.kind != "hold":
            return
        self._move(sender, e)
        t = _now()
        self.motion.release(t)
        self.form.Capture = False
        self.last_touch = t
        if t >= self._next_pet:
            self._next_pet = t + .5
            self._earn("pet")
        self.render()

    def _down(self, sender, e):
        from System.Windows.Forms import MouseButtons  # noqa
        if e.Button == MouseButtons.Right:
            self.last_touch = _now()
            self.sleeping, self.face = False, None
            self._press_origin = self.form.Left + (self.form.Width - self.size) // 2
            self.motion.press(self.last_touch, (self.form.Left + e.X - self._press_origin) / self.size,
                              e.Y / self.size)
            self.form.Capture = True
            self.render()
            return
        if e.Button != MouseButtons.Left or self.motion.kind == "hold":
            return
        self.last_touch = _now()
        self.sleeping = False
        user = ctypes.windll.user32
        before = (self.form.Left, self.form.Top)
        prev = self.face
        self.set_face("wow", 0)
        user.ReleaseCapture()
        user.SendMessageW(ctypes.c_void_p(self.form.Handle.ToInt64()), 0xA1, 2, 0)   # 제목줄을 잡은 것처럼 → 끌기
        after = (self.form.Left, self.form.Top)
        if abs(after[0] - before[0]) + abs(after[1] - before[1]) < 4:
            self.set_face(prev if prev != "wow" else None, 0)
            self.on_click()
        else:   # 옮겨 주면 어지러워하다가 웃기
            self.set_face(_pick(["dizzy", "squint", "sweat"]), 1300)

    # ── 우클릭 메뉴: 접은 채로 같이 놀기 ──
    def say(self, text, sec=3.5):
        self.say_text, self.say_until = text, _now() + sec
        self._last_frame = None

    def pop(self, ch="♥", rgb=(255, 92, 147), n=4):
        t = _now()
        for i in range(n):
            self.parts.append((ch, rgb, _rand(.15, .85), t + i * .12))

    def _earn(self, *reasons):
        def run():
            try:
                from . import game
                for r in reasons:
                    res = game.earn(r)
                    if res.get("level_up"):
                        _ui(lambda: (self.say(f"레벨 업! Lv.{res['lv']} {res['title']}", 5), self.set_face("star", 3000),
                                     self.pop("★", (255, 213, 74), 8)))
                w = STATE.get("widget")
                if w is not None:
                    w.evaluate_js("window.Game && Game.reload && Game.reload()")
            except Exception as e:
                config.log(f"별사탕 실패: {e}")
        threading.Thread(target=run, daemon=True).start()

    def _menu(self):
        from System.Drawing import Font, FontStyle, Point
        from System.Windows.Forms import ContextMenuStrip, Cursor, ToolStripMenuItem, ToolStripSeparator
        m = ContextMenuStrip()
        m.Font = Font("맑은 고딕", 10.0)
        m.ShowImageMargin = False

        def item(text, fn, parent=None):
            it = ToolStripMenuItem(text)
            it.Click += lambda s, e: fn()
            (parent.DropDownItems if parent is not None else m.Items).Add(it)
            return it

        item("💕  쓰다듬기", self.pet)
        rps = item("✊  가위바위보", lambda: None)
        for hand in ("바위", "가위", "보"):
            item({"바위": "✊ 바위", "가위": "✌ 가위", "보": "🖐 보"}[hand], lambda h=hand: self.rps(h), rps)
        item("🍱  점심 뭐 먹지?", self.lunch)
        item("💪  힘내라 한마디", self.cheer)
        item("🎵  노래 불러 줘", self.sing)
        item("☀  깨우기" if self.sleeping or self.face == "sleep" else "😴  낮잠 재우기", self.nap)
        m.Items.Add(ToolStripSeparator())
        item("🔮  오늘의 운세", lambda: self.open_play("fortune"))
        item("☕  커피 내기", lambda: self.open_play("coffee"))
        item("🔤  끝말잇기", lambda: self.open_play("word"))
        item("🙆  1분 스트레칭", lambda: self.open_play("stretch"))
        item("💜  모아 키우기 (상점·옷장)", lambda: self.open_play("shop"))
        m.Items.Add(ToolStripSeparator())
        item("⬜  펼치기", self.on_click)
        m.Closed += lambda s, e: self.face == "shiny" and self.set_face(None, 0)
        m.Show(Cursor.Position)

    def pet(self):
        self.last_touch = _now()
        self.sleeping, self.face = False, None
        self.motion.press(self.last_touch, .5, .25)
        self.motion.release(self.last_touch)
        self.render()
        self._earn("pet")

    def rps(self, me):
        mo = _pick(["바위", "가위", "보"])
        beat = {"바위": "가위", "가위": "보", "보": "바위"}
        if me == mo:
            self.set_face("sweat", 2200)
            self.say(f"모아도 {mo}! 비겼다")
            self._earn("game")
        elif beat[me] == mo:
            self.set_face(_pick(["cry", "pout"]), 2600)
            self.say(f"모아는 {mo}… 졌어요ㅠ")
            self.pop("•", (124, 199, 255), 3)
            self._earn("game", "win")
        else:
            self.set_face(_pick(["star", "bleh", "smug"]), 2600)
            self.say(f"모아는 {mo}! 제가 이겼다")
            self.pop("★", (255, 213, 74), 4)
            self._earn("game")

    MENU = ["김치찌개", "된장찌개", "제육볶음", "순대국", "돈까스", "짜장면", "짬뽕", "칼국수", "비빔밥", "부대찌개", "쌀국수", "초밥",
            "햄버거", "국밥", "마라탕", "김밥+라면", "닭갈비", "생선구이", "카레", "우동", "순두부찌개", "갈비탕", "백반", "냉면",
            "쭈꾸미볶음", "덮밥", "감자탕", "보쌈", "파스타"]

    def lunch(self):
        self.set_face("shiny", 0)
        self.spin = {"until": _now() + 1.8, "final": _pick(self.MENU)}

    def cheer(self):
        line = _pick(["오늘도 잘하고 있어요!", "조금만 더 힘내요!", "제가 응원할게요!", "쉬는 것도 일이에요", "끝내는 게 이기는 거예요",
                      "당신 덕분에 굴러가요"])
        self.set_face(_pick(["love", "star", "squint"]), 2600)
        self.say(line)
        self.pop("★", (255, 213, 74), 4)
        self._earn("talk")

    def sing(self):
        self.set_face("cat", 3200)
        self.say(_pick(["랄라~ 룰루~", "메일이 왔어요~ 랄라", "오늘도 퇴근을 향해~", "흥얼흥얼~"]))
        self.pop("♪", (157, 146, 255), 6)

    def nap(self):
        if self.sleeping or self.face == "sleep":
            self.sleeping = False
            self.set_face("wow", 900)
            self.say("잘 잤다! 다시 일해요")
        else:
            self.sleeping = True
            self.set_face("yawn", 1500)
            self.say("하암… 잠깐만 잘게요", 2.5)
            self.last_touch = _now() - 6 * 60   # 하품 끝나면 바로 잠
            self.pop("z", (157, 146, 255), 3)

    def open_play(self, what):
        """위젯이 필요한 놀이는 펼쳐서 바로 그 놀이를 연다."""
        def run():
            Api().expand()
            w = STATE.get("widget")
            if w is not None:
                js = "Play.open(); Play.tab('shop')" if what == "shop" else f"Play.open(); Play.start('{what}')"
                w.evaluate_js(f"setTimeout(() => {{ {js} }}, 150)")
        threading.Thread(target=run, daemon=True).start()

    def render(self):
        """캐릭터 + (새 메일 숫자) + (알림 한 줄)을 그려서 창에 올린다."""
        from System.Drawing import (Bitmap, Brushes, Color, Font, FontStyle, Graphics, GraphicsUnit, Rectangle,
                                    RectangleF, SolidBrush, StringAlignment, StringFormat)
        from System.Drawing.Drawing2D import InterpolationMode, SmoothingMode
        from System.Drawing.Imaging import PixelFormat
        from System.Drawing.Text import TextRenderingHint
        k, n = self.scale, self.size
        t = _now()
        name = self.face or ("blink" if t < self.blink_until else "default")
        pose = self.motion.pose(t)
        self.timer.Interval = 32 if self.motion.kind else 65 if pose else 120
        if pose:
            name = pose.face if pose.face in self.faces else "happy"
        dy = int(round((1 - __import__("math").cos(self.bob / BOB_STEPS * 6.2832)) * 1.6 * k)) if name not in ("sleep",) else 0
        line = self.say_text or self.text
        frame = (pose, name, dy, self.count, line, self.form.Left, self.form.Top, len(self.parts), int(t * 8) if self.parts else 0)
        if frame == self._last_frame:
            return
        self._last_frame = frame
        extra = int(20 * k) if line else 0
        width = max(n, int(170 * k)) if line else n
        pad = int(3 * k)
        bmp = Bitmap(width, n + pad + extra, PixelFormat.Format32bppArgb)
        g = Graphics.FromImage(bmp)
        g.SmoothingMode = SmoothingMode.AntiAlias
        g.InterpolationMode = InterpolationMode.HighQualityBicubic
        g.TextRenderingHint = TextRenderingHint.AntiAliasGridFit
        g.Clear(Color.Transparent)
        x0 = (width - n) // 2
        img = self.faces.get(name) or self.faces.get("default")
        if pose:
            g.TranslateTransform(float(x0 + n*.5), float(n*(.82-pose.lift)))
            g.RotateTransform(float(pose.tilt))
            g.ScaleTransform(float(1 + pose.squash*.55), float(1 - pose.squash))
            g.TranslateTransform(float(-x0 - n*.5), float(-n*.82))
        if img is not None:
            g.DrawImage(img, Rectangle(x0, int(2 * k) - dy, n, n))
        else:
            img = Bitmap(MASCOT)
            g.DrawImage(img, Rectangle(x0, 0, n, n))
            img.Dispose()
        g.ResetTransform()
        sf = StringFormat()
        sf.Alignment = StringAlignment.Center
        sf.LineAlignment = StringAlignment.Center
        if self.count:
            d = int(24 * k)
            brush = SolidBrush(Color.FromArgb(255, 255, 122, 168))
            font = Font("맑은 고딕", float(9 * k), FontStyle.Bold, GraphicsUnit.Point)
            g.FillEllipse(brush, x0 + n - d, 0, d, d)
            g.DrawString(str(min(self.count, 99)), font, Brushes.White, RectangleF(x0 + n - d, 0, d, d), sf)
            font.Dispose()
            brush.Dispose()
        for ch, rgb, xr, t0 in self.parts:   # 떠오르는 하트·별
            age = t - t0
            if age < 0:
                continue
            a = max(0, min(255, int(255 * (1 - age / 1.4))))
            fx = x0 + n * xr - 6 * k
            fy = n * .35 - age * 34 * k
            font = Font("맑은 고딕", float(11 * k), FontStyle.Bold, GraphicsUnit.Point)
            brush = SolidBrush(Color.FromArgb(a, rgb[0], rgb[1], rgb[2]))
            g.DrawString(ch, font, brush, float(fx), float(fy))
            font.Dispose()
            brush.Dispose()
        if line:   # 이모지는 이 글꼴로 못 그리니 뺀다
            import re as _re
            line = _re.sub(r"[^\u0000-\uFFFF]|[\u2300-\u23FF\u2600-\u27BF\uFE0F]", "", line).strip()
        if line:
            r = RectangleF(0, n + pad + 1, width, extra - 2)
            brush = SolidBrush(Color.FromArgb(235, 255, 122, 168) if self.say_text else Color.FromArgb(235, 108, 92, 242))
            font = Font("맑은 고딕", float(8 * k), FontStyle.Bold, GraphicsUnit.Point)
            g.FillRectangle(brush, r)
            g.DrawString(line[:18], font, Brushes.White, r, sf)
            font.Dispose()
            brush.Dispose()
        sf.Dispose()
        g.Dispose()
        self._push(bmp)
        bmp.Dispose()

    def _push(self, bmp):
        from System.Drawing import Color
        gdi, user = ctypes.windll.gdi32, ctypes.windll.user32
        gdi.CreateCompatibleDC.restype = ctypes.c_void_p
        gdi.SelectObject.restype = ctypes.c_void_p
        gdi.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        gdi.DeleteObject.argtypes = [ctypes.c_void_p]
        gdi.DeleteDC.argtypes = [ctypes.c_void_p]
        user.GetDC.restype = ctypes.c_void_p
        user.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]

        class PT(ctypes.Structure):
            _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]

        class SZ(ctypes.Structure):
            _fields_ = [("cx", ctypes.c_long), ("cy", ctypes.c_long)]

        class BLEND(ctypes.Structure):
            _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_byte)]

        screen = user.GetDC(None)
        mem = gdi.CreateCompatibleDC(ctypes.c_void_p(screen))
        hbmp = ctypes.c_void_p(bmp.GetHbitmap(Color.FromArgb(0)).ToInt64())
        old = gdi.SelectObject(ctypes.c_void_p(mem), hbmp)
        size = SZ(bmp.Width, bmp.Height)
        src = PT(0, 0)
        pos = PT(self.form.Left, self.form.Top)
        blend = BLEND(0, 0, 255, 1)   # AC_SRC_OVER, 불투명도 255, AC_SRC_ALPHA
        user.UpdateLayeredWindow(ctypes.c_void_p(self.form.Handle.ToInt64()), ctypes.c_void_p(screen), ctypes.byref(pos),
                                 ctypes.byref(size), ctypes.c_void_p(mem), ctypes.byref(src), 0, ctypes.byref(blend), 2)
        gdi.SelectObject(ctypes.c_void_p(mem), ctypes.c_void_p(old))
        gdi.DeleteObject(hbmp)
        gdi.DeleteDC(ctypes.c_void_p(mem))
        user.ReleaseDC(None, ctypes.c_void_p(screen))

    def show_at(self, x, y):
        self.form.Left, self.form.Top = int(x), int(y)
        self.render()
        self.form.Show()
        self.render()

    def hide(self):
        self.form.Hide()


def _ui(fn):
    """위젯 창의 UI 스레드에서 실행하고 결과를 돌려준다."""
    from System import Action  # noqa
    form = STATE["widget"].native
    box = {}

    def run():
        try:
            box["v"] = fn()
        except Exception as e:
            box["e"] = e
    form.Invoke(Action(run))
    if "e" in box:
        raise box["e"]
    return box.get("v")


HOME_LEFT, HOME_BOTTOM = 14, 47   # 처음 자리: 화면 왼쪽 아래 (작업 표시줄 위로 47px)


def _lower_half(left, top, height):
    """창 가운데가 그 화면 아래쪽 절반이면 True → 아래 모서리에 맞춰 접고 편다."""
    from System.Drawing import Point  # noqa
    from System.Windows.Forms import Screen  # noqa
    wa = Screen.FromPoint(Point(int(left) + 10, int(top + height / 2))).WorkingArea
    return top + height / 2 > wa.Top + wa.Height / 2


def _place_home():
    """켰을 때 위젯을 화면 왼쪽 아래에."""
    from System.Windows.Forms import Screen  # noqa
    f = STATE["widget"].native
    wa = Screen.PrimaryScreen.WorkingArea
    f.Left = wa.Left + HOME_LEFT
    f.Top = max(wa.Top, wa.Bottom - HOME_BOTTOM - f.Height)


def _mini():
    if STATE.get("mini") is None:
        w = STATE["widget"]
        # 작게 접힌 아이콘은 항상 맨 앞 (펼친 위젯만 📌 설정을 따른다)
        STATE["mini"] = MiniIcon(w.native, lambda: threading.Thread(target=Api().expand, daemon=True).start(), True)
        if STATE.get("faces"):
            STATE["mini"].set_faces(STATE["faces"])
    return STATE["mini"]


def _dpi(form):
    """창의 실제 배율 (DeviceDpi 는 96 으로 나올 때가 있어 윈도우에 직접 묻는다)."""
    try:
        d = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(form.Handle.ToInt64()))
        if d:
            return d / 96.0
    except Exception:
        pass
    return form.DeviceDpi / 96.0


def _beside_widget(width, height, room=True):
    """위젯(접혀 있으면 캐릭터) 바로 오른쪽 자리. 옆에 자리가 없으면: 위젯이 항상 위일 때만 캐릭터로 접고 그 옆에,
    아니면 화면 오른쪽에 맞춰 연다 (새 창이 위젯 앞에 오므로). 반환: 논리 좌표 (x, y, w, h)."""
    fit_only = True   # 위젯은 접지 않는다 (옆자리가 없으면 화면 오른쪽에 맞춰 연다)

    def calc():
        from System.Windows.Forms import Screen  # noqa
        f = STATE["widget"].native
        sc = _dpi(f)
        m = STATE.get("mini")
        a = m.form if (STATE.get("mode") == "mini" and m is not None and m.form.Visible) else f
        wa = Screen.FromHandle(a.Handle).WorkingArea
        x = a.Left + a.Width + GAP * sc
        avail = wa.Right - x - 10 * sc
        if avail < 900 * sc:
            if fit_only:   # 옆자리가 없으면 화면 오른쪽에 맞춰 연다 (위젯과 겹쳐도 새 창이 앞에 옴)
                wp = min(width * sc, wa.Width - 20 * sc)
                hp = min(height * sc, wa.Height - 60 * sc)
                x = wa.Right - wp - 10 * sc
                y = max(wa.Top + 10 * sc, min(a.Top, wa.Bottom - hp - 10 * sc))
                return int(x / sc), int(y / sc), int(wp / sc), int(hp / sc)
            return None
        wp = min(width * sc, avail)
        hp = min(height * sc, wa.Height - 60 * sc)
        y = min(a.Top, wa.Bottom - hp - 10 * sc)
        y = max(wa.Top + 10 * sc, y)
        return int(x / sc), int(y / sc), int(wp / sc), int(hp / sc)
    try:
        pos = _ui(calc)
        if pos is None and room and STATE.get("mode") == "open":
            STATE["widget"].evaluate_js("collapse()")
            for _ in range(20):
                time.sleep(0.1)
                if STATE.get("mode") == "mini":
                    break
            time.sleep(0.2)
            pos = _ui(calc)
        return pos
    except Exception as e:
        config.log(f"창 자리 계산 실패: {e}")
        return None

STATE = {"widget": None, "mail": None, "port": 8765, "mode": "open"}
_open_lock = threading.RLock()   # 창 열기는 한 번에 하나씩 (타일을 연달아 눌러도 창이 두 개 뜨지 않게)
_opened_at = {}
OPEN_GAP = 2.5


def _opening(key, wait=False):
    """그 창을 방금 만들어 아직 뜨는 중인지. wait 면 (전할 것이 있는 부름) 다 뜰 때까지 기다렸다가 아니라고 답한다."""
    left = OPEN_GAP - (time.time() - _opened_at.get(key, 0))
    if left <= 0 or STATE.get(key) is None:
        return False
    if not wait:
        return True
    time.sleep(left)
    return False


def _quiet_js(w, code):
    try:
        w.evaluate_js(code)
    except Exception as e:
        config.log(f"창에 전하지 못함 ({type(e).__name__})")


def _make_room(win, delay=0.6):
    """메일·브리핑·회의 창이 위젯에 가려지면(위젯은 항상 위) 위젯을 캐릭터로 접어 길을 비킨다."""
    return   # 위젯을 접지 않기로 함 (2026-12-16 사용자 요청)

    def go():
        time.sleep(delay)
        try:
            wd = STATE.get("widget")
            if wd is None or win is None or STATE.get("mode") != "open" or not wd.on_top:
                return   # 위젯이 항상 위가 아니면 새 창이 앞에 오므로 접을 필요 없음
            ax, ay, aw, ah = wd.x, wd.y, wd.width, wd.height
            bx, by, bw, bh = win.x, win.y, win.width, win.height
            ox = min(ax + aw, bx + bw) - max(ax, bx)
            oy = min(ay + ah, by + bh) - max(ay, by)
            if ox > 40 and oy > 40:
                wd.evaluate_js("collapse()")
        except Exception as e:
            config.log(f"창 자리 비키기 실패: {e}")
    threading.Thread(target=go, daemon=True).start()


def _set_icon(win):
    """창 제목줄·작업 표시줄에 모아 아이콘."""
    try:
        from System import Action  # noqa: pythonnet
        from System.Drawing import Icon
        form = win.native
        if form is None:
            return
        form.Invoke(Action(lambda: setattr(form, "Icon", Icon(ICON))))
    except Exception as e:
        config.log(f"아이콘 설정 실패: {e}")


class Api:
    """위젯 화면(JS)에서 부르는 기능: window.pywebview.api.이름()"""

    # ── 위젯 모양 ──
    def collapse(self):
        w = STATE["widget"]
        STATE["mode"] = "mini"
        try:   # 위젯 왼쪽 위 자리에 캐릭터만 띄우고 위젯은 숨김
            f = w.native

            def go():
                x, y = f.Left, f.Top
                low = _lower_half(f.Left, f.Top, f.Height)
                m = _mini()
                m.count, m.text = STATE.get("badge", 0), STATE.get("peek", "")
                task, since = STATE.get("work_pose", ("", 0))
                if _now() - since < 10 and task in ("study", "typing", "minutes"):
                    m.motion.working(_now(), task)
                m.show_at(x, y)
                if low:   # 위젯 아래 모서리 자리에 캐릭터
                    m.form.Top = y + f.Height - m.form.Height
                    m.render()
                f.Hide()
            _ui(go)
        except Exception as e:
            config.log(f"접기 실패: {e}")
        return True

    def mini_shape(self, count=0, text=""):
        """접은 상태에서 새 메일 숫자·알림 줄이 바뀔 때."""
        mail = int(count or 0) > STATE.get("badge", 0) or (str(text).startswith("📮") and text != STATE.get("peek"))
        more = mail or (text and text != STATE.get("peek"))
        STATE["badge"], STATE["peek"] = int(count or 0), str(text or "")
        if STATE.get("mini") is not None:
            def go():
                m = STATE["mini"]
                m.count, m.text = STATE["badge"], STATE["peek"]
                m._last_frame = None
                if more:
                    m.sleeping = False
                    m.last_touch = _now()
                    if mail and m.form.Visible:
                        m.motion.mail(m.last_touch)
                    m.set_face("wow", 1500)
                elif m.form.Visible:
                    m.render()
            _ui(go)
        return True

    def work_pose(self, name=""):
        """표정 이름만 받는다. 메일이나 파일 정보는 주고받지 않는다."""
        from .moa_motion import Motion
        if not isinstance(name, str) or (name and name not in Motion.WORK):
            return False
        STATE["work_pose"] = (name, _now())
        def update():
            m = STATE.get("mini")
            if m is not None:
                m.motion.working(_now(), name)
                if name:
                    m.sleeping, m.face, m.last_touch = False, None, _now()
                if m.form.Visible:
                    m.render()
        if STATE.get("mini") is not None:
            _ui(update)
        return True

    def mini_faces(self, pngs):
        """위젯 JS 가 그린 표정 그림들(꾸민 모습 포함)을 접은 캐릭터에 넘김."""
        STATE["faces"] = pngs
        if STATE.get("mini") is not None:
            _ui(lambda: STATE["mini"].set_faces(pngs))
        return True

    def mini_face(self, name, ms=1800):
        """접은 상태에서 표정 하나 (예: 메일 왔을 때)."""
        if STATE.get("mini") is not None:
            _ui(lambda: STATE["mini"].set_face(name, ms))
        return True

    def expand(self):
        w = STATE["widget"]
        STATE["mode"] = "open"
        try:   # 캐릭터가 있던 자리에서 위젯 펼치기
            def go():
                f = w.native
                m = STATE.get("mini")
                if m is not None and m.form.Visible:
                    f.Left = m.form.Left
                    if _lower_half(m.form.Left, m.form.Top, m.form.Height):   # 캐릭터 아래 모서리에 맞춰 위로 펼치기
                        f.Top = m.form.Top + m.form.Height - f.Height
                    else:
                        f.Top = m.form.Top
                    m.hide()
                f.Show()
                f.Activate()
            _ui(go)
            w.evaluate_js("document.body.classList.remove('mini')")
        except Exception as e:
            config.log(f"펼치기 실패: {e}")
        return True

    def resize_start(self, edge="br"):
        """위젯 가장자리를 잡고 끌어 크기 조절 (윈도우 기본 크기 조절을 그대로 씀). 끝나면 크기를 기억."""
        hit = {"l": 10, "r": 11, "t": 12, "tl": 13, "tr": 14, "b": 15, "bl": 16, "br": 17}.get(edge, 17)
        def go():
            f = STATE["widget"].native
            u = ctypes.windll.user32
            u.ReleaseCapture()
            u.SendMessageW(ctypes.c_void_p(f.Handle.ToInt64()), 0x00A1, hit, 0)   # WM_NCLBUTTONDOWN → 끌기가 끝나면 돌아옴
            return (f.Width, f.Height)
        try:
            w, h = _ui(go)
            config.save({"widget_size": [int(w), int(h)]})
        except Exception as e:
            config.log(f"크기 조절 실패: {e}")
        return True

    def resize_reset(self):
        def go():
            f = STATE["widget"].native
            sc = _dpi(f)
            bottom = f.Top + f.Height
            f.Width, f.Height = int(OPEN_SIZE[0] * sc), int(OPEN_SIZE[1] * sc)
            if _lower_half(f.Left, bottom - 10, 10):
                f.Top = bottom - f.Height
        try:
            _ui(go)
            config.save({"widget_size": None})
        except Exception as e:
            config.log(f"크기 되돌리기 실패: {e}")
        return True

    def toggle_on_top(self):
        w = STATE["widget"]
        w.on_top = not w.on_top
        config.save({"widget_on_top": w.on_top})   # 접힌 아이콘은 이 설정과 상관없이 항상 맨 앞
        return w.on_top

    def quit(self):
        for key in ("mail", "widget"):
            w = STATE.get(key)
            if w is not None:
                try:
                    w.destroy()
                except Exception:
                    pass
        return True

    # ── 프로그램 열기 ──
    def choose_search_folder(self):
        window = STATE.get("mail")
        if not window:
            return ""
        picked = window.create_file_dialog(webview.FileDialog.FOLDER, allow_multiple=False)
        return picked[0] if picked else ""

    def open_mail(self, message=None, settings=False, mail_id=None, tasks=False):
        with _open_lock:
            if _opening("mail", wait=bool(message or settings or mail_id or tasks)):
                return True
            return self._open_mail(message, settings, mail_id, tasks)

    def _open_mail(self, message=None, settings=False, mail_id=None, tasks=False):
        url = f"http://127.0.0.1:{STATE['port']}/"
        w = STATE.get("mail")
        if w is not None:
            try:
                w.restore()
                pos = _beside_widget(1280, 820)
                if pos:
                    w.move(pos[0], pos[1])
                w.show()
                if message:
                    w.evaluate_js(f"send({json.dumps(message)})")
                if mail_id:
                    w.evaluate_js(f"openMail({int(mail_id)})")
                if settings:
                    w.evaluate_js("openSettings()")
                if tasks:
                    w.evaluate_js("MoaTasks.open('today')")
                if not (message or mail_id or settings or tasks):
                    w.evaluate_js("showFolder(curFolder || 'inbox', true)")
                _make_room(w)
                return True
            except Exception:
                STATE["mail"] = None
        q = {}
        if message:      # 보낼 글은 주소에 싣지 않는다: 한 번짜리 표만 싣고 화면이 그 표로 글을 받아 간다
            q["k"] = safe_open.launch_key({"ask": str(message)})
        if settings:
            q["settings"] = "1"
        if mail_id:
            q["open"] = str(int(mail_id))
        if tasks:
            q["tasks"] = "1"
        if q:
            url += "?" + urllib.parse.urlencode(q)
        cfg = config.load()
        pos = _beside_widget(1280, 820)
        kw = dict(x=pos[0], y=pos[1], width=pos[2], height=pos[3]) if pos else dict(width=1280, height=820)
        w = webview.create_window(f"{cfg.get('assistant_name', '모아')} · 메일", url, js_api=self, **kw,   # (통합 검색의 폴더 '찾아보기'가 이 창에서 모아를 부른다)
                                  min_size=(900, 560), background_color="#121419" if _dark() else "#f3f4f7", text_select=True)
        STATE["mail"] = w
        _opened_at["mail"] = time.time()
        w.events.closed += lambda: STATE.update(mail=None)
        w.events.shown += lambda: (_set_icon(w), _make_room(w, 1.0))
        return True

    def open_brief(self):
        w = STATE.get("brief")
        if w is not None:
            try:
                w.restore()
                w.show()
                w.evaluate_js("load()")
                _make_room(w)
                return True
            except Exception:
                STATE["brief"] = None
        pos = _beside_widget(640, 860)
        kw = dict(x=pos[0], y=pos[1], width=640, height=pos[3]) if pos else dict(width=640, height=860)
        w = webview.create_window("아침 브리핑", f"http://127.0.0.1:{STATE['port']}/brief", js_api=self, **kw, min_size=(480, 500), background_color="#15141f" if _dark() else "#f6f5fb", text_select=True)
        STATE["brief"] = w
        w.events.closed += lambda: STATE.update(brief=None)
        w.events.shown += lambda: (_set_icon(w), _make_room(w, 1.0))
        return True

    def open_setup(self):
        """처음 설정 화면 (나중에 내 정보를 고칠 때도 같은 화면)."""
        w = STATE.get("setup")
        if w is not None:
            try:
                w.restore()
                w.show()
                return True
            except Exception:
                STATE["setup"] = None
        w = webview.create_window("모아 · 처음 설정", f"http://127.0.0.1:{STATE['port']}/setup", js_api=self,
                                  width=620, height=820, min_size=(480, 560), background_color="#15141f" if _dark() else "#f6f5fb")
        STATE["setup"] = w
        w.events.closed += lambda: STATE.update(setup=None)
        w.events.shown += lambda: _set_icon(w)
        return True

    def open_meeting(self, autostart=True):
        """회의 창 (녹음 + 메모). autostart 면 열자마자 녹음 시작."""
        with _open_lock:
            if _opening("meeting"):
                return True
            return self._open_meeting(autostart)

    def _open_meeting(self, autostart=True):
        w = STATE.get("meeting")
        if w is not None:
            try:
                w.restore()
                w.show()
                _make_room(w)
                if autostart:   # 창이 이미 열려 있어도 '회의 시작'이면 녹음을 시작한다 (회의 중이면 화면 쪽에서 그냥 둔다)
                    threading.Thread(target=_quiet_js, args=(w, "window.moaStart && window.moaStart()"), daemon=True).start()
                return True
            except Exception:
                STATE["meeting"] = None
        pos = _beside_widget(520, 860)
        kw = dict(x=pos[0], y=pos[1], width=520, height=pos[3]) if pos else dict(width=520, height=860)
        url = f"http://127.0.0.1:{STATE['port']}/meeting" + ("?k=" + safe_open.launch_key({"start": True}) if autostart else "")
        w = webview.create_window("회의 · 모아", url, js_api=self, **kw, min_size=(420, 520),
                                  background_color="#15141f" if _dark() else "#f6f5fb", text_select=True, on_top=False)
        STATE["meeting"] = w
        _opened_at["meeting"] = time.time()
        w.events.closed += lambda: STATE.update(meeting=None)
        w.events.shown += lambda: (_set_icon(w), _make_room(w, 1.0))
        return True

    def meeting_on_top(self, on):
        w = STATE.get("meeting")
        if w is not None:
            w.on_top = bool(on)
        return True

    def new_mail(self, to=""):
        """아웃룩 새 메일 창 (받는 사람만 채움, 보내지 않음)."""
        try:
            app, _ = outlook.connect()
            m = app.CreateItem(0)
            m.To = to or ""
            try:   # 내 서명(명함) 넣기
                from . import signature
                sig = signature.body_html("", "")
                if sig:
                    m.HTMLBody = "<html><body><p><br></p><p><br></p>" + sig + "</body></html>"
                    signature.embed(m)
            except Exception as e:
                config.log(f"서명 넣기 실패: {e}")
            m.Display()
            return True
        except Exception as e:
            config.log(f"새 메일 창 실패: {e}")
            return False

    def open_outlook(self, what="inbox"):
        app, ns = outlook.connect()
        folder = ns.GetDefaultFolder(9 if what == "calendar" else 6)
        folder.Display()
        return True

    def open_path(self, path):
        """위젯 바로가기 열기: 설정에 넣어 둔 바로가기 경로만 연다 (화면이 넘긴 아무 경로나 열지 않는다)."""
        mine = {os.path.normcase(os.path.abspath(config.expand(str(s.get("path") or ""))))
                for s in config.load().get("shortcuts") or [] if isinstance(s, dict) and s.get("path")}
        full = os.path.abspath(config.expand(str(path or "")))
        if path and os.path.normcase(full) in mine and os.path.exists(full):
            os.startfile(full)
            return True
        return False


def show_widget():
    """이미 켜져 있는데 아이콘을 또 눌렀을 때."""
    w = STATE.get("widget")
    if w is None:
        return
    try:
        w.restore()
        w.show()
        if STATE["mode"] == "mini":
            Api().expand()
    except Exception:
        pass


def _voice_hotkey():
    """단축키(기본 Ctrl+Shift+Space): 위젯을 펴고 🎤 녹음 시작 (녹음 중이면 멈춤)."""
    w = STATE.get("widget")
    if w is None:
        return
    try:
        w.restore()
        w.show()
        _ui(lambda: w.native.Activate())   # 앞으로 가져와서 받아 쓴 뒤 Enter 가 바로 먹히게
    except Exception:
        pass
    w.evaluate_js("(document.body.classList.contains('mini') && window.expand && expand()); setTimeout(() => window.voiceToggle && voiceToggle(), 250)")


def _watch():
    """위젯이 켜져 있는 동안 2분마다 새 메일 확인 → (AI 켜져 있으면) 중요도·회의 소집 판단."""
    import time
    import pythoncom
    pythoncom.CoInitialize()
    time.sleep(5)
    next_retry = 0
    while STATE.get("widget") is not None:
        if not config.load().get("setup_done"):   # 처음 설정 전에는 메일함을 읽지 않는다
            time.sleep(5)
            continue
        try:   # 아침 브리핑 시각이 지났는데 아직 없으면 (PC를 늦게 켠 날 등) 여기서 만든다
            if morning.should_run():
                threading.Thread(target=morning.generate, kwargs={"wait": True}, daemon=True).start()
        except Exception as e:
            config.log(f"아침 브리핑 확인 실패: {e}")
        try:
            r = index.scan()
            cfg = config.load()
            if r["added"]:
                from . import contacts
                contacts.build()
                contacts.sync_outlook()
            if (r["added"] or time.monotonic() >= next_retry) and cfg.get("auto_triage") and ai.available():
                # 새 메일이 없어도 누락 건을 재확인하되 서비스 장애 때 2분마다 호출하지 않는다.
                next_retry = time.monotonic() + 900
                t = assistant.triage_pending(days=1)
                for m in t.get("meetings") or []:
                    what = assistant.meeting_notice(m["status"])
                    assistant.toast(f"회의 소집 메일 · {what}",
                                    f"{m['title']} — {m['start']:%m월 %d일 %H:%M}" + (f" · {m['location']}" if m["location"] else ""))
        except Exception as e:
            config.log(f"위젯 메일 확인 실패: {e}")
        time.sleep(120)


def run(port):
    STATE["port"] = port
    try:   # 작업 표시줄에서 파이썬이 아니라 '모아'로 묶이도록
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Moa.Assistant")
    except Exception:
        pass
    cfg = config.load()
    api = Api()
    w = webview.create_window(
        cfg.get("assistant_name", "모아"), f"http://127.0.0.1:{port}/widget",
        js_api=api, width=OPEN_SIZE[0], height=OPEN_SIZE[1], x=14, y=14,
        min_size=MINI_SIZE, frameless=True, easy_drag=False, transparent=False, shadow=True, resizable=False,
        on_top=cfg.get("widget_on_top", True), text_select=False, background_color="#1e1c2e" if _dark() else "#fbfaff")
    STATE["widget"] = w
    def shown():
        _set_icon(w)
        _round_corners(w)
        try:
            def size():   # 크기 조절 하한 + 지난번 크기
                from System.Drawing import Size  # noqa
                f = w.native
                sc = _dpi(f)
                f.MinimumSize = Size(int(290 * sc), int(400 * sc))
                ws = cfg.get("widget_size")
                if ws and len(ws) == 2:
                    from System.Windows.Forms import Screen  # noqa
                    wa = Screen.PrimaryScreen.WorkingArea
                    f.Width, f.Height = min(int(ws[0]), wa.Width), min(int(ws[1]), wa.Height)
            _ui(size)
        except Exception as e:
            config.log(f"위젯 크기 맞추기 실패: {e}")
        try:
            _ui(_place_home)
        except Exception as e:
            config.log(f"처음 자리 잡기 실패: {e}")
    w.events.shown += shown
    threading.Thread(target=_watch, daemon=True).start()
    from . import voice
    threading.Thread(target=voice.hotkey_loop, args=(_voice_hotkey,), daemon=True).start()
    storage = os.path.join(config.DATA_DIR, "webview")
    os.makedirs(storage, exist_ok=True)
    webview.start(private_mode=False, storage_path=storage)
