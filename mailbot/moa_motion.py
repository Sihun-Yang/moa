"""접힌 모아의 손짓과 표정. 시각은 초, 좌표는 캐릭터 너비 기준."""
from math import sin, pi, exp
from typing import NamedTuple


class Pose(NamedTuple):
    face: str
    tilt: float = 0
    squash: float = 0
    lift: float = 0


class Motion:
    WORK = {"study", "typing", "minutes", "alarm", "parcel", "clock", "done",
            "coffee", "bag", "monday", "dance"}

    def __init__(self):
        self.work = ""
        self.work_until = 0
        self.work_start = 0
        self.kind = ""
        self.start = 0
        self.last_tap = -10
        self.chain = 0
        self.pull = 0
        self.side = 1
        self.queued = False
        self.gaze_until = 0
        self.gaze = None

    def working(self, t, name):
        if name and name not in self.WORK:
            return
        if name != self.work:
            self.work_start = t
        self.work = name
        self.work_until = t + (12 if name in ("study", "typing", "minutes") else 2.45)

    def _work_pose(self, t):
        if not self.work or t >= self.work_until:
            self.work = ""
            return None
        age = t - self.work_start
        name = self.work
        step = int(age * (5 if name == "typing" else 2.6)) % 2
        if name == "done":
            return Pose("taDa" if age < 1.4 else "grin", 6*sin(10*age), 0, .06*abs(sin(6*age)))
        if name == "dance":
            return Pose("taDa" if step else "cat", 9*sin(9*age), .03, .05*abs(sin(9*age)))
        if name == "monday":
            return Pose("yawn" if age < 1 else "coffee1", 5*sin(age*3))
        return Pose(name + str(step), (6 if name in ("clock","alarm","parcel") else 2)*sin(age*8),
                    .04 if name == "parcel" else 0, .012*step)

    def follow(self, t, x, y):
        """창 위치를 고정하고 작은 창 안에서만 시선과 고개를 움직인다."""
        if self.kind or not (0 <= x <= 1 and 0 <= y <= 1):
            return
        dx = -1 if x < .41 else 1 if x > .59 else 0
        dy = -1 if y < .42 else 1 if y > .63 else 0
        self.gaze = Pose(f"look{dx+1}{dy+1}", 5*dx, .02*dy, -.018*dy)
        self.gaze_until = t + .85

    def wake(self, t):
        if not self.kind or self.kind == "doze":
            self.kind, self.start = "wake", t

    def doze(self, t):
        if not self.kind:
            self.kind, self.start = "doze", t

    def press(self, t, x, y):
        self.queued |= self.kind == "mail"
        self.kind, self.start = "hold", t
        self.x, self.y, self.pull = x, y, 0
        self.side = -1 if x < .5 else 1

    def move(self, x):
        if self.kind == "hold":
            self.pull = max(-1, min(1, (x - self.x) * 3.6))

    def release(self, t):
        if self.kind != "hold":
            return False
        if abs(self.pull) >= .22:
            self.kind = "spring"
            self.side = 1 if self.pull > 0 else -1
        elif t - self.start >= .48:
            self.kind = "peek"
        elif self.y >= .69:
            self.kind, self.chain = "snack", 0
        else:
            self.chain = self.chain % 3 + 1 if t - self.last_tap < .78 else 1
            self.last_tap = t
            self.kind = ("pat" if self.y < .47 else "tap", "wiggle", "peek")[self.chain - 1]
        self.start = t
        return True

    def mail(self, t):
        if self.kind == "doze":
            self.kind = ""
        if self.kind and self.kind != "mail":
            self.queued = True
        elif self.kind != "mail":
            self.kind, self.start = "mail", t

    def pose(self, t):
        a = max(0, t - self.start)
        k = self.kind
        if k == "mail" and self.work in ("alarm","parcel") and t < self.work_until:
            return self._work_pose(t)
        if not k:
            return self._work_pose(t) or (self.gaze if t < self.gaze_until else None)
        if k == "hold":
            if abs(self.pull) >= .22:
                p = abs(self.pull)
                step = "1" if p < .33 else "1b" if p < .46 else "2" if p < .62 else "2b" if p < .81 else "3"
                return Pose(("left" if self.pull < 0 else "right") + step,
                            9 * self.pull, .035 * abs(self.pull))
            if a >= .48:
                return Pose("peekOne" if a % 1.6 > 1.26 else "hide", 4*sin(5*a), .055)
            return Pose("squint", self.side*4, min(.115, a*.8))
        if a >= {"mail":2.15, "snack":2.2, "doze":2.6}.get(k, 1.42):
            self.kind = ""
            if self.queued:
                self.queued = False
                self.mail(t)
                return self.pose(t)
            return self._work_pose(t)
        if k == "snack":
            face = ("cookie" if a < .47 else "bite" if a < .88 else
                    ("puff" if int(a*6)%2 else "munch") if a < 1.8 else "grin")
            return Pose(face, 5*sin(6*a), .04+.04*sin(19*a), .012*sin(19*a))
        if k == "doze":
            return Pose("yawn" if a < 1.12 else "sleep", 9*sin(a*pi/2.6), .055*sin(a*pi/2.6))
        if k == "wake":
            hop = sin(pi*min(1, max(0, (a-.14)/.42)))
            return Pose("blink" if a < .14 else "wow" if a < .6 else "shy" if a < 1 else "wink",
                        8*sin(a*9)*exp(-a), .09 if a < .14 else -.04*hop, .068*hop)
        if k == "mail":
            hop = max(0, sin(a*3*pi)) * exp(-1.5*a)
            return Pose("wow" if a < .19 else "post" if a < 1.62 else "postWink",
                        -6*sin(7*a)*exp(-a), -.055*hop, .09*hop)
        if k == "spring":
            if a < .12:
                remaining = abs(self.pull)*(1-a/.12)
                if remaining >= .22:
                    step = "2b" if remaining >= .62 else "1b" if remaining >= .33 else "1"
                    return Pose(("left" if self.side < 0 else "right")+step, 9*self.side*remaining, .04)
            s = self.side * exp(-4.2*a) * sin(19*a + 1.6)
            return Pose("wow" if a < .19 else "dizzy" if a < .54 else "grin",
                        15*s, .10*abs(s))
        if k == "peek":
            hop = sin(pi*min(1, max(0, (a-.34)/.46)))
            return Pose("hide" if a < .16 else "peekOne" if a < .34 else "taDa" if a < .95 else "grin",
                        -7 if a < .34 else 7*sin(a*7), .08 if a < .34 else -.045*hop, .09*hop)
        if k == "wiggle":
            return Pose("cat" if a < .62 else "kiss", 13*sin(15*a)*exp(-1.6*a), .055*abs(sin(12*a)))
        if k == "pat":
            return Pose("squint" if a < .42 else "snuggle", 8*sin(a*5), .07*abs(sin(a*6)))
        return Pose("pout" if a < .24 else "grin" if a < .89 else "wink",
                    self.side*13*exp(-2*a)*sin(9*a+1), .105*exp(-4*a)*sin(15*a+1.5))
