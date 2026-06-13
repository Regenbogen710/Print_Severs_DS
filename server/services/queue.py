"""打印队列管理器 — 顺序任务处理，支持暂停/恢复。

功能特性：
- 基于守护线程的内存 FIFO 队列
- 状态持久化（JSON 快照），支持崩溃恢复
- 打印机出错时自动暂停
- 仅限本机恢复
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
# 状态
# ---------------------------------------------------------------------------

# 有序队列 — 任务从左到右依次处理
_queue: Deque[PrintTask] = deque()

# 按 ID 快速查找
_task_index: Dict[str, PrintTask] = {}

# 暂停事件 — 设置后，工作线程阻塞
_pause_event = threading.Event()
# 初始清除 = 未暂停
_pause_event.set()

# 工作线程
_worker_thread: Optional[threading.Thread] = None
_worker_running = False

# UI 通知回调（由应用工厂设置）
_on_state_change: Optional[Callable] = None

# 队列变更锁
_lock = threading.Lock()

# 状态文件路径
_STATE_FILE = "queue_state.json"


# ---------------------------------------------------------------------------
# 公开 API — 队列管理
# ---------------------------------------------------------------------------


def enqueue(task: PrintTask) -> bool:
    """将任务添加到队列末尾。

    如果队列已满则返回 False。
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
    """移除并返回下一个任务。如果队列为空则返回 None。"""
    with _lock:
        if not _queue:
            return None
        task = _queue.popleft()
        # 保留在索引中以便历史查找
        _persist()
        _notify_change()
        return task


def cancel_task(task_id: str) -> bool:
    """按 ID 取消待处理任务。无法取消正在打印的任务。"""
    with _lock:
        task = _task_index.get(task_id)
        if task is None:
            return False
        if task.status != TaskStatus.PENDING:
            return False  # 只能取消待处理状态的任务
        task.status = TaskStatus.CANCELLED
        task.error_message = "用户取消"
        log_info(f"任务已取消: [{task.id}] {task.original_filename}")
        _persist()
        _notify_change()
        return True


def delete_task(task_id: str) -> bool:
    """从索引中完全移除任务。同时清理存储的文件。"""
    with _lock:
        task = _task_index.pop(task_id, None)
        if task is None:
            return False
        # 如果还在队列中则移除
        try:
            _queue.remove(task)
        except ValueError:
            pass
        # 清理临时文件
        if task.stored_path:
            from server.services.file_handler import delete_upload
            delete_upload(task.stored_path)
        log_info(f"任务已删除: [{task.id}] {task.original_filename}")
        _persist()
        _notify_change()
        return True


def clear_completed() -> int:
    """从索引中移除所有已完成和已取消的任务。返回移除的数量。"""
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
    """以字典列表形式返回所有任务（队列 + 历史记录），按上传时间排序。"""
    with _lock:
        # 构建有序列表：队列任务在前，历史记录在后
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
    """按 ID 查找任务。"""
    return _task_index.get(task_id)


def queue_size() -> int:
    """返回当前队列中的任务数量（待处理 + 打印中）。"""
    return len(_queue)


def is_paused() -> bool:
    """如果队列已暂停则返回 True。"""
    return not _pause_event.is_set()


# ---------------------------------------------------------------------------
# 公开 API — 暂停 / 恢复
# ---------------------------------------------------------------------------


def pause(reason: str = "") -> str:
    """暂停打印队列。

    如果提供了原因，会附加到当前正在打印的任务（如果有的话）。
    返回状态消息。
    """
    _pause_event.clear()
    msg = "打印队列已暂停"
    if reason:
        msg += f": {reason}"
    log_warning(msg)

    # 如果有正在打印的任务，将其标记为失败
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
    """恢复打印队列。

    返回状态消息。工作线程会在恢复前检查打印机状态。
    """
    if _pause_event.is_set():
        return "队列未暂停，无需恢复"

    # 恢复前检查打印机状态
    status = check_printer_status()
    if not status.ready:
        return f"无法恢复: 打印机状态异常 — {status.status_text}"

    _pause_event.set()
    log_info("打印队列已恢复")
    _persist()
    _notify_change()
    return "打印队列已恢复"


# ---------------------------------------------------------------------------
# 工作线程
# ---------------------------------------------------------------------------


def start_worker():
    """启动后台工作线程，处理打印作业。"""
    global _worker_thread, _worker_running

    if _worker_running:
        return

    _worker_running = True
    _worker_thread = threading.Thread(target=_worker_loop, daemon=True, name="print-worker")
    _worker_thread.start()
    log_info("打印工作线程已启动")


def stop_worker():
    """通知工作线程停止。"""
    global _worker_running
    _worker_running = False
    _pause_event.set()  # 解除阻塞，让工作线程可以退出
    log_info("打印工作线程正在停止")


def set_state_change_callback(callback: Callable):
    """注册回调函数，当队列状态变化时调用。"""
    global _on_state_change
    _on_state_change = callback


def _notify_change():
    """通知监听器队列状态已更改。"""
    if _on_state_change:
        try:
            _on_state_change()
        except Exception:
            pass


def _worker_loop():
    """主工作循环 — 逐个处理任务。"""
    log_info("打印工作线程开始运行")

    while _worker_running:
        # 如果已暂停则等待
        _pause_event.wait()

        # 获取下一个任务
        task = None
        with _lock:
            if _queue:
                task = _queue[0]  # 查看队首 — 等任务完成或失败后再出队

        if task is None:
            # 没有任务 — 休眠后重试
            time.sleep(1)
            continue

        # 只处理待处理状态的任务
        if task.status != TaskStatus.PENDING:
            with _lock:
                if _queue and _queue[0] is task:
                    _queue.popleft()  # 将已完成/已取消的任务移出队列
            continue

        # ---- 打印前检查打印机状态 ----
        printer_status = check_printer_status()
        if not printer_status.ready:
            reason = f"打印机不可用: {printer_status.status_text}"
            log_warning(f"打印前检查失败: {reason}")
            with _lock:
                task.status = TaskStatus.FAILED
                task.error_message = reason
            # 暂停队列
            _pause_event.clear()
            log_error(f"队列已暂停 — {reason}")
            _persist()
            _notify_change()
            continue

        # ---- 执行打印 ----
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

        # ---- 处理结果 ----
        with _lock:
            # 从队列头部移除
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
                # 失败时暂停队列
                _pause_event.clear()
                log_warning("队列已暂停（打印失败）")

        # 打印后清理临时文件（失败时保留以便调试）
        if success and task.stored_path:
            from server.services.file_handler import delete_upload
            delete_upload(task.stored_path)

        _persist()
        _notify_change()

    log_info("打印工作线程已退出")


# ---------------------------------------------------------------------------
# 状态持久化
# ---------------------------------------------------------------------------


def _persist():
    """将队列状态保存到 JSON 文件，用于崩溃恢复。"""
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
                # 完整反序列化所需的额外字段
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
    """从 JSON 状态文件恢复队列状态。

    启动时调用一次。原本为待处理或打印中的任务会重置为待处理状态。
    """
    if not os.path.exists(_STATE_FILE):
        log_info("未找到队列状态文件，从空队列开始")
        return

    try:
        with open(_STATE_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        with _lock:
            task_details = data.get("task_details", {})

            # 先恢复历史记录
            for td in task_details.values():
                task = PrintTask.from_dict(td)
                task.stored_path = td.get("stored_path", "")
                _task_index[task.id] = task

            # 恢复队列顺序
            for td in data.get("tasks", []):
                task = _task_index.get(td["id"])
                if task is None:
                    task = PrintTask.from_dict(td)
                    task.stored_path = task_details.get(td["id"], {}).get("stored_path", "")
                    _task_index[task.id] = task

                # 将进行中的任务重置为待处理状态
                if task.status in (TaskStatus.PRINTING,):
                    task.status = TaskStatus.PENDING
                    task.error_message = ""

                _queue.append(task)

            # 恢复暂停状态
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
