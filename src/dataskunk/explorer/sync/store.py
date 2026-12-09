"""Content-addressed SQLite snapshots and conservative incremental change plans."""
from __future__ import annotations

import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path


def canonical(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def stable(value):
    if isinstance(value, dict):
        return {k: stable(v) for k, v in value.items() if k not in {"retrieved_at", "processed_at"} and not (k == "checksum" and value.get("method") == "live Toolbox metadata response")}
    if isinstance(value, list): return [stable(v) for v in value]
    return value


def fingerprint(value):
    return hashlib.sha256(canonical(stable(value)).encode()).hexdigest()


def source_checksum(record):
    for claim in (record.get("claims") or {}).get("identifier", []):
        value = (claim.get("provenance") or {}).get("checksum")
        if value: return value
    return None


class SnapshotStore:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.executescript("""
        PRAGMA foreign_keys=ON;
        CREATE TABLE IF NOT EXISTS snapshots(id TEXT PRIMARY KEY, created_at TEXT NOT NULL, provider_completeness TEXT NOT NULL, previous_id TEXT);
        CREATE TABLE IF NOT EXISTS objects(hash TEXT PRIMARY KEY, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS snapshot_records(snapshot_id TEXT NOT NULL REFERENCES snapshots(id), provider TEXT NOT NULL, dataset_id TEXT NOT NULL, object_hash TEXT NOT NULL REFERENCES objects(hash), semantic_hash TEXT NOT NULL, observed INTEGER NOT NULL, PRIMARY KEY(snapshot_id,provider,dataset_id));
        CREATE TABLE IF NOT EXISTS changes(snapshot_id TEXT NOT NULL REFERENCES snapshots(id), provider TEXT NOT NULL, dataset_id TEXT NOT NULL, kind TEXT NOT NULL, old_hash TEXT, new_hash TEXT);
        """)

    def close(self): self.db.close()

    def latest(self):
        row = self.db.execute("SELECT id FROM snapshots ORDER BY rowid DESC LIMIT 1").fetchone()
        return row[0] if row else None

    def ingest(self, records, complete: dict[str, bool]):
        """Atomically create a reproducible snapshot; incomplete providers never imply removal."""
        old_id = self.latest(); old = {}
        if old_id:
            old = {(p, i): (h, semantic, json.loads(body)) for p, i, h, semantic, body in self.db.execute("SELECT r.provider,r.dataset_id,r.object_hash,r.semantic_hash,o.body FROM snapshot_records r JOIN objects o ON o.hash=r.object_hash WHERE r.snapshot_id=?", (old_id,))}
        current = {}; objects = {}; changes = []
        for item in records:
            provider, identifier = item["provider"]["identifier"], item["identifier"]
            key = (provider, identifier)
            if key in current: raise ValueError("Duplicate dataset identifier for provider")
            semantic_hash = fingerprint(item)
            body = canonical(item)
            object_hash = hashlib.sha256(body.encode()).hexdigest()
            current[key] = (object_hash, semantic_hash, True, item)
            objects[object_hash] = body
            if key not in old: changes.append((provider, identifier, "added", None, object_hash))
            elif old[key][1] != semantic_hash:
                changes.append((provider, identifier, "modified", old[key][0], object_hash))
                old_source, new_source = source_checksum(old[key][2]), source_checksum(item)
                if old_source and new_source and old_source != new_source:
                    changes.append((provider, identifier, "source_modified", old[key][0], object_hash))
                elif not old_source or not new_source:
                    changes.append((provider, identifier, "modified_unknown_source", old[key][0], object_hash))
                oldprops = old[key][2].get("extensions", {}).get("provider_properties", {}) or {}
                newprops = item.get("extensions", {}).get("provider_properties", {}) or {}
                if newprops.get("admp_retired_date") and newprops.get("admp_retired_date") != oldprops.get("admp_retired_date"):
                    changes.append((provider, identifier, "retirement_declared", old[key][0], object_hash))
                if item.get("catalogue_status") == "not_listed" and old[key][2].get("catalogue_status") != "not_listed":
                    changes.append((provider, identifier, "removed_from_catalogue", old[key][0], object_hash))
        for (provider, identifier), (old_hash, old_semantic, body) in old.items():
            if (provider, identifier) in current: continue
            if complete.get(provider) is True:
                changes.append((provider, identifier, "removed", old_hash, None))
            else:
                current[(provider, identifier)] = (old_hash, old_semantic, False, body)
        identity = {"records": sorted((p, i, h, seen) for (p, i), (h, _, seen, _) in current.items()), "complete": complete}
        snapshot_id = hashlib.sha256(canonical(identity).encode()).hexdigest()
        if old_id:
            old_complete = json.loads(self.db.execute("SELECT provider_completeness FROM snapshots WHERE id=?", (old_id,)).fetchone()[0])
            old_rows = sorted((p, i, h, bool(seen)) for p, i, h, seen in self.db.execute("SELECT provider,dataset_id,object_hash,observed FROM snapshot_records WHERE snapshot_id=?", (old_id,)))
            if identity == {"records": old_rows, "complete": old_complete}: return old_id, [], False
        if self.db.execute("SELECT 1 FROM snapshots WHERE id=?", (snapshot_id,)).fetchone():
            # Revisiting prior content is a new history event; the prior snapshot
            # remains immutable, and the event ID is deterministic for this parent.
            snapshot_id = hashlib.sha256(f"revisit:{snapshot_id}:{old_id}".encode()).hexdigest()
        try:
            with self.db:
                self.db.execute("INSERT INTO snapshots VALUES (?,?,?,?)", (snapshot_id, datetime.now(timezone.utc).isoformat(), canonical(complete), old_id))
                self.db.executemany("INSERT OR IGNORE INTO objects VALUES (?,?)", objects.items())
                self.db.executemany("INSERT INTO snapshot_records VALUES (?,?,?,?,?,?)", [(snapshot_id, p, i, h, semantic, int(seen)) for (p, i), (h, semantic, seen, _) in current.items()])
                self.db.executemany("INSERT INTO changes VALUES (?,?,?,?,?,?)", [(snapshot_id, *change) for change in changes])
        except BaseException:
            self.db.rollback(); raise
        return snapshot_id, changes, True

    def enrichment_plan(self, snapshot_id):
        rows = self.db.execute("SELECT DISTINCT provider,dataset_id FROM changes WHERE snapshot_id=? AND kind IN ('added','source_modified','modified_unknown_source') ORDER BY provider,dataset_id", (snapshot_id,))
        return [{"provider": p, "dataset_id": i} for p, i in rows]
