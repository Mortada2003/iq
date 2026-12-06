"""Picks how to reach an account: the MT5 terminal on this Windows computer, or MT5 in the cloud through MetaApi."""
from __future__ import annotations


def make_broker(cfg: dict, account: dict = None):
    if (account or {}).get("platform") == "metaapi":
        from .broker_metaapi import MetaApiBroker
        return MetaApiBroker(cfg)
    from .broker_mt5 import MT5Broker  # imported here so everything else works without the MetaTrader5 package
    return MT5Broker(cfg)
