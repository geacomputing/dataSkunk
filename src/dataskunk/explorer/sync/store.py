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
    """Fingerprint all source-scoped checksums, not just the STAC identifier."""
    sources = set()
    def visit(value):
        if isinstance(value, dict):
            provenance = value.get("provenance")
            if isinstance(provenance, dict) and provenance.get("checksum"):
                # Extraction paths, methods and scope can change as the model
                # improves even when the underlying source bytes do not.
                sources.add(tuple(str(provenance.get(k) or "") for k in ("source", "checksum")))
            for child in value.values(): visit(child)
        elif isinstance(value, list):
            for child in value: visit(child)
    visit(record)
    return hashlib.sha256(canonical(sorted(sources)).encode()).hexdigest() if sources else None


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
        CREATE TABLE IF NOT EXISTS enrichment_queue(provider TEXT NOT NULL, dataset_id TEXT NOT NULL, snapshot_id TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 1, state TEXT NOT NULL DEFAULT 'pending', owner TEXT, lease_until REAL, lease_token TEXT, PRIMARY KEY(provider,dataset_id));
        CREATE TABLE IF NOT EXISTS enrichment_results(provider TEXT NOT NULL, dataset_id TEXT NOT NULL, revision INTEGER NOT NULL, snapshot_id TEXT NOT NULL, result_hash TEXT NOT NULL, body TEXT NOT NULL, completed_at TEXT NOT NULL, PRIMARY KEY(provider,dataset_id,revision));
        CREATE TABLE IF NOT EXISTS enrichment_attempts(provider TEXT NOT NULL, dataset_id TEXT NOT NULL, revision INTEGER NOT NULL, status TEXT NOT NULL, attempted_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS sync_meta(key TEXT PRIMARY KEY, value TEXT NOT NULL);
        """)
        if "lease_token" not in {row[1] for row in self.db.execute("PRAGMA table_info(enrichment_queue)")}:
            try:
                self.db.execute("BEGIN IMMEDIATE")
                if "lease_token" not in {row[1] for row in self.db.execute("PRAGMA table_info(enrichment_queue)")}:
                    self.db.execute("ALTER TABLE enrichment_queue ADD COLUMN lease_token TEXT")
                self.db.commit()
            except BaseException:
                self.db.rollback(); raise
        # Older stores have no durable completion history. Conservatively queue
        # the current observed records once rather than assuming work succeeded.
        if not self.db.execute("SELECT 1 FROM sync_meta WHERE key='queue_initialized'").fetchone():
            head = self.latest()
            with self.db:
                if head:
                    self.db.execute("INSERT OR IGNORE INTO enrichment_queue(provider,dataset_id,snapshot_id) SELECT provider,dataset_id,snapshot_id FROM snapshot_records WHERE snapshot_id=? AND observed=1", (head,))
                self.db.execute("INSERT OR IGNORE INTO sync_meta VALUES ('queue_initialized','1')")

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
            elif old[key][1] != semantic_hash or source_checksum(old[key][2]) != source_checksum(item):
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
                if item.get("catalogue_status") == "listed" and old[key][2].get("catalogue_status") == "not_listed":
                    changes.append((provider, identifier, "relisted", old[key][0], object_hash))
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
                # Model-only modifications also need a fresh reconciliation of
                # cached provider claims; otherwise an old completed result
                # could overwrite the newer normalized record.
                queue = {(provider, identifier) for provider, identifier, kind, _, _ in changes if kind in {"added", "modified", "relisted", "source_modified", "modified_unknown_source"}}
                self.db.executemany("""INSERT INTO enrichment_queue(provider,dataset_id,snapshot_id) VALUES (?,?,?)
                    ON CONFLICT(provider,dataset_id) DO UPDATE SET snapshot_id=excluded.snapshot_id,
                    revision=enrichment_queue.revision+1, state='pending', owner=NULL, lease_until=NULL, lease_token=NULL""",
                    [(provider, identifier, snapshot_id) for provider, identifier in sorted(queue)])
                removed = {(provider, identifier) for provider, identifier, kind, _, _ in changes if kind in {"removed", "removed_from_catalogue"}}
                self.db.executemany("UPDATE enrichment_queue SET state='cancelled',revision=revision+1,owner=NULL,lease_until=NULL,lease_token=NULL WHERE provider=? AND dataset_id=?", sorted(removed))
        except BaseException:
            self.db.rollback(); raise
        return snapshot_id, changes, True

    def enrichment_plan(self, snapshot_id):
        rows = self.db.execute("SELECT DISTINCT provider,dataset_id FROM changes WHERE snapshot_id=? AND kind IN ('added','relisted','source_modified','modified_unknown_source') ORDER BY provider,dataset_id", (snapshot_id,))
        return [{"provider": p, "dataset_id": i} for p, i in rows]

    def pending_enrichment(self):
        """Return unfinished work, including currently leased tasks."""
        rows = self.db.execute("SELECT provider,dataset_id,revision,state FROM enrichment_queue WHERE state IN ('pending','leased') ORDER BY provider,dataset_id")
        return [{"provider": p, "dataset_id": i, "revision": r, "state": state} for p, i, r, state in rows]

    def claim_enrichment(self, owner, lease_seconds=300, *, now=None, provider=None, exclude_ids=(), include_ids=None):
        """Atomically lease one task; expired leases are automatically recoverable."""
        import secrets
        import time
        if not owner or lease_seconds <= 0: raise ValueError("An owner and positive lease are required")
        now = time.time() if now is None else now
        try:
            self.db.execute("BEGIN IMMEDIATE")
            selection = None if include_ids is None else json.dumps(sorted(set(include_ids)))
            row = self.db.execute("SELECT provider,dataset_id,revision,snapshot_id FROM enrichment_queue WHERE (state='pending' OR (state='leased' AND lease_until <= ?)) AND (? IS NULL OR provider=?) AND dataset_id NOT IN (SELECT value FROM json_each(?)) AND (? IS NULL OR dataset_id IN (SELECT value FROM json_each(?))) ORDER BY provider,dataset_id LIMIT 1", (now, provider, provider, json.dumps(sorted(set(exclude_ids))), selection, selection)).fetchone()
            if row:
                token = secrets.token_hex(16)
                self.db.execute("UPDATE enrichment_queue SET state='leased',owner=?,lease_until=?,lease_token=? WHERE provider=? AND dataset_id=?", (owner, now + lease_seconds, token, row[0], row[1]))
            self.db.commit()
        except BaseException:
            self.db.rollback(); raise
        return {"provider": row[0], "dataset_id": row[1], "revision": row[2], "snapshot_id": row[3], "owner": owner, "lease_token": token} if row else None

    def complete_enrichment(self, task, result, *, now=None):
        """Atomically persist successful metadata and acknowledge its lease."""
        import time
        if not isinstance(result, dict) or result.get("provider") != task["provider"] or result.get("dataset_id") != task["dataset_id"] or result.get("status") not in {"ok", "ok_partial", "cached_metadata"} or not isinstance(result.get("normalized"), dict):
            raise ValueError("A successful matching normalized result is required")
        normalized = result["normalized"]
        if normalized.get("identifier") != task["dataset_id"] or (normalized.get("provider") or {}).get("identifier") != task["provider"]:
            raise ValueError("Normalized result identity mismatch")
        body = canonical(result)
        result_hash = hashlib.sha256(body.encode()).hexdigest()
        now = time.time() if now is None else now
        with self.db:
            cursor = self.db.execute("UPDATE enrichment_queue SET state='done',owner=NULL,lease_until=NULL,lease_token=NULL WHERE provider=? AND dataset_id=? AND revision=? AND owner=? AND lease_token=? AND state='leased' AND lease_until > ?", (task["provider"], task["dataset_id"], task["revision"], task["owner"], task["lease_token"], now))
            if cursor.rowcount:
                self.db.execute("INSERT INTO enrichment_results VALUES (?,?,?,?,?,?,?)", (task["provider"], task["dataset_id"], task["revision"], task["snapshot_id"], result_hash, body, datetime.now(timezone.utc).isoformat()))
        return cursor.rowcount == 1

    def release_enrichment(self, task, status):
        """Return a failed task to the queue without exposing exception text."""
        allowed = {"credentials_unavailable", "authentication_failed", "connection_error", "source_unavailable", "source_changed", "offline_cache_miss", "metadata_unavailable", "metadata_error", "identity_mismatch", "normalization_error", "worker_error"}
        if status not in allowed: raise ValueError("Unsupported enrichment failure status")
        with self.db:
            cursor = self.db.execute("UPDATE enrichment_queue SET state='pending',owner=NULL,lease_until=NULL,lease_token=NULL WHERE provider=? AND dataset_id=? AND revision=? AND owner=? AND lease_token=? AND state='leased'", (task["provider"], task["dataset_id"], task["revision"], task["owner"], task["lease_token"]))
            if cursor.rowcount:
                self.db.execute("INSERT INTO enrichment_attempts VALUES (?,?,?,?,?)", (task["provider"], task["dataset_id"], task["revision"], status, datetime.now(timezone.utc).isoformat()))
        return cursor.rowcount == 1
