# -*- coding: utf-8 -*-
"""daily-checkin-hub 的核心库（仅标准库，Python 3.10+）。

定位：面向用户已授权个人账号的每日积分/额度签到编排器。
本包不包含任何第三方签到实现，只负责：目录、发现、计划、命令适配器隔离执行、
本地账本与报告。
"""

__version__ = "0.1.0"

from .common import (  # noqa: F401
    HubError,
    ConfigError,
    InputError,
    CatalogError,
    STATUSES,
    STATUS_LABELS,
    NEEDS_ATTENTION,
    SCHEMA_CONFIG,
    SCHEMA_LEDGER,
    SCHEMA_REPORT,
    SCHEMA_PLAN,
    SCHEMA_RUN,
)
