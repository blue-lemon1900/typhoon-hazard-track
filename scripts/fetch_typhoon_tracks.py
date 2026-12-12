"""从年度台风列表批量获取中央气象台轨迹，默认复用已保存的详情。"""

import argparse
import sys
import time
from pathlib import Path

import httpx

from typhoon_hazard_track import http_client
from typhoon_hazard_track.nmc import decode_json, save_json
from typhoon_hazard_track.tracks import observation_rows, split_tracks

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
BASE_URL = "https://typhoon.nmc.cn/weatherservice/typhoon/jsons"


def read_ids(year: int | None) -> list[int]:
    raw = DATA_DIR / "raw"
    if year is None:
        files = sorted(raw.glob("list_[0-9][0-9][0-9][0-9].json"))
    else:
        files = [raw / f"list_{year}.json"]
    ids = {}
    for path in files:
        rows = decode_json(path.read_bytes()).get("typhoonList")
        if not isinstance(rows, list):
            raise TypeError(f"{path} 缺少台风列表")
        for index, row in enumerate(rows):
            if not isinstance(row, list) or not row or not str(row[0]).isdecimal():
                raise ValueError(f"{path} 第 {index + 1} 条记录的台风 ID 无效")
            ids[int(row[0])] = None
    if not ids:
        raise ValueError("请先在 data/raw 下准备年度台风列表 list_YYYY.json")
    return list(ids)


def fetch_details(nmc_id: int, client: httpx.Client) -> dict:
    response = http_client.get(f"{BASE_URL}/view_{nmc_id}", client=client)
    return decode_json(response.content)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, help="只处理指定年份的本地列表")
    parser.add_argument(
        "--id", type=int, dest="nmc_id", help="只处理指定的中央气象台记录 ID"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--force", action="store_true", help="重新下载已有详情")
    mode.add_argument("--offline", action="store_true", help="只解析本地已保存的详情")
    args = parser.parse_args()
    try:
        ids = read_ids(args.year)
    except (OSError, ValueError, TypeError) as exc:
        parser.error(str(exc))
    if args.nmc_id is not None:
        if args.nmc_id not in ids:
            parser.error(f"指定列表中找不到 ID {args.nmc_id}")
        ids = [args.nmc_id]

    if args.offline:
        ids = [i for i in ids if (DATA_DIR / "raw" / f"view_{i}.json").is_file()]
        if not ids:
            parser.error("未找到与列表匹配的本地详情文件")

    failures = []
    downloaded = observed = predicted = radius_count = 0
    last_request = 0.0
    with httpx.Client() as client:
        for nmc_id in ids:
            path = DATA_DIR / "raw" / f"view_{nmc_id}.json"
            try:
                cached = path.exists()
                if args.offline or (cached and not args.force):
                    data = decode_json(path.read_bytes())
                else:
                    time.sleep(max(0, last_request + 1 - time.monotonic()))
                    last_request = time.monotonic()
                    data = fetch_details(nmc_id, client)
                    downloaded += 1
                    observation_rows(data, nmc_id)
                    if not cached:
                        # 首次下载保留原始资料，遇到新格式可在本地重新解析。
                        save_json(path, data)
                tracks = split_tracks(data, nmc_id)
                if cached and args.force:
                    save_json(path, data)
                save_json(DATA_DIR / "processed" / f"tracks_{nmc_id}.json", tracks)
                obs = len(tracks["observations"])
                forecasts = len(tracks["forecasts"])
                rings = len(tracks["wind_radii"])
                observed += obs
                predicted += forecasts
                radius_count += rings
                print(f"{nmc_id} 实测 {obs} 条，预报 {forecasts} 条，风圈 {rings} 条")
            except (
                OSError,
                httpx.HTTPError,
                ValueError,
                TypeError,
                OverflowError,
            ) as exc:
                print(f"{nmc_id} 处理失败，{exc}", file=sys.stderr)
                failures.append(nmc_id)

    print(
        f"成功 {len(ids) - len(failures)}/{len(ids)}，下载 {downloaded}，"
        f"实测 {observed}，预报 {predicted}，风圈 {radius_count}"
    )
    if failures:
        raise SystemExit(f"失败 ID {', '.join(map(str, failures))}")


if __name__ == "__main__":
    main()
