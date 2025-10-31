import os
from dotenv import load_dotenv
from datetime import datetime, timedelta
load_dotenv()

TICKERS = os.getenv("TICKERS", "NVDA,AAPL,TSLA,BTC-USD,XAUUSD,XAGUSD").split(",")
END_ISO = os.getenv("END_ISO", datetime.utcnow().isoformat())
START_ISO = os.getenv("START_ISO", (datetime.utcnow() - timedelta(days=365)).isoformat())
FREQ_MIN = int(os.getenv("FREQ_MIN", "5"))
SEED = os.getenv("SEED", "42")
DEFAULT_DRIFT = float(os.getenv("DEFAULT_DRIFT", "0.12"))
DEFAULT_VOL   = float(os.getenv("DEFAULT_VOL", "0.55"))
STARTING_CASH = float(os.getenv("STARTING_CASH", "10000"))
