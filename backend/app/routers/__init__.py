"""业务路由汇总：通用资源路由 + 内审取证专用路由。"""
from __future__ import annotations

from app.routers import audit, resource

ROUTERS = [audit, resource]
