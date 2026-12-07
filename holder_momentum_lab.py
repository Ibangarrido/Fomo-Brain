"""Research only; consumes existing observations, never queries network."""
import math

def holder_momentum(samples):
    """Last three chronological (seconds, holder count) observations."""
    if len(samples) < 3:
        return None
    a,b,c = samples[-3:]
    if any(not isinstance(t,(int,float)) or not math.isfinite(t)
           or type(n) is not int or n <= 0 for t,n in (a,b,c)):
        return None
    dt1,dt2 = b[0]-a[0],c[0]-b[0]
    if not (60 <= dt1 <= 900 and 60 <= dt2 <= 900):
        return None
    v1 = math.log(b[1]/a[1])*60/dt1
    v2 = math.log(c[1]/b[1])*60/dt2
    return dict(status="RESEARCH_ONLY", growth_per_minute=v2,
                acceleration=v2-v1,
                sustained_acceleration=0 < v1 < v2,
                independent_buyers_verified=False)
