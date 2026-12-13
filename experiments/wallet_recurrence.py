"""PAPER-only analysis of public, decoded on-chain evidence."""
from collections import defaultdict

ROLES = {"creator", "early_buyer", "funder", "early_seller"}

def recurring_wallets(records, excluded=()):
    """Input rows must be independently verified by a transaction decoder.
    Shared infrastructure must be excluded; recurrence is not identity proof.
    """
    groups = defaultdict(dict)
    for row in records:
        if row.get("verified") is not True:
            continue
        wallet, mint, role, sig = (row.get(k) for k in ("wallet","mint","role","signature"))
        if not all(isinstance(x,str) and x for x in (wallet,mint,role,sig)):
            continue
        if wallet in excluded or role not in ROLES or wallet == mint:
            continue
        groups[(wallet,role)].setdefault(mint,set()).add(sig)
    return [{"wallet":w,"role":r,"distinct_tokens":len(m),
             "evidence":{k:sorted(v) for k,v in sorted(m.items())},
             "identity_confirmed":False}
            for (w,r),m in sorted(groups.items()) if len(m)>=2]
