"""Pure PAPER shadow stop intent, with no side effects or order API."""
from dataclasses import dataclass, field
from decimal import Decimal
from hashlib import sha256
from prior_frozen_exit_guard import (
    MAX_AGE, STOP_PCT, Quote, decimal, exact_quote, finite_number,
)

@dataclass
class StopMonitor:
    key: str
    units: Decimal
    entry_price: Decimal
    entry_ts: float
    first_stop_ts: float | None = field(init=False, default=None)
    last_valid_ts: float = field(init=False)
    last_seen_now: float = field(init=False)
    gap_detected: bool = field(init=False, default=False)
    first_stop_snapshot: dict | None = field(init=False, default=None)

    def __post_init__(self):
        if not isinstance(self.key, str) or not self.key.strip():
            raise ValueError("invalid_key")
        self.units, self.entry_price = decimal(self.units), decimal(self.entry_price)
        if self.units <= 0 or self.entry_price <= 0 or not finite_number(self.entry_ts):
            raise ValueError("invalid_position")
        self.last_valid_ts = self.last_seen_now = self.entry_ts

    def observe(self, *, key, price, observed_ts, now, liquidity=None,
                quote=None, response_bytes=None, known_gap=False):
        valid_now = finite_number(now) and now >= self.last_seen_now
        fresh = (valid_now and key == self.key and finite_number(observed_ts)
                 and 0 <= now-observed_ts <= MAX_AGE
                 and observed_ts > self.last_valid_ts
                 and finite_number(price) and decimal(price) > 0)
        if known_gap is not False:
            self.gap_detected = True
        if valid_now:
            self.last_seen_now = now
            if (now-self.last_valid_ts > MAX_AGE and not fresh
                    or fresh and observed_ts-self.last_valid_ts > MAX_AGE):
                self.gap_detected = True
        move = None
        new_stop = False
        if fresh:
            self.last_valid_ts = observed_ts
            mark = decimal(price)
            move = (mark-self.entry_price)*Decimal(100)/self.entry_price
            if mark*Decimal(100) <= self.entry_price*(Decimal(100)+STOP_PCT) and self.first_stop_ts is None:
                self.first_stop_ts = observed_ts
                new_stop = True
                self.first_stop_snapshot = {"observed_ts": observed_ts,
                    "indicative_move_pct": str(move), "known_gap": self.gap_detected}
        estimate = None
        quote_status = "no_pending_stop" if self.first_stop_ts is None else "no_current_valid_mark"
        if self.first_stop_ts is not None and fresh:
            estimate, quote_status = exact_quote(quote,key=self.key,units=self.units,now=now)
            if estimate is not None:
                if quote.observed_ts < self.first_stop_ts:
                    estimate, quote_status = None,"quote_predates_stop"
                elif not isinstance(response_bytes, bytes) or sha256(response_bytes).hexdigest().lower()!=quote.response_sha256.lower():
                    estimate, quote_status = None,"response_integrity_unproven"
                else:
                    quote_status = "structural_local_integrity_only_provenance_unverified"
        result = dict(state="STOP_INDICATIVE_PENDING" if self.first_stop_ts is not None else
                           "NO_STOP_OBSERVED" if fresh else "UNKNOWN",
            new_stop_intent=new_stop, stop_intent=self.first_stop_ts is not None,
            observation_valid=fresh, first_stop_ts=self.first_stop_ts,
            observation_move_pct=str(move) if fresh else None,
            gap_detected=self.gap_detected,
            low_liquidity=decimal(liquidity)<Decimal(10000) if finite_number(liquidity) and decimal(liquidity)>=0 else None,
            held_by_min_liquidity=False, entries_authorized=False,
            quote_status=quote_status, structural_unverified_estimate_eur=str(estimate) if estimate is not None else None,
            execution_verified=False, protected=False, realized_eur=None, verified_simulable=False)
        return result
