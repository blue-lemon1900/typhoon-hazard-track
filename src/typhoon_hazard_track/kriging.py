"""按台风读取归一化危险性指数，用局部普通克里金生成广东省 GeoTIFF。"""

from dataclasses import dataclass
from math import ceil, floor, isfinite
from pathlib import Path
from tempfile import NamedTemporaryFile

import numpy as np
import rasterio
from pyproj import Transformer
from pyproj.crs import ProjectedCRS
from pyproj.crs.coordinate_operation import LambertConformalConic2SPConversion
from rasterio.features import geometry_mask
from rasterio.transform import from_origin, xy as pixel_centers
from scipy.optimize import minimize_scalar
from scipy.spatial import cKDTree
from scipy.spatial.distance import pdist
from shapely import transform
from sqlalchemy import text

from .database import database_engine
from .region_entries import load_boundary

OUTPUT_DIR = Path("data/processed")
TYPHOON_ID_PATTERN = r"^[A-Za-z0-9_-]{1,36}$"
DEFAULT_RESOLUTION_M = 1000

CRS = ProjectedCRS(
    name="WGS 84 / Guangdong Lambert Conformal Conic",
    geodetic_crs="EPSG:4326",
    conversion=LambertConformalConic2SPConversion(
        latitude_first_parallel=21, latitude_second_parallel=25,
        latitude_false_origin=23, longitude_false_origin=113.5,
        easting_false_origin=500000, northing_false_origin=500000,
    ),
)
PROJECT = Transformer.from_crs(4326, CRS, always_xy=True)
NODATA = -9999.0
NEIGHBORS = 16

SAMPLES = text("""
    SELECT s.longitude, s.latitude, i.hazard_index_normalized
    FROM typhoon.typhoon_station_impact i
    LEFT JOIN typhoon.station s ON s.id = i.station_id
    WHERE i.typhoon_id = :typhoon_id
    ORDER BY i.station_id
""")


class NoImpactData(ValueError):
    """指定台风没有站点影响记录。"""


@dataclass(frozen=True)
class ExportResult:
    path: Path
    stations: int
    missing: int
    width: int
    height: int
    valid: int
    clipped: int


def read_samples(engine, typhoon_id):
    with engine.connect() as connection:
        rows = connection.execute(SAMPLES, {"typhoon_id": typhoon_id}).all()
    if not rows:
        raise NoImpactData(f"没有找到台风 {typhoon_id} 的站点影响记录")
    if any(lon is None or lat is None for lon, lat, _ in rows):
        raise ValueError("存在未关联到站点或缺少坐标的影响记录")
    samples = [row for row in rows if row[2] is not None]
    return np.asarray(samples, dtype=float).reshape(-1, 3), len(rows) - len(samples)


def variogram(distance, scale):
    """单位基台、零块金的 Matérn 3/2 半变异函数。"""
    h = distance / scale
    return -np.expm1(-h) - h * np.exp(-h)


def fit_scale(xy, values):
    """以样本方差作为基台，拟合近距离至半个站网跨度的经验半变异函数。"""
    distances = pdist(xy)
    limit = max(distances.min(), distances.max() / 2)
    selected = distances <= limit
    distances = distances[selected]
    gamma = pdist(values[:, None], "sqeuclidean")[selected] / (2 * values.var())
    bins = np.minimum((distances / limit * 20).astype(int), 19)
    counts = np.bincount(bins)
    valid = counts > 0
    lags = np.bincount(bins, weights=distances)[valid] / counts[valid]
    observed = np.bincount(bins, weights=gamma)[valid] / counts[valid]

    def loss(scale):
        return np.mean((variogram(lags, scale) - observed) ** 2)

    fit = minimize_scalar(loss, bounds=(distances.min() / 10, limit), method="bounded")
    if not fit.success:
        raise ValueError("半变异函数拟合失败")
    return fit.x


def ordinary_kriging(tree, values, targets, scale):
    """按像元中心选取近邻，分批求解带权重和为 1 约束的普通克里金方程。"""
    k = min(NEIGHBORS, tree.n)
    result = np.empty(len(targets))
    for start in range(0, len(targets), 2048):
        distances, indices = tree.query(targets[start:start + 2048], k=k)
        neighbors = tree.data[indices]
        dx = neighbors[:, :, None, 0] - neighbors[:, None, :, 0]
        dy = neighbors[:, :, None, 1] - neighbors[:, None, :, 1]
        matrix = np.ones((len(indices), k + 1, k + 1))
        matrix[:, :k, :k] = variogram(np.sqrt(dx * dx + dy * dy), scale)
        matrix[:, k, k] = 0
        rhs = np.ones((len(indices), k + 1, 1))
        rhs[:, :k, 0] = variogram(distances, scale)
        weights = np.linalg.solve(matrix, rhs)[:, :k, 0]
        result[start:start + len(indices)] = (weights * values[indices]).sum(axis=1)
    if not np.isfinite(result).all():
        raise ValueError("克里金计算产生非有限数值")
    return result


def _write_blocks(dst, region, xy, values):
    tree = cKDTree(xy)
    scale = fit_scale(xy, values) if np.ptp(values) else None
    dst.update_tags(station_count=len(values), method="ordinary_kriging" if scale else "constant")
    if scale:
        dst.update_tags(variogram="Matern_3/2", scale_m=scale,
                        neighbors=min(NEIGHBORS, len(values)))
    valid = clipped = 0
    for _, window in dst.block_windows(1):
        local = dst.window_transform(window)
        inside = geometry_mask([region], (window.height, window.width), local, invert=True)
        block = np.full(inside.shape, NODATA, dtype="float32")
        rows, cols = np.nonzero(inside)
        valid += len(rows)
        if scale is None:
            block[inside] = values[0]
        elif len(rows):
            targets = np.column_stack(pixel_centers(local, rows, cols))
            z = ordinary_kriging(tree, values, targets, scale)
            clipped += int(np.count_nonzero((z < 0) | (z > 1)))
            block[inside] = np.clip(z, 0, 1)
        dst.write(block, 1, window=window)
    if not valid:
        raise ValueError("省界内没有像元中心，请减小分辨率数值")
    return valid, clipped


def write_geotiff(path: Path, typhoon_id: str, samples, boundary, resolution=DEFAULT_RESOLUTION_M):
    """输入列为 WGS84 经度、纬度和归一化指数。按米对齐网格，成功后替换目标。"""
    if not isfinite(resolution) or resolution <= 0:
        raise ValueError("分辨率必须是正的有限米数")
    if len(samples) < 3:
        raise ValueError("归一化指数非空的站点不足 3 个")
    lon, lat, values = samples.T
    if not np.isfinite(samples).all() or np.any((values < 0) | (values > 1)):
        raise ValueError("站点数据必须为有限数值，归一化指数须在 0 至 1 之间")
    xy = np.column_stack(PROJECT.transform(lon, lat, errcheck=True))
    if len(np.unique(xy, axis=0)) != len(xy):
        raise ValueError("存在重复站点坐标，请先核对数据")
    if np.linalg.matrix_rank(xy - xy[0]) < 2:
        raise ValueError("站点共线，无法可靠地进行面插值")
    region = transform(boundary, PROJECT.transform, interleaved=False)
    west, south, east, north = region.bounds
    left, top = floor(west / resolution), ceil(north / resolution)
    width = ceil(east / resolution) - left
    height = top - floor(south / resolution)
    affine = from_origin(left * resolution, top * resolution, resolution, resolution)

    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, suffix=".tif", delete_on_close=False) as tmp:
        tmp.close()
        with rasterio.open(
            tmp.name, "w", driver="GTiff", width=width, height=height,
            count=1, dtype="float32", nodata=NODATA, crs=CRS.to_wkt(), transform=affine,
            tiled=True, blockxsize=256, blockysize=256, compress="deflate", predictor=3,
            BIGTIFF="IF_SAFER",
        ) as dst:
            dst.set_band_description(1, "hazard_index_normalized")
            dst.update_tags(typhoon_id=typhoon_id)
            valid, clipped = _write_blocks(dst, region, xy, values)
        Path(tmp.name).replace(path)
    return width, height, valid, clipped


def export_hazard_geotiff(typhoon_id: str, resolution_m: int, password: str, directory: Path):
    """命令行和 HTTP 共用的单场台风导出流程。"""
    engine = database_engine(password)
    try:
        samples, missing = read_samples(engine, typhoon_id)
    finally:
        engine.dispose()
    boundary = load_boundary(Path("data/geojson/广东省-省级.geojson"))
    path = directory / f"hazard_index_normalized_{typhoon_id}_{resolution_m}m.tif"
    stats = write_geotiff(path, typhoon_id, samples, boundary, resolution_m)
    return ExportResult(path, len(samples), missing, *stats)
