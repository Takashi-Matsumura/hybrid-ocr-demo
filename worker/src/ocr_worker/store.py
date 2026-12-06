"""SQLite store. The Python worker is the only writer/reader; the UI goes through the API."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]  # worker/
DATA = ROOT / "data"
DB_PATH = DATA / "experiments.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
  id INTEGER PRIMARY KEY,
  name TEXT UNIQUE NOT NULL,
  source TEXT NOT NULL,            -- synth | real
  path TEXT NOT NULL,
  meta_json TEXT,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS pages (
  id INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES datasets(id),
  page_key TEXT NOT NULL,
  image_path TEXT NOT NULL,
  width INTEGER, height INTEGER,
  doc_type TEXT, kind TEXT, level INTEGER,
  gt_json TEXT,                    -- {"lines":[{text,bbox,fields}]} or NULL
  gt_source TEXT,                  -- synth | human | NULL
  gt_updated_at REAL,
  UNIQUE(dataset_id, page_key)
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY,
  dataset_id INTEGER NOT NULL REFERENCES datasets(id),
  method TEXT NOT NULL,            -- A | B | C | D
  config_json TEXT NOT NULL,
  status TEXT NOT NULL,            -- queued | running | done | failed
  progress TEXT,
  error TEXT,
  created_at REAL NOT NULL,
  started_at REAL, finished_at REAL,
  env_json TEXT                    -- versions, memory samples summary
);
CREATE TABLE IF NOT EXISTS page_results (
  id INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  page_id INTEGER NOT NULL REFERENCES pages(id),
  ocr_json TEXT,                   -- OCR lines used (C/D) or output (A)
  output_json TEXT NOT NULL,       -- final lines with provenance
  latency_ms REAL,
  timing_json TEXT,                -- per stage
  mem_json TEXT,                   -- peak RSS samples (MB)
  UNIQUE(run_id, page_id)
);
CREATE TABLE IF NOT EXISTS ocr_cache (
  key TEXT PRIMARY KEY,            -- engine|model|image sha
  result_json TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS vlm_cache (
  key TEXT PRIMARY KEY,            -- sha of (model, gguf, prompt version, image crop sha, candidate, ctx)
  model TEXT NOT NULL,
  result_json TEXT NOT NULL,
  created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS numeric_gt (
  page_id INTEGER PRIMARY KEY REFERENCES pages(id),
  items_json TEXT NOT NULL,        -- [{id, type, field, value, source, note, bbox, verified}]
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS numeric_gt_human (
  page_id INTEGER PRIMARY KEY REFERENCES pages(id),
  items_json TEXT NOT NULL,        -- [{id, type, field, value, source, note, bbox}], entered by a person from scratch
  done INTEGER NOT NULL DEFAULT 0, -- the person marked this page complete
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS form_templates (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  ref_page_id INTEGER NOT NULL REFERENCES pages(id),
  fields_json TEXT NOT NULL,       -- [{id, name, type, source, bbox (ref page px)}]
  created_at REAL NOT NULL,
  updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS evaluations (
  id INTEGER PRIMARY KEY,
  run_id INTEGER NOT NULL REFERENCES runs(id),
  norm_json TEXT NOT NULL,
  gt_fingerprint TEXT NOT NULL,
  metrics_json TEXT NOT NULL,
  created_at REAL NOT NULL
);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, timeout=30, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA foreign_keys=ON")
    con.executescript(SCHEMA)
    return con


@contextmanager
def tx(con: sqlite3.Connection):
    try:
        yield con
        con.commit()
    except Exception:
        con.rollback()
        raise


def sha(*parts: object) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(
            p
            if isinstance(p, bytes)
            else json.dumps(p, ensure_ascii=False, sort_keys=True).encode()
        )
        h.update(b"\x00")
    return h.hexdigest()


def import_synth(con: sqlite3.Connection, ds_dir: Path) -> int:
    meta = json.loads((ds_dir / "dataset.json").read_text())
    with tx(con):
        cur = con.execute(
            "INSERT INTO datasets(name, source, path, meta_json, created_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET path=excluded.path, meta_json=excluded.meta_json RETURNING id",
            (
                meta["name"],
                "synth",
                str(ds_dir.resolve()),
                json.dumps(meta),
                time.time(),
            ),
        )
        ds_id = cur.fetchone()[0]
        for line in (ds_dir / "manifest.jsonl").read_text().splitlines():
            row = json.loads(line)
            con.execute(
                "INSERT INTO pages(dataset_id, page_key, image_path, width, height, doc_type, kind, level,"
                " gt_json, gt_source, gt_updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)"
                " ON CONFLICT(dataset_id, page_key) DO NOTHING",
                (
                    ds_id,
                    row["id"],
                    str((ds_dir / "images" / f"{row['id']}.png").resolve()),
                    row["width"],
                    row["height"],
                    row["doc_type"],
                    row["kind"],
                    row["level"],
                    json.dumps({"lines": row["lines"]}, ensure_ascii=False),
                    "synth",
                    time.time(),
                ),
            )
    return ds_id


def import_real(con: sqlite3.Connection, name: str, image_dir: Path) -> int:
    """Real scans: images only, GT starts empty and is created in the UI."""
    exts = {".png", ".jpg", ".jpeg", ".tif", ".tiff"}
    from PIL import Image

    with tx(con):
        cur = con.execute(
            "INSERT INTO datasets(name, source, path, meta_json, created_at) VALUES(?,?,?,?,?) "
            "ON CONFLICT(name) DO UPDATE SET path=excluded.path RETURNING id",
            (name, "real", str(image_dir.resolve()), "{}", time.time()),
        )
        ds_id = cur.fetchone()[0]
        for p in sorted(image_dir.iterdir()):
            if p.suffix.lower() not in exts:
                continue
            with Image.open(p) as im:
                w, h = im.size
            con.execute(
                "INSERT INTO pages(dataset_id, page_key, image_path, width, height, kind, level)"
                " VALUES(?,?,?,?,?,?,?) ON CONFLICT(dataset_id, page_key) DO NOTHING",
                (ds_id, p.stem, str(p.resolve()), w, h, "real", None),
            )
    return ds_id
