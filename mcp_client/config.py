"""读 .mcp.json 和 Clude Code 共用同一份配置，避免两套 server 定义漂移。"""

from __future__ import annotations

import json
from pathlib import Path

from .session import ServerSpec


def load_specs(path: Path) -> list[ServerSpec]:
    data = json.loads(path.read_text(encoding="utf-8"))
    specs = []
    for name, cfg in data.get("mcpServers", {}).items():
        specs.append(
            ServerSpec(
                name=name,
                command=cfg["command"],
                args=cfg.get("args", []),
                env=cfg.get("env", {}),
                # 不给 cwd 的话 `-m mcp_server.server` 找不到包
                cwd=cfg.get("cwd") or str(path.parent),
            )
        )
    return specs
