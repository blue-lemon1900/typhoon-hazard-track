"""台风轨迹点数据处理与计算。"""

import os
from pathlib import Path


def main() -> None:
    password = os.environ.get("DB_PASSWORD")
    if not password:
        raise SystemExit("请先在本地终端设置环境变量 DB_PASSWORD。")

    from sqlalchemy.exc import SQLAlchemyError

    from .importer import run_import

    try:
        run_import(password, Path.cwd() / "data" / "raw")
    except (ValueError, TypeError, OSError) as exc:
        raise SystemExit(f"导入中止，整批回滚。{exc}") from exc
    except SQLAlchemyError as exc:
        original = getattr(exc, "orig", exc)
        raise SystemExit(
            f"数据库操作失败，{str(original).replace(password, '***')}"
        ) from None
