"""按年份下载中央气象台台风列表，默认获取 2024 年数据。"""

import argparse
from pathlib import Path

import httpx

from typhoon_hazard_track import http_client
from typhoon_hazard_track.nmc import decode_json, save_json

RAW_DIR = Path(__file__).resolve().parents[1] / "data" / "raw"


def fetch_typhoon_list(year: int, *, client: httpx.Client | None = None) -> dict:
    url = f"https://typhoon.nmc.cn/weatherservice/typhoon/jsons/list_{year}"
    response = http_client.get(url, client=client)
    data = decode_json(response.content)
    if not isinstance(data.get("typhoonList"), list):
        raise TypeError("接口响应中缺少有效的 typhoonList 数组")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2024, help="四位年份，默认 2024")
    year = parser.parse_args().year
    if not 1000 <= year <= 9999:
        parser.error("请使用四位年份")

    output = RAW_DIR / f"list_{year}.json"
    try:
        data = fetch_typhoon_list(year)
        save_json(output, data)
    except (OSError, httpx.HTTPError, ValueError, TypeError) as exc:
        raise SystemExit(f"获取或保存 {year} 年台风列表失败，原因是 {exc}") from exc

    print(f"{year} 年共 {len(data['typhoonList'])} 条记录，已保存至 {output}")


if __name__ == "__main__":
    main()
