/**
 * Print Server — Frontend JavaScript
 *
 * Handles:
 * - File upload via AJAX (FormData + XMLHttpRequest for progress)
 * - Queue status polling and table refresh
 * - Admin controls (pause, resume, delete, cancel)
 * - Status indicator updates
 */

// =========================================================================
// Status helpers
// =========================================================================

const STATUS_LABELS = {
    pending:   '等待中',
    printing:  '打印中',
    completed: '已完成',
    failed:    '失败',
    cancelled: '已取消',
};

const STATUS_BADGES = {
    pending:   'bg-secondary',
    printing:  'bg-info',
    completed: 'bg-success',
    failed:    'bg-danger',
    cancelled: 'bg-warning text-dark',
};

function statusLabel(status) {
    return STATUS_LABELS[status] || status;
}

function statusBadge(status) {
    return STATUS_BADGES[status] || 'bg-secondary';
}


// =========================================================================
// Upload
// =========================================================================

const uploadForm = document.getElementById('upload-form');
if (uploadForm) {
    uploadForm.addEventListener('submit', function(e) {
        e.preventDefault();
        uploadFile();
    });
}

function uploadFile() {
    const fileInput = document.getElementById('file-input');
    const copiesInput = document.getElementById('copies');
    const uploadBtn = document.getElementById('upload-btn');
    const alertDiv = document.getElementById('upload-alert');
    const progressDiv = document.getElementById('upload-progress');
    const progressBar = progressDiv ? progressDiv.querySelector('.progress-bar') : null;

    if (!fileInput.files.length) {
        showAlert('请选择文件', 'warning');
        return;
    }

    const file = fileInput.files[0];
    const copies = parseInt(copiesInput.value) || 1;

    // Quick client-side check
    const maxSize = 50 * 1024 * 1024; // 50 MB
    if (file.size > maxSize) {
        showAlert(`文件过大: ${(file.size / 1024 / 1024).toFixed(1)} MB，最大 50 MB`, 'danger');
        return;
    }

    // Build FormData
    const formData = new FormData();
    formData.append('file', file);
    // copies handled server-side... actually add it too
    formData.append('copies', copies);

    // Disable button & show progress
    uploadBtn.disabled = true;
    uploadBtn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> 上传中...';
    alertDiv.style.display = 'none';
    if (progressDiv) progressDiv.style.display = 'block';
    if (progressBar) {
        progressBar.style.width = '0%';
        progressBar.textContent = '0%';
    }

    const xhr = new XMLHttpRequest();

    // Progress
    xhr.upload.addEventListener('progress', function(e) {
        if (e.lengthComputable && progressBar) {
            const pct = Math.round((e.loaded / e.total) * 100);
            progressBar.style.width = pct + '%';
            progressBar.textContent = pct + '%';
        }
    });

    // Complete
    xhr.addEventListener('load', function() {
        uploadBtn.disabled = false;
        uploadBtn.innerHTML = '<i class="bi bi-upload"></i> 上传';
        if (progressDiv) progressDiv.style.display = 'none';

        if (xhr.status === 200) {
            try {
                const resp = JSON.parse(xhr.responseText);
                if (resp.success) {
                    showAlert(resp.message, 'success');
                    fileInput.value = '';
                    refreshQueue();
                } else {
                    showAlert(resp.error || '上传失败', 'danger');
                }
            } catch (e) {
                showAlert('服务器响应异常', 'danger');
            }
        } else if (xhr.status === 401) {
            window.location.href = '/login';
        } else if (xhr.status === 413) {
            showAlert('文件过大，超出服务器限制', 'danger');
        } else if (xhr.status === 429) {
            showAlert('打印队列已满，请稍后再试', 'warning');
        } else {
            try {
                const resp = JSON.parse(xhr.responseText);
                showAlert(resp.error || `上传失败 (${xhr.status})`, 'danger');
            } catch (e) {
                showAlert(`上传失败 (${xhr.status})`, 'danger');
            }
        }
    });

    // Error
    xhr.addEventListener('error', function() {
        uploadBtn.disabled = false;
        uploadBtn.innerHTML = '<i class="bi bi-upload"></i> 上传';
        if (progressDiv) progressDiv.style.display = 'none';
        showAlert('网络错误，请检查连接', 'danger');
    });

    xhr.open('POST', '/api/upload');
    xhr.send(formData);
}


// =========================================================================
// Queue refresh
// =========================================================================

function refreshQueue() {
    fetch('/api/queue')
        .then(function(resp) {
            if (resp.status === 401) {
                window.location.href = '/login';
                return null;
            }
            return resp.json();
        })
        .then(function(data) {
            if (!data) return;
            updateQueueTable(data.tasks);
            updateStatusBar(data);
        })
        .catch(function(err) {
            console.error('Queue refresh error:', err);
        });
}

function updateQueueTable(tasks) {
    const tbody = document.getElementById('queue-tbody');
    if (!tbody) return;

    if (!tasks || tasks.length === 0) {
        tbody.innerHTML = `
            <tr>
                <td colspan="7" class="text-center text-muted py-4">
                    <i class="bi bi-inbox" style="font-size:2rem;"></i>
                    <p class="mt-2">队列为空，请上传文件</p>
                </td>
            </tr>`;
        return;
    }

    let html = '';
    tasks.forEach(function(task, idx) {
        html += `
            <tr class="task-row status-${task.status}">
                <td>${idx + 1}</td>
                <td title="${escapeHtml(task.original_filename)}">${truncate(task.original_filename, 50)}</td>
                <td><span class="badge bg-secondary">${escapeHtml(task.file_type)}</span></td>
                <td>${task.file_size_mb} MB</td>
                <td>${(task.upload_time || '').substring(0, 19)}</td>
                <td><span class="badge ${statusBadge(task.status)}">${statusLabel(task.status)}</span></td>
                <td class="text-danger small">${truncate(escapeHtml(task.error_message || ''), 60)}</td>
            </tr>`;
    });
    tbody.innerHTML = html;
}

function updateStatusBar(data) {
    // Update queue size display
    const paused = data.paused;
    const qsize = data.queue_size;

    // Find status cards and update
    const cards = document.querySelectorAll('.card .card-body');
    cards.forEach(function(body) {
        const smalls = body.querySelectorAll('small');
        smalls.forEach(function(small) {
            if (small.textContent.includes('运行中') || small.textContent.includes('已暂停')) {
                if (paused) {
                    small.innerHTML = '<span class="text-warning">已暂停</span> · ' + qsize + ' 个待处理';
                } else {
                    small.innerHTML = '<span class="text-info">运行中</span> · ' + qsize + ' 个待处理';
                }
                // Update the indicator dot too
                const indicator = body.querySelector('.status-indicator');
                if (indicator) {
                    indicator.className = 'status-indicator me-2 ' + (paused ? 'paused' : 'running');
                }
            }
        });
    });
}


// =========================================================================
// Admin controls
// =========================================================================

function pauseQueue() {
    adminAction('/api/admin/pause', 'POST', { reason: '管理员手动暂停' });
}

function resumeQueue() {
    adminAction('/api/admin/resume', 'POST');
}

function cancelTask(taskId) {
    if (!confirm('确定要取消这个打印任务吗？')) return;
    adminAction('/api/admin/task/' + taskId + '/cancel', 'POST');
}

function deleteTask(taskId) {
    if (!confirm('确定要删除这个任务吗？此操作不可恢复。')) return;
    adminAction('/api/admin/task/' + taskId, 'DELETE');
}

function clearCompleted() {
    if (!confirm('确定要清除所有已完成和已取消的任务吗？')) return;
    adminAction('/api/admin/clear-completed', 'POST');
}

function adminAction(url, method, body) {
    const alertDiv = document.getElementById('admin-alert');

    fetch(url, {
        method: method,
        headers: body ? { 'Content-Type': 'application/json' } : {},
        body: body ? JSON.stringify(body) : undefined,
    })
        .then(function(resp) {
            return resp.json().then(function(data) {
                return { status: resp.status, data: data };
            });
        })
        .then(function(result) {
            if (result.status === 403) {
                showAdminAlert(result.data.error || '管理操作仅限本机执行', 'danger');
            } else if (result.data.success) {
                showAdminAlert(result.data.message || '操作成功', 'success');
                // Refresh page data
                setTimeout(refreshAdminPage, 500);
            } else {
                showAdminAlert(result.data.error || '操作失败', 'danger');
            }
        })
        .catch(function(err) {
            showAdminAlert('网络错误: ' + err.message, 'danger');
        });
}

function showAdminAlert(msg, type) {
    const alertDiv = document.getElementById('admin-alert');
    if (!alertDiv) return;
    alertDiv.style.display = 'block';
    alertDiv.className = 'alert alert-' + type + ' alert-dismissible fade show mt-2';
    alertDiv.innerHTML = msg +
        '<button type="button" class="btn-close" data-bs-dismiss="alert"></button>';
}

function refreshAdmin() {
    // Refresh queue table on admin page
    fetch('/api/admin/state')
        .then(function(resp) { return resp.json(); })
        .then(function(data) {
            updateAdminTasksTable(data.tasks);
            // Update pause/resume buttons
            const btnPause = document.getElementById('btn-pause');
            const btnResume = document.getElementById('btn-resume');
            if (data.paused) {
                if (btnPause) btnPause.style.display = 'none';
                if (btnResume) btnResume.style.display = '';
            } else {
                if (btnPause) btnPause.style.display = '';
                if (btnResume) btnResume.style.display = 'none';
            }
        })
        .catch(function(err) {
            console.error('Admin refresh error:', err);
        });
}

function refreshAdminPage() {
    refreshAdmin();
    // Also refresh the full page periodically by reloading
    // Only every 30 seconds to not be disruptive
}

function updateAdminTasksTable(tasks) {
    const tbody = document.getElementById('admin-tbody');
    if (!tbody) return;

    if (!tasks || tasks.length === 0) {
        tbody.innerHTML = '<tr><td colspan="8" class="text-center text-muted py-4">队列为空</td></tr>';
        return;
    }

    let html = '';
    tasks.forEach(function(task) {
        let actions = '';
        if (task.status === 'pending') {
            actions += `<button class="btn btn-sm btn-outline-warning me-1" onclick="cancelTask('${task.id}')">取消</button>`;
        }
        actions += `<button class="btn btn-sm btn-outline-danger" onclick="deleteTask('${task.id}')">删除</button>`;

        html += `
            <tr class="task-row status-${task.status}">
                <td><code>${task.id}</code></td>
                <td title="${escapeHtml(task.original_filename)}">${truncate(task.original_filename, 40)}</td>
                <td><span class="badge bg-secondary">${escapeHtml(task.file_type)}</span></td>
                <td>${task.file_size_mb} MB</td>
                <td>${(task.upload_time || '').substring(0, 19)}</td>
                <td><span class="badge ${statusBadge(task.status)}">${statusLabel(task.status)}</span></td>
                <td class="text-danger small">${truncate(escapeHtml(task.error_message || ''), 50)}</td>
                <td>${actions}</td>
            </tr>`;
    });
    tbody.innerHTML = html;
}


// =========================================================================
// Utility
// =========================================================================

function showAlert(msg, type) {
    const alertDiv = document.getElementById('upload-alert');
    if (!alertDiv) return;
    alertDiv.style.display = 'block';
    alertDiv.className = 'alert alert-' + type + ' alert-dismissible fade show mt-2';
    alertDiv.innerHTML = msg +
        '<button type="button" class="btn-close" data-bs-dismiss="alert"></button>';
    // Auto-hide after 5 seconds
    setTimeout(function() {
        alertDiv.style.display = 'none';
    }, 5000);
}

function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

function truncate(str, maxLen) {
    if (!str) return '';
    if (str.length <= maxLen) return str;
    return str.substring(0, maxLen) + '...';
}
