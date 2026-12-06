# Real market data

`EURUSD_H1_2017-2018.csv`: 5000 real hourly EURUSD bars (2017-04-19 → 2018-02-07).

Source: the test dataset shipped with [backtesting.py](https://github.com/kernc/backtesting.py) 0.6.6,
© its authors, licensed under the GNU AGPL-3.0 (full text in `LICENSE-backtesting.py-AGPL-3.0.md`).
It is redistributed here unmodified, as a separate data file, for training the firm on real prices.

`dukascopy/SYMBOL_H1_YEAR.csv` (not in git): real hourly bid prices of EURUSD and XAUUSD from Dukascopy Bank SA's
public datafeed, downloaded with `python tools/fetch_dukascopy.py` for your own use. `python tools/make_manifest.py`
then writes `manifest.json`, the list the phone app trains on (also not in git).

`binance/SYMBOL_H1_YEAR.csv` (not in git): the fallback from `python tools/fetch_binance.py`, Binance's public
EUR/USDT and PAXG/USDT markets (forex weekend hours removed). They track EURUSD and gold closely but are not forex.
Keep one source at a time so the same hours are not learned twice.
