from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from sqlalchemy.orm import Session

from app.video.fingerprint import band_probes, bands, blobs_to_array
from app.video.matching import CandidateMatch, MatchParams, QueryFrame


@dataclass
class CandidateStats:
    query_frames: int = 0
    probes: int = 0
    rows_scanned: int = 0
    unique_fingerprints: int = 0
    candidates: int = 0
    elapsed_ms: float = 0.0

    def to_dict(self) -> dict:
        return {"query_frames": self.query_frames, "probes": self.probes,
                "rows_scanned": self.rows_scanned, "unique_fingerprints": self.unique_fingerprints,
                "candidates": self.candidates, "elapsed_ms": round(self.elapsed_ms, 2)}


def band_candidates(s: Session, frames: Sequence[QueryFrame], params: MatchParams,
                    version: str) -> tuple[list[CandidateMatch], CandidateStats]:
    t0 = time.perf_counter()
    stats = CandidateStats()
    usable = [q for q in frames if q.informativeness >= params.min_informativeness]
    stats.query_frames = len(usable)
    probe_rows = {(i, pv, q.index) for q in usable for i, bv in enumerate(bands(q.hash))
                  for pv in band_probes(bv, params.probe_radius)}
    stats.probes = len(probe_rows)
    if not probe_rows:
        stats.elapsed_ms = (time.perf_counter() - t0) * 1000
        return [], stats
    conn = s.connection()
    conn.exec_driver_sql("CREATE TEMP TABLE IF NOT EXISTS ms_probe "
                         "(band_index INTEGER NOT NULL, band_value INTEGER NOT NULL, qi INTEGER NOT NULL)")
    conn.exec_driver_sql("DELETE FROM ms_probe")
    conn.exec_driver_sql("INSERT INTO ms_probe (band_index, band_value, qi) VALUES (?, ?, ?)", list(probe_rows))
    rows = conn.exec_driver_sql(
        "SELECT DISTINCT p.qi, f.movie_id, f.timestamp_ms, f.hash_blob "
        "FROM ms_probe AS p "
        "CROSS JOIN fingerprint_bands AS b ON b.band_index = p.band_index AND b.band_value = p.band_value "
        "JOIN fingerprints AS f ON f.id = b.fingerprint_id "
        "JOIN movies AS m ON m.id = f.movie_id "
        "WHERE m.status = 'indexed' AND f.algorithm_version = ? AND f.informativeness >= ?",
        (version, params.min_informativeness)).fetchall()
    conn.exec_driver_sql("DELETE FROM ms_probe")
    stats.rows_scanned = len(rows)
    if not rows:
        stats.elapsed_ms = (time.perf_counter() - t0) * 1000
        return [], stats

    n = len(rows)
    qi = np.fromiter((r[0] for r in rows), dtype=np.int64, count=n)
    movie = np.fromiter((r[1] for r in rows), dtype=np.int64, count=n)
    ts_arr = np.fromiter((r[2] for r in rows), dtype=np.int64, count=n)
    hashes = blobs_to_array([r[3] for r in rows])
    stats.unique_fingerprints = len(set(zip(movie.tolist(), ts_arr.tolist())))
    query_hash = np.zeros(max(q.index for q in usable) + 1, dtype=np.uint64)
    for q in usable:
        query_hash[q.index] = np.uint64(q.hash)
    dist = np.bitwise_count(np.bitwise_xor(hashes, query_hash[qi])).astype(np.int16)
    keep = dist <= params.max_hamming
    qi, movie, ts_arr, dist = qi[keep], movie[keep], ts_arr[keep], dist[keep]
    order = np.lexsort((ts_arr, movie, dist, qi))
    qi, movie, ts_arr, dist = qi[order], movie[order], ts_arr[order], dist[order]
    if qi.size:
        group_start = np.r_[0, np.flatnonzero(np.diff(qi)) + 1]
        rank = np.arange(qi.size) - np.repeat(group_start, np.diff(np.r_[group_start, qi.size]))
        sel = rank < params.max_candidates_per_frame
        qi, movie, ts_arr, dist = qi[sel], movie[sel], ts_arr[sel], dist[sel]
    out = [CandidateMatch(int(a), int(b), int(c), int(d))
           for a, b, c, d in zip(qi.tolist(), movie.tolist(), ts_arr.tolist(), dist.tolist())]
    stats.candidates = len(out)
    stats.elapsed_ms = (time.perf_counter() - t0) * 1000
    return out, stats
