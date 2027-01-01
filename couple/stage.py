"""The 3D world: two original chibi characters, their living room and the props.

Everything is built from code (no .blend files). `Stage.pose(state)` puts the whole scene in
the state for one frame, so animation is just a function of time.
"""
from __future__ import annotations

import math
import random

import bpy
from mathutils import Vector

from reels.config import ASSETS

HEAD = Vector((1.0, 0.92, 0.95))  # head ellipsoid radii; the face looks towards -Y
FONT = ASSETS / "fonts" / "ArchivoBlack-Regular.ttf"
TABLE_TOP = 1.02
FRIES_AT = Vector((0.0, -2.3, TABLE_TOP))

COL = dict(
    wall="#E9B9A0", wall_low="#D99E86", floor="#B9794F", rug="#F6E3C5", couch="#2F7F86",
    couch_dark="#276C73", wood="#8A5533", wood_dark="#6B3F25", cream="#FFF3DD", gold="#E8A93B",
    leaf="#4F8F5B", pot="#F2F0EA", black="#17131A", white="#FFFFFF", fry="#F7C544", fry_dark="#E9A92C",
    red="#E2483D", box="#E2483D", heart="#F0476A", lamp="#FFE2A3",
    her_skin="#A9683F", her_hair="#3A1C18", her_top="#F4B52E", her_leg="#5B4B8A", her_blush="#D9604F",
    him_skin="#F2BE97", him_hair="#B4552A", him_top="#4C8C6B", him_leg="#33405E", him_blush="#EF8F7A",
    shoe="#FFF8EC",
)


def lin(hexcol: str):
    v = [int(hexcol[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    return tuple(c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in v) + (1.0,)


_mats: dict = {}


def mat(name: str, rough=0.55, emit=0.0):
    key = (name, rough, emit)
    if key not in _mats:
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        b = m.node_tree.nodes["Principled BSDF"]
        b.inputs["Base Color"].default_value = lin(COL[name])
        b.inputs["Roughness"].default_value = rough
        b.inputs["Specular IOR Level"].default_value = 0.25
        if emit:
            b.inputs["Emission Color"].default_value = lin(COL[name])
            b.inputs["Emission Strength"].default_value = emit
        _mats[key] = m
    return _mats[key]


def _link(obj, parent=None):
    bpy.context.scene.collection.objects.link(obj)
    if parent:
        obj.parent = parent
    return obj


def mesh(name, verts, faces, material, parent=None, smooth=True, mats=None, idx=None):
    me = bpy.data.meshes.new(name)
    me.from_pydata(verts, [], faces)
    for m in (mats or [material]):
        me.materials.append(m)
    for i, p in enumerate(me.polygons):
        p.use_smooth = smooth
        if idx:
            p.material_index = idx[i]
    me.update()
    return _link(bpy.data.objects.new(name, me), parent)


def ball(material, r=(1, 1, 1), loc=(0, 0, 0), parent=None, seg=32, name="ball"):
    r = (r, r, r) if isinstance(r, (int, float)) else r
    rings = seg // 2
    v = [(0, 0, 1)]
    for i in range(1, rings):
        a = math.pi * i / rings
        v += [(math.sin(a) * math.cos(2 * math.pi * j / seg), math.sin(a) * math.sin(2 * math.pi * j / seg), math.cos(a))
              for j in range(seg)]
    v.append((0, 0, -1))
    f = [(0, 1 + j, 1 + (j + 1) % seg) for j in range(seg)]
    for i in range(rings - 2):
        a, b = 1 + i * seg, 1 + (i + 1) * seg
        f += [(a + j, b + j, b + (j + 1) % seg, a + (j + 1) % seg) for j in range(seg)]
    a = 1 + (rings - 2) * seg
    f += [(a + j, len(v) - 1, a + (j + 1) % seg) for j in range(seg)]
    o = mesh(name, v, f, material, parent)
    o.scale, o.location = r, loc
    return o


def box(material, size, loc, bevel=0.05, parent=None, rot=(0, 0, 0), name="box"):
    x, y, z = (s / 2 for s in size)
    v = [(-x, -y, -z), (x, -y, -z), (x, y, -z), (-x, y, -z), (-x, -y, z), (x, -y, z), (x, y, z), (-x, y, z)]
    f = [(0, 3, 2, 1), (4, 5, 6, 7), (0, 1, 5, 4), (1, 2, 6, 5), (2, 3, 7, 6), (3, 0, 4, 7)]
    o = mesh(name, v, f, material, parent)
    if bevel:
        b = o.modifiers.new("b", "BEVEL")
        b.width, b.segments = bevel, 4
    o.location, o.rotation_euler = loc, rot
    return o


def loft(material, rings, parent=None, seg=40, power=3.0, name="loft"):
    """Stack of rounded-square rings: (z, half_width, half_depth)."""
    v, f = [], []
    for z, hw, hd in rings:
        for j in range(seg):
            a = 2 * math.pi * j / seg
            c, s = math.cos(a), math.sin(a)
            v.append((math.copysign(abs(c) ** (2 / power), c) * hw, math.copysign(abs(s) ** (2 / power), s) * hd, z))
    for i in range(len(rings) - 1):
        a, b = i * seg, (i + 1) * seg
        f += [(a + j, a + (j + 1) % seg, b + (j + 1) % seg, b + j) for j in range(seg)]
    f += [tuple(reversed(range(seg))), tuple(range((len(rings) - 1) * seg, len(rings) * seg))]
    return mesh(name, v, f, material, parent)


class Tube:
    """A round-capped tube through a few points, re-posable every frame."""

    def __init__(self, material, radius, n, parent=None, name="tube", caps=True):
        cu = bpy.data.curves.new(name, "CURVE")
        cu.dimensions, cu.bevel_depth, cu.bevel_resolution, cu.use_fill_caps = "3D", radius, 5, True
        cu.materials.append(material)
        self.sp = cu.splines.new("POLY")
        self.sp.points.add(n - 1)
        self.obj = _link(bpy.data.objects.new(name, cu), parent)
        self.caps = [ball(material, radius, parent=parent, seg=16) for _ in range(2)] if caps else []

    def set(self, pts):
        for p, q in zip(self.sp.points, pts):
            p.co = (*q, 1)
        if self.caps:
            self.caps[0].location, self.caps[1].location = pts[0], pts[-1]
        self.obj.data.update_tag()

    def hide(self, h):
        for o in (self.obj, *self.caps):
            o.hide_render = h


def bez(a, b, c, n):
    return [(1 - t) ** 2 * a + 2 * t * (1 - t) * b + t * t * c for t in (i / (n - 1) for i in range(n))]


def on_head(az, el, k=1.0):
    """Point on the head surface. az: + is the viewer's right, el: + is up (degrees)."""
    a, e = math.radians(az), math.radians(el)
    return Vector((HEAD.x * math.sin(a) * math.cos(e), -HEAD.y * math.cos(a) * math.cos(e), HEAD.z * math.sin(e))) * k


def aim(obj, az, el, roll=0.0):
    p = on_head(az, el)
    n = Vector((p.x / HEAD.x ** 2, p.y / HEAD.y ** 2, p.z / HEAD.z ** 2)).normalized()
    q = n.to_track_quat("-Y", "Z")
    obj.rotation_mode = "QUATERNION"
    from mathutils import Quaternion
    obj.rotation_quaternion = q @ Quaternion((0, 1, 0), roll)


# Every mood is a small set of face numbers; the animator blends between them.
MOODS = {
    #            brow lift, brow tilt (+ angry), mouth curve (+ smile), mouth width, eye open, eye size, closed (1 happy, -1 asleep)
    "happy":      dict(lift=3, tilt=0, curve=7, width=13, open=1.0, size=1.0, closed=0),
    "content":    dict(lift=4, tilt=0, curve=8, width=13, open=1.0, size=1.0, closed=1),
    "flat":       dict(lift=-1, tilt=0, curve=0, width=10, open=0.85, size=1.0, closed=0),
    "annoyed":    dict(lift=-4, tilt=5, curve=-2, width=10, open=0.7, size=1.0, closed=0),
    "suspicious": dict(lift=-3, tilt=3, curve=-1, width=9, open=0.5, size=1.0, closed=0),
    "dread":      dict(lift=6, tilt=-7, curve=-6, width=11, open=1.12, size=0.92, closed=0),
    "pleading":   dict(lift=6, tilt=-7, curve=3, width=7, open=1.18, size=1.28, closed=0),
    "asleep":     dict(lift=2, tilt=0, curve=3, width=7, open=1.0, size=1.0, closed=-1),
    "creepy":     dict(lift=7, tilt=0, curve=10, width=17, open=1.2, size=1.1, closed=0),
    "tempted":    dict(lift=8, tilt=-2, curve=4, width=8, open=1.2, size=1.25, closed=0),
    "shocked":    dict(lift=9, tilt=-2, curve=-3, width=6, open=1.25, size=1.05, closed=0),
    "smug":       dict(lift=1, tilt=2, curve=6, width=11, open=0.6, size=1.0, closed=0),
}


class Character:
    def __init__(self, key: str, x: float):
        self.key, self.x = key, x
        self.root = _link(bpy.data.objects.new(key, None))
        self.root.location = (x, 0.25, 1.35)
        self.neck = _link(bpy.data.objects.new(key + "_neck", None), self.root)
        self.neck.location = (0, 0, 1.35)
        self.head = _link(bpy.data.objects.new(key + "_head", None), self.neck)
        self.head.location = (0, 0, 0.82)
        skin, top, leg = mat(key + "_skin"), mat(key + "_top", 0.8), mat(key + "_leg", 0.8)
        h = self.head
        ball(skin, HEAD, parent=h, seg=64)
        for s in (-1, 1):
            ball(skin, (0.13, 0.12, 0.19), (s * 0.99, 0.02, -0.1), h)
        self.eyes, self.shine, self.lids = [], [], []
        for _ in (0, 1):
            self.eyes.append(ball(mat("black", 0.25), 1, parent=h))
            self.shine.append(ball(mat("white", 0.4, 0.6), 1, parent=h, seg=16))
            self.lids.append(Tube(mat("black"), 0.026, 9, h))
        self.brows = [Tube(mat(key + "_hair"), 0.045, 7, h) for _ in (0, 1)]
        self.mouth = Tube(mat("black"), 0.032, 13, h)
        self.gape = ball(mat("black"), 1, parent=h)
        self.tongue = ball(mat("heart"), 1, parent=h, seg=16)
        self.cheeks = [ball(mat(key + "_blush", 0.8), 1, parent=h) for _ in (0, 1)]
        self.lashes = [Tube(mat("black"), 0.018, 3, h) for _ in range(4)] if key == "her" else []
        # body
        loft(top, [(-0.02, .60, .44), (0.0, .66, .50), (0.1, .68, .52), (0.7, .58, .44), (1.1, .47, .36),
                   (1.26, .38, .30), (1.32, .26, .22)], self.root)
        ball(skin, (0.24, 0.24, 0.25), (0, 0, 1.36), self.root)
        for s in (-1, 1):
            t = Tube(leg, 0.25, 9, self.root)
            t.set(bez(Vector((s * .32, -.1, .12)), Vector((s * .34, -1.35, .2)), Vector((s * .36, -1.12, -1.0)), 9))
            ball(mat("shoe"), (0.25, 0.4, 0.2), (s * .37, -1.28, -1.12), self.root)
        self.long_sleeve = key == "her"
        self.sleeve, self.arm, self.hand = [], [], []
        for _ in (0, 1):
            self.sleeve.append(Tube(top, 0.2, 12, self.root))
            self.arm.append(Tube(skin, 0.145, 12, self.root))
            self.hand.append(ball(skin, 0.19, parent=self.root))
        self.fry = box(mat("fry"), (0.1, 0.1, 0.72), (0, 0, 0), 0.03, self.root)
        self.phone = box(mat("black", 0.3), (0.62, 0.07, 1.05), (0, 0, 0), 0.05, self.root)
        (self._hair_her if key == "her" else self._hair_him)()

    # ---- hair -------------------------------------------------------------------------------
    def _cap(self, hairline, k=1.075, seg=96, rows=18):
        """Hair shell from the crown down to hairline(az)."""
        v, f = [], []
        for i in range(rows + 1):
            for j in range(seg):
                az = -180 + 360 * j / seg
                low = hairline(az)
                el = 90 - (90 - low) * i / rows
                kk = k + 0.02 * math.sin(math.pi * i / rows)
                v.append(on_head(az, el, kk))
        for i in range(rows):
            a, b = i * seg, (i + 1) * seg
            f += [(a + j, b + j, b + (j + 1) % seg, a + (j + 1) % seg) for j in range(seg)]
        o = mesh("hair", v, f, mat(self.key + "_hair", 0.42), self.head)
        rim = Tube(mat(self.key + "_hair", 0.42), 0.06, seg + 1, self.head, caps=False)
        rim.set([on_head(-180 + 360 * j / seg, hairline(-180 + 360 * j / seg), k - 0.02) for j in range(seg + 1)])
        return o

    @staticmethod
    def _smooth(a, b, x):
        t = min(1, max(0, (x - a) / (b - a)))
        return t * t * (3 - 2 * t)

    def _hair_her(self):
        s = self._smooth

        def line(az):  # centre parting, curls framing the face
            a = abs(az)
            return 52 - 22 * s(0, 40, a) - 42 * s(42, 72, a) - 14 * s(90, 130, a)
        self._cap(line)
        hair, gold = mat("her_hair", 0.42), mat("gold", 0.3)
        rng = random.Random(4)
        for side in (-1, 1):  # two curly puffs
            c = Vector((side * 0.78, 0.12, 0.98))
            ball(hair, 0.4, c, self.head)
            for i in range(22):
                g = math.acos(1 - 2 * (i + .5) / 22)
                p = math.pi * (1 + 5 ** .5) * i
                d = Vector((math.sin(g) * math.cos(p), math.sin(g) * math.sin(p), math.cos(g)))
                ball(hair, rng.uniform(.15, .2), c + d * 0.36, self.head, 16)
            ball(gold, (0.27, 0.27, 0.12), c * 0.86, self.head)
            for i in range(4):  # curls in front of the ears
                ball(hair, 0.13 - .012 * i, on_head(side * (70 + 2 * (i % 2)), 4 - 13 * i, 1.05), self.head, 16)
            ball(gold, 0.085, (side * 1.02, -0.02, -0.33), self.head, 16)
        self.specs = self._glasses(mat("gold", 0.3))

    def _hair_him(self):
        s = self._smooth

        def line(az):  # short back and sides
            a = abs(az)
            return 42 - 8 * s(-30, 50, az) * (a < 60) - 30 * s(55, 80, a) - 22 * s(95, 130, a)
        self._cap(line, 1.06)
        hair = mat("him_hair", 0.42)
        for i in range(7):  # swept-up quiff
            u = i / 6
            o = ball(hair, (0.27, 0.34, 0.25), on_head(-38 + 76 * u, 55 + 9 * math.sin(math.pi * u), 1.1), self.head)
            o.rotation_euler = (0.5, 0.55 - 0.5 * u, 0)
        for i in range(4):
            ball(hair, (0.3, 0.3, 0.2), on_head(-30 + 22 * i, 74, 1.1), self.head)
        self._glasses(mat("black", 0.3))
        # a lipstick kiss on the cheek, shown only when asked for
        self.kiss = []
        for k, (el, up) in enumerate(((-25, .055), (-31.5, .065))):
            for s in (-1, 1) if k == 0 else (0,):
                o = ball(mat("red", 0.6), (.095 if s else .15, .03, up), on_head(37 + s * 4.6, el, 1.01), self.head, 16)
                aim(o, 37 + s * 4.6, el, s * .25)
                self.kiss.append(o)

    def _glasses(self, frame):
        before = set(self.head.children)
        for side in (-1, 1):
            t = Tube(frame, 0.028, 33, self.head, caps=False)
            c = on_head(side * 23, -2, 1.0) + Vector((0, -0.2, 0))
            t.set([c + Vector((0.27 * math.cos(2 * math.pi * i / 32), 0.05 * side * math.cos(2 * math.pi * i / 32),
                               0.27 * math.sin(2 * math.pi * i / 32))) for i in range(33)])
            temple = Tube(frame, 0.026, 3, self.head)
            temple.set([c + Vector((side * .27, .05, .04)), Vector((side * .93, -.5, .06)), Vector((side * 1.03, 0, .06))])
        b = Tube(frame, 0.028, 5, self.head)
        w = on_head(23, -2).x - 0.27
        y = on_head(23, -2).y - 0.2
        b.set([Vector((-w + 2 * w * i / 4, y - .03 * math.sin(math.pi * i / 4), .03 + .05 * math.sin(math.pi * i / 4) - .03))
               for i in range(5)])
        new = [o for o in self.head.children if o not in before]
        for o in new:  # no glasses shadow: it reads as wrinkles on the cheeks
            o.visible_shadow = False
        return new

    def grandma(self, on):
        """Her own grandmother: the same face in grey hair, reading glasses and a lilac cardigan."""
        for key, old in (("her_hair", "#D3D0DA"), ("her_top", "#A487C7"), ("her_leg", "#6E5A52")):
            for (name, _, _), m in _mats.items():
                if name == key:
                    m.node_tree.nodes["Principled BSDF"].inputs["Base Color"].default_value = lin(old if on else COL[key])
        for o in self.specs:
            o.hide_render = not on

    # ---- per-frame pose ---------------------------------------------------------------------
    def pose(self, p: dict):
        """p: face numbers from MOODS plus yaw, pitch, roll, gaze(x, y), blink, talk, chew, bob, hands, fry."""
        y, pt, r = (math.radians(p[k]) for k in ("yaw", "pitch", "roll"))
        self.neck.rotation_euler = (pt, r, y)
        b = p["bob"]
        self.neck.location.z = 1.35 + b
        self.root.scale = (1, 1, 1 + b * 0.25)
        gx, gy = p["gaze"]
        closed = p["closed"]
        eo = max(0.06, p["open"] * (1 - p["blink"]))
        show_lid = abs(closed) > 0.5 or eo < 0.16
        for i, s in enumerate((-1, 1)):
            az, el = s * 23 + gx * 5, -3 + gy * 4
            e = self.eyes[i]
            sz = p["size"]
            e.location = on_head(az, el, 0.985)
            aim(e, az, el)
            e.scale = (0.125 * sz, 0.05, 0.165 * sz * eo)
            sh = self.shine[i]
            sh.location = on_head(az - 2.8 * sz + gx, el + 4 * sz * min(1, eo), 1.035)
            aim(sh, az, el)
            sh.scale = (0.043 * sz, 0.02, 0.05 * sz * min(1, eo))
            e.hide_render = sh.hide_render = show_lid
            self.lids[i].hide(not show_lid)
            arc = 4.5 if closed > 0.5 else -3 if closed < -0.5 else -1.5
            self.lids[i].set([on_head(az + 8 * u, el + arc * (1 - u * u) - 1, 1.012) for u in (k / 4 - 1 for k in range(9))])
            up = 20 + p["lift"] if self.key == "him" else 15 + p["lift"]
            # u runs from the outer end (-1) to the inner end (+1)
            self.brows[i].set([on_head(s * (24 - 8.5 * u) + gx * 2, up - p["tilt"] * u + 1.6 * (1 - u * u), 1.02)
                               for u in (k / 3 - 1 for k in range(7))])
            c = self.cheeks[i]
            ca = s * 40 + gx * 3
            c.location = on_head(ca, -21, 0.985)
            aim(c, ca, -21)
            c.scale = (0.15 * (1 + 0.25 * p["chew"]), 0.03 + 0.08 * p["chew"], 0.105 * (1 + 0.25 * p["chew"]))
        for i, l in enumerate(self.lashes):
            s = -1 if i < 2 else 1
            k = i % 2
            a0, e0 = s * (30 + 1.5 * k) + gx * 5, 3 - 4 * k + gy * 4
            l.set([on_head(a0, e0, 1.0), on_head(a0 + s * 3, e0 + 1.5, 1.03), on_head(a0 + s * 5.5, e0 + 4 - k, 1.05)])
            l.hide(show_lid)
        mx, my = gx * 4, -27 + gy * 2
        talk = p["talk"]
        self.mouth.hide(talk > 0.12)
        self.gape.hide_render = self.tongue.hide_render = talk <= 0.12
        wob = p["chew"] * math.sin(p["t"] * 22) * 2.2
        self.mouth.set([on_head(mx + p["width"] * u + wob, my - p["curve"] * (1 - u * u) + p["curve"] * .5, 1.01)
                        for u in (k / 6 - 1 for k in range(13))])
        self.gape.location = on_head(mx, my, 0.985)
        aim(self.gape, mx, my)
        self.gape.scale = (0.13 + .03 * (1 - talk), 0.05, 0.05 + 0.11 * talk)
        self.tongue.location = on_head(mx, my - 3.5 * talk - 1, 1.0)
        aim(self.tongue, mx, my - 3)
        self.tongue.scale = (0.08, 0.045, 0.02 + 0.045 * talk)
        for i, s in enumerate((-1, 1)):
            sh = Vector((s * 0.47, 0, 1.08))
            hd = Vector(p["hands"][i])
            mid = (sh + hd) / 2
            reach = (hd - sh).length
            elbow = mid + Vector((s * max(0.06, 0.55 - 0.3 * reach), 0.05, -max(0.05, 0.4 - .12 * reach)))
            pts = bez(sh, elbow, hd, 12)
            self.arm[i].set(pts)
            self.hand[i].location = hd
            n = 12
            cut = 0.86 if self.long_sleeve else 0.42
            full = [pts[0].lerp(pts[1], 0)] + [self._at(pts, cut * j / (n - 1)) for j in range(1, n)]
            self.sleeve[i].set(full)
        self.phone.hide_render = not p.get("phone")
        if p.get("phone"):
            self.phone.location = (Vector(p["hands"][0]) + Vector(p["hands"][1])) / 2 + Vector((0, -0.05, 0.3))
            self.phone.rotation_euler = (-0.35, 0, 0)
        self.fry.hide_render = not p["fry"]
        if p["fry"]:
            hd = Vector(p["hands"][1 if self.key == "her" else 0])
            self.fry.scale = (1, 1, p["fry"])
            self.fry.location = hd + Vector((0, -0.16, 0.12 + 0.3 * p["fry"]))
            self.fry.rotation_euler = (0, 0.12, 0)

    @staticmethod
    def _at(pts, t):
        x = t * (len(pts) - 1)
        i = min(int(x), len(pts) - 2)
        return pts[i].lerp(pts[i + 1], x - i)

    def mouth_hand(self):
        """Where a hand goes to put something in the mouth, in body space."""
        return Vector((0.12, -1.12, 1.42))


class FriesBox:
    def __init__(self, x=0.0, seed=1):
        self.root = _link(bpy.data.objects.new("fries", None))
        self.home = FRIES_AT + Vector((x, 0, 0))
        red, cream = mat("box"), mat("cream")
        h, strips = 0.85, 7
        v, f, idx = [], [], []
        for side in (-1, 1):  # front and back panels, striped, front one scooped
            base = len(v)
            for j in range(strips * 4 + 1):
                u = j / (strips * 4) * 2 - 1
                top = h - (0.2 * (1 - u * u) if side < 0 else -0.12 * (1 - u * u))
                v += [(u * .34, side * .16, 0), (u * .48, side * .25, top)]
            for j in range(strips * 4):
                a = base + 2 * j
                f.append((a, a + 2, a + 3, a + 1))
                idx.append((j // 4) % 2)
        n = strips * 4 * 2
        b = n + 2
        f += [(0, 1, b + 1, b), (n, n + 1, b + n + 1, b + n), (0, n, b + n, b)]
        idx += [0, 0, 0]
        o = mesh("carton", v, f, None, self.root, smooth=False, mats=[red, cream], idx=idx)
        sm = o.modifiers.new("s", "SOLIDIFY")
        sm.thickness = 0.03
        rng = random.Random(seed)
        self.fries = []
        for i in range(26):
            row = i % 3
            x0 = ((i // 3) / 8 * 2 - 1) * .33 + rng.uniform(-.02, .02)
            L = rng.uniform(.62, .95)
            fr = box(mat("fry" if rng.random() < .65 else "fry_dark"), (0.095, 0.095, L),
                     (x0, -.05 + .09 * row, .42 + L / 2 - .02 + .03 * row), .025, self.root,
                     (rng.uniform(-.05, .05), x0 * .5 + rng.uniform(-.1, .1), rng.uniform(0, 1)))
            self.fries.append(fr)
        rng.shuffle(self.fries)

    def pose(self, n, drop=0.0, squash=0.0):
        """n fries showing (-1 hides the carton)."""
        hide = n < 0
        for o in self.root.children:
            o.hide_render = hide
        for i, fr in enumerate(self.fries):
            fr.hide_render = hide or i >= n
        self.root.location = self.home + Vector((0, 0, drop))
        self.root.scale = (1.15 * (1 + squash * .5), 1.15 * (1 + squash * .5), 1.15 * (1 - squash))


class Plant:
    """A lush potted plant with a name tag, for the coffee table."""

    def __init__(self, name="JESSICA"):
        self.root = _link(bpy.data.objects.new("plant", None))
        self.home = FRIES_AT.copy()
        loft(mat("pot", .5), [(0, .34, .34), (.04, .37, .37), (.62, .5, .5), (.64, .56, .56), (.8, .57, .57), (.82, .5, .5)],
             self.root, power=2)
        ball(mat("wood_dark", .9), (.49, .49, .06), (0, 0, .8), self.root)
        self.leaves = []
        for ring, (n, tilt, length) in enumerate(((7, 1.05, .62), (6, .65, .78), (4, .22, .85))):
            for i in range(n):
                a = 2 * math.pi * (i + ring * .37) / n
                pivot = _link(bpy.data.objects.new("leaf", None), self.root)
                pivot.location = (.12 * math.cos(a), .12 * math.sin(a), .82)
                ball(mat("leaf", .45), (.2, .05, length / 2), (0, 0, length / 2 + .08), pivot, 24)
                self.leaves.append((pivot, a, tilt))
        box(mat("cream", .8), (.86, .04, .3), (0, -.56, .4), .03, self.root)
        cu = bpy.data.curves.new("tag", "FONT")
        cu.body, cu.size, cu.align_x, cu.align_y, cu.extrude = name, .19, "CENTER", "CENTER", .008
        cu.font = bpy.data.fonts.load(str(FONT))
        cu.materials.append(mat("black"))
        t = _link(bpy.data.objects.new("tag", cu), self.root)
        t.location, t.rotation_euler = (0, -.59, .4), (math.pi / 2, 0, 0)

    def pose(self, show, t=0.0, drop=0.0, squash=0.0):
        for o in self.root.children_recursive:
            o.hide_render = not show
        for i, (pivot, a, tilt) in enumerate(self.leaves):
            lean = tilt + .05 * math.sin(t * 1.7 + i) + squash
            pivot.rotation_mode = "QUATERNION"
            pivot.rotation_quaternion = Vector((math.cos(a) * math.sin(lean), math.sin(a) * math.sin(lean), math.cos(lean))).to_track_quat("Z", "Y")
        self.root.location = self.home + Vector((0, 0, drop))
        self.root.scale = (1.12 * (1 + squash * .4), 1.12 * (1 + squash * .4), 1.12 * (1 - squash))


def heart_mesh(parent=None):
    pts = []
    for i in range(40):
        t = 2 * math.pi * i / 40
        pts.append((16 * math.sin(t) ** 3 / 17, (13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t)) / 17))
    v = [(x, -.18, z) for x, z in pts] + [(x, .18, z) for x, z in pts]
    n = len(pts)
    f = [tuple(range(n)), tuple(reversed(range(n, 2 * n)))] + [(i, n + i, n + (i + 1) % n, (i + 1) % n) for i in range(n)]
    o = mesh("heart", v, f, mat("heart", 0.4), parent, smooth=False)
    b = o.modifiers.new("b", "BEVEL")
    b.width, b.segments = .08, 3
    return o


class Phone:
    W, H = 2.05, 4.2

    def __init__(self):
        self.root = _link(bpy.data.objects.new("phone", None))
        body = loft(mat("black", 0.3), [(-.12, 1.0, 2.07), (-.08, 1.06, 2.13), (.08, 1.06, 2.13), (.12, 1.0, 2.07)],
                    self.root, seg=96, power=9)
        body.rotation_euler = (math.radians(90), 0, 0)
        w, h = .96, 2.03
        me = bpy.data.meshes.new("screen")
        me.from_pydata([(-w, -.135, -h), (w, -.135, -h), (w, -.135, h), (-w, -.135, h)], [], [(0, 1, 2, 3)])
        uv = me.uv_layers.new()
        for l, c in zip(uv.data, [(0, 0), (1, 0), (1, 1), (0, 1)]):
            l.uv = c
        m = bpy.data.materials.new("screen")
        m.use_nodes = True
        nt = m.node_tree
        nt.nodes.clear()
        out, em = nt.nodes.new("ShaderNodeOutputMaterial"), nt.nodes.new("ShaderNodeEmission")
        self.tex = nt.nodes.new("ShaderNodeTexImage")
        nt.links.new(self.tex.outputs["Color"], em.inputs["Color"])
        nt.links.new(em.outputs[0], out.inputs[0])
        me.materials.append(m)
        _link(bpy.data.objects.new("screen", me), self.root)

    def pose(self, image, offset=0.0, tilt=0.0):
        for o in self.root.children:
            o.hide_render = image is None
        if image:
            self.tex.image = bpy.data.images.load(image, check_existing=True)
        self.root.location = (0, -7, 3.3 + offset)
        self.root.rotation_euler = (0, math.radians(tilt), math.radians(tilt * 1.5))


class Stage:
    def __init__(self, width, height, samples, threads=0):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        _mats.clear()
        s = self.scene = bpy.context.scene
        s.render.engine = "CYCLES"
        s.cycles.samples, s.cycles.use_denoising, s.cycles.max_bounces = samples, True, 2
        s.cycles.diffuse_bounces, s.cycles.glossy_bounces = 2, 1
        s.cycles.use_adaptive_sampling = True
        s.render.use_persistent_data = True
        s.render.resolution_x, s.render.resolution_y = width, height
        s.render.image_settings.file_format = "JPEG"
        s.render.image_settings.quality = 96
        s.view_settings.view_transform = "Standard"
        if threads:
            s.render.threads_mode, s.render.threads = "FIXED", threads
        self._room()
        self.her, self.him = Character("her", -1.22), Character("him", 1.22)
        self.box, self.box2 = FriesBox(0, 1), FriesBox(1.15, 2)
        self.plant = Plant()
        self.phone = Phone()
        self.hearts = [heart_mesh() for _ in range(9)]
        cam = bpy.data.cameras.new("cam")
        self.cam = _link(bpy.data.objects.new("cam", cam))
        cam.lens, cam.sensor_fit, cam.sensor_height = 50, "VERTICAL", 36
        s.camera = self.cam

    def _light(self, kind, energy, loc, target, color, size=1.0):
        d = bpy.data.lights.new(kind, kind)
        d.energy, d.color = energy, color
        if kind == "SUN":
            d.angle = size
        else:
            d.size = size
        o = _link(bpy.data.objects.new(kind, d))
        o.location = loc
        o.rotation_euler = (Vector(target) - Vector(loc)).to_track_quat("-Z", "Y").to_euler()
        return o

    def _room(self):
        w = bpy.data.worlds.new("w")
        self.scene.world = w
        w.use_nodes = True
        w.node_tree.nodes["Background"].inputs[0].default_value = lin("#FFE9DA")
        w.node_tree.nodes["Background"].inputs[1].default_value = 0.62
        self.bg = w.node_tree.nodes["Background"]
        self.sun = self._light("SUN", 2.7, (-5, -9, 11), (0, 0, 1.5), (1, .94, .86), .12)
        box(mat("wall", .9), (24, .2, 14), (0, 2.6, 6), 0)
        box(mat("wall_low", .9), (24, .12, .5), (0, 2.45, .25), .03)
        box(mat("floor", .7), (24, 24, .2), (0, -8, -.1), 0)
        rug = ball(mat("rug", .95), (4.2, 2.6, .05), (0, -2.6, .02), seg=64)
        rug.location.z = 0.01
        c, d = mat("couch", .85), mat("couch_dark", .85)
        box(c, (6.4, 1.1, 2.4), (0, 1.55, 1.75), .3)          # back
        box(d, (6.2, 2.3, .8), (0, .55, .55), .2)             # base
        for s in (-1, 1):
            box(c, (2.75, 2.2, .55), (s * 1.39, .3, 1.08), .2)  # seat cushions
            box(c, (.75, 2.5, 1.75), (s * 3.2, .5, 1.05), .3)   # arms
            box(mat("wood_dark"), (.2, .2, .3), (s * 2.9, -.4, .1), .04)
        cu = box(mat("gold", .9), (1.05, .4, 1.05), (2.5, .55, 1.95), .18)
        cu.rotation_euler = (-.2, .25, .15)
        # coffee table
        box(mat("wood"), (3.7, 1.35, .16), (0, -2.3, TABLE_TOP - .08), .06)
        for sx in (-1, 1):
            for sy in (-1, 1):
                box(mat("wood_dark"), (.17, .17, .9), (sx * 1.6, -2.3 + sy * .48, .45), .04)
        # pictures: a sunny hill and a little cactus
        self._frame(-1.5, 6.55, 1.5, 1.9, "sun")
        self._frame(1.15, 6.95, 1.15, 1.15, "cactus")
        # plant and lamp at the sides
        ball(mat("pot", .5), (.45, .45, .5), (-4.1, 1.2, .5))
        for i in range(9):
            a = i * 2.4
            lf = ball(mat("leaf", .6), (.2, .07, .85), (-4.1 + .45 * math.cos(a), 1.2 + .35 * math.sin(a), 1.75 + .12 * (i % 3)))
            lf.rotation_euler = (-.45 * math.sin(a), .5 * math.cos(a), a)
        Tube(mat("wood_dark"), .05, 2).set([Vector((3.75, 1.8, 0)), Vector((3.75, 1.8, 4.6))])
        self.lamp = mat("lamp", .8, .9)
        self.glow = self._light("AREA", 0, (0, -2, 3), (0, 0, 3.4), (.62, .8, 1), .7)
        loft(self.lamp, [(4.5, .75, .75), (5.5, .45, .45)], power=2).location = (3.75, 1.8, 0)
        shelf = box(mat("wood"), (1.5, .45, .1), (3.1, 2.3, 6.3), .03)
        shelf.location.x = 3.2

    def _frame(self, x, z, w, h, art):
        y = 2.46
        box(mat("gold", .5), (w + .22, .12, h + .22), (x, y, z), .03)
        box(mat("cream", .9), (w, .06, h), (x, y - .06, z), 0)
        if art == "sun":
            ball(mat("red"), (.3, .02, .3), (x + .2, y - .1, z + .4))
            for dx, r, m in ((-.3, .5, "leaf"), (.32, .42, "couch")):
                n = 24
                pts = [(x + dx + r * math.cos(math.pi * i / n), y - .11 - (.01 if m == "couch" else 0),
                        z - h / 2 + .12 + r * 1.2 * math.sin(math.pi * i / n)) for i in range(n + 1)]
                mesh("hill", pts, [tuple(range(n + 1))], mat(m, .9), smooth=False)
        else:
            ball(mat("leaf"), (.15, .03, .33), (x, y - .1, z + .05))
            ball(mat("leaf"), (.09, .03, .16), (x + .2, y - .1, z + .12))
            box(mat("red"), (.4, .04, .25), (x, y - .1, z - .32), .02)

    def night(self, on, phone_light=None):
        """Lights out; phone_light is the character whose face the phone lights up."""
        self.bg.inputs[0].default_value = lin("#5B74C8" if on else "#FFE9DA")
        self.bg.inputs[1].default_value = 0.27 if on else 0.62
        self.sun.data.energy = 0.35 if on else 2.7
        self.sun.data.color = (.5, .65, 1) if on else (1, .94, .86)
        self.lamp.node_tree.nodes["Principled BSDF"].inputs["Emission Strength"].default_value = 0 if on else .9
        self.glow.data.energy = (55 if phone_light is self.her else 26) if on and phone_light else 0
        if phone_light:
            self.glow.location = (phone_light.x, -1.75, 2.75)
            self.glow.rotation_euler = (Vector((0, 1.6, 0.75))).to_track_quat("-Z", "Y").to_euler()

    def camera(self, pos, target, lens=50, roll=0.0, focus=None):
        self.cam.location = pos
        d = Vector(target) - Vector(pos)
        self.cam.rotation_euler = d.to_track_quat("-Z", "Y").to_euler()
        self.cam.data.lens = lens
        self.cam.data.dof.use_dof = focus is not None
        if focus:
            self.cam.data.dof.focus_distance = focus
            self.cam.data.dof.aperture_fstop = 0.12

    def pose_hearts(self, t):
        for i, h in enumerate(self.hearts):
            age = (t - i * 0.13) if t is not None else -1
            h.hide_render = not 0 <= age < 1.7
            if h.hide_render:
                continue
            k = min(1, age / .2) * (1 - max(0, age - 1.3) / .4)
            sc = (0.13 + 0.05 * (i % 3)) * k
            h.scale = (sc, sc, sc)
            h.location = (-0.1 + 1.5 * math.sin(i * 2.2) + .12 * math.sin(age * 5 + i), -1.2, 4.1 + age * 1.5 + .25 * (i % 2))
            h.rotation_euler = (0, .25 * math.sin(age * 4 + i), .3 * math.sin(i))

    def render(self, path):
        self.scene.render.filepath = path
        bpy.ops.render.render(write_still=True)
