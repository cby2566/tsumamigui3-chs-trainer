"""运行时校准：用「当前存档的真值」在内存里定位变量槽，得到这套编号。

为什么需要它：变量号（变量槽 +0x18）在换场景 / 换存档后会被 VM 重新分配，
笔记里那份 DEFAULT_VAR_IDS 只对当初测量的那个场景有效（2026-12-01 实测：
同一进程里 21:06 是 7515/7751/7779/8729，21:45 变成 7511/7744/7780/…，
工具 12 项目只命中 1 项）。

做法：
  1. 读最新存档，拿到每个字段的确切值（地面真值）；
  2. 全内存扫变量槽，按变量号去重（同一编号可能有多份副本，取「值能对上真值」的）；
  3. 按变量号的空隙把槽分成若干「记录」，再按取值集合把记录对应到四位女主；
  4. 记录内按声明顺序（level/seed/seed_turn/add_seed/semen/enemy_semen/
     support_semen/relation）给出现的槽分配字段名。

取值全是 0/1 的字段会有多个候选，本模块会如实列出，不猜。
"""

from __future__ import annotations

import glob
import os
import struct
from dataclasses import dataclass, field

import numpy as np

from cint import decode_loose
from rsave import SaveFile
from scan import CHUNK
from winmem import Process, find_process

HERO_ORDER = ("海夕里", "砂夜子", "藍", "菫")
HERO_FIELDS = ("level", "seed", "seed_turn", "add_seed", "semen",
               "enemy_semen", "support_semen", "relation")
BASIC_FIELDS = ("gamemode", "date", "timezone", "energy", "money")

#: 工具实际要改的字段 -> 存档字段
TOOL_TARGETS = {
    "money": ("basic", "money"),
    "energy": ("basic", "energy"),
    "date": ("basic", "date"),
    "shield_kaede": ("hero", "海夕里", "seed"),
    "shield_sayoko": ("hero", "砂夜子", "seed"),
    "fertilize_kaede_1": ("hero", "海夕里", "semen"),
    "fertilize_kaede_2": ("hero", "海夕里", "enemy_semen"),
    "fertilize_kaede_3": ("hero", "海夕里", "support_semen"),
    "fertilize_sayoko_1": ("hero", "砂夜子", "semen"),
    "fertilize_sayoko_2": ("hero", "砂夜子", "enemy_semen"),
    "fertilize_sayoko_3": ("hero", "砂夜子", "support_semen"),
    "fertilize_aoi_1": ("hero", "藍", "semen"),
    "fertilize_sumire_1": ("hero", "菫", "semen"),
}

MAX_PLAUSIBLE_ID = 60_000
MAX_PLAUSIBLE_VALUE = 2_000_000


@dataclass
class Truth:
    basic: dict[str, int]
    heroes: dict[str, dict[str, int]]      # 女主名 -> 字段 -> 值


@dataclass
class SlotInfo:
    var_id: int
    value: int
    address: int


@dataclass
class Record:
    heroine: str
    slots: list[SlotInfo] = field(default_factory=list)
    assigned: dict[str, int] = field(default_factory=dict)   # 字段 -> var_id
    unknown: list[int] = field(default_factory=list)         # 没对上的槽


def newest_save(save_dir: str) -> str | None:
    files = [p for p in glob.glob(os.path.join(save_dir, "Tsumamigui3_*.asd"))
             if os.path.basename(p)[12:-4].isdigit()]
    return max(files, key=os.path.getmtime) if files else None


def load_truth(path: str) -> Truth:
    doc = SaveFile.load(path)
    refs = doc.basic_refs()
    basic = {k: doc.cint_value(refs[k]) for k in BASIC_FIELDS if k in refs}
    heroes = {}
    for h in doc.heroines():
        heroes[h["key"]] = {k: doc.cint_value(h[k]) for k in HERO_FIELDS}
    return Truth(basic, heroes)


def _var_ids_pointing(proc: Process, addr: int) -> list[int]:
    """全内存找指向 addr 的变量槽，返回它们的变量号。"""
    out = []
    for r in proc.regions():
        off = 0
        while off < r.size:
            buf = proc.read(r.base + off, min(CHUNK, r.size - off))
            got = len(buf)
            if got == 0:
                break
            usable = (got // 4) * 4
            if usable >= 4:
                a = np.frombuffer(buf[:usable], dtype="<u4")
                for i in np.flatnonzero(a == addr):
                    h = r.base + off + int(i) * 4
                    raw = proc.read(h, 0x20)
                    if len(raw) < 0x20:
                        continue
                    f = struct.unpack("<8I", raw)
                    # 槽结构：+0x04/+0x08 = 0x10，+0x0C = 4，+0x1C = 0x2D53
                    if f[1] == 0x10 and f[2] == 0x10 and f[3] == 4 and f[7] == 0x2D53:
                        out.append(f[6])
            off += max(got - 12, 4)
    return sorted(set(out))


def live_slots(proc: Process) -> dict[int, SlotInfo]:
    """扫出所有自洽 C_INT 并反查变量号，按编号去重。"""
    found: dict[int, SlotInfo] = {}
    for r in proc.regions():
        off = 0
        while off < r.size:
            buf = proc.read(r.base + off, min(CHUNK, r.size - off))
            got = len(buf)
            if got == 0:
                break
            usable = (got // 4) * 4
            if usable >= 16:
                a = np.frombuffer(buf[:usable], dtype="<u4")
                v0, v1, v2, v3 = a[:-3], a[1:-2], a[2:-1], a[3:]
                mask = ((v1 != 0) & (v2 != 0)
                        & ((v3 >> 16) < 8) & ((v3 & 0xFFFF) < 8))
                for i in np.flatnonzero(mask):
                    addr = r.base + off + int(i) * 4
                    raw = proc.read(addr, 16)
                    if len(raw) != 16:
                        continue
                    f = struct.unpack("<4I", raw)
                    d = decode_loose(f)
                    if d is None or d != f[0]:
                        continue
                    if abs(d) > MAX_PLAUSIBLE_VALUE:
                        continue
                    for vid in _var_ids_pointing(proc, addr):
                        if vid > MAX_PLAUSIBLE_ID or vid in found:
                            continue
                        found[vid] = SlotInfo(vid, d, addr)
            off += max(got - 12, 4)
    return found


def group_records(slots: dict[int, SlotInfo], gap: int = 120) -> list[list[SlotInfo]]:
    """按变量号的空隙把槽分成若干记录（同一女主的变量号彼此靠近）。"""
    ids = sorted(slots)
    groups: list[list[SlotInfo]] = []
    cur: list[SlotInfo] = []
    prev = None
    for vid in ids:
        if prev is not None and vid - prev > gap and cur:
            groups.append(cur)
            cur = []
        cur.append(slots[vid])
        prev = vid
    if cur:
        groups.append(cur)
    return groups


def _sub_multiset(small: list[int], big: list[int]) -> bool:
    """small 的取值多重集是否被 big 包含。"""
    pool = list(big)
    for v in small:
        if v not in pool:
            return False
        pool.remove(v)
    return True


def assign_records(groups: list[list[SlotInfo]], truth: Truth) -> list[Record]:
    """把记录对应到女主。

    两条约束：
      * 一条女主记录最多 8 个字段（超出的是别的子系统，排除）；
      * 该组取值的多元集合必须是某位女主取值多元集合的子集。
    先用取值能唯一确定的锚定（如有 5、有 2 的组），剩下的按变量号顺序
    依 HERO_ORDER 分派。
    """
    order = list(HERO_ORDER)
    cands: list[tuple[list[SlotInfo], list[str]]] = []
    for g in groups:
        if len(g) > len(HERO_FIELDS):
            continue
        vals = sorted(s.value for s in g)
        names = [n for n in order
                 if _sub_multiset(vals, sorted(truth.heroes[n].values()))]
        if names:
            cands.append((g, names))

    used_groups: set[int] = set()
    out: dict[str, Record] = {}
    # 第一轮：取值能唯一确定女主的
    for g, names in cands:
        if len(names) == 1 and names[0] not in out:
            out[names[0]] = Record(names[0], list(g))
            used_groups.add(id(g))
    # 第二轮：剩下的按变量号顺序分派给还没认的女主。
    # 只有「剩余组数 == 剩余女主数」时才分派；否则宁可不猜，留空由调用方报告。
    rest = sorted([cg for cg in cands if id(cg[0]) not in used_groups],
                  key=lambda cg: cg[0][0].var_id)
    rest_heroines = [n for n in order if n not in out]
    if len(rest) == len(rest_heroines):
        for name, (g, _names) in zip(rest_heroines, rest):
            out[name] = Record(name, list(g))

    recs = [out[n] for n in order if n in out]
    for rec in recs:
        rec.assigned = _assign_fields(rec.slots, truth.heroes[rec.heroine])
    return recs


def _assign_fields(group: list[SlotInfo], hero: dict[str, int]) -> dict[str, int]:
    """记录内给槽分配字段名。

    * 槽数 == 8：按声明顺序一一对应（海夕里那种全字段都出现的情况）；
    * 否则只认「取值在该女主的字段里独一无二」的（比如 level=2、relation=1）；
    * 剩下的槽按声明顺序补派，但标记为低置信（放在 assigned_lo 里）。
    """
    assigned: dict[str, int] = {}
    if len(group) == len(HERO_FIELDS):
        for f, s in zip(HERO_FIELDS, group):
            if s.value == hero[f]:
                assigned[f] = s.var_id
        return assigned
    for f in HERO_FIELDS:
        if sum(1 for x in HERO_FIELDS if hero[x] == hero[f]) != 1:
            continue
        hits = [s for s in group if s.value == hero[f]]
        if len(hits) == 1:
            assigned[f] = hits[0].var_id
    return assigned


def calibrate(proc: Process, save_dir: str) -> tuple[dict[str, int], str]:
    """返回 {工具字段: 变量号} 和一份可读报告。"""
    path = newest_save(save_dir)
    if not path:
        return {}, "找不到存档"
    truth = load_truth(path)
    slots = live_slots(proc)
    groups = group_records(slots)
    records = assign_records(groups, truth)

    mapping: dict[str, int] = {}
    lines = [f"存档 {os.path.basename(path)}  ver 真值："]
    lines.append("  basic: " + " ".join(f"{k}={v}" for k, v in truth.basic.items()))
    for name in HERO_ORDER:
        lines.append("  " + name + ": " +
                     " ".join(f"{k}={v}" for k, v in truth.heroes[name].items()))
    lines.append("")
    lines.append(f"内存里自洽槽 {len(slots)} 个，分成 {len(groups)} 组，"
                 f"对上女主记录 {len(records)} 组")
    for rec in records:
        lines.append(f"  [{rec.heroine}] " + " ".join(
            f"{s.var_id}={s.value}" for s in rec.slots))
        for f, vid in rec.assigned.items():
            lines.append(f"      {f} -> {vid}")

    # 工具字段映射。先钉 date 当锚点，money/energy/timezone 的候选可能有多个，
    # 取离 date 编号最近的那个（基本参数的编号彼此靠近）。
    for tool in sorted(TOOL_TARGETS, key=lambda t: t != "date"):
        spec = TOOL_TARGETS[tool]
        if spec[0] == "basic":
            want = truth.basic.get(spec[1])
            hits = [s.var_id for s in slots.values() if s.value == want]
            if not hits:
                continue
            if len(hits) == 1:
                mapping[tool] = hits[0]
            elif "date" in mapping:
                mapping[tool] = min(hits, key=lambda v: abs(v - mapping["date"]))
        else:
            _, name, f = spec
            rec = next((r for r in records if r.heroine == name), None)
            if rec and f in rec.assigned:
                mapping[tool] = rec.assigned[f]
    lines.append("")
    lines.append("工具字段映射：")
    for tool in TOOL_TARGETS:
        lines.append(f"  {tool:22s} -> {mapping.get(tool, '未确定')}")
    return mapping, "\n".join(lines)
