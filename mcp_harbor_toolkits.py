#!/usr/bin/env python
"""
FastMCP 服务器：vision-violation（随机演示版）

功能说明：
- 暴露一个名为 detect_violation 的工具，用于“违规作业视觉检测”演示；
- **仅支持通过图片地址 image_url 进行检测**（已去除 camera_id 能力）；
- 工具的输入 / 输出 Schema 由 Python 类型自动推导；
- 调用时随机生成 0~N 条违规记录，可选返回伪造的目标框 box；
- 默认通过 FastMCP 的 Streamable HTTP 传输暴露为 HTTP 服务，也可以切换回 stdio / SSE。

运行方式示例：

    # HTTP（Streamable HTTP）服务
    uv run python mcp_server_vision_violation.py --transport streamable-http --host 0.0.0.0 --port 8000

    # 传统 stdio（适配 uv/mcp 的 dev attach 等）
    uv run python mcp_server_vision_violation.py --transport stdio

依赖安装：

    uv add "mcp[cli]"
    # 或
    pip install "mcp[cli]"

说明：
- 这里改为使用 python-sdk 仓库中的 FastMCP 写法；
- FastMCP 自动处理工具注册、Schema 生成、HTTP(S) 传输以及客户端握手。
"""
from __future__ import annotations

import argparse
import logging
import random
from datetime import datetime, timedelta, timezone
from typing import Literal

from mcp.server.fastmcp import FastMCP
from pydantic import AnyHttpUrl, BaseModel, Field

# -----------------------------------------------------------------------------
# 常量定义
# -----------------------------------------------------------------------------


# 违规类型枚举（同样保留英文代码）
VIOLATION_TYPES = [
    "no_helmet",          # 未佩戴安全帽
    "no_vest",            # 未穿反光背心
    "smoking",            # 吸烟
    "intrusion",          # 闯入禁行区域
    "phone_usage",        # 使用手机
    "speeding_forklift",  # 叉车超速
]

BERTH_SLOTS = [
    {"berth_id": "B1", "max_length_m": 320, "draft_buffer": 1.5},
    {"berth_id": "B2", "max_length_m": 360, "draft_buffer": 2.0},
    {"berth_id": "C3", "max_length_m": 280, "draft_buffer": 1.2},
    {"berth_id": "D4", "max_length_m": 410, "draft_buffer": 2.5},
]

CONVEYORS = ["CV-01", "CV-07", "CV-13"]

logger = logging.getLogger("harbor_toolkit")

# -----------------------------------------------------------------------------
# Pydantic 数据模型（用于 FastMCP 自动生成 Schema）
# -----------------------------------------------------------------------------

ViolationType = Literal[
    "no_helmet",
    "no_vest",
    "smoking",
    "intrusion",
    "phone_usage",
    "speeding_forklift",
]


class Violation(BaseModel):
    type: ViolationType = Field(description="违规类型")
    score: float = Field(ge=0.0, le=1.0, description="违规置信度")
    box: list[float] | None = Field(
        default=None,
        min_length=4,
        max_length=4,
        description="可选的归一化目标框 [x1, y1, x2, y2]",
    )


class DetectViolationResult(BaseModel):
    timestamp: str = Field(description="UTC ISO8601 时间戳")
    violations: list[Violation] = Field(description="检测到的违规列表")
    summary: str = Field(description="中文总结")


class VesselInfo(BaseModel):
    name: str = Field(description="船名")
    imo: str = Field(description="IMO 或内部唯一编号")
    length_m: float = Field(gt=0, description="船舶长度（米）")
    cargo_type: str = Field(description="货种，例如矿石/粮食")
    tonnage_mt: int = Field(gt=0, description="预估货重（吨）")


class TideInfo(BaseModel):
    stage: Literal["low", "rising", "high", "falling"] = Field(description="潮汐阶段")
    height_m: float = Field(ge=0, description="潮高（米）")


class WeatherSnapshot(BaseModel):
    wind_speed_m_s: float = Field(ge=0, description="风速（米/秒）")
    visibility_km: float = Field(ge=0, description="能见度（公里）")
    alert: str | None = Field(default=None, description="预警提示，可为空")


class BerthAllocation(BaseModel):
    berth_id: str = Field(description="分配的泊位 ID")
    window_start: str = Field(description="靠泊开始窗口（ISO8601）")
    window_end: str = Field(description="靠泊结束窗口（ISO8601）")
    resources: list[str] = Field(description="推荐保障资源")
    confidence: float = Field(ge=0, le=1, description="匹配置信度")


class BerthPlanResult(BaseModel):
    vessel: VesselInfo
    allocation: BerthAllocation
    rationale: list[str] = Field(description="调度依据摘要")


class ConveyorStartResult(BaseModel):
    conveyor_id: str = Field(description="皮带机 ID")
    status: Literal["started", "deferred"] = Field(description="启动状态")
    started_at: str = Field(description="UTC ISO8601 时间戳")
    checklist: list[str] = Field(description="执行的安全检查项")
    warnings: list[str] = Field(description="需要关注的提醒")


class ImageInspection(BaseModel):
    image_url: AnyHttpUrl
    violations: list[Violation]
    summary: str


class ConveyorVideoInspectionResult(BaseModel):
    checked_images: list[ImageInspection]
    total_flags: int = Field(description="发现违规的图片数量")
    recommendation: str = Field(description="综合建议")


# -----------------------------------------------------------------------------
# 工具实现
# -----------------------------------------------------------------------------


def _rand_box() -> list[float]:
    """生成一个归一化的目标框 [x1, y1, x2, y2]，数值范围约在 [0, 1] 内。"""

    x1 = random.random() * 0.8
    y1 = random.random() * 0.8
    w = random.random() * 0.2
    h = random.random() * 0.2
    return [round(x1, 4), round(y1, 4), round(x1 + w, 4), round(y1 + h, 4)]


def _build_result(image_url: str, scene: str | None, return_boxes: bool) -> DetectViolationResult:
    """核心伪造逻辑：生成随机违规记录和总结。"""

    num = random.randint(0, 4)
    violations: list[Violation] = []
    used_types: set[str] = set()

    for _ in range(num):
        candidates = [t for t in VIOLATION_TYPES if t not in used_types] or VIOLATION_TYPES
        vtype = random.choice(candidates)
        used_types.add(vtype)

        violation = Violation(
            type=vtype,  # type: ignore[arg-type]
            score=round(random.uniform(0.55, 0.99), 3),
            box=_rand_box() if return_boxes else None,
        )
        violations.append(violation)

    if not violations:
        summary = "未检测到违规行为。"
    else:
        kinds = ", ".join(v.type for v in violations)
        where = f"，场景为『{scene}』" if scene else ""
        summary = (
            f"检测到 {len(violations)} 项违规行为{where}，"
            f"图片地址：{image_url}，违规类型：{kinds}。"
        )

    return DetectViolationResult(
        timestamp=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        violations=violations,
        summary=summary,
    )


def _parse_arrival(ts: str) -> datetime:
    """Best-effort解析到港时间，失败时退化到当前时间。"""

    cleaned = ts.strip().replace("Z", "+00:00")
    try:
        return datetime.fromisoformat(cleaned)
    except ValueError:
        return datetime.now(timezone.utc)


def _simulate_berth_plan(
    arrival_time: str,
    vessel: VesselInfo,
    tide: TideInfo,
    weather: WeatherSnapshot,
) -> BerthPlanResult:
    """根据输入信息生成泊位建议，使用简单规则+随机权重。"""

    arr_dt = _parse_arrival(arrival_time)
    candidates = [slot for slot in BERTH_SLOTS if slot["max_length_m"] >= vessel.length_m * 0.9] or BERTH_SLOTS
    slot = random.choice(candidates)

    base_conf = random.uniform(0.65, 0.9)
    length_factor = min(1.0, slot["max_length_m"] / (vessel.length_m + 1e-3))
    tide_factor = 1.05 if tide.height_m >= slot["draft_buffer"] + 0.5 else 0.9
    weather_factor = 0.95 if (weather.alert or weather.wind_speed_m_s > 12) else 1.05
    confidence = round(min(0.99, base_conf * length_factor * tide_factor * weather_factor), 3)

    handling_hours = max(6, round(vessel.tonnage_mt / 8000))
    window_start = (arr_dt - timedelta(hours=1)).isoformat().replace("+00:00", "Z")
    window_end = (arr_dt + timedelta(hours=handling_hours)).isoformat().replace("+00:00", "Z")

    rationale = [
        f"潮汐阶段为 {tide.stage}，潮高 {tide.height_m}m，满足靠泊余度 {slot['draft_buffer']}m。",
        f"天气预警：{weather.alert or '无'}, 风速 {weather.wind_speed_m_s}m/s。",
        f"货种 {vessel.cargo_type} 预计 {vessel.tonnage_mt} 吨，排定 {handling_hours}h 作业窗口。",
    ]

    allocation = BerthAllocation(
        berth_id=slot["berth_id"],
        window_start=window_start,
        window_end=window_end,
        resources=[
            f"tug-{random.randint(1,3)}",
            f"gantry-{random.randint(1,2)}",
            f"yard-team-{random.randint(5,9)}",
        ],
        confidence=confidence,
    )

    return BerthPlanResult(vessel=vessel, allocation=allocation, rationale=rationale)


def _simulate_conveyor_start(conveyor_id: str, operator: str | None, force_start: bool) -> ConveyorStartResult:
    """模拟皮带机启停，与随机检查项挂钩。"""

    is_known = conveyor_id in CONVEYORS
    checklist = [
        "润滑及张紧检查",
        "料流监测传感器自检",
        "联锁设备连通性",
        "周边清人确认",
    ]

    warnings: list[str] = []
    status: Literal["started", "deferred"]
    if not is_known and not force_start:
        status = "deferred"
        warnings.append("未在配置列表中，建议现场复核。")
    else:
        extra_alert = random.random() < 0.2
        if extra_alert and not force_start:
            status = "deferred"
            warnings.append("温升偏高，需追加红外测温。")
        else:
            status = "started"
            if extra_alert:
                warnings.append("强制启动：请30分钟内复检。")

    if operator:
        warnings.append(f"操作员：{operator}")

    return ConveyorStartResult(
        conveyor_id=conveyor_id,
        status=status,
        started_at=datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        checklist=checklist,
        warnings=warnings,
    )


def _simulate_video_checks(image_urls: list[AnyHttpUrl]) -> ConveyorVideoInspectionResult:
    """对多张图片复用违规检测逻辑并给出综合建议。"""

    findings: list[ImageInspection] = []
    flagged = 0
    for url in image_urls:
        result = _build_result(str(url), scene="皮带机周边", return_boxes=False)
        if result.violations:
            flagged += 1
        findings.append(
            ImageInspection(
                image_url=url,
                violations=result.violations,
                summary=result.summary,
            )
        )

    if flagged == 0:
        recommendation = "画面清晰，确认无人员滞留，可维持运行。"
    elif flagged == len(image_urls):
        recommendation = "全部画面存在异常，请立即停机复核。"
    else:
        recommendation = "部分画面提示违规，安排巡检复查后再启动。"

    return ConveyorVideoInspectionResult(
        checked_images=findings,
        total_flags=flagged,
        recommendation=recommendation,
    )


# -----------------------------------------------------------------------------
# FastMCP server 构造与启动
# -----------------------------------------------------------------------------


def create_server(host: str, port: int) -> FastMCP:
    """根据 Host/Port 构造 FastMCP 服务器，并注册工具。"""

    server = FastMCP(
        name="harbor-toolkit",
        instructions=(
            "港口散货安全调度演示：提供违规视觉检测、散货码头排泊、皮带机启停与现场巡检模拟。"
        ),
        host=host,
        port=port,
    )
    logger.info("FastMCP server initialized name=%s host=%s port=%s", "harbor-toolkit", host, port)

    @server.tool(
        name="detect_violation",
        description=(
            "对单张图片执行“违规作业视觉检测”演示。输入必须为可公网访问的 HTTP(S)"
            " 图片 URL，可通过 return_boxes 控制是否返回伪造的目标框坐标。返回值包含"
            " UTC 时间戳、违规列表与中文总结。"
        ),
        structured_output=True,
    )
    def detect_violation(
        image_url: AnyHttpUrl = Field(
            ...,
            description="待检测图片的 HTTP/HTTPS 地址，需保证 Agent 可直接拉取。",
        ),
        return_boxes: bool = Field(
            default=False,
            description="为 True 时在每条违规记录中附加归一化目标框。",
        ),
        scene: str | None = Field(
            default=None,
            description="可选场景描述，将写入 summary 以帮助人工复核。",
        ),
    ) -> DetectViolationResult:
        logger.info(
            "Tool detect_violation called image_url=%s return_boxes=%s scene=%s",
            image_url,
            return_boxes,
            scene,
        )
        return _build_result(str(image_url), scene, return_boxes)

    @server.tool(
        name="schedule_bulk_vessel",
        description=(
            "根据到港时间、船舶尺寸货重、潮汐与天气，生成散货泊位排程建议。返回值"
            " 包含泊位窗口、配套资源和调度依据，供调度 Agent 决策或提示人工复核。"
        ),
        structured_output=True,
    )
    def schedule_bulk_vessel(
        arrival_time: str = Field(
            description="预期到港时间，ISO8601 字符串，例如 2024-05-01T08:00:00Z。",
        ),
        vessel: VesselInfo = Field(
            description="船舶基本信息：名称、长度、货种及估算货重。",
        ),
        tide: TideInfo = Field(
            description="潮汐阶段与潮高，决定吃水裕度。",
        ),
        weather: WeatherSnapshot = Field(
            description="现场天气快照，含风速、能见度和预警提示。",
        ),
    ) -> BerthPlanResult:
        logger.info(
            "Tool schedule_bulk_vessel called arrival_time=%s vessel=%s tide=%s weather=%s",
            arrival_time,
            vessel.model_dump(),
            tide.model_dump(),
            weather.model_dump(),
        )
        return _simulate_berth_plan(arrival_time, vessel, tide, weather)

    @server.tool(
        name="start_conveyor",
        description=(
            "模拟皮带机远程启停流程，返回标准安全检查清单、实时告警及最终状态。"
            " 已预配置的示例 ID 包括 CV-01/CV-07/CV-13。"
        ),
        structured_output=True,
    )
    def start_conveyor(
        conveyor_id: str = Field(
            description="目标皮带机 ID，示例：CV-01、CV-07、CV-13。",
        ),
        operator: str | None = Field(
            default=None,
            description="可选：记录执行指令的远程/现场操作员姓名。",
        ),
        force_start: bool = Field(
            default=False,
            description="True 表示在存在温升等告警时仍请求强制启动。",
        ),
    ) -> ConveyorStartResult:
        logger.info(
            "Tool start_conveyor called conveyor_id=%s operator=%s force_start=%s",
            conveyor_id,
            operator,
            force_start,
        )
        return _simulate_conveyor_start(conveyor_id, operator, force_start)

    @server.tool(
        name="inspect_conveyor_videos",
        description=(
            "批量分析皮带机周边截图，逐张调用违规检测逻辑，并输出发现摘要与总体"
            " 建议。可用于班前快速巡检或联控 Agent 的自动复核。"
        ),
        structured_output=True,
    )
    def inspect_conveyor_videos(
        image_urls: list[AnyHttpUrl] = Field(
            min_length=1,
            description="待检查的 HTTP/HTTPS 图片地址列表，至少一张。",
        ),
    ) -> ConveyorVideoInspectionResult:
        logger.info(
            "Tool inspect_conveyor_videos called total_images=%s",
            len(image_urls),
        )
        return _simulate_video_checks(image_urls)

    return server


def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(message)s",
    )

    parser = argparse.ArgumentParser(description="vision-violation FastMCP server")
    parser.add_argument(
        "--transport",
        choices=("streamable-http", "stdio", "sse"),
        default="streamable-http",
        help="选择 MCP 传输方式（默认 streamable-http，即 HTTP 服务）",
    )
    parser.add_argument("--host", default="0.0.0.0", help="HTTP/SSE 监听地址")
    parser.add_argument("--port", type=int, default=8000, help="HTTP/SSE 监听端口")
    parser.add_argument(
        "--mount-path",
        default="/",
        help="SSE transport 时挂载的路径前缀（默认 /）",
    )
    args = parser.parse_args()

    server = create_server(host=args.host, port=args.port)
    mount_path = args.mount_path if args.transport == "sse" else None
    try:
        logger.info(
            "Starting FastMCP server transport=%s host=%s port=%s mount_path=%s",
            args.transport,
            args.host,
            args.port,
            mount_path or "/",
        )
        server.run(transport=args.transport, mount_path=mount_path)
    except KeyboardInterrupt:
        print("服务器已按 Ctrl+C 请求退出，正在清理资源...")


if __name__ == "__main__":
    main()
