"""Saved trading accounts (JustMarkets / any MT5 broker), kept ONLY on this computer in accounts.json."""
from __future__ import annotations

import json
import os
import threading
import time
import uuid
from pathlib import Path

FIELDS = ("name", "broker", "kind", "login", "password", "server", "path")
PERMISSION = ("real_allowed", "capital", "granted_at", "grant_id", "accept_unready")


class AccountStore:
    def __init__(self, path):
        self.path = Path(path)
        self.lock = threading.Lock()

    def _read(self) -> list:
        if not self.path.exists():
            return []
        with open(self.path, encoding="utf-8") as f:
            return json.load(f)

    def _write(self, items: list) -> None:
        tmp = self.path.with_suffix(".tmp")
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.path)

    @staticmethod
    def public(a: dict) -> dict:
        """Never send passwords to the browser."""
        d = {k: a.get(k, "") for k in ("id",) + FIELDS if k != "password"}
        d["has_password"] = bool(a.get("password"))
        d.update({k: a.get(k, False if k in ("real_allowed", "accept_unready") else "") for k in PERMISSION
                  if k != "grant_id"})
        return d

    @staticmethod
    def validate(data: dict) -> dict:
        login = str(data.get("login", "")).strip()
        if not login.isdigit():
            raise ValueError("رقم الحساب (Login) لازم يكون أرقام فقط")
        kind = data.get("kind", "demo")
        if kind not in ("demo", "real"):
            raise ValueError("نوع الحساب لازم يكون demo أو real")
        server = str(data.get("server", "")).strip()
        if not server:
            raise ValueError("اكتب اسم السيرفر (مثل اللي يطلع بنافذة تسجيل الدخول بـ MT5)")
        return {
            "name": str(data.get("name") or f"{data.get('broker', 'JustMarkets')} {kind} {login}").strip()[:60],
            "broker": str(data.get("broker") or "JustMarkets").strip()[:40],
            "kind": kind, "login": login, "server": server,
            "password": str(data.get("password", "")),
            "path": str(data.get("path", "")).strip(),
        }

    def list(self) -> list:
        with self.lock:
            return [self.public(a) for a in self._read()]

    def get(self, acc_id: str) -> dict:
        with self.lock:
            for a in self._read():
                if a["id"] == acc_id:
                    return a
        raise KeyError("الحساب غير موجود")

    def add(self, data: dict) -> dict:
        a = self.validate(data)
        a["id"] = uuid.uuid4().hex[:8]
        with self.lock:
            items = self._read()
            items.append(a)
            self._write(items)
        return self.public(a)

    def update(self, acc_id: str, data: dict) -> dict:
        with self.lock:
            items = self._read()
            for i, a in enumerate(items):
                if a["id"] == acc_id:
                    merged = {**a, **{k: v for k, v in data.items() if k in FIELDS}}
                    if not data.get("password"):
                        merged["password"] = a.get("password", "")  # keep old password if left empty
                    new = self.validate(merged)
                    new["id"] = acc_id
                    same = all(new[k] == a.get(k) for k in ("kind", "login", "server"))
                    if same:  # a permission belongs to one exact account; changing it cancels the permission
                        new.update({k: a[k] for k in PERMISSION if k in a})
                    items[i] = new
                    self._write(items)
                    return self.public(new)
        raise KeyError("الحساب غير موجود")

    def grant_real(self, acc_id: str, capital: float, accept_unready: bool) -> dict:
        """The owner allows the firm to trade this REAL account with `capital` (in the account currency)."""
        with self.lock:
            items = self._read()
            for a in items:
                if a["id"] == acc_id:
                    if a.get("kind") != "real":
                        raise ValueError("الإذن بالأموال الحقيقية بس لحساب نوعه حقيقي (real).")
                    a.update(real_allowed=True, capital=round(float(capital), 2), accept_unready=bool(accept_unready),
                             granted_at=time.strftime("%Y-%m-%d %H:%M"), grant_id=uuid.uuid4().hex[:10])
                    self._write(items)
                    return self.public(a)
        raise KeyError("الحساب غير موجود")

    def revoke_real(self, acc_id: str) -> dict:
        with self.lock:
            items = self._read()
            for a in items:
                if a["id"] == acc_id:
                    for k in PERMISSION:
                        a.pop(k, None)
                    self._write(items)
                    return self.public(a)
        raise KeyError("الحساب غير موجود")

    def delete(self, acc_id: str) -> None:
        with self.lock:
            items = [a for a in self._read() if a["id"] != acc_id]
            self._write(items)
