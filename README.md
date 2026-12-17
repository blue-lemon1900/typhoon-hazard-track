# 台风轨迹数据采集与导入

从中央气象台采集年度台风列表和轨迹详情，将台风、实况点、预报点和风圈半径导入 PostgreSQL。项目使用 Python 3.13 和 uv，采集使用 HTTPX 与 Tenacity，入库使用 SQLAlchemy 2 和 Psycopg 3。

**已有四张表和完整原始数据时**，可直接跳到[导入数据库](#导入数据库)。所有终端命令都在项目根目录执行。

## 数据来源、使用与免责声明

本项目供编程学习和技术交流。**开源许可仅适用于项目代码**，详见 [Apache License 2.0](LICENSE)。

脚本采集的台风列表、实况轨迹、预报轨迹和风圈数据来自[中央气象台台风网](https://typhoon.nmc.cn/)。相关数据和气象产品的权利由国家气象中心及其他相关权利人依法享有。运行脚本前，请确认已取得下载和使用数据所需的授权。引用时请注明来源，商业使用前须取得书面授权，对外发布气象信息时须保持原文完整、准确。详见[中央气象台《网站声明》](https://www.nmc.cn/publish/cms/view/722665831f0a4e98800c41e691444963.html)。

数据和处理结果可能存在误差、缺失或延迟。涉及防灾避险、航行等安全决策，请以气象主管机构发布的最新预报和预警为准。使用者应对自己的数据采集、使用和传播行为负责。在适用法律允许的范围内，项目作者和贡献者不承担因使用本项目、相关数据或处理结果造成的损失。

## 准备环境

```sh
uv sync --locked
```

需要访问数据库的命令连接 `typhoon_hazard` 数据库，使用角色 `typhoon_user`，按 `typhoon,public` 的顺序查找表。主机、端口和连接选项见 [database.py](src/typhoon_hazard_track/database.py)。密码从环境变量 `DB_PASSWORD` 读取。

## 启动 HTTP 服务

使用 Uvicorn 启动 [FastAPI 应用](src/typhoon_hazard_track/api.py)。启动服务不会执行数据导入。仅使用健康检查时无需数据库密码。要导出 GeoTIFF，请在启动前为 Python 服务设置 `DB_PASSWORD`。

```sh
uv run uvicorn typhoon_hazard_track.api:app
```

默认监听 `127.0.0.1:8000`，仅供本机调用。开发时可在命令末尾加 `--reload`。在另一个终端验证连通性，或用同机 Java 客户端向同一地址发送 GET 请求。

```sh
curl http://127.0.0.1:8000/health
```

成功时返回 HTTP 200 和 `{"status":"ok"}`，仅表示 HTTP 服务可响应。可在 [Swagger UI](http://127.0.0.1:8000/docs) 中调试接口，或通过 [OpenAPI JSON](http://127.0.0.1:8000/openapi.json) 查看接口定义。

Java 11 及以上版本可用 JDK 自带的 `HttpClient`。直连 Uvicorn 时指定 HTTP/1.1，可避免客户端尝试升级到 HTTP/2 时产生的服务端警告。

```java
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.time.Duration;

class HealthCheck {
    public static void main(String[] args) throws Exception {
        var client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:8000/health"))
                .timeout(Duration.ofSeconds(5))
                .GET()
                .build();
        var response = client.send(request, HttpResponse.BodyHandlers.ofString());
        System.out.println(response.statusCode() + " " + response.body());
    }
}
```

### Java 调用 GeoTIFF 导出接口

`POST /api/typhoons/{typhoon_id}/hazard-geotiff?resolution_m=1000`
完整参数、错误响应和 Java 下载示例见[GeoTIFF 接口说明](docs/hazard-geotiff-api.md)。

路径参数使用 `typhoon_list.id`，可选查询参数 `resolution_m` 是正整数米，默认 1000。请求无需正文。
每次请求都会重新读取站点数据并计算。服务端将文件保存到
`data/processed/hazard_index_normalized_<台风ID>_<分辨率>m.tif`，同名文件在成功后原子替换。
成功时返回 HTTP 200、`Content-Type: image/tiff` 和带文件名的 `Content-Disposition`。Java 端可直接保存响应流，无需挂载 Python 的目录。

```sh
curl --fail --request POST --output hongxia.tif \
  'http://127.0.0.1:8000/api/typhoons/01a26b21-19a4-79df-8809-06696e5a3919/hazard-geotiff?resolution_m=1000'
```

Java 11 及以上版本可按以下示例下载。错误响应为 JSON，先检查状态码再写文件。

```java
import java.io.IOException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.time.Duration;

class DownloadHazard {
    public static void main(String[] args) throws Exception {
        String id = "01a26b21-19a4-79df-8809-06696e5a3919";
        int resolution = 1000;
        String url = "http://127.0.0.1:8000/api/typhoons/" + id
                + "/hazard-geotiff?resolution_m=" + resolution;
        var client = HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).build();
        var request = HttpRequest.newBuilder(URI.create(url))
                .timeout(Duration.ofMinutes(2))
                .POST(HttpRequest.BodyPublishers.noBody())
                .build();
        var response = client.send(request, HttpResponse.BodyHandlers.ofInputStream());
        try (var body = response.body()) {
            if (response.statusCode() != 200) {
                throw new IOException("HTTP " + response.statusCode() + " "
                        + new String(body.readAllBytes(), StandardCharsets.UTF_8));
            }
            Path file = Path.of("hazard_" + id + "_" + resolution + "m.tif");
            Files.copy(body, file, StandardCopyOption.REPLACE_EXISTING);
        }
    }
}
```

| HTTP 状态码 | 说明 |
| --- | --- |
| 404 | 该台风没有站点影响记录 |
| 422 | 参数无效或站点数据不满足插值条件 |
| 500 | 计算或文件读写失败 |
| 503 | 服务端未配置数据库密码或查询失败 |

每个 Uvicorn 工作进程一次计算一场台风，其他导出请求会等待。分辨率数值越小，计算和下载通常越耗时。
接口未配置鉴权。跨主机调用时，请将服务绑定到受信任的内网地址，Java 端使用该地址访问。

## 建表与授权

### 首次建表

项目使用 PostgreSQL 19 和 PostGIS。连接到 `typhoon_hazard` 后，使用具备相应权限的角色准备模式和扩展。

```sql
CREATE SCHEMA IF NOT EXISTS typhoon;
CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA public;
SET search_path TO typhoon, public;
```

建表脚本使用未限定模式的表名。请在设置好 `search_path` 的同一会话中按顺序执行以下脚本。四张表已存在时直接检查授权。

| 顺序 | 脚本 | 创建的表 |
| --- | --- | --- |
| 1 | [typhoon_list.sql](sql/typhoon_list.sql) | 台风列表 `typhoon_list` |
| 2 | [typhoon_tracks.sql](sql/typhoon_tracks.sql) | 实况点 `typhoon_observation`、预报点 `typhoon_forecast` |
| 3 | [typhoon_wind_radius.sql](sql/typhoon_wind_radius.sql) | 风圈半径 `typhoon_wind_radius` |

### 已有表和未来新表的权限

使用有授权权限的建表角色执行 [typhoon_privileges.sql](sql/typhoon_privileges.sql)。脚本授予 `typhoon_user` 对 `typhoon` 模式的 `USAGE` 权限，以及该模式下所有现有表的 `SELECT`、`INSERT`、`UPDATE`、`DELETE` 权限。

脚本中的 `ALTER DEFAULT PRIVILEGES` 让**当前建表角色**以后在 `typhoon` 模式下创建的表自动获得相同授权。若有多个建表角色，每个角色都需执行一次这条默认授权语句。

## 采集数据

以 2024 年为例，先下载年度列表，再用列表中的中央气象台记录 ID（`nmc_id`）逐场获取轨迹详情。

```sh
uv run scripts/fetch_typhoon_list.py --year 2024
uv run scripts/fetch_typhoon_tracks.py --year 2024
```

年度列表脚本默认年份为 2024。轨迹脚本默认遍历本地全部年度列表，复用已有详情并下载缺失文件。采集中断后可再次执行同一命令。

| 需求 | 命令 |
| --- | --- |
| 补齐所有年度的轨迹详情 | `uv run scripts/fetch_typhoon_tracks.py` |
| 获取本地列表中的指定台风 | `uv run scripts/fetch_typhoon_tracks.py --id 3276378` |
| 重新下载指定台风的详情 | `uv run scripts/fetch_typhoon_tracks.py --id 3276378 --force` |
| 离线重新解析已有详情 | `uv run scripts/fetch_typhoon_tracks.py --offline` |

`--id` 要求该记录已出现在本地列表中。示例 `3276378` 来自 2025 年列表。`--offline` 只处理已有详情，`--force` 会重新下载，两者互斥。

| 文件 | 内容和用途 |
| --- | --- |
| `data/raw/list_YYYY.json` | 年度台风列表，决定导入范围 |
| `data/raw/view_<nmc_id>.json` | 每场台风的原始详情，包含实况、预报和风圈数据 |
| `data/processed/tracks_<nmc_id>.json` | 轨迹脚本生成的结构化结果，便于核对字段 |

Git 默认忽略这两个目录中的本地数据文件。导入程序只读取 `data/raw/`，并在内存中重新解析原始数据。

## 导入数据库

**执行前确认导入范围。** 入口会读取 `data/raw/` 下的全部年度列表。每条列表记录都需要有对应的详情文件。采集时指定的 `--year` 或 `--id` 只影响当次采集。

已设置 `DB_PASSWORD` 时直接运行以下命令。

```sh
uv run typhoon-hazard-track
```

也可以在 zsh 中隐藏输入密码，运行完毕后清除变量。

```zsh
read -rs 'DB_PASSWORD?数据库密码：'
echo
export DB_PASSWORD
uv run typhoon-hazard-track
unset DB_PASSWORD
```

使用 PyCharm 时，选择 `.venv/bin/python`，将工作目录设为项目根目录，在运行配置中设置 `DB_PASSWORD`，然后运行 [main.py](main.py)。

### 重复导入与冲突

一次运行使用一个事务。程序跳过内容相同的记录，补齐缺失记录，提交成功后打印各表的新增和跳过数量。遇到同键内容冲突、库内重复匹配、详情文件缺失或状态无法识别时，整批回滚。

| 数据 | 匹配依据 |
| --- | --- |
| 台风 | 列表年份和 `nmc_id` |
| 实况点 | 同一台风内的 `nmc_point_id` |
| 预报点 | 同一台风内的实况点、预报机构、起报时间和预报时效 |
| 风圈 | 同一台风内的实况点和风圈代码 |

导入命令只执行查询和新增。刷新接口数据后，若同一台风的状态从 `start` 变为 `stop`，程序会报告 `status` 冲突。请根据提示核对来源文件和库内记录，确定处理方式后再重跑。匹配逻辑见 [importer.py](src/typhoon_hazard_track/importer.py)。

## 数据约定

- 各表使用独立的 `varchar(36)` 主键，默认由 PostgreSQL 生成 UUIDv7。应用通过 `typhoon_id` 关联台风，通过 `observation_id` 关联所属实况点。来源点 ID 可能跨台风重复。
- 列表保留 `nameless` 记录。`start` 对应进行中（0），`stop` 对应已结束（1）。
- 时间统一按 UTC 解析。预报目标时间等于起报时间加上预报时效，时效单位为小时。
- 风圈按 `30KTS`、`50KTS`、`64KTS` 分别映射为 7、10、12 级，按东北、东南、西南、西北记录半径，单位为千米。
- 实况表和预报表的 `geom` 由经纬度自动生成，类型为 `geometry(Point, 4326)`，并建立 GiST 索引。经度保留接口原值，例如 `190.9`。地图框选时需让选区与轨迹采用相同的经度范围。

## 常见问题

| 现象 | 排查方法 |
| --- | --- |
| `No route to host` | 检查运行终端所在网络能否访问配置的数据库主机和端口。macOS 用户可检查终端或 IDE 的本地网络权限。 |
| `password authentication failed` | 确认当前终端或 PyCharm 运行配置中的 `DB_PASSWORD` 与数据库角色匹配。 |
| `permission denied for table` | 核对表所在模式、表所有者及当前角色。若表在 `typhoon` 模式下，按[建表与授权](#建表与授权)检查授权。 |
| 缺少 `view_*.json` | 运行轨迹采集脚本补齐缺失详情，检查输出中的失败 ID，再重新导入。 |

## 生成模拟站点

先创建 [station.sql](sql/station.sql) 中的表并授予现有入库账号权限。
脚本仅生成模拟位置，不生成任何真实气象观测值。默认区域文件为
`data/geojson/广东省.geojson`，数量为 4000，省级名称为广东省。
只在文件实际覆盖的范围中采样，不补充缺失行政区。

输入坐标系通过 `--input-crs` 指定。当前广东省文件已由用户确认是 GCJ-02，
使用以下命令。脚本先在内存转换各区域边界，再统一按 WGS84 生成站点。
GCJ-02 使用常见偏移模型的迭代逆解，属于近似转换，不保证测绘级精度。
迭代残差仅反映模型数值收敛，不代表实际位置精度。
亦支持 PyProj 可识别的地理坐标系，例如 WGS84 输入使用 `--input-crs EPSG:4326`。

```sh
uv run scripts/generate_stations.py --input-crs GCJ-02 --repair-geometries --dry-run
uv run scripts/generate_stations.py --input-crs GCJ-02 --repair-geometries
```

第二条命令需要设置 `DB_PASSWORD`，连接配置复用 `database.py`，写入
`typhoon.station`。`--dry-run` 只在内存验证，不连接数据库或输出数据文件。
当前广东省文件中有 7 个自相交边界，默认拒绝处理。显式指定
`--repair-geometries` 才会在内存中用 Shapely `make_valid` 修复，原文件保持不变。
修复可能改变局部边界，请在正式使用前核对。

使用局部等面积投影，递归将边界切分成相近面积的小区域，每个小区域随机取点，
使点数精确且整体分布均匀。默认随机种子为 42，可通过 `--seed` 调整。
此方法不保证每座小岛、每个区县都有点，也不保证最小点间距。
编号从 `SIM000001` 开始，名称从 `模拟站点000001` 开始。
区县名称从输入文件读取，地市、海拔和站点类型留空，状态使用表默认启用值。
其他省份输入须同时指定 `--province`。

入库沿用单事务及同编号内容比对逻辑。相同内容跳过，重复编号或内容冲突时
整批回滚，不删除或覆盖已有站点。更改数量、种子或边界后重复执行可能产生冲突。

## 检测并保存进入区域候选事件

设置 `DB_PASSWORD` 后运行以下命令。

```sh
uv run scripts/detect_region_entries.py
```

默认使用 `data/geojson/广东省-省级.geojson`，坐标系按用户确认为 GCJ-02，
在内存中转换为 WGS84。可通过 `--geojson` 指定其他 GCJ-02 区域文件。
无效几何默认拒绝处理，只有明确指定 `--repair-geometries` 才在内存修复。

脚本只从 `typhoon_list` 和 `typhoon_observation` 读取台风及实测轨迹，完全不查询预报表。
计算和写入使用 `typhoon_landfall`，轨迹点间按经纬度直线连接，时间按线段比例估算。
进入时间和位置是候选估算值，不代表已确认的海岸登陆。每条记录标记
`source_name = 'typhoon_observation'`，说明字段保存相邻实测点 ID 及候选事件标记。
省份从 GeoJSON 文件名得到，`city` 和 `county` 留空。`pressure_hpa` 和 `wind_speed_ms` 按进入时刻在前后实测点之间线性插值，写入两位小数；单侧缺失时使用另一侧实测值，两侧都缺失则留空。`intensity` 是等级代码，不做数值插值，取时间最近的非空实测值，正好居中时取进入前的点。脚本会在终端显示这三个估算值。

程序以事务保存结果。同一相邻实测点区间的候选事件可重复执行，已有脚本生成记录会更新，
内容一致的记录跳过，不会修改其他来源的登陆记录，也不会自动删除后来不再命中的旧候选记录。
每次运行在终端输出命中台风和候选事件详情。运行账号须有读取两张来源表及
对 `typhoon_landfall` 查询、新增、更新的权限。

仅接触边界或沿边界行进不计入。台风首个实测点已在区域内时，脚本会单独提示，
但无法由该轨迹确定进入时间。相邻点间的实际路径未知，实测间隔越长，时间和位置的不确定性越高。
省级边界也可能使从陆上进入区域的台风命中，因此结果不能直接视为海岸登陆。

## 台风站点影响统计表

按上文设置 `search_path` 后执行 [typhoon_station_impact.sql](sql/typhoon_station_impact.sql)。
已有表需确保包含 `hazard_index_normalized` 列。先设置 `DB_PASSWORD`，在项目根目录执行只读试算。

```sh
uv sync --locked
uv run scripts/calculate_station_impact.py --dry-run
```

确认命中台风、站点数量和缺报提示后，执行以下命令写入统计表。

```sh
uv run scripts/calculate_station_impact.py
```

脚本选取 `typhoon_list.list_year = 2026` 且 `typhoon_landfall` 至少有一条
`province = '广东省'` 的台风，包含按行政边界推算的候选事件。同一场台风只算一次，
使用整场实测轨迹和对应风圈，覆盖 `station` 全表，含远距离和停用站点。
所有台风在同一事务内按 `(typhoon_id, station_id)` 新增或更新，保留主键，
刷新计算时间和版本，缺失指标也会覆盖为 NULL。失败整批回滚，未入选的旧记录保持原样。

### 三阶段试算方法（holland-trial-v2）

1. **距离和风圈**。按观测时间连接相隔不超过 6 小时的实测点，沿球面短弧匀速移动，
   求站点到弧段及实测端点的最短距离。最近时刻中心气压、风速和移速按时间线性插值，
   强度取最近的非空代码。按最多 5 分钟一步采样，四象限半径随时间线性变化，
   以相邻采样状态变化的中点估算进出时刻，分别累加 30、50、64 节风圈覆盖时长。
   观测开始或结束时已处于风圈内，无法确定的进出时刻留空。
2. **站点风速与气压**。简化 Holland 模型采用环境气压 1010 hPa、形状参数 1.5。
   每个实测点分象限用可用风圈外侧解反推最大风速半径 R，多个阈值取中位数，
   无有效解取 30 km。R、中心附近最大风速 V 及中心气压 P 随时间线性变化。
   对距离 r（km），令 x = (R/r)^1.5，站点风速为 V × √(x × exp(1−x))，
   气压为 P + (1010−P) × exp(−x)。中心取零风速和中心气压。分别记录全程采样的
   风速峰值、气压最低值及出现时间。模型未校准，未模拟地形、地表粗糙度及移速不对称效应。
3. **综合危险性**。Vmax 为站点模型峰值风速（m/s），H 为模型风速达到 30 节的累计小时数。
   指数为 `70 × min(Vmax / 50, 1) + 30 × min(H / 24, 1)`，保留四位小数。
   等级 1 至 5 的分界为 20、40、60、80，达到分界值进入上一级。仅用于模拟趋势比较。
   每场台风按全部站点的有效 `hazard_index` 求最小值和最大值，计算
   `hazard_index_normalized = (指数 − 最小值) / (最大值 − 最小值)`，保留六位小数。
   有效指数全部相同时记 0，缺失值不参与计算且归一化结果留空。
   归一化值用于比较同一场台风下各站点的相对危险性，跨台风比较仍使用原指数。

缺圈时，只有中心附近最大风速低于该阈值才判定未覆盖。已报的零半径保留。
某等级有未知时段时，该等级累计时长及首末时间均留空。超过 6 小时的间隔会使
全部等级时长留空，断档期间不插值。已知未覆盖的时长记为 0。
模型极值和评分只使用可计算的时段，缺报或断档会打印提示。无连续可计算风速时段时评分留空。
模型评分用的 H 与实测风圈覆盖时长是分开计算的。

地图查询通过 `station_id` 关联站点坐标，按单场 `typhoon_id` 提取 `hazard_index`。
站点模型峰值风速使用 `estimated_max_wind_speed_ms`，`closest_wind_speed_ms`
表示最接近站点时的台风中心附近最大风速。

## 按台风导出广东省危险性指数 GeoTIFF

先运行 `uv sync --locked`，设置 `DB_PASSWORD`。指定的台风需要在
`typhoon.typhoon_station_impact` 中已有 `hazard_index_normalized` 数据。
脚本只读数据库，按 `typhoon_id` 选择一场台风，通过 `station_id` 取得站点经纬度。
`--typhoon-id` 使用本库的 `typhoon_list.id`，与台风编号和 `nmc_id` 不同。

以本库红霞（2612）为例，默认像元边长为 1000 米。可用 `--resolution-m 500` 改为 500 米。

```sh
uv run scripts/export_hazard_geotiff.py --typhoon-id 01a26b21-19a4-79df-8809-06696e5a3919
```

结果保存在 `data/processed/hazard_index_normalized_<台风ID>_<分辨率>m.tif`。
同一台风和分辨率再次导出时，写完后原子替换同名文件。可用 QGIS 打开，或运行以下命令查看元数据。

```sh
uv run rio info data/processed/hazard_index_normalized_01a26b21-19a4-79df-8809-06696e5a3919_1000m.tif
```

- **站点与缺值**。保留零值，跳过空指数并报告数量。有效站点不足 3 个、坐标重复或共线、关联站点缺失时中止。全部有效指数相同时直接填充该常量。
- **空间参考**。复用 `data/geojson/广东省-省级.geojson`，在内存中由 GCJ-02 近似转为 WGS84。站点与边界均投影到广东省兰伯特等角圆锥坐标系，中央经线 113.5°E，原点纬度 23°N，标准纬线 21°N、25°N，假东、假北均为 500000 米。投影参数内嵌在文件中。
- **插值**。用 SciPy 对半个站网跨度内的站点对按距离分 20 组，以样本方差为基台、块金为零，拟合 Matérn 3/2 半变异函数。对每个像元中心使用最近的最多 16 个站点求解普通克里金方程。超出 0–1 的估值截到最近端点，终端报告限幅数量。
- **栅格**。Rasterio 输出单波段 Float32 GeoTIFF，采用分块存储和 DEFLATE 无损压缩。像元中心在省界外或孔洞内时写 NoData（`-9999`）。波段名为 `hazard_index_normalized`，表示同场台风内的相对危险性，不能直接用于跨台风比较。

站点数据来自模拟计算。站网边缘及缺少站点的岛屿可能涉及外推，减小像元尺寸不会增加观测信息。
