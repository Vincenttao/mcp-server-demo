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
import random
from datetime import datetime, timezone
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


# -----------------------------------------------------------------------------
# FastMCP server 构造与启动
# -----------------------------------------------------------------------------


def create_server(host: str, port: int) -> FastMCP:
    """根据 Host/Port 构造 FastMCP 服务器，并注册工具。"""

    server = FastMCP(
        name="vision-violation",
        instructions=(
            "港口/园区安全巡检的“违规作业视觉检测”演示服务，只接受 image_url 输入，"
            "随机返回违规类型、置信度、可选目标框以及中文总结。"
        ),
        host=host,
        port=port,
    )

    @server.tool(
        name="detect_violation",
        description=(
            "对输入图片地址执行“违规作业视觉检测”演示。"
            "可通过 return_boxes 控制是否返回伪造的目标框。"
        ),
        structured_output=True,
    )
    def detect_violation(
        image_url: AnyHttpUrl,
        return_boxes: bool = False,
        scene: str | None = Field(
            default=None,
            description="可选场景描述，仅影响 summary 文案（非必填）。",
        ),
    ) -> DetectViolationResult:
        return _build_result(str(image_url), scene, return_boxes)

    return server


def main() -> None:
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
    server.run(transport=args.transport, mount_path=mount_path)


if __name__ == "__main__":
    main()
