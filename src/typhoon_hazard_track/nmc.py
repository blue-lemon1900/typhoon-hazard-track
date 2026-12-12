"""中央气象台列表与详情共用的 JSON 读写逻辑。"""

import json
import re
from pathlib import Path
from tempfile import TemporaryDirectory


def decode_json(content: bytes) -> dict:
    """兼容 JSON 和 JSONP，只解析回调的参数。"""
    text = content.decode("utf-8-sig").strip()
    callback = re.fullmatch(r"[\w.$]*\s*\((.*)\)\s*;?", text, re.DOTALL)
    data = json.loads(callback.group(1) if callback else text)
    if not isinstance(data, dict):
        raise TypeError("中央气象台接口应返回 JSON 对象")
    return data


def save_json(output: Path, data: dict) -> None:
    """在目标目录内写完临时文件，再原子替换已有文件。"""
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as tmp:
        path = Path(tmp) / output.name
        content = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
        path.write_text(content + "\n", encoding="utf-8")
        path.replace(output)
