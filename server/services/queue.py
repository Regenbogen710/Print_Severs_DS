"""Print queue manager — sequential job processing with pause/resume.

Features:
- In-memory FIFO queue backed by a worker daemon thread
- State persistence (JSON snapshot) for crash recovery
- Automatic pause on printer errors
- Local-only resume
"""

from __future__ import annotations

import json
import os
import threading
import time
from collections import deque
from typing import Callable, Deque, Dict, List, Optional

from server.config import get_config
from server.models.print_task import PrintTask, TaskStatus
from server.services.logger import info as log_info
from server.services.logger import warning as log_warning
from server.services.logger import error as log_error
from server.services.printer import check_printer_status, print_file

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

# Ordered queue — tasks are processed left to right
_queue: Deque[PrintTask] = deque()

# Fast lookup by ID
_task_index: Dict[str, PrintTask] = {}

# Pause event — when set, the worker blocks
_pause_event = threading.Event()
# Initially clear = not paused
_pause_event.set()

# Worker thread
_worker_thread: Optional[threading.Thread] = None
_worker_running = False

# Callback for UI notifications (set by app factory)
_on_state_change: Optional[Callable] = None

# Lock for queue mutations
_lock = threading.Lock()

# Path to state file
_STATE_FILE = "queue_state.json"


# ---------------------------------------------------------------------------
# Public API — queue management
# ---------------------------------------------------------------------------


def enqueue(task: PrintTask) -> bool:
    """Add a task to the end of the queue.

    Returns False if the queue is full.
    """
    max_size = get_config()["queue"]["max_size"]
    with _lock:
        if len(_queue) >= max_size:
            return False
        _queue.append(task)
        _task_index[task.id] = task
        log_info(f"任务入队: [{task.id}] {task.original_filename} "
                 f"(队列: {len(_queue)}/{max_size})")
        _persist()
        _notify_change()
    return True


def dequeue() -> Optional[PrintTask]:
    """Remove and return the next task. Returns None if queue is empty."""
    with _lock:
        if not _queue:
            return None
        task = _queue.popleft()
        # Keep in index for history lookup
        _persist()
        _notify_change()
        return task


def cancel_task(task_id: str) -> bool:
    """Cancel a pending task by ID. Cannot cancel a task that's already printing."""
    with _lock:
        task = _task_index.get(task_id)
        if task is None:
            return False
        if task.status != TaskStatus.PENDING:
            return False  # Only pending tasks can be cancelled
        task.status = TaskStatus.CANCELLED
        task.error_message = "用户取消"
        log_info(f"任务已取消: [{task.id}] {task.original_filename}")
        _persist()
        _notify_change()
        return True


def delete_task(task_id: str) -> bool:
    """Remove a task from the index entirely. Also cleans up stored file."""
    with _lock:
        task = _task_index.pop(task_id, None)
        if task is None:
            return False
        # Remove from queue if still there
        try:
            _queue.remove(task)
        except ValueError:
            pass
        # Clean up temp file
        if task.stored_path:
            from server.services.file_handler import delete_upload
            delete_upload(task.stored_path)
        log_info(f"任务已删除: [{task.id}] {task.original_filename}")
        _persist()
        _notify_change()
        return True


def clear_completed() -> int:
    """Remove all completed and cancelled tasks from the index. Returns count."""
    with _lock:
        to_remove = [
            tid
            for tid, t in _task_index.items()
            if t.status in (TaskStatus.COMPLETED, TaskStatus.CANCELLED)
        ]
        for tid in to_remove:
            task = _task_index.pop(tid)
            if task.stored_path:
                from server.services.file_handler import delete_upload
                delete_upload(task.stored_path)
        if to_remove:
            log_info(f"已清除 {len(to_remove)} 个已完成/已取消的任务")
            _persist()
            _notify_change()
        return len(to_remove)


def get_all_tasks() -> List[dict]:
    """Return all tasks (queue + history) as dicts, ordered by upload time."""
    with _lock:
        # Build ordered list: queue tasks first, then history
        seen = set()
        tasks = []
        for task in _queue:
            tasks.append(task)
            seen.add(task.id)
        for tid, task in _task_index.items():
            if tid not in seen:
                tasks.append(task)
        tasks.sort(key=lambda t: t.upload_time)
        return [t.to_dict() for t in tasks]


def get_task(task_id: str) -> Optional[PrintTask]:
    """Look up a task by ID."""
    return _task_index.get(task_id)


def queue_size() -> int:
    """Return the number of tasks currently in the queue (pending + printing)."""
    return len(_queue)


def is_paused() -> bool:
    """Return True if the queue is paused."""
    return not _pause_event.is_set()


# ---------------------------------------------------------------------------
# Public API — pause / resume
# ---------------------------------------------------------------------------


def pause(reason: str = "") -> str:
    """Pause the print queue.

    If a reason is provided, it's attached to the current printing task (if any).
    Returns a status message.
    """
    _pause_event.clear()
    msg = "打印队列已暂停"
    if reason:
        msg += f": {reason}"
    log_warning(msg)

    # Mark the current printing task as failed if there is one
    with _lock:
        for task in _queue:
            if task.status == TaskStatus.PRINTING:
                task.status = TaskStatus.FAILED
                task.error_message = reason or "打印队列已暂停"
                break

    _persist()
    _notify_change()
    return msg


def resume() -> str:
    """Resume the print queue.

    Returns a status message. The worker will check the printer status
    before resuming.
    """
    if _pause_event.is_set():
        return "队列未暂停，无需恢复"

    # Check printer status before resuming
    status = check_printer_status()
    if not status.ready:
        return f"无法恢复: 打印机状态异常 — {status.status_text}"

    _pause_event.set()
    log_info("打印队列已恢复")
    _persist()
    _notify_change()
    return "打印队列已恢复"


# ---------------------------------------------------------------------------
# Worker thread
# ---------------------------------------------------------------------------


def start_worker():
    """Start the background worker thread that processes print jobs."""
    global _worker_thread, _worker_running

    if _worker_running:
        return

    _worker_running = True
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="print-worker")
    _worker_thread.start()
    log_info("打印工作线程已启动")


def stop_worker():
    """Signal the worker thread to stop."""
    global _worker_running
    _worker_running = False
    _pause_event.set()  # Unblock the worker so it can exit
    log_info("打印工作线程正在停止")


def set_state_change_callback(callback: Callable):
    """Register a callback to be invoked when queue state changes."""
    global _on_state_change
    _on_state_change = callback


def _notify_change():
    """Notify listeners that queue state changed."""
    if _on_state_change:
        try:
            _on_state_change()
        except Exception:
            pass


def _worker_loop():
    """Main worker loop — processes tasks one at a time."""
    log_info("打印工作线程开始运行")

    while _worker_running:
        # Wait if paused
        _pause_event.wait()

        # Get next task
        task = None
        with _lock:
            if _queue:
                task = _queue[0]  # Peek — don't dequeue until done/failed

        if task is None:
            # No work — sleep and retry
            time.sleep(1)
            continue

        # Only process PENDING tasks
        if task.status != TaskStatus.PENDING:
            with _lock:
                if _queue and _queue[0] is task:
                    _queue.popleft()  # Remove completed/cancelled from queue
            continue

        # ---- Check printer before printing ----
        printer_status = check_printer_status()
        if not printer_status.ready:
            reason = f"打印机不可用: {printer_status.status_text}"
            log_warning(f"打印前检查失败: {reason}")
            with _lock:
                task.status = TaskStatus.FAILED
                task.error_message = reason
            # Pause the queue
            _pause_event.clear()
            log_error(f"队列已暂停 — {reason}")
            _persist()
            _notify_change()
            continue

        # ---- Execute print ----
        with _lock:
            task.status = TaskStatus.PRINTING
            _notify_change()

        printer_name = get_config()["printer"]["name"]
        copies = task.copies

        log_info(f"开始打印: [{task.id}] {task.original_filename} "
                 f"({task.file_type}, {copies} 份)")
        _persist()

        success, error_msg = print_file(
            file_path=task.stored_path,
            file_type=task.file_type,
            printer_name=printer_name,
            copies=copies,
        )

        # ---- Handle result ----
        with _lock:
            # Remove from queue head
            if _queue and _queue[0] is task:
                _queue.popleft()

            if success:
                task.status = TaskStatus.COMPLETED
                task.error_message = ""
                log_info(f"打印完成: [{task.id}] {task.original_filename}")
            else:
                task.status = TaskStatus.FAILED
                task.error_message = error_msg
                log_error(f"打印失败: [{task.id}] {task.original_filename} — {error_msg}")
                # Pause queue on failure
                _pause_event.clear()
                log_warning("队列已暂停（打印失败）")

        # Clean up temp file after printing (keep on failure for debugging)
        if success and task.stored_path:
            from server.services.file_handler import delete_upload
            delete_upload(task.stored_path)

        _persist()
        _notify_change()

    log_info("打印工作线程已退出")


# ---------------------------------------------------------------------------
# State persistence
# ---------------------------------------------------------------------------


def _persist():
    """Save queue state to a JSON file for crash recovery."""
    if not get_config()["queue"].get("persist_state", True):
        return

    try:
        with _lock:
            data = {
                "paused": not _pause_event.is_set(),
                "tasks": [t.to_dict() for t in _queue],
                "history": [
                    t.to_dict()
                    for tid, t in _task_index.items()
                    if t not in _queue
                ],
                # Extra fields needed for full deserialization
                "task_details": {
                    tid: {
                        **t.to_dict(),
                        "stored_path": t.stored_path,
                    }
                    for tid, t in _task_index.items()
                },
            }
        with open(_STATE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        log_warning(f"保存队列状态失败: {exc}")


def restore_state():
    """Restore queue state from the JSON state file.

    Called once at startup. Tasks that were PENDING or PRINTING are reset to PENDING.
    """
    if not os.path.exists(_STATE_FILE):
        log_info("未找到队列状态文件，从空队列开始")
        return

    try:
        with open(_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        with _lock:
            task_details = data.get("task_details", {})

            # Restore history first
            for td in task_details.values():
                task = PrintTask.from_dict(td)
                task.stored_path = td.get("stored_path", "")
                _task_index[task.id] = task

            # Restore queue order
            for td in data.get("tasks", []):
                task = _task_index.get(td["id"])
                if task is None:
                    task = PrintTask.from_dict(td)
                    task.stored_path = task_details.get(td["id"], {}).get("stored_path", "")
                    _task_index[task.id] = task

                # Reset in-progress tasks back to pending
                if task.status in (TaskStatus.PRINTING,):
                    task.status = TaskStatus.PENDING
                    task.error_message = ""

                _queue.append(task)

            # Restore pause state
            was_paused = data.get("paused", False)
            if was_paused:
                _pause_event.clear()
            else:
                _pause_event.set()

        log_info(
            f"队列状态已恢复: {len(_queue)} 个待处理, "
            f"{len(_task_index)} 个历史记录"
        )
    except Exception as exc:
        log_warning(f"恢复队列状态失败: {exc}，从空队列开始")
