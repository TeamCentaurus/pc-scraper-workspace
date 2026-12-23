"""Doble en memoria de una conexión psycopg 3 con las tablas que toca la carga. Sin red ni base real.

Reproduce lo que importa para la spec: transacciones con rollback, ON CONFLICT, el CHECK `fx` y que las columnas
`group_id` y `group_locked` solo cambian si el SQL las nombra (`slug` vive en company/brand/category). NO valida SQL: para eso hace falta Postgres.
"""

import copy
import re
from contextlib import contextmanager
from datetime import datetime


class CheckViolation(Exception):
    pass


class FakePg:
    def __init__(self, companies=("Impacto", "CGS Computer", "Computer Shopper", "MemoryKings", "CompuVision")):
        self.companies = {n: i for i, n in enumerate(companies, start=1)}
        self.brands, self.categories = {}, {}
        self.products, self.prices, self.stocks, self.runs = {}, [], [], []
        self.groups = {}
        self.sql = []  # todo lo ejecutado, en orden
        self.commits = self.rollbacks = 0
        self.fail_when = None  # callable(sql, params) -> excepción o None

    # ---- estado transaccional
    def _snap(self):
        return copy.deepcopy((self.brands, self.categories, self.products, self.prices, self.stocks, self.runs,
                              self.groups))

    def _restore(self, s):
        self.brands, self.categories, self.products, self.prices, self.stocks, self.runs, self.groups = s

    @contextmanager
    def transaction(self):
        s = self._snap()
        try:
            yield
        except BaseException:
            self._restore(s)
            self.rollbacks += 1
            raise
        self.commits += 1

    def cursor(self):
        return _Cur(self)


class _Cur:
    def __init__(self, db):
        self.db, self._rows = db, []

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)

    def executemany(self, sql, seq):
        for p in seq:
            self.execute(sql, p)

    def execute(self, sql, params=()):
        db = self.db
        db.sql.append(sql)
        if db.fail_when and (exc := db.fail_when(sql, params)):
            raise exc
        s = " ".join(sql.split())
        self._rows = []
        if s.startswith("SELECT pg_advisory_xact_lock"):
            pass
        elif s.startswith("SELECT id, started_at FROM products_scraperun"):
            self._rows = [(r["id"], r["started_at"]) for r in db.runs if r["status"] == "running"]
        elif s.startswith("UPDATE products_scraperun SET status = 'failed' WHERE"):
            next(r for r in db.runs if r["id"] == params[0])["status"] = "failed"
        elif s.startswith("UPDATE products_scraperun SET status = 'failed', stores"):
            r = next(r for r in db.runs if r["id"] == params[1])
            r["status"], r["stores"] = "failed", params[0].obj
        elif s.startswith("INSERT INTO products_scraperun"):
            rid = len(db.runs) + 1
            db.runs.append({"id": rid, "started_at": params[0], "status": "running", "stores": {}, "loaded_at": None})
            self._rows = [(rid,)]
        elif s.startswith("UPDATE products_scraperun SET stores"):
            next(r for r in db.runs if r["id"] == params[1])["stores"] = params[0].obj
        elif s.startswith("UPDATE products_scraperun SET status = %s"):
            r = next(r for r in db.runs if r["id"] == params[3])
            r["status"], r["stores"], r["loaded_at"] = params[0], params[1].obj, params[2]
        elif s.startswith("SELECT started_at, stores ->"):
            previas = [r for r in db.runs if r["stores"].get(params[0], {}).get("status") in params[2]]
            if previas:
                r = max(previas, key=lambda r: r["started_at"])
                self._rows = [(r["started_at"], str(r["stores"][params[0]]["products"]))]
        elif s.startswith("SELECT code, price_usd FROM products_price"):
            self._rows = [(p["code"], p["price_usd"]) for p in db.prices
                          if p["datetime_scraper"] == params[0] and p["code"] in params[1]]
        elif s.startswith("UPDATE products_scraperun SET status = 'partial'"):
            r = next(r for r in db.runs if r["id"] == params[1])
            r["status"], r["stores"] = "partial", params[0].obj
        elif s.startswith("SELECT p.code, p.company_id"):
            nombres = {i: n for n, i in db.companies.items()}
            marcas = {i: n for n, i in db.brands.items()}
            self._rows = [
                (p["code"], p["company_id"], nombres[p["company_id"]], p["brand_id"], marcas[p["brand_id"]],
                 p["category_id"], p["name"], p["price_usd"], p["datetime_scraper"], p["group_id"],
                 p["group_source"], p["group_locked"], p["mpn"])
                for p in db.products.values()]
        elif s.startswith("SELECT id, mpn, brand_id, category_id FROM products_productgroup"):
            self._rows = [(g["id"], g["mpn"], g["brand_id"], g["category_id"]) for g in db.groups.values()]
        elif s.startswith("INSERT INTO products_productgroup"):
            gid = len(db.groups) + 1
            db.groups[gid] = dict(zip(("mpn", "name", "brand_id", "category_id", "created_at"), params), id=gid)
            self._rows = [(gid,)]
        elif s.startswith("UPDATE products_product SET group_id"):
            p = db.products[params[2]]
            if not p["group_locked"]:
                p["group_id"], p["group_source"] = params[0], params[1]
        elif s.startswith("DELETE FROM products_productgroup"):
            del db.groups[params[0]]
        elif s.startswith("SELECT id FROM products_company"):
            self._rows = [(db.companies[params[0]],)] if params[0] in db.companies else []
        elif m := re.match(r"INSERT INTO products_(brand|category) \(name\)", s):
            tabla = db.brands if m.group(1) == "brand" else db.categories
            tabla.setdefault(params[0], len(tabla) + 1)
        elif m := re.match(r"SELECT name, id FROM products_(brand|category)", s):
            tabla = db.brands if m.group(1) == "brand" else db.categories
            self._rows = [(n, tabla[n]) for n in params[0] if n in tabla]
        elif s.startswith("INSERT INTO products_product"):
            cols = [c.strip() for c in re.search(r"\((code.*?)\) VALUES", s).group(1).split(",")]
            fila = dict(zip(cols, params))
            if fila["price_usd_source"] == "fx" and (fila["fx_rate"] is None or fila["fx_date"] is None):
                raise CheckViolation("product_fx_check")
            if "ON CONFLICT (code) DO UPDATE SET" in s:
                actualizadas = re.findall(r"(\w+) = (?:COALESCE\()?EXCLUDED", s)
            else:
                raise AssertionError("el upsert de productos debe ser ON CONFLICT (code) DO UPDATE")
            previa = db.products.get(fila["code"])
            if previa is None:
                db.products[fila["code"]] = {**fila, "group_id": None, "group_source": None, "group_locked": False}
            else:
                nuevos = {c: fila[c] for c in actualizadas}
                if "image = COALESCE(EXCLUDED.image" in s and nuevos.get("image") is None:
                    nuevos["image"] = previa["image"]  # COALESCE(EXCLUDED.image, products_product.image)
                previa.update(nuevos)
        elif s.startswith("INSERT INTO products_price"):
            cols = re.search(r"\((code.*?)\) VALUES", s).group(1).split(", ")
            fila = dict(zip(cols, params))
            if fila["price_usd_source"] == "fx" and (fila["fx_rate"] is None or fila["fx_date"] is None):
                raise CheckViolation("price_fx_check")
            db.prices.append(fila)
        elif s.startswith("INSERT INTO products_stock"):
            db.stocks.append(dict(zip(("code", "stock", "datetime_scraper"), params)))
        else:
            raise AssertionError(f"SQL no previsto por el doble: {s[:80]}")
