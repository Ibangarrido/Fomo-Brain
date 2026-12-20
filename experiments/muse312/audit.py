"""Conservative retrospective classification, no route requests or fills.
Threshold frozen at 60 seconds before any live poll, consistent with P0 docs.
"""
import math
GAP_SECONDS = 60

def number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)

def valid_positive(value):
    try:
        return not isinstance(value, bool) and math.isfinite(float(value)) and float(value) > 0
    except (TypeError, ValueError, OverflowError):
        return False

def classify_exits(state):
    rows = []
    for row in state['closed']:
        gap = row.get('quote_gap_seconds')
        # No route evidence in this snapshot. Do not equate pool liquidity to executable route.
        rows.append(dict(symbol=row.get('symbol'), key=row.get('key'), status='closed_indicative',
                         indicative_pnl_eur=row.get('pnl_eur'), indicative_proceeds_eur=row.get('proceeds'),
                         realizable_pnl_eur=None, realizable_proceeds_eur=None,
                         route_status=row.get('route_status'), execution_verified=row.get('execution_verified'),
                         exit_liquidity_usd=row.get('exit_liquidity_usd'), quote_gap_seconds=gap,
                         censored_by_gap=(gap > GAP_SECONDS if number(gap) and gap >= 0 else None),
                         observed_move_pct=row.get('observed_move_pct'), exit_reason=row.get('exit_reason'),
                         exit_quote_ts=row.get('exit_quote_ts')))
    for row in state['isolated_positions'].values():
        e = row.get('isolation_evidence') or {}
        first, second = e.get('first_ts'), e.get('second_ts')
        gap = second-first if number(first) and number(second) and second >= first else None
        rows.append(dict(symbol=row.get('symbol'),key=row.get('key'),status='isolated_not_sold',
                         indicative_pnl_eur=None, indicative_proceeds_eur=None, realizable_pnl_eur=None,
                         realizable_proceeds_eur=None, route_status=(row.get('shadow_exit_audit') or {}).get('route_status'),
                         execution_verified=False, exit_liquidity_usd=None, quote_gap_seconds=None,
                         censored_by_gap=None, isolation_evidence_interval_seconds=gap,
                         isolation_evidence_gap_over_threshold=(gap > GAP_SECONDS if gap is not None else None),
                         isolation_evidence=e, historical_cost_eur=row.get('cost')))
    return {'threshold_seconds':GAP_SECONDS,'scope':'historical classification only; no verified route for #312; isolation interval is not a proven quote outage',
            'rows':rows,'realizable_verified_count':0,
            'closed_censored':sum(r['censored_by_gap'] is True for r in rows),
            'closed_gap_unknown':sum(r['status']=='closed_indicative' and r['censored_by_gap'] is None for r in rows)}

def coverage(polls):
    ordered=sorted(polls,key=lambda p:p['started_at'])
    gaps=[]; window_end=None; observed=0
    for p in ordered:
        start,end=p['started_at'],p['ended_at']
        if end < start: raise ValueError('negative duration')
        if window_end is not None: gaps.append(max(0,start-window_end))
        observed+=max(0,end-max(start,window_end if window_end is not None else start))
        window_end=max(end,window_end if window_end is not None else end)
    span=(window_end-ordered[0]['started_at']) if ordered else 0
    return {'threshold_seconds':GAP_SECONDS,'span_seconds':span,'poll_window_union_seconds':observed,
            'poll_window_fraction':observed/span if span else None,'outside_poll_seconds':max(0,span-observed),
            'inter_poll_gaps_seconds':gaps,'max_gap_seconds':max(gaps,default=None),
            'gaps_over_threshold':sum(g>GAP_SECONDS for g in gaps),
            'start_to_start_seconds':[b['started_at']-a['started_at'] for a,b in zip(ordered,ordered[1:])],
            'continuous_monitoring_verified':False,
            'note':'poll-window coverage is an upper bound, not quote freshness or uninterrupted surveillance; no active positions in #312'}
