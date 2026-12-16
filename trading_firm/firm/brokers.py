"""Picks how to reach an account: the MT5 terminal on this Windows computer, or MT5 in the cloud through MetaApi."""
from __future__ import annotations


def make_broker(cfg: dict, account: dict = None):
    if (account or {}).get("platform") == "metaapi":
        from .broker_metaapi import MetaApiBroker
        return MetaApiBroker(cfg)
    from .broker_mt5 import MT5Broker  # imported here so everything else works without the MetaTrader5 package
    return MT5Broker(cfg)


ALIASES = {"XAUUSD": ("GOLD",), "XAGUSD": ("SILVER",)}


def pick_symbol(want: str, names) -> str | None:
    """The broker's own name for a symbol: real JustMarkets accounts often add a suffix (EURUSD.m, XAUUSD.ecn ...).

    Exact name first, then the shortest name that is the symbol plus a short suffix like '.m', 'm', '_i' or '.ecn'.
    """
    import re
    names = [str(n) for n in names or []]
    for base in (want, *ALIASES.get(want.upper(), ())):
        if base in names:
            return base
        found = [n for n in names if n.upper().startswith(base.upper())
                 and (re.fullmatch(r"[._\-#][A-Za-z0-9]{1,4}", n[len(base):])    # EURUSD.m, XAUUSD.ecn
                      or re.fullmatch(r"[a-z]{1,3}", n[len(base):]))]                  # EURUSDm (an uppercase rest
                                                                                       # is another symbol: EURUSDT)
        if found:
            return min(found, key=len)
    return None
