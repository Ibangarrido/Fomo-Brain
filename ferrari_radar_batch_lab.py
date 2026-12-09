"""Experimental PAPER-only radar helpers. No orders or ledger writes.
API reference: https://docs.dexscreener.com/api/reference
Original implementation, not copied from third-party bots.
"""
import re
import math

def unique(addresses):
    return list(dict.fromkeys(a for a in addresses if isinstance(a,str) and re.fullmatch(r"[1-9A-HJ-NP-Za-km-z]{32,44}",a)))

def plan(active, isolated, watches, cases, cursor=0):
    active=unique(active)
    isolated=[a for a in unique(isolated) if a not in active]
    cases=[a for a in unique(cases) if a not in active+isolated]
    watches=[a for a in unique(watches) if a not in active+isolated+cases]
    def rotate(items):
        return items[cursor%len(items):]+items[:cursor%len(items)] if items else []
    return {"active":active,"discovery":rotate(cases)[:2]+rotate(watches)[:8],
            "isolated":rotate(isolated)[:2]}

def batch_urls(addresses):
    addresses=unique(addresses)
    return ["https://api.dexscreener.com/tokens/v1/solana/"+",".join(addresses[i:i+30])
            for i in range(0,len(addresses),30)]

def verified_pairs(payload, requested):
    if not isinstance(payload,list):
        raise ValueError("Invalid response; not evidence of missing quotes")
    requested=set(requested)
    pairs={}
    for p in payload:
        if not isinstance(p,dict) or p.get("chainId")!="solana":
            continue
        base=p.get("baseToken")
        if not isinstance(base,dict):
            continue
        a=base.get("address")
        pool=p.get("pairAddress")
        if isinstance(a,str) and a in requested and isinstance(pool,str) and pool:
            pairs[(a,pool)]=p
    return list(pairs.values())


def freshness(pairs, now_ts, max_age=7*86400, min_age=300):
    """Classify pool age, never infer token age or authorize an entry."""
    if not isinstance(now_ts,(int,float)) or not math.isfinite(now_ts) or not 0<=min_age<=max_age:
        raise ValueError("Invalid freshness configuration")
    result={k:[] for k in ("recent","old","too_new","unknown")}
    for p in pairs:
        created=p.get("pairCreatedAt")
        category="unknown"
        if type(created) in (int,float) and math.isfinite(created) and created>0:
            age=now_ts-created/1000
            if age>=0:
                category="old" if age>max_age else "too_new" if age<min_age else "recent"
        result[category].append(p)
    return result


def discovery_queue(profiles, generic, excluded, limit=30):
    """Reserve discovery capacity for recent-profile leads, not verified entries.
    Inputs are ordered upstream; pool freshness must still be checked.
    """
    if type(limit) is not int or not 1<=limit<=30:
        raise ValueError("Invalid discovery limit")
    blocked=set(unique(excluded))
    recent=[a for a in unique(profiles) if a not in blocked]
    fallback=[a for a in unique(generic) if a not in blocked and a not in recent]
    reserve=(limit*3+3)//4
    first=recent[:reserve]
    second=fallback[:limit-len(first)]
    rest=recent[len(first):len(first)+limit-len(first)-len(second)]
    return {"addresses":first+second+rest,
            "profile_count":len(first)+len(rest),"generic_count":len(second)}
