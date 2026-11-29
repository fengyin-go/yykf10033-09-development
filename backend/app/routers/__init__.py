"""业务路由汇总：专用编排路由在前，通用资源路由兜底。"""
from __future__ import annotations

from app.routers import resource, settle

ROUTERS = [settle, resource]
