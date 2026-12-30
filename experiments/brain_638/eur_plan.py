"""Replay-only validation plan preserving the 637 exact pair and 120 s rules."""
from joint_638 import freeze, joint
def plan():
    f=freeze()
    return {"endpoint":joint.freeze()["eur"]["url"],"mode":"FIXTURE_ONLY","live_authorized":False,
            "max_age_s":f["eur"]["max_age_s"],"attempts_per_valid_exit":1,
            "criteria":["receive status 200 and JSON with exact SOLEUR key; no redirect","latest eligible trade <= quote receipt, age <=120s","FX receipt no later than 120s after quote","reject ambiguity, future-only, missing, stale, oversized response, 429","preserve receipt body/hash and timestamps; no retry or fallback","no verified execution/net/realized gain","denominator 30; >=27 real routes required independently; no fixtures credited"],
            "required_before_live":["authorization and zero-cost account evidence","independently verified physical capacity enforcement","prospective frozen cohort and start/end timestamps","separate approval of actual read-only HTTP invocation"],
            "real_requests":0}
if __name__=="__main__":
    import json
    print(json.dumps(plan(),indent=2))
