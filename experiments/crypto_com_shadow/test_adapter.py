import json
import socket
import unittest
from unittest.mock import patch
from adapter import *

T = 1_800_000_000_000

def body(method, data, **extra):
    return json.dumps({"method":method,"code":0,"result":{"data":data,**extra}}).encode()

def instruments():
    return [{"symbol":s,"base_ccy":b,"quote_ccy":q,"inst_type":k,"tradable":True}
            for s,(b,q,k) in CANDIDATES.items()]

def trade(symbol="SOL_EUR",time=T-1000,price="100",id="1"):
    return {"i":symbol,"t":time,"p":price,"q":"0.25","s":"BUY","d":id}

class TestAdapter(unittest.TestCase):
    def setUp(self):
        self.cat=catalogue(body("public/get-instruments",instruments()))
        self.guard=patch.object(socket,"socket",side_effect=AssertionError("network forbidden"))
        self.guard.start()
        self.addCleanup(self.guard.stop)

    def test_candidate_exact(self):
        self.assertEqual(resolve(self.cat,"SOL_EUR")["quote_ccy"],"EUR")
    def test_not_listed(self):
        with self.assertRaises(ValueError): resolve({},"SOL_EUR")
    def test_otc_wrong_type(self):
        self.cat["SOL_EUR"]["inst_type"]="OTC"
        with self.assertRaises(ValueError): resolve(self.cat,"SOL_EUR")
    def test_wrong_currency(self):
        self.cat["SOL_EUR"]["quote_ccy"]="USD"
        with self.assertRaises(ValueError): resolve(self.cat,"SOL_EUR")
    def test_disabled(self):
        self.cat["SOL_EUR"]["tradable"]=False
        with self.assertRaises(ValueError): resolve(self.cat,"SOL_EUR")
    def test_duplicate_catalogue(self):
        with self.assertRaises(ValueError): catalogue(body("public/get-instruments",instruments()*2))
    def test_plan(self):
        p=request_plan("public/get-trades", self.cat,"SOL_EUR")
        self.assertEqual(p["url"],REST+"public/get-trades?instrument_name=SOL_EUR&count=10")
        self.assertFalse(p["live_authorized"])
    def test_private_blocked(self):
        with self.assertRaises(ValueError): request_plan("private/create-order")
    def test_subscription(self):
        p=ws_plan(self.cat,"BTCUSD-PERP",1,T)
        self.assertEqual(p["endpoint"],MARKET_WS)
        self.assertEqual(p["message"]["params"]["channels"],["ticker.BTCUSD-PERP","trade.BTCUSD-PERP","candlestick.1m.BTCUSD-PERP"])
        self.assertFalse(p["live_authorized"])
    def test_heartbeat(self):
        self.assertEqual(parse_ws(b'{"method":"public/heartbeat","code":0,"id":12}',self.cat,"BTC_USD",T)["heartbeat_reply"],
                         {"method":"public/respond-heartbeat","id":12})
    def test_ws_trade(self):
        b=body("subscribe",[trade("BTC_USD")],channel="trade",subscription="trade.BTC_USD",instrument_name="BTC_USD")
        self.assertEqual(parse_ws(b,self.cat,"BTC_USD",T)["records"][0]["price"],"100")
    def test_ws_wrong_channel(self):
        b=body("subscribe",[trade()],channel="trade",subscription="trade.BTC_USD",instrument_name="SOL_EUR")
        with self.assertRaises(ValueError): parse_ws(b,self.cat,"SOL_EUR",T)
    def test_ticker(self):
        row={"i":"BTCUSD-PERP","t":T,"a":"100","b":"99","k":"101","v":"20","vv":"2000","oi":"20"}
        r=parse_rest(body("public/get-tickers",[row]),"public/get-tickers","BTCUSD-PERP",self.cat,T)[0]
        self.assertEqual((r["volume_24h"],r["open_interest"],r["instrument_type"]),("20","20","PERPETUAL_SWAP"))
    def test_nullable_ticker(self):
        r=parse_rest(body("public/get-tickers",[{"i":"BTC_USD","t":T,"a":None}]),"public/get-tickers","BTC_USD",self.cat,T)[0]
        self.assertIsNone(r["last"])
    def test_stale_ticker(self):
        r=parse_rest(body("public/get-tickers",[{"i":"BTC_USD","t":T-120001}]),"public/get-tickers","BTC_USD",self.cat,T)[0]
        self.assertFalse(r["fresh"])
    def test_candle(self):
        b=body("public/get-candlestick",[{"o":"100","h":"102","l":"99","c":"101","v":"4","t":T}],instrument_name="BTC_USD",interval="1m")
        self.assertEqual(parse_rest(b,"public/get-candlestick","BTC_USD",self.cat,T)[0]["volume"],"4")
    def test_bad_candle(self):
        b=body("public/get-candlestick",[{"o":"100","h":"98","l":"99","c":"101","v":"4","t":T}],instrument_name="BTC_USD",interval="1m")
        with self.assertRaises(ValueError): parse_rest(b,"public/get-candlestick","BTC_USD",self.cat,T)
    def test_book(self):
        b=body("public/get-book",[{"bids":[["99","1","0"]],"asks":[["101","1","0"]]}],instrument_name="BTC_USD")
        r=parse_rest(b,"public/get-book","BTC_USD",self.cat,T)[0]
        self.assertIsNone(r["event_ms"]); self.assertFalse(r["fresh"])
    def test_crossed_book(self):
        b=body("public/get-book",[{"bids":[["101","1","0"]],"asks":[["99","1","0"]]}],instrument_name="BTC_USD")
        with self.assertRaises(ValueError): parse_rest(b,"public/get-book","BTC_USD",self.cat,T)
    def test_funding(self):
        b=body("public/get-valuations",[{"v":"-0.0001","t":T}],instrument_name="BTCUSD-PERP")
        self.assertEqual(parse_rest(b,"public/get-valuations","BTCUSD-PERP",self.cat,T,valuation="funding_rate")[0]["value"],"-0.0001")
    def eur(self,data,**kwargs):
        return candidate_eur(body("public/get-trades",data),self.cat,T,T,T+500,**kwargs)
    def test_eur_valid(self):
        r=self.eur([trade(),trade(price="102",time=T-2000,id="2")])
        self.assertEqual(r["price_eur_per_sol"],"100")
        self.assertEqual(r["status"],"FIXTURE_EUR_CANDIDATE")
        self.assertIsNone(r["realized_eur"]); self.assertEqual(r["real_routes"],0)
        self.assertFalse(r["execution_verified"])
    def test_no_lookahead(self):
        r=self.eur([trade(),trade(price="200",time=T+100,id="2")])
        self.assertEqual(r["price_eur_per_sol"],"100")
    def test_future_only(self):
        self.assertEqual(self.eur([trade(time=T+100)])["status"],"CENSORED")
    def test_invalid_future(self):
        self.assertEqual(self.eur([trade(),trade(time=T+501,id="2")])["status"],"CENSORED")
    def test_stale(self):
        self.assertEqual(self.eur([trade(time=T-120001)])["status"],"CENSORED")
    def test_boundary(self):
        self.assertEqual(self.eur([trade(time=T-120000)])["status"],"FIXTURE_EUR_CANDIDATE")
    def test_wrong_pair(self):
        self.assertEqual(self.eur([trade("SOL_USD")])["status"],"CENSORED")
    def test_ambiguity(self):
        self.assertEqual(self.eur([trade(),trade(price="101",id="2")])["status"],"CENSORED")
    def test_duplicate_conflict(self):
        self.assertEqual(self.eur([trade(),trade(price="101")])["status"],"CENSORED")
    def test_duplicate_identical(self):
        self.assertEqual(self.eur([trade(),trade()])["status"],"FIXTURE_EUR_CANDIDATE")
    def test_rate_limit(self):
        self.assertEqual(self.eur([trade()],status=429)["status"],"CENSORED")
    def test_redirect(self):
        self.assertEqual(self.eur([trade()],status=302)["status"],"CENSORED")
    def test_bad_price(self):
        for price in ("NaN","Infinity","0","-1"):
            with self.subTest(price=price): self.assertEqual(self.eur([trade(price=price)])["status"],"CENSORED")
    def test_late_receipt(self):
        r=candidate_eur(body("public/get-trades",[trade()]),self.cat,T,T,T+120001)
        self.assertEqual(r["status"],"CENSORED")
    def test_missing_data(self):
        self.assertEqual(self.eur([])["status"],"CENSORED")
    def test_duplicate_json_key(self):
        with self.assertRaises(ValueError): decode(b'{"code":0,"code":0}')
    def test_oversized(self):
        with self.assertRaises(ValueError): decode(b"x"*(MAX_BODY+1))
    def test_api_error(self):
        with self.assertRaises(ValueError): decode(b'{"code":429}')
    def test_excess_trade_rows(self):
        self.assertEqual(self.eur([trade(id=str(i)) for i in range(11)])["status"],"CENSORED")
    def test_book_bad_count(self):
        b=body("public/get-book",[{"bids":[["99","1",True]],"asks":[["101","1","0"]]}],instrument_name="BTC_USD")
        with self.assertRaises(ValueError): parse_rest(b,"public/get-book","BTC_USD",self.cat,T)
    def test_hash_binding(self):
        b=body("public/get-trades",[trade()])
        r=candidate_eur(b,self.cat,T,T,T)
        self.assertEqual(r["body_sha256"],hashlib.sha256(b).hexdigest())
    def test_receipt_not_approved(self):
        r=self.eur([trade()])
        self.assertFalse(r["live_authorized"])
        self.assertEqual(r["source"],"crypto.com_exchange_fixture")

if __name__=="__main__": unittest.main()
