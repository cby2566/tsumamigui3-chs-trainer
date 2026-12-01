"""运行时校准：用最新存档的真值，在内存里定位当前这套变量号。

用法（在 game_tools 目录下，游戏要在跑）：
    python tools/calibrate.py                 # 用 config.json 的 save_dir
    python tools/calibrate.py <存档目录>      # 指定存档目录

背景：变量号会随场景/存档重新载入被 VM 重排，硬编码的那份只对某个场景有效。
本工具每次运行都按「当前存档 + 当前内存」重新对一遍，输出工具字段的编号。
"""

from __future__ import annotations

import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "core"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from _paths import exe_name                                  # noqa: E402
from calib import calibrate                                  # noqa: E402
from winmem import Process, WinMemError, find_process        # noqa: E402


def main() -> int:
    if len(sys.argv) > 1:
        save_dir = sys.argv[1]
    else:
        cfg_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "config.json")
        try:
            with open(cfg_path, encoding="utf-8") as f:
                save_dir = json.load(f).get("save_dir") or ""
        except (OSError, ValueError):
            save_dir = ""
    if not save_dir or not os.path.isdir(save_dir):
        print("找不到存档目录：请传参或在 config.json 里填 save_dir")
        return 1

    try:
        name = exe_name()
    except SystemExit as exc:
        print(exc)
        return 1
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
        mapping, report = calibrate(proc, save_dir)
    print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
