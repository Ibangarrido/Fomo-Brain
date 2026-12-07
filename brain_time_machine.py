"""Offline research only. No orders, network, persistence or wallet access."""
import math

def replay(prices, *, target=1.0, stop=0.35, cost=0.04):
    """Replay ordered sampled prices; fills at observed price, not threshold.
    Missing/invalid samples make the outcome unknown. No interpolation.
    Cost is an assumed round-trip fraction of initial notional.
    """
    if not (math.isfinite(target) and target > 0 and 0 < stop < 1 and 0 <= cost < 1):
        raise ValueError("invalid parameters")
    if len(prices) < 2:
        return None
    if any(not isinstance(p, (int, float)) or not math.isfinite(p) or p <= 0 for p in prices):
        return None
    initial = prices[0]
    for index, price in enumerate(prices[1:], 1):
        change = price / initial - 1
        if change <= -stop or change >= target:
            return dict(reason="stop" if change <= -stop else "target",
                        net_return=change-cost, sample=index)
    return dict(reason="horizon", net_return=prices[-1]/initial-1-cost,
                sample=len(prices)-1)

def summarize(paths, *, minimum=50, **kwargs):
    """Caller must supply independent, completed, comparable historical paths.
    This is descriptive evidence, not a calibrated forecast.
    """
    if minimum < 1:
        raise ValueError("invalid minimum")
    results = [replay(path, **kwargs) for path in paths]
    valid = [r for r in results if r is not None]
    n = len(valid)
    return dict(status="RESEARCH_ONLY" if n >= minimum else "INSUFFICIENT_DATA",
                valid=n, unknown=len(results)-n,
                target_first=sum(r["reason"]=="target" for r in valid),
                stop_first=sum(r["reason"]=="stop" for r in valid),
                mean_net_return=sum(r["net_return"] for r in valid)/n if n >= minimum else None)
