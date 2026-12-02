"""Deferred, per-conversation-locked LangGraph checkpointer wrapper.

Root cause of checkpoint slowness:
- ``MongoDBSaver`` in ``langgraph-checkpoint-mongodb`` uses synchronous ``pymongo``
  and wraps ``put`` / ``put_writes`` in ``run_in_executor``.
- LangGraph calls ``put`` + ``put_writes`` on every superstep (4-6 writes/turn),
  blocking the critical path with multiple sequential Atlas round-trips (945ms-8.4s).

This wrapper keeps ``aget_tuple`` consistent per ``conversation_id`` using a
per-``thread_id`` ``asyncio.Lock``, stages intermediate step writes in memory
(<1ms), and flushes the final checkpoint to MongoDB in a background task with
retry + disconnect/shutdown flushing.
"""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Iterator, Optional, Sequence

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)

from services.perf_metrics import add_metric

logger = logging.getLogger(__name__)


class DeferredMongoCheckpointer(BaseCheckpointSaver):
    """Non-blocking checkpointer with per-conversation ordering and background flush."""

    def __init__(self, inner: BaseCheckpointSaver, max_retries: int = 2):
        super().__init__(serde=getattr(inner, "serde", None))
        self._inner = inner
        self._max_retries = max_retries
        self._locks: dict[str, asyncio.Lock] = {}
        self._staged: dict[str, dict[str, Any]] = {}
        self._staged_writes: dict[str, list[tuple[RunnableConfig, Sequence[tuple[str, Any]], str, str]]] = {}
        self._pending_tasks: dict[str, asyncio.Task] = {}
        self.last_save_complete_ms: dict[str, float] = {}

    def _lock_for(self, thread_id: str) -> asyncio.Lock:
        lock = self._locks.get(thread_id)
        if lock is None:
            lock = asyncio.Lock()
            self._locks[thread_id] = lock
        return lock

    @staticmethod
    def _thread_id(config: RunnableConfig) -> str:
        return str((config.get("configurable") or {}).get("thread_id") or "")

    @staticmethod
    def _checkpoint_ns(config: RunnableConfig) -> str:
        return str((config.get("configurable") or {}).get("checkpoint_ns") or "")

    def get_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        t0 = time.perf_counter()
        try:
            return self._inner.get_tuple(config)
        finally:
            add_metric("checkpoint_load_ms", (time.perf_counter() - t0) * 1000.0)

    def list(
        self,
        config: Optional[RunnableConfig],
        *,
        filter: Optional[dict[str, Any]] = None,
        before: Optional[RunnableConfig] = None,
        limit: Optional[int] = None,
    ) -> Iterator[CheckpointTuple]:
        return self._inner.list(config, filter=filter, before=before, limit=limit)

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        t0 = time.perf_counter()
        try:
            return self._inner.put(config, checkpoint, metadata, new_versions)
        finally:
            add_metric("checkpoint_save_ms", (time.perf_counter() - t0) * 1000.0)

    def put_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        t0 = time.perf_counter()
        try:
            return self._inner.put_writes(config, writes, task_id, task_path)
        finally:
            add_metric("checkpoint_save_ms", (time.perf_counter() - t0) * 1000.0)

    async def aget_tuple(self, config: RunnableConfig) -> Optional[CheckpointTuple]:
        tid = self._thread_id(config)
        # Wait for any in-flight background save for THIS conversation_id only.
        pending = self._pending_tasks.get(tid)
        if pending is not None and not pending.done():
            await asyncio.shield(pending)

        t0 = time.perf_counter()
        try:
            async with self._lock_for(tid):
                staged = self._staged.get(tid)
                if staged is not None:
                    return CheckpointTuple(
                        config=staged["saved_config"],
                        checkpoint=staged["checkpoint"],
                        metadata=staged["metadata"],
                        parent_config=staged.get("parent_config"),
                        pending_writes=None,
                    )
                return await self._inner.aget_tuple(config)
        finally:
            add_metric("checkpoint_load_ms", (time.perf_counter() - t0) * 1000.0)

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        t0 = time.perf_counter()
        tid = self._thread_id(config)
        ns = self._checkpoint_ns(config)
        parent_cfg = None
        if (config.get("configurable") or {}).get("checkpoint_id"):
            parent_cfg = {
                "configurable": {
                    "thread_id": tid,
                    "checkpoint_ns": ns,
                    "checkpoint_id": config["configurable"]["checkpoint_id"],
                }
            }
        saved_config: RunnableConfig = {
            "configurable": {
                "thread_id": tid,
                "checkpoint_ns": ns,
                "checkpoint_id": checkpoint["id"],
            }
        }
        self._staged[tid] = {
            "config": config,
            "saved_config": saved_config,
            "parent_config": parent_cfg,
            "checkpoint": checkpoint,
            "metadata": metadata,
            "new_versions": new_versions,
        }
        self._staged_writes[tid] = []
        add_metric("checkpoint_save_ms", (time.perf_counter() - t0) * 1000.0)
        return saved_config

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        t0 = time.perf_counter()
        tid = self._thread_id(config)
        self._staged_writes.setdefault(tid, []).append((config, writes, task_id, task_path))
        add_metric("checkpoint_save_ms", (time.perf_counter() - t0) * 1000.0)

    async def _flush_thread_impl(self, thread_id: str, metrics_ref: Any = None) -> None:
        async with self._lock_for(thread_id):
            staged = self._staged.get(thread_id)
            writes = list(self._staged_writes.get(thread_id) or [])
            if staged is None and not writes:
                return

            t_bg0 = time.perf_counter()
            for attempt in range(self._max_retries + 1):
                try:
                    if staged is not None:
                        await asyncio.to_thread(
                            self._inner.put,
                            staged["config"],
                            staged["checkpoint"],
                            staged["metadata"],
                            staged["new_versions"],
                        )
                    for cfg, w, task_id, task_path in writes:
                        await asyncio.to_thread(
                            self._inner.put_writes,
                            cfg,
                            w,
                            task_id,
                            task_path,
                        )
                    self._staged.pop(thread_id, None)
                    self._staged_writes.pop(thread_id, None)
                    complete_ms = round((time.perf_counter() - t_bg0) * 1000.0, 2)
                    self.last_save_complete_ms[thread_id] = complete_ms
                    if metrics_ref is not None:
                        metrics_ref.checkpoint_save_complete_ms = complete_ms
                    return
                except Exception as exc:
                    if attempt < self._max_retries:
                        await asyncio.sleep(0.15 * (2 ** attempt))
                    else:
                        logger.error(
                            "Checkpoint background flush failed for thread_id=%s after %d attempts: %r",
                            thread_id,
                            self._max_retries + 1,
                            exc,
                        )

    def schedule_flush(self, thread_id: str, metrics_ref: Any = None) -> Optional[asyncio.Task]:
        """Schedule a non-blocking background flush for ``thread_id``."""
        if not thread_id:
            return None
        if thread_id not in self._staged and not self._staged_writes.get(thread_id):
            return None

        async def _runner() -> None:
            prev = self._pending_tasks.get(thread_id)
            if prev is not None and prev is not asyncio.current_task() and not prev.done():
                await asyncio.gather(prev, return_exceptions=True)
            await self._flush_thread_impl(thread_id, metrics_ref=metrics_ref)

        task = asyncio.create_task(_runner())
        self._pending_tasks[thread_id] = task
        return task

    async def flush_thread(self, thread_id: str) -> None:
        """Await any staged or in-flight checkpoint flush for ``thread_id``."""
        if not thread_id:
            return
        task = self._pending_tasks.get(thread_id)
        if task is not None and not task.done():
            await asyncio.gather(task, return_exceptions=True)
        if thread_id in self._staged or self._staged_writes.get(thread_id):
            await self._flush_thread_impl(thread_id)

    async def flush_all(self) -> None:
        """Flush all pending checkpoints (called on app shutdown)."""
        thread_ids = set(self._pending_tasks.keys()) | set(self._staged.keys()) | set(self._staged_writes.keys())
        if thread_ids:
            await asyncio.gather(
                *(self.flush_thread(tid) for tid in thread_ids),
                return_exceptions=True,
            )
