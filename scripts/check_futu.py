"""Verify the OpenD connection: quote access, lot size and the trading account list."""
import os
import sys

from futu import RET_OK, OpenQuoteContext, OpenSecTradeContext, TrdMarket

host = os.environ.get("FUTU_HOST", "127.0.0.1")
port = int(os.environ.get("FUTU_PORT", "11111"))
symbol = sys.argv[1] if len(sys.argv) > 1 else "HK.00100"

quote = OpenQuoteContext(host=host, port=port)
ret, data = quote.get_market_snapshot([symbol])
print("snapshot:", data[["code", "last_price", "lot_size"]] if ret == RET_OK else data)
quote.close()

trade = OpenSecTradeContext(filter_trdmarket=TrdMarket.HK, host=host, port=port)
ret, data = trade.get_acc_list()
print("accounts:", data)
trade.close()
