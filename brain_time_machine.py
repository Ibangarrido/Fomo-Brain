"""Offline research only. No orders, network, persistence or wallet access."""
import math


def _valid_price(price):
    return type(price) in (int, float) and math.isfinite(price) and price > 0

def replay(prices, *, target=1.0, stop=0.35, cost=0.04):
    """Replay ordered sampled prices; fills at observed price, not threshold.
    Missing/invalid samples make the outcome unknown. No interpolation.
    Cost is an assumed round-trip fraction of initial notional.
    """
    if not (math.isfinite(target) and target > 0 and 0 < stop < 1 and 0 <= cost < 1):
        raise ValueError("invalid parameters")
    if len(prices) < 2:
        return None
    if not _valid_price(prices[0]):
        return None
    initial = prices[0]
    for index, price in enumerate(prices[1:], 1):
        if not _valid_price(price):
            return None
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

def staged_replay(prices, *, stop=0.35, cost=0.04):
    """Half at +100%, remainder trails peak by 25%; sampled fills only."""
    if replay(prices, stop=stop, cost=cost) is None:
        return None
    initial = prices[0]
    peak = initial
    remaining = 1.0
    proceeds = 0.0
    for price in prices[1:]:
        if not _valid_price(price):
            return None
        peak = max(peak, price)
        if price <= initial*(1-stop) or (remaining == 0.5 and price <= peak*0.75):
            return proceeds + remaining*price/initial - 1 - cost
        if remaining == 1 and price >= initial*2:
            proceeds += 0.5*price/initial
            remaining = 0.5
    return proceeds + remaining*prices[-1]/initial - 1 - cost

def compare_exits(paths, *, stop=0.35, cost=0.04):
    """Paired comparison on identical paths; no strategy selection."""
    pairs = []
    for path in paths:
        baseline = replay(path, stop=stop, cost=cost)
        if baseline is not None:
            staged = staged_replay(path, stop=stop, cost=cost)
            if staged is not None:
                pairs.append((baseline["net_return"], staged))
    return pairs

def liquidity_replay(prices, executable, *, stop=0.35, cost=0.04):
    """Conservative research replay: executable flags must come from size-aware quotes.
    Unknown or failed exit is unresolved, never a realized gain.
    """
    if len(prices) != len(executable):
        return None
    result = replay(prices, stop=stop, cost=cost)
    if result is None or executable[0] is not True:
        return None
    if type(executable[result["sample"]]) is not bool:
        return None
    if not executable[result["sample"]]:
        return dict(reason="exit_unresolved", net_return=None, sample=result["sample"])
    return result


def staged_liquidity_replay(prices, executable, *, stop=0.35, cost=0.04):
    """Offline staged exit; flags must cover the actual requested sale size.
    A failed sale terminates the replay as unresolved, not as a realized return.
    Gross proceeds from earlier successful partial sales remain observable.
    """
    if len(prices) != len(executable):
        return None
    if not (0 < stop < 1 and 0 <= cost < 1):
        raise ValueError("invalid parameters")
    if len(prices) < 2 or not _valid_price(prices[0]) or executable[0] is not True:
        return None
    initial = peak = prices[0]
    remaining, proceeds = 1.0, 0.0
    for i, price in enumerate(prices[1:], 1):
        if not _valid_price(price):
            return dict(reason="quote_unknown", net_return=None, sample=i,
                        gross_proceeds=proceeds, remaining=remaining)
        peak = max(peak, price)
        final = i == len(prices)-1
        stopped = price <= initial*(1-stop) or (remaining == 0.5 and price <= peak*0.75)
        partial = remaining == 1 and price >= initial*2 and not final and not stopped
        if not (stopped or partial or final):
            continue
        if type(executable[i]) is not bool:
            if proceeds == 0:
                return None
            return dict(reason="quote_unknown", net_return=None, sample=i,
                        gross_proceeds=proceeds, remaining=remaining)
        if not executable[i]:
            return dict(reason="exit_unresolved", net_return=None, sample=i,
                        gross_proceeds=proceeds, remaining=remaining)
        if partial:
            proceeds += 0.5*price/initial
            remaining = 0.5
        else:
            proceeds += remaining*price/initial
            return dict(reason="stop" if stopped else "horizon",
                        net_return=proceeds-1-cost, sample=i,
                        gross_proceeds=proceeds, remaining=0.0)


def compare_exits_protected(cases, *, stop=0.35, cost=0.04):
    """Paired offline comparison; retain every case, including unresolved exits.

    Each case is (prices, baseline_flags, staged_flags). Flags must be
    independently validated for the requested size of each strategy.
    The legacy price-only comparator is not execution evidence.
    """
    def classify(result):
        if result is None or result["reason"] == "quote_unknown":
            return "unknown"
        if result["net_return"] is None:
            return "blocked"
        return "resolved"

    rows = []
    counts = {name: dict(resolved=0, blocked=0, unknown=0)
              for name in ("baseline", "staged")}
    for prices, baseline_flags, staged_flags in cases:
        baseline = liquidity_replay(prices, baseline_flags, stop=stop, cost=cost)
        staged = staged_liquidity_replay(prices, staged_flags, stop=stop, cost=cost)
        row = dict(baseline=baseline, staged=staged)
        for name in counts:
            status = classify(row[name])
            row[name + "_status"] = status
            counts[name][status] += 1
        rows.append(row)
    paired = [r for r in rows if r["baseline_status"] == r["staged_status"] == "resolved"]
    # Do not publish a headline return on a selected subset of survivors.
    complete = bool(rows) and len(paired) == len(rows)
    return dict(status="RESEARCH_ONLY", total=len(rows), counts=counts,
                paired_resolved=len(paired), rows=rows,
                mean_delta=(sum(r["staged"]["net_return"] - r["baseline"]["net_return"]
                                for r in paired)/len(paired) if complete else None))
