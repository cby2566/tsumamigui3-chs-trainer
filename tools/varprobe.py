"""按变量号读值 / 监控变化 —— 用来确认「哪个变量号对应哪个数值」。

典型场景：砂夜子的愛盾变量号还没找到（见 docs/RE_NOTES.md 6.1）。做法是让主人
连续做一次「补充」、再做一次「消耗」，两次事件里**对称变化**的那个变量号就是候选。

用法（在 game_tools 目录下）：
    python tools/varprobe.py                       # 列出已接通变量号的当前值
    python tools/varprobe.py --all                 # 全量枚举变量槽（严格解码）
    python tools/varprobe.py --ids 8729,9352,9884  # 只看指定变量号（宽松解码）
    python tools/varprobe.py --watch               # 每 0.5 秒采样，打印变化的变量号
    python tools/varprobe.py --watch --ids 8729    # 只监控指定变量号
    python tools/varprobe.py --watch 0.25          # 自定义轮询间隔（秒）

进程名缺省取 config.json 的 exe_name，也可以作为位置参数传进来。
游戏中途重启（pid 变了）会自动重新查找并附加；同时开着多个游戏时会等只剩一个。

注意：全量枚举（`--all`，以及不带 `--ids` 的 `--watch`）走**严格解码**，
校验码呈 `0xFF00|值` 那几种形态的数值可能被漏掉或读成 0xFFxx
（见 docs/RE_NOTES.md 3.10）。要盯某个具体编号时用 `--ids`（走宽松解码）。
`--watch` 全量模式还会按「变量号 ≤ 60000 且 |值| ≤ 1000 万」过滤伪槽。
"""

from __future__ import annotations

import os
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _paths import exe_name                            # noqa: E402
from vmslot import DEFAULT_VAR_IDS, scan_slots         # noqa: E402
from winmem import Process, WinMemError, find_process  # noqa: E402

# 变量号 -> 已接通的名字，只用于输出时加注释
LABELS = {vid: kind for kind, vid in DEFAULT_VAR_IDS.items()}


def _parse_ids(text: str) -> set[int]:
    out: set[int] = set()
    for part in text.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.add(int(part, 0))
        except ValueError:
            raise SystemExit(f"变量号要是整数：{part!r}") from None
    return out


def _fmt(slot) -> str:
    shown = "不可读" if slot.value is None else slot.value
    return f"0x{slot.value_addr:08X}  值={shown}"


def _snapshot(proc, ids: set[int] | None):
    """ids 为 None 时全量枚举（严格解码），否则只取指定编号（宽松解码）。"""
    return scan_slots(proc, set(ids) if ids else None)


# 全量枚举会把别的结构误判成变量槽（实测一次能捞出上万个，绝大多数是假的）。
# 真变量号都在几万以内，值也是正常游戏数值，按这两条过滤后噪声几乎为零。
MAX_PLAUSIBLE_ID = 60_000
MAX_PLAUSIBLE_VALUE = 10_000_000


def _plausible(slot) -> bool:
    v = slot.value
    return (slot.var_id <= MAX_PLAUSIBLE_ID
            and v is not None and -MAX_PLAUSIBLE_VALUE <= v <= MAX_PLAUSIBLE_VALUE)


def _print_snapshot(slots, title: str) -> None:
    print(title)
    if not slots:
        print("  （没有命中任何变量槽）")
        return
    for vid in sorted(slots):
        kind = LABELS.get(vid)
        tag = f"  [{kind}]" if kind else ""
        print(f"  {vid:>6}  {_fmt(slots[vid])}{tag}")


def _watch(name: str, ids: set[int] | None, interval: float) -> int:
    """循环采样。游戏中途重启（pid 变了）会自动重新查找并附加。"""
    proc: Process | None = None
    prev: dict = {}
    changed: dict[int, list[tuple[int, int]]] = {}
    print(f"开始监控，每 {interval:g} 秒采样一次；Ctrl+C 停止并汇总")
    print("（在游戏里做一次「补充」、再做一次「消耗」，看哪个编号对称变化）")
    try:
        while True:
            stamp = time.strftime("%H:%M:%S")
            # 进程没了 / 重启了：重新找。多开时等只剩一个，避免绑错。
            if proc is None or not proc.alive():
                if proc is not None:
                    print(f"[{stamp}] 进程 {proc.pid} 已退出，重新附加…")
                    proc.close()
                    proc = None
                    prev = {}
                try:
                    pids = find_process(name)
                except WinMemError as exc:
                    print(f"[{stamp}] 查找进程失败：{exc}")
                    time.sleep(interval)
                    continue
                if not pids:
                    print(f"[{stamp}] 没找到 {name}，等它启动…")
                    time.sleep(interval)
                    continue
                if len(pids) > 1:
                    print(f"[{stamp}] 有多个 {name} 进程 {pids}，等只剩一个…")
                    time.sleep(interval)
                    continue
                try:
                    proc = Process(pids[0])
                except WinMemError as exc:
                    print(f"[{stamp}] 附加失败：{exc}")
                    time.sleep(interval)
                    continue
                print(f"[{stamp}] 已附加 {name} pid={pids[0]}")
                continue

            try:
                raw = _snapshot(proc, ids)
            except WinMemError as exc:
                print(f"[{stamp}] 扫描失败：{exc}")
                time.sleep(interval)
                continue
            # 全量枚举要过滤掉伪槽，否则日志会被噪声淹掉
            slots = raw if ids is not None else {
                vid: s for vid, s in raw.items() if _plausible(s)}
            for vid, s in slots.items():
                old = prev.get(vid)
                if old is None:
                    print(f"[{stamp}] 新槽 {vid} = {_fmt(s)}")
                elif old.value != s.value:
                    print(f"[{stamp}] {vid}: {old.value} → {s.value}  ({_fmt(s)})")
                    changed.setdefault(vid, []).append((old.value, s.value))
            for vid, old in prev.items():
                if vid not in slots:
                    print(f"[{stamp}] 槽 {vid} 消失（原值 {old.value}）")
            prev = slots
            time.sleep(interval)
    except KeyboardInterrupt:
        pass

    print("\n变化汇总：")
    if not changed:
        print("  没有变量号的值发生变化")
        return 0
    for vid, moves in sorted(changed.items()):
        kind = LABELS.get(vid)
        tag = f"  [{kind}]" if kind else ""
        seq = "，".join(f"{a}→{b}" for a, b in moves)
        print(f"  {vid:>6}  {len(moves):>3} 次  {seq}{tag}")
    print("\n已知编号以外的那些就是候选；重点看出现 0↔1 对称变化的。")
    return 0


def main() -> int:
    args = sys.argv[1:]
    watch = False
    all_slots = False
    ids: set[int] | None = None
    interval = 0.5
    name: str | None = None

    i = 0
    while i < len(args):
        a = args[i]
        if a == "--watch":
            watch = True
        elif a == "--all":
            all_slots = True
        elif a == "--ids":
            i += 1
            if i >= len(args):
                raise SystemExit("--ids 后面要跟变量号，例如 --ids 8729,9352")
            ids = _parse_ids(args[i])
        elif a.startswith("--"):
            raise SystemExit(f"不认识的参数：{a}")
        else:
            try:
                interval = float(a)
            except ValueError:
                name = a
        i += 1

    if name is None:
        try:
            name = exe_name()
        except SystemExit as exc:
            print(exc)
            return 1

    if watch:
        return _watch(name, ids, interval)

    pids = find_process(name)
    if not pids:
        print(f"没找到 {name}，先把游戏开起来")
        return 1

    try:
        proc = Process(pids[0])
    except WinMemError as exc:
        print("失败：", exc)
        return 1

    with proc:
        print(f"附加 {name} pid={pids[0]}")
        if all_slots:
            title = "全量枚举变量槽（严格解码）"
            slots = _snapshot(proc, None)
        else:
            use = ids if ids is not None else set(DEFAULT_VAR_IDS.values())
            title = (f"指定变量号（{len(use)} 个，宽松解码）" if ids is not None
                     else f"已接通变量号（{len(use)} 个，宽松解码）")
            slots = _snapshot(proc, use)
        _print_snapshot(slots, title)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
