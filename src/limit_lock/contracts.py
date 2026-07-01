"""Shared contracts for pipeline modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class ModuleResult:
    """Standard output contract passed between trading workflow modules."""

    module: str
    trade_date: str
    status: str
    score: float
    summary: str
    signals: dict[str, Any] = field(default_factory=dict)
    risk_flags: list[str] = field(default_factory=list)
    next_context: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "module": self.module,
            "trade_date": self.trade_date,
            "status": self.status,
            "score": self.score,
            "summary": self.summary,
            "signals": self.signals,
            "risk_flags": self.risk_flags,
            "next_context": self.next_context,
        }

