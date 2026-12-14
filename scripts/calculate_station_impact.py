"""计算 2026 年有广东省登陆记录的台风对全部站点的影响，默认写入统计表。"""

import argparse
import os

from sqlalchemy.exc import SQLAlchemyError

from typhoon_hazard_track.database import database_engine
from typhoon_hazard_track.impact_importer import run_impacts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true", help="只读数据库，试算并打印汇总")
    args = parser.parse_args()
    password = os.environ.get("DB_PASSWORD")
    if not password:
        parser.error("请先设置 DB_PASSWORD 环境变量")
    engine = database_engine(password)
    try:
        count = run_impacts(engine, args.dry_run)
    except (ValueError, ArithmeticError, SQLAlchemyError) as exc:
        message = str(getattr(exc, "orig", exc)).replace(password, "***")
        raise SystemExit(f"统计失败，{message}") from None
    finally:
        engine.dispose()
    if args.dry_run:
        print(f"试算完成，共 {count} 条，未写入数据库。")
    else:
        print(f"统计完成，已提交 {count} 条站点影响记录。")


if __name__ == "__main__":
    main()
