"""从本地抽帧估计桌面边缘是否反复出现彩色图标列，不识别具体 App。"""
import subprocess
from itertools import groupby

SIZE = 384


def signature(rgb, offset, side):
    """沿边缘取一条扫描线，保留短色块的中心与主色，忽略长色带和单像素噪声。"""
    def colors():
        for i in range(SIZE):
            pixel = i * SIZE + offset if side == "left" else (SIZE - offset - 1) * SIZE + i
            color = rgb[3 * pixel:3 * pixel + 3]
            peak = max(color)
            yield color.index(peak) if peak - min(color) >= 65 else None

    runs = []
    pos = 0
    for color, group in groupby(colors()):
        length = sum(1 for _ in group)
        if color is not None and 3 <= length <= 22:
            runs.append((pos + length // 2, color))
        pos += length
    # 需要跨越多个位置、至少三种主色。单色工具条和局部徽章不算。
    if (len(runs) >= 6 and len({c for _, c in runs}) == 3
            and runs[-1][0] - runs[0][0] >= SIZE // 5):
        return runs
    return []


def edge_candidates(rgb):
    result = {}
    for side in ("left", "bottom"):
        for offset in range(2, SIZE // 12, 2):
            runs = signature(rgb, offset, side)
            if runs:
                result[f"{side}-{offset}"] = runs
    return result


def annotate(files, frames):
    """复用 JPEG 和源帧时间。约每三秒一张，长片最多取 120 张。"""
    interval = max(3, (frames[-1]["t"] - frames[0]["t"]) / 119)
    picked = []
    dest = files[0].parent / "edges"
    dest.mkdir()
    for file, frame in zip(files, frames):
        if not picked or frame["t"] - picked[-1]["t"] >= interval:
            picked.append(frame)
            (dest / f"{len(picked)}.jpg").hardlink_to(file)
    data = subprocess.check_output([
        "ffmpeg", "-nostdin", "-loglevel", "error", "-i", str(dest / "%d.jpg"),
        "-vf", f"scale={SIZE}:{SIZE}:flags=area", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"
    ])
    stride = SIZE * SIZE * 3
    if len(data) != len(picked) * stride:
        raise RuntimeError("边缘取样与源帧未对齐")
    for i, frame in enumerate(picked):
        frame["edge_candidates"] = edge_candidates(data[i * stride:(i + 1) * stride])


def persistent_edges(frames, thresholds):
    """要求同一边缘、同一位置的色块在多帧重复，允许少量压缩抖动。"""
    sampled = [f for f in frames if "edge_candidates" in f]
    minimum = max(thresholds["min_frames"], thresholds["min_ratio"] * len(sampled))
    for side in ("left", "bottom"):
        votes = {}
        for frame in sampled:
            for key, runs in frame["edge_candidates"].items():
                if not key.startswith(side + "-"):
                    continue
                # 同帧相邻色块不能重复投票。
                points = {(key, pos + delta, color) for pos, color in runs for delta in (-1, 0, 1)}
                for point in points:
                    votes.setdefault(point, set()).add(frame["t"])
        stable = {}
        for (key, pos, color), stamps in sorted(votes.items()):
            if len(stamps) < minimum:
                continue
            locations = stable.setdefault(key, [])
            if not locations or pos - locations[-1][0] >= 4:
                locations.append((pos, color, stamps))
        best = []
        for locations in stable.values():
            if len(locations) < 5 or locations[-1][0] - locations[0][0] < SIZE // 5:
                continue
            times = [f["t"] for f in sampled
                     if sum(f["t"] in stamps for _, _, stamps in locations) >= 5]
            if len(times) >= minimum and len(times) > len(best):
                best = times
        if best:
            yield side, best, len(sampled)
