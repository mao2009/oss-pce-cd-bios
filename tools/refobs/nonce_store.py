"""Persistent, atomic nonce replay guard for Owner approvals (Issue #1305).

An approval nonce may authorize at most one attempt, forever, across process
restarts. :class:`NonceStore` is the durable implementation of the
``NonceStore`` protocol in :mod:`refobs.approval`:

- **Durable**: a consumed nonce is committed before ``consume`` returns
  ``True``. SQLite runs with ``synchronous=FULL`` and a rollback journal, so a
  commit is on stable storage before it is acknowledged.
- **Atomic**: each attempt is one ``BEGIN IMMEDIATE`` transaction with a
  ``PRIMARY KEY (namespace, nonce)`` insert. SQLite serializes writers across
  processes, so of N concurrent attempts exactly one insert succeeds and every
  other attempt observes the existing row and returns ``False``.
- **Namespaced**: rows are keyed by ``(namespace, nonce)``. One approval source
  cannot consume (or be consumed by) another source that shares the file.
- **Retention**: a row carries the ``not_after`` of the approval that consumed
  it. It is pruned only once that approval can no longer be valid (plus an
  optional grace period), never earlier. A later attempt for the same nonce
  never revives *its own* row: the row is selected before pruning and its
  expiry may only grow. Once a row has been pruned, the store has no tombstone
  and cannot distinguish a replayed nonce from a first use; safety then rests
  on the Owner-side invariant that a nonce is signed for at most one approval,
  plus the authority's record-expiry check (an expired approval is refused
  before the store is reached).
- **One clock**: the caller may pass the ``now`` it already used for its
  approval checks; the store then never consults a second clock. A persisted,
  per-namespace high-water mark with a bounded skew tolerance refuses a real
  clock rollback (``NONCE_STORE_CLOCK_ROLLBACK``) without rejecting legitimate
  concurrent callers whose clocks differ by less than the tolerance. Expiry is
  also judged against that mark: an approval whose ``not_after`` is not after
  the highest clock value ever observed is refused even if the supplied clock
  rolled back, so a pruned nonce cannot be replayed by the same signed record.
- **Storage rollback**: without a trusted external anchor the guarantee
  assumes the database file is neither deleted nor rolled back and is not
  restored from an older backup. Those storage-level actions can resurrect a
  pruned nonce and cannot be detected from the same storage alone. An optional
  caller-supplied :class:`GenerationAnchor` -- trusted state kept OUTSIDE this
  SQLite file -- records a monotonic store generation. The store persists its
  generation and bumps it in the same commit as every consume, then advances
  the anchor. On a later consume a database generation below the anchor is
  refused as ``NONCE_STORE_ROLLED_BACK`` (deleted, restored or rolled-back
  file) and one above it as ``NONCE_STORE_ANCHOR_MISMATCH``; an unreadable or
  unadvanceable anchor refuses as ``NONCE_STORE_ANCHOR_UNAVAILABLE``, and a
  failed advance leaves the nonce consumed rather than reporting success.
  This detects rollback of the database file; it does not detect a malicious
  editor that rewrites the generation to match the anchor, nor rollback of the
  anchor itself, nor two anchors that disagree. The anchor must be durable,
  monotonic and independent of the database's storage: providing it (and
  initializing it to the store's current generation when it is enabled on an
  existing database) remains an Owner/deployment prerequisite. A second file
  on the same storage is not independent and is never accepted as one.
  ``production=True`` refuses to construct without an anchor
  (``NONCE_STORE_ANCHOR_REQUIRED``); the default stays permissive for
  development and tests. After a failed post-commit advance,
  :meth:`NonceStore.reconcile_anchor` is the explicit recovery path: it never
  moves the anchor backwards and never resurrects a consumed nonce.
- **Fail closed**: a missing configuration, an unreadable/corrupt file, a
  write failure or a lock timeout raises a fixed :class:`~refobs.contract.Refused`
  code. No path, nonce, SQL text or exception detail is ever included.

Why SQLite and not an ``O_EXCL`` file store: SQLite is in the Python standard
library on the supported host, gives cross-process serialization, a crash-safe
journal and an atomic uniqueness constraint in one well-tested primitive. An
``O_EXCL`` + ``fsync`` store needs a directory entry per nonce, manual pruning,
and a hand-written recovery story for a crash between create and fsync. The
downside -- a native dependency -- is handled by importing ``sqlite3`` lazily
and refusing when it is unavailable.

The nonce is public data (it is part of the signed approval), but the store
still treats its contents as sensitive enough to keep out of every message.
"""
import math
import os
import re
import time

from .contract import Refused
from .generation_anchor import GenerationAnchor, production_gate, require_anchor

# Same token shapes as approval.py. Duplicated deliberately: this module is a
# storage primitive and must not import the signing layer.
_NONCE = re.compile(r"[0-9a-f]{64}\Z")
_NAMESPACE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")

_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS consumed_nonces ("
    " namespace TEXT NOT NULL,"
    " nonce TEXT NOT NULL,"
    " expires_at REAL NOT NULL,"
    " consumed_at REAL NOT NULL,"
    " PRIMARY KEY (namespace, nonce)"
    ") WITHOUT ROWID"
)
_CLOCK_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS namespace_clock ("
    " namespace TEXT PRIMARY KEY,"
    " last_now REAL NOT NULL"
    ") WITHOUT ROWID"
)
_GENERATION_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS store_generation ("
    " namespace TEXT PRIMARY KEY,"
    " generation INTEGER NOT NULL"
    ") WITHOUT ROWID"
)


def is_nonce(value):
    """A nonce is exactly 64 lower-case hex characters."""
    return isinstance(value, str) and _NONCE.fullmatch(value) is not None


def is_namespace(value):
    """A namespace is a short opaque token, never a path or empty string."""
    return isinstance(value, str) and _NAMESPACE.fullmatch(value) is not None


def _is_generation(value):
    """A store generation is a non-negative integer, never a bool or float."""
    return type(value) is int and value >= 0


def _is_finite_number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _import_sqlite3():
    try:
        import sqlite3
    except ImportError:
        raise Refused("NONCE_STORE_UNAVAILABLE") from None
    return sqlite3


def _is_busy(error):
    text = str(error).lower()
    return "locked" in text or "busy" in text


def _sync_directory(path):
    """Make a newly created database's directory entry durable."""
    flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
    fd = os.open(path or ".", flags)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class NonceStore:
    """One SQLite-backed replay guard for one approval-source namespace.

    ``path`` is the database file (created on first use whose parent directory
    already exists). ``namespace`` identifies the approval source; the same
    file may be shared, but namespaces never see each other's nonces.
    ``retention_seconds`` is the grace period after an approval's ``not_after``
    before its row may be pruned. ``clock`` returns seconds like ``time.time``.
    ``anchor`` is an optional :class:`GenerationAnchor`: trusted state outside
    this database that lets a restored or rolled-back file be refused.
    ``production=True`` requires an anchor (``NONCE_STORE_ANCHOR_REQUIRED``);
    the default ``False`` keeps the anchor optional.
    """

    def __init__(self, path=None, *, namespace=None, clock=time.time,
                 retention_seconds=0.0, busy_timeout_ms=5000,
                 clock_skew_seconds=5.0, anchor=None, production=False):
        if path is not None:
            try:
                path = os.fspath(path)
            except TypeError:
                raise Refused("NONCE_STORE_PATH_INVALID") from None
            if not isinstance(path, str) or not path or "\x00" in path:
                raise Refused("NONCE_STORE_PATH_INVALID")
        if namespace is not None and not is_namespace(namespace):
            raise Refused("NONCE_STORE_NAMESPACE_INVALID")
        if not callable(clock):
            raise Refused("NONCE_STORE_CLOCK_INVALID")
        if not _is_finite_number(retention_seconds) or retention_seconds < 0:
            raise Refused("NONCE_STORE_RETENTION_INVALID")
        if type(busy_timeout_ms) is not int or busy_timeout_ms < 0:
            raise Refused("NONCE_STORE_TIMEOUT_INVALID")
        if not _is_finite_number(clock_skew_seconds) or clock_skew_seconds < 0:
            raise Refused("NONCE_STORE_SKEW_INVALID")
        if anchor is not None:
            require_anchor(anchor)
        production_gate(anchor, production=production)
        self._path = path
        self._namespace = namespace
        self._clock = clock
        self._retention = float(retention_seconds)
        self._busy_timeout_ms = busy_timeout_ms
        self._clock_skew = float(clock_skew_seconds)
        self._anchor = anchor
        self._production = production

    @classmethod
    def unconfigured(cls):
        """A store object that refuses every attempt (no path, no namespace)."""
        return cls()

    @property
    def namespace(self):
        return self._namespace

    @property
    def path(self):
        return self._path

    @property
    def production(self):
        return self._production

    def _check_configured(self):
        if self._path is None or self._namespace is None:
            raise Refused("NONCE_STORE_UNAVAILABLE")

    def _now(self):
        now = self._clock()
        if not _is_finite_number(now):
            raise Refused("NONCE_STORE_CLOCK_INVALID")
        return now

    def _configure(self, connection):
        """Connection-local settings: durability and lock patience."""
        connection.execute("PRAGMA busy_timeout = %d" % self._busy_timeout_ms)
        connection.execute("PRAGMA synchronous = FULL")

    def _connect(self, sqlite3):
        path = self._path
        try:
            existed = os.path.exists(path)
        except OSError:
            raise Refused("NONCE_STORE_UNAVAILABLE") from None
        try:
            connection = sqlite3.connect(
                path,
                timeout=self._busy_timeout_ms / 1000.0,
                isolation_level=None,
            )
        except sqlite3.Error:
            raise Refused("NONCE_STORE_UNAVAILABLE") from None
        try:
            self._configure(connection)
            # quick_check is a maintenance check, not a per-attempt cost: it
            # runs only when the schema has to be created (a new file). An
            # existing file is checked by SQLite's own reads; any database
            # error below still maps to NONCE_STORE_CORRUPT.
            existing = connection.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type = 'table' AND name = 'consumed_nonces'"
            ).fetchone()
            if existing is None:
                row = connection.execute("PRAGMA quick_check").fetchone()
                if not row or row[0] != "ok":
                    raise Refused("NONCE_STORE_CORRUPT")
            connection.execute(_SCHEMA)
            connection.execute(_CLOCK_SCHEMA)
            connection.execute(_GENERATION_SCHEMA)
            if not existed:
                _sync_directory(os.path.dirname(os.path.abspath(path)))
        except Refused:
            connection.close()
            raise
        except sqlite3.OperationalError as exc:
            connection.close()
            if _is_busy(exc):
                raise Refused("NONCE_STORE_BUSY") from None
            raise Refused("NONCE_STORE_UNAVAILABLE") from None
        except sqlite3.DatabaseError:
            connection.close()
            raise Refused("NONCE_STORE_CORRUPT") from None
        except OSError:
            connection.close()
            raise Refused("NONCE_STORE_UNAVAILABLE") from None
        return connection

    def _read_generation(self, connection):
        row = connection.execute(
            "SELECT generation FROM store_generation WHERE namespace = ?",
            (self._namespace,),
        ).fetchone()
        if row is None:
            return 0
        if not _is_generation(row[0]):
            raise Refused("NONCE_STORE_CORRUPT")
        return row[0]

    def _bump_generation(self, connection, generation):
        next_generation = generation + 1
        connection.execute(
            "INSERT INTO store_generation (namespace, generation)"
            " VALUES (?, ?)"
            " ON CONFLICT(namespace) DO UPDATE"
            " SET generation = excluded.generation",
            (self._namespace, next_generation),
        )
        return next_generation

    def _anchor_generation(self):
        try:
            generation = self._anchor.read_generation(self._namespace)
        except Exception:
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE") from None
        if not _is_generation(generation):
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE")
        return generation

    def _advance_anchor(self, generation):
        if self._anchor is None:
            return
        try:
            self._anchor.advance_generation(self._namespace, generation)
        except Exception:
            raise Refused("NONCE_STORE_ANCHOR_UNAVAILABLE") from None

    def reconcile_anchor(self, *, operator_confirmed=False):
        """Bring a lagging anchor up to the store's committed generation.

        Recovery after a failed post-commit anchor advance. The database is
        only read: no row is deleted and the clock high-water mark is never
        lowered, so reconciliation cannot resurrect a consumed nonce.

        - database generation below the anchor: refused with
          ``NONCE_STORE_ROLLED_BACK``; the anchor is never moved backwards.
        - equal: nothing to do.
        - database generation above the anchor: the anchor is advanced to it
          only when ``operator_confirmed`` is exactly ``True``; otherwise
          refused with ``NONCE_STORE_ANCHOR_CONFIRMATION_REQUIRED``.

        Returns the generation the store and anchor agree on. An absent anchor
        is ``NONCE_STORE_ANCHOR_REQUIRED`` and a failed advance is
        ``NONCE_STORE_ANCHOR_UNAVAILABLE`` (fail closed).
        """
        self._check_configured()
        require_anchor(self._anchor)
        sqlite3 = _import_sqlite3()
        connection = self._connect(sqlite3)
        try:
            database_generation = self._read_generation(connection)
        except sqlite3.OperationalError as exc:
            if _is_busy(exc):
                raise Refused("NONCE_STORE_BUSY") from None
            raise Refused("NONCE_STORE_UNAVAILABLE") from None
        except sqlite3.DatabaseError:
            raise Refused("NONCE_STORE_CORRUPT") from None
        finally:
            connection.close()
        anchor_generation = self._anchor_generation()
        if database_generation < anchor_generation:
            raise Refused("NONCE_STORE_ROLLED_BACK")
        if database_generation == anchor_generation:
            return database_generation
        if operator_confirmed is not True:
            raise Refused("NONCE_STORE_ANCHOR_CONFIRMATION_REQUIRED")
        self._advance_anchor(database_generation)
        return database_generation

    def _check_generation(self, connection):
        """Return the committed generation, refusing a rolled-back file.

        The anchor is read inside the write transaction so a concurrent
        caller's committed generation and anchor advance cannot be observed
        half-way. Equality is the only accepted state; both a lower database
        generation (restored/rolled-back file) and a higher one (anchor not
        advanced) fail closed.
        """
        generation = self._read_generation(connection)
        if self._anchor is None:
            return generation
        anchor = self._anchor_generation()
        if generation < anchor:
            raise Refused("NONCE_STORE_ROLLED_BACK")
        if generation > anchor:
            raise Refused("NONCE_STORE_ANCHOR_MISMATCH")
        return generation

    def consume(self, nonce, *, not_after, now=None):
        """Durably mark ``nonce`` used; return ``True`` only for the first use.

        ``not_after`` is the expiry of the approval that owns the nonce. It is
        required: the store must never prune a nonce while its approval could
        still be valid. An approval that has already expired is refused rather
        than recorded (recording it would make it prunable immediately).

        ``now`` is the caller's already-checked clock value. Passing it keeps a
        single clock source between the approval checks and this store; when it
        is omitted the store's own clock is used. It should be an epoch/wall
        clock value: the per-namespace high-water mark is persisted across
        restarts. Values up to ``clock_skew_seconds`` below the mark are
        accepted (concurrent callers may capture ``now`` in a different order
        than they commit); a larger step back is refused as a clock rollback.

        With an ``anchor`` configured the committed store generation must equal
        the anchor's generation before anything is consumed, and is advanced
        after every commit. A failed advance refuses (the nonce stays consumed)
        instead of reporting success, and the anchor must then be reconciled to
        the store's generation before the store is usable again. Concurrent
        callers can transiently see a committed generation the previous caller
        has not yet published to the anchor and are refused with
        ``NONCE_STORE_ANCHOR_MISMATCH``; that is fail-closed, never a lost
        protection, and such an attempt may be retried after the anchor catches
        up.
        """
        if not is_nonce(nonce):
            raise Refused("NONCE_STORE_NONCE_INVALID")
        self._check_configured()
        if now is None:
            now = self._now()
        elif not _is_finite_number(now):
            raise Refused("NONCE_STORE_CLOCK_INVALID")
        if not _is_finite_number(not_after) or not_after <= now:
            raise Refused("NONCE_STORE_EXPIRY_INVALID")
        sqlite3 = _import_sqlite3()
        connection = self._connect(sqlite3)
        try:
            connection.execute("BEGIN IMMEDIATE")
            try:
                generation = self._check_generation(connection)
                clock_row = connection.execute(
                    "SELECT last_now FROM namespace_clock WHERE namespace = ?",
                    (self._namespace,),
                ).fetchone()
                if clock_row is not None and now < clock_row[0] - self._clock_skew:
                    raise Refused("NONCE_STORE_CLOCK_ROLLBACK")
                # The mark never moves backwards, even for a tolerated skew.
                mark = now if clock_row is None else max(clock_row[0], now)
                # Expiry is judged against the durable high-water mark, not
                # only the supplied now: a row pruned at some observed time P
                # had not_after <= P, so a later clock rollback (accepted
                # within the skew) must not make that same signed approval
                # consumable again. This holds for every retention/skew value.
                if not_after <= mark:
                    raise Refused("NONCE_STORE_EXPIRY_INVALID")
                connection.execute(
                    "INSERT INTO namespace_clock (namespace, last_now)"
                    " VALUES (?, ?)"
                    " ON CONFLICT(namespace) DO UPDATE"
                    " SET last_now = excluded.last_now",
                    (self._namespace, mark),
                )
                # Select before pruning: an existing nonce is never deleted by
                # its own attempt, and a later expiry only extends the row.
                row = connection.execute(
                    "SELECT expires_at FROM consumed_nonces"
                    " WHERE namespace = ? AND nonce = ?",
                    (self._namespace, nonce),
                ).fetchone()
                if row is not None:
                    stored = row[0]
                    if not_after > stored:
                        connection.execute(
                            "UPDATE consumed_nonces SET expires_at = ?"
                            " WHERE namespace = ? AND nonce = ?",
                            (float(not_after), self._namespace, nonce),
                        )
                    next_generation = self._bump_generation(
                        connection, generation
                    )
                    connection.execute("COMMIT")
                    self._advance_anchor(next_generation)
                    return False
                # Rows are prunable only after the owning approval expired
                # (plus the configured grace), never while it can be valid.
                connection.execute(
                    "DELETE FROM consumed_nonces"
                    " WHERE namespace = ? AND expires_at <= ?",
                    (self._namespace, now - self._retention),
                )
                connection.execute(
                    "INSERT INTO consumed_nonces"
                    " (namespace, nonce, expires_at, consumed_at)"
                    " VALUES (?, ?, ?, ?)",
                    (self._namespace, nonce, float(not_after), now),
                )
                next_generation = self._bump_generation(connection, generation)
                connection.execute("COMMIT")
                self._advance_anchor(next_generation)
            except BaseException:
                try:
                    connection.execute("ROLLBACK")
                except sqlite3.Error:
                    pass
                raise
        except Refused:
            raise
        except sqlite3.OperationalError as exc:
            if _is_busy(exc):
                raise Refused("NONCE_STORE_BUSY") from None
            raise Refused("NONCE_STORE_UNAVAILABLE") from None
        except sqlite3.DatabaseError:
            raise Refused("NONCE_STORE_CORRUPT") from None
        finally:
            connection.close()
        return True
