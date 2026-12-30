"""Experimental, pure PAPER shadow evaluation. No side effects or order API."""
from dataclasses import dataclass
from decimal import Decimal
from math import isfinite
import re

MAX_AGE = 120
MIN_OBSERVATIONS = 3
STOP_PCT = Decimal("-15")
EXCESS_PCT = Decimal("-20")
ENTRIES_AUTHORIZED = False

def finite_number(x):
    return not isinstance(x, bool) and isinstance(x, (int, float, Decimal)) and isfinite(x)

def decimal(x):
    if not finite_number(x):
        raise ValueError("nonfinite_or_missing")
    return Decimal(str(x))

@dataclass(frozen=True)
class Quote:
    key: str
    units: Decimal
    observed_ts: float
    liquidity_usd: Decimal
    gross_after_impact_eur: Decimal
    impact_pct: Decimal
    fees_eur: Decimal
    slippage_reserve_eur: Decimal
    route: str
    provider: str
    response_sha256: str
    simulation_verified: bool = False

def exact_quote(quote, *, key, units, now):
    """Check supplied evidence structure. Not an external execution verifier."""
    if quote is None:
        return None, "missing_exact_size_route"
    try:
        if not isinstance(quote, Quote) or not key or quote.key != key or decimal(quote.units) != decimal(units) or decimal(units) <= 0:
            return None, "wrong_pair_or_size"
        age = decimal(now) - decimal(quote.observed_ts)
        if not 0 <= age <= MAX_AGE:
            return None, "stale_or_future_quote"
        if quote.simulation_verified is not True:
            return None, "simulation_unverified"
        if not all(isinstance(s, str) and s.strip() and s.upper() != "UNVERIFIED" for s in (quote.route, quote.provider)):
            return None, "route_or_provider_unknown"
        if not isinstance(quote.response_sha256, str) or not re.fullmatch(r"[a-fA-F0-9]{64}", quote.response_sha256):
            return None, "evidence_hash_missing"
        vals = [decimal(x) for x in (quote.liquidity_usd, quote.gross_after_impact_eur, quote.impact_pct, quote.fees_eur, quote.slippage_reserve_eur)]
        liq, gross, impact, fees, slip = vals
        if liq <= 0 or gross < 0 or not 0 <= impact <= 100 or min(fees, slip) < 0 or gross - fees - slip < 0:
            return None, "invalid_quote_values"
        return gross - fees - slip, "simulable_evidence_supplied"
    except (ValueError, TypeError, ArithmeticError, AttributeError):
        return None, "invalid_quote_values"

def cadence_gate(observed_times, *, now, gap_known=False, active_unmonitored=False):
    """Times are same-pair observations since last known reconnect; no future data."""
    if gap_known or active_unmonitored:
        return False, "known_gap_or_active_unmonitored"
    if not finite_number(now):
        return False, "invalid_decision_time"
    if not all(finite_number(t) for t in observed_times):
        return False, "invalid_observation_time"
    recent = sorted(set(t for t in observed_times if now - 360 <= t <= now))
    if len(recent) < MIN_OBSERVATIONS:
        return False, "insufficient_recent_history"
    last = recent[-MIN_OBSERVATIONS:]
    if now-last[-1] > MAX_AGE or any(b-a > MAX_AGE for a,b in zip(last,last[1:])):
        return False, "freshness_or_cadence_gap"
    return True, "cadence_evidence_supplied"

def evaluate_entry_evidence(*, key, units, now, observed_times, quote=None,
                            gap_known=False, active_unmonitored=False):
    cadence_ok, cadence_reason = cadence_gate(observed_times, now=now,
        gap_known=gap_known, active_unmonitored=active_unmonitored)
    _, quote_reason = exact_quote(quote, key=key, units=units, now=now)
    return dict(cadence_ok=cadence_ok, cadence_reason=cadence_reason,
        route_reason=quote_reason, would_pass_hypothetical=bool(cadence_ok and quote_reason == "simulable_evidence_supplied"),
        entries_authorized=False)

def evaluate_exit(*, key, units, now, observed_move_pct, quote=None, known_gap=False):
    """Stop only. No global entry minima; intent emitted even when data are censored."""
    if not finite_number(observed_move_pct):
        return dict(stop_intent=False, classification="censored", reason="unknown_mark", net_eur=None, protected=False)
    if decimal(observed_move_pct) > STOP_PCT:
        return dict(stop_intent=False, classification="indicative", reason="stop_not_observed", net_eur=None, protected=False)
    net, reason = exact_quote(quote, key=key, units=units, now=now)
    return dict(stop_intent=True, classification="verified_simulable" if net is not None and not known_gap else "censored",
        reason="monitoring_gap" if known_gap else reason,
        quote_status=reason, net_eur=str(net) if net is not None and not known_gap else None,
        protected=net is not None and not known_gap, held_by_min_liquidity=False)
