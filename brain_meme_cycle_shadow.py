"""PAPER ONLY: historical name recurrence, not a buy signal."""
import unicodedata
from math import isfinite

def normalize(name):
    return "".join(c for c in unicodedata.normalize("NFKC",name).casefold() if c.isalnum())

def evaluate(candidate, history):
    name=normalize(candidate["name"])
    mint=candidate["mint"]
    now=candidate["timestamp"]
    chain=candidate["chain"]
    if not name or not mint or not chain or not isfinite(now):
        raise ValueError("invalid candidate")
    matches={}
    for row in history:
        t=row["timestamp"]
        if row["chain"]!=chain or not row["mint"] or row["mint"]==mint or normalize(row["name"])!=name:
            continue
        if not isfinite(t) or not 0<now-t<=30*86400:
            continue
        old=matches.get(row["mint"])
        if old is None or t<old:
            matches[row["mint"]]=t
    ages=sorted((now-t)/86400 for t in matches.values())
    return dict(distinct_prior_contracts=len(ages),days_since_prior=ages,
                weekly_matches=sum(5<=a<=9 for a in ages),
                fortnight_matches=sum(12<=a<=18 for a in ages),
                recurring=bool(ages),safety_verified=False)

if __name__=="__main__":
    c=dict(name="SOLMAN",mint="new",chain="solana",timestamp=30*86400)
    a=dict(c,name="Sol Man",mint="old",timestamp=23*86400)
    b=dict(c,mint="older",timestamp=15*86400)
    result=evaluate(c,[a,a,b,c,dict(a,mint="future",timestamp=31*86400),dict(a,mint="other",chain="other")])
    assert result["distinct_prior_contracts"]==2
    assert result["weekly_matches"]==1 and result["fortnight_matches"]==1
    assert result["safety_verified"] is False
    assert not evaluate(c,[c])["recurring"]
    print("meme cycle smoke tests passed")
