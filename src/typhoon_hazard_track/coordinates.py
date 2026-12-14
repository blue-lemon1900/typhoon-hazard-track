"""GCJ-02 常用偏移模型的数值逆解，不提供测绘级精度保证。"""

import math


def wgs84_to_gcj02(longitude: float, latitude: float) -> tuple[float, float]:
    """常用正向偏移模型，矩形适用范围外保持原值。"""
    if not (72.004 <= longitude <= 137.8347 and 0.8293 <= latitude <= 55.8271):
        return longitude, latitude
    x, y = longitude - 105, latitude - 35
    dlat = -100 + 2*x + 3*y + 0.2*y*y + 0.1*x*y + 0.2*math.sqrt(abs(x))
    dlat += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
    dlat += (20*math.sin(y*math.pi) + 40*math.sin(y*math.pi/3))*2/3
    dlat += (160*math.sin(y*math.pi/12) + 320*math.sin(y*math.pi/30))*2/3
    dlon = 300 + x + 2*y + 0.1*x*x + 0.1*x*y + 0.1*math.sqrt(abs(x))
    dlon += (20*math.sin(6*x*math.pi) + 20*math.sin(2*x*math.pi))*2/3
    dlon += (20*math.sin(x*math.pi) + 40*math.sin(x*math.pi/3))*2/3
    dlon += (150*math.sin(x*math.pi/12) + 300*math.sin(x*math.pi/30))*2/3
    rad = math.radians(latitude)
    eccentricity = 0.006693421622965943
    magic = 1 - eccentricity * math.sin(rad)**2
    axis = 6378245.0
    dlat = dlat*180 / ((axis*(1-eccentricity)/(magic*math.sqrt(magic)))*math.pi)
    dlon = dlon*180 / ((axis/math.sqrt(magic)*math.cos(rad))*math.pi)
    return longitude + dlon, latitude + dlat


def gcj02_to_wgs84(longitude: float, latitude: float) -> tuple[float, float]:
    """迭代求逆，收敛阈值为角度残差，不代表真实位置精度。"""
    if not (math.isfinite(longitude) and math.isfinite(latitude)):
        raise ValueError("坐标必须为有限数值")
    if not (-180 <= longitude <= 180 and -90 <= latitude <= 90):
        raise ValueError("坐标超出经纬度范围")
    lon, lat = longitude, latitude
    for _ in range(30):
        projected_lon, projected_lat = wgs84_to_gcj02(lon, lat)
        dx, dy = projected_lon - longitude, projected_lat - latitude
        if max(abs(dx), abs(dy)) < 1e-10:
            return lon, lat
        lon -= dx
        lat -= dy
    raise ValueError("GCJ-02 逆转换未收敛")


def gcj02_coordinates_to_wgs84(longitudes, latitudes):
    """适配 Shapely 的批量二维坐标转换回调。"""
    converted = [gcj02_to_wgs84(float(lon), float(lat))
                 for lon, lat in zip(longitudes, latitudes)]
    return tuple(zip(*converted)) if converted else ((), ())
