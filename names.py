"""MMD slots and the naming families used to find them in a source rig.

A *slot* is one standard MMD bone the converter needs (``arm.L`` -> 左腕).  A *family*
is one naming convention (XPS standard names, Daz Genesis, 3ds Max Biped, UE, Mixamo).
``identify`` picks the family that matches the most bones and returns slot -> bone name.
"""

import re

SIDES = (("L", "左"), ("R", "右"))

# (key, MMD name, UI group)
CORE = (
    ("root", "全ての親", "body"),
    ("waist", "腰", "body"),
    ("lower", "下半身", "body"),
    ("upper", "上半身", "body"),
    ("upper2", "上半身2", "body"),
    ("neck", "首", "body"),
    ("head", "頭", "body"),
)
SIDE = (
    ("eye", "目", "body"),
    ("breast", "胸", "body"),
    ("shoulder", "肩", "arm"),
    ("arm", "腕", "arm"),
    ("arm_twist", "腕捩", "arm"),
    ("elbow", "ひじ", "arm"),
    ("wrist_twist", "手捩", "arm"),
    ("wrist", "手首", "arm"),
    ("leg", "足", "leg"),
    ("knee", "ひざ", "leg"),
    ("ankle", "足首", "leg"),
    ("toe", "足先EX", "leg"),
    ("thumb0", "親指０", "finger"), ("thumb1", "親指１", "finger"), ("thumb2", "親指２", "finger"),
    ("index1", "人指１", "finger"), ("index2", "人指２", "finger"), ("index3", "人指３", "finger"),
    ("middle1", "中指１", "finger"), ("middle2", "中指２", "finger"), ("middle3", "中指３", "finger"),
    ("ring1", "薬指１", "finger"), ("ring2", "薬指２", "finger"), ("ring3", "薬指３", "finger"),
    ("pinky1", "小指１", "finger"), ("pinky2", "小指２", "finger"), ("pinky3", "小指３", "finger"),
)
GROUPS = (("body", "躯干 / 头"), ("arm", "手臂"), ("leg", "腿"), ("finger", "手指"))
# Slots a conversion cannot do without.
REQUIRED = ("upper", "head", "arm.L", "arm.R", "elbow.L", "elbow.R", "wrist.L", "wrist.R",
            "leg.L", "leg.R", "knee.L", "knee.R", "ankle.L", "ankle.R")


def all_slots():
    """[(key, mmd name, group)] in panel order: core slots, then left/right pairs."""
    out = [(k, n, g) for k, n, g in CORE]
    for k, n, g in SIDE:
        for s, jp in SIDES:
            out.append((f"{k}.{s}", jp + n, g))
    return out


SLOT_NAMES = {k: n for k, n, _g in all_slots()}


def _fingers(thumb, index, middle, ring, pinky):
    out = {}
    for base, names in (("thumb", thumb), ("index", index), ("middle", middle), ("ring", ring), ("pinky", pinky)):
        first = 0 if base == "thumb" else 1
        for i, n in enumerate(names):
            out[f"{base}{first + i}"] = (n,)
    return out


# Candidates are *normalised* names (see _norm); "{s}" is the family's side token.
FAMILIES = {
    "XPS": dict(
        sides=("left", "right"),
        root=("rootground",), lower=("roothips",), upper=("spinelower",),
        upper2=("spinemiddle", "spineupper"), neck=("headnecklower",), head=("headneckupper",),
        eye=("headeyeball{s}",), breast=("boob{s}1",),
        shoulder=("arm{s}shoulder1",), arm=("arm{s}shoulder2",), elbow=("arm{s}elbow",), wrist=("arm{s}wrist",),
        leg=("leg{s}thigh",), knee=("leg{s}knee",), ankle=("leg{s}ankle",), toe=("leg{s}toes",),
        **_fingers(["arm{s}finger1a", "arm{s}finger1b", "arm{s}finger1c"],
                   ["arm{s}finger2a", "arm{s}finger2b", "arm{s}finger2c"],
                   ["arm{s}finger3a", "arm{s}finger3b", "arm{s}finger3c"],
                   ["arm{s}finger4a", "arm{s}finger4b", "arm{s}finger4c"],
                   ["arm{s}finger5a", "arm{s}finger5b", "arm{s}finger5c"]),
    ),
    "Daz": dict(
        sides=("l", "r"),
        root=("root",), waist=("hip",), lower=("pelvis",), upper=("abdomenlower", "abdomen"),
        upper2=("chestlower", "abdomen2", "chest"), neck=("necklower", "neck"), head=("head",),
        eye=("{s}eye",), breast=("{s}pectoral",),
        shoulder=("{s}collar",), arm=("{s}shldrbend", "{s}shldr"), arm_twist=("{s}shldrtwist",),
        elbow=("{s}forearmbend", "{s}forearm"), wrist_twist=("{s}forearmtwist",), wrist=("{s}hand",),
        leg=("{s}thighbend", "{s}thigh"), knee=("{s}shin",), ankle=("{s}foot",), toe=("{s}toe",),
        **_fingers(["{s}thumb1", "{s}thumb2", "{s}thumb3"], ["{s}index1", "{s}index2", "{s}index3"],
                   ["{s}mid1", "{s}mid2", "{s}mid3"], ["{s}ring1", "{s}ring2", "{s}ring3"],
                   ["{s}pinky1", "{s}pinky2", "{s}pinky3"]),
    ),
    "Biped": dict(
        sides=("l", "r"),
        root=("bip",), lower=("bippelvis",), upper=("bipspine",), upper2=("bipspine1",),
        neck=("bipneck",), head=("biphead",),
        shoulder=("bip{s}clavicle",), arm=("bip{s}upperarm",), elbow=("bip{s}forearm",), wrist=("bip{s}hand",),
        leg=("bip{s}thigh",), knee=("bip{s}calf",), ankle=("bip{s}foot",), toe=("bip{s}toe0",),
        **_fingers(["bip{s}finger0", "bip{s}finger01", "bip{s}finger02"],
                   ["bip{s}finger1", "bip{s}finger11", "bip{s}finger12"],
                   ["bip{s}finger2", "bip{s}finger21", "bip{s}finger22"],
                   ["bip{s}finger3", "bip{s}finger31", "bip{s}finger32"],
                   ["bip{s}finger4", "bip{s}finger41", "bip{s}finger42"]),
    ),
    "UE": dict(
        sides=("l", "r"),
        root=("root",), lower=("pelvis",), upper=("spine01",), upper2=("spine02",),
        neck=("neck01",), head=("head",),
        shoulder=("clavicle{s}",), arm=("upperarm{s}",), elbow=("lowerarm{s}",), wrist=("hand{s}",),
        leg=("thigh{s}",), knee=("calf{s}",), ankle=("foot{s}",), toe=("ball{s}",),
        **_fingers(["thumb01{s}", "thumb02{s}", "thumb03{s}"], ["index01{s}", "index02{s}", "index03{s}"],
                   ["middle01{s}", "middle02{s}", "middle03{s}"], ["ring01{s}", "ring02{s}", "ring03{s}"],
                   ["pinky01{s}", "pinky02{s}", "pinky03{s}"]),
    ),
    "Mixamo": dict(
        sides=("left", "right"),
        lower=("hips",), upper=("spine",), upper2=("spine1",), neck=("neck",), head=("head",),
        eye=("{s}eye",),
        shoulder=("{s}shoulder",), arm=("{s}arm",), elbow=("{s}forearm",), wrist=("{s}hand",),
        leg=("{s}upleg",), knee=("{s}leg",), ankle=("{s}foot",), toe=("{s}toebase",),
        **_fingers(["{s}handthumb1", "{s}handthumb2", "{s}handthumb3"],
                   ["{s}handindex1", "{s}handindex2", "{s}handindex3"],
                   ["{s}handmiddle1", "{s}handmiddle2", "{s}handmiddle3"],
                   ["{s}handring1", "{s}handring2", "{s}handring3"],
                   ["{s}handpinky1", "{s}handpinky2", "{s}handpinky3"]),
    ),
}


def _norm(name):
    s = name.lower()
    s = re.sub(r"^(mixamorig\d*[:_]?|valvebiped[._]?)", "", s)
    s = re.sub(r"bip0+\d", "bip", s)             # Bip01 / Bip001 / Bip002 -> bip
    return re.sub(r"[^a-z0-9]", "", s)


def _match(family, by_norm):
    spec = FAMILIES[family]
    left, right = spec["sides"]
    out = {}
    for key, _mmd, _grp in CORE:
        for cand in spec.get(key, ()):
            if cand in by_norm:
                out[key] = by_norm[cand]
                break
    for key, _mmd, _grp in SIDE:
        for side, token in (("L", left), ("R", right)):
            for cand in spec.get(key, ()):
                n = cand.replace("{s}", token)
                if n in by_norm:
                    out[f"{key}.{side}"] = by_norm[n]
                    break
    return out


def identify(bone_names):
    """(family name, {slot key: bone name}).  A bone that already carries the MMD name wins."""
    by_norm = {}
    for n in bone_names:
        by_norm.setdefault(_norm(n), n)
    best_name, best = "", {}
    for family in FAMILIES:
        found = _match(family, by_norm)
        if len(found) > len(best):
            best_name, best = family, found
    exact = set(bone_names)
    already = {k: n for k, n in SLOT_NAMES.items() if n in exact}
    if len(already) > len(best):
        best_name, best = "MMD", {}
    best.update(already)
    return best_name, best
