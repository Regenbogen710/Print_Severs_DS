/**
 * 打印服务器 — 前端 JavaScript
 *
 * 处理：
 * - 通过 AJAX 上传文件（FormData + XMLHttpRequest 显示进度）
 * - 队列状态轮询和表格刷新
 * - 管理控制（暂停、恢复、删除、取消）
 * - 状态指示器更新
 */

// =========================================================================
// 状态辅助函数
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
// 上传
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

    // 快速客户端检查
    const maxSize = 50 * 1024 * 1024; // 50 MB
    if (file.size > maxSize) {
        showAlert(`文件过大: ${(file.size / 1024 / 1024).toFixed(1)} MB，最大 50 MB`, 'danger');
        return;
    }

    // 构建 FormData
    const formData = new FormData();
    formData.append('file', file);
    // 份数由服务端处理……其实也添加到请求中
    formData.append('copies', copies);

    // 禁用按钮并显示进度
    uploadBtn.disabled = true;
    uploadBtn.innerHTML = '<span class="spinner-border spinner-border-sm"></span> 上传中...';
    alertDiv.style.display = 'none';
    if (progressDiv) progressDiv.style.display = 'block';
    if (progressBar) {
        progressBar.style.width = '0%';
        progressBar.textContent = '0%';
    }

    const xhr = new XMLHttpRequest();

    // 进度
    xhr.upload.addEventListener('progress', function(e) {
        if (e.lengthComputable && progressBar) {
            const pct = Math.round((e.loaded / e.total) * 100);
            progressBar.style.width = pct + '%';
            progressBar.textContent = pct + '%';
        }
    });

    // 完成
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

    // 错误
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
// 队列刷新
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
    // 更新队列大小显示
    const paused = data.paused;
    const qsize = data.queue_size;

    // 查找状态卡片并更新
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
                // 同时更新状态指示点
                const indicator = body.querySelector('.status-indicator');
                if (indicator) {
                    indicator.className = 'status-indicator me-2 ' + (paused ? 'paused' : 'running');
                }
            }
        });
    });
}


// =========================================================================
// 管理控制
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
                // 刷新页面数据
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
    // 刷新管理页面的队列表格
    fetch('/api/admin/state')
        .then(function(resp) { return resp.json(); })
        .then(function(data) {
            updateAdminTasksTable(data.tasks);
            // 更新暂停/恢复按钮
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
    // 也通过重新加载定期刷新整个页面
    // 仅每30秒刷新一次，避免打扰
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
// 工具函数
// =========================================================================

function showAlert(msg, type) {
    const alertDiv = document.getElementById('upload-alert');
    if (!alertDiv) return;
    alertDiv.style.display = 'block';
    alertDiv.className = 'alert alert-' + type + ' alert-dismissible fade show mt-2';
    alertDiv.innerHTML = msg +
        '<button type="button" class="btn-close" data-bs-dismiss="alert"></button>';
    // 5 秒后自动隐藏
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
