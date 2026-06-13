# Print Server — 本地打印服务端

基于 Flask 的局域网打印服务系统，专为 **Lenovo LJ2205** 单色激光打印机设计，支持 Windows 环境运行。

## 功能特性

- **Web 管理界面** — 通过浏览器上传文件、查看打印队列、管理打印任务
- **多格式支持** — PDF、图片（PNG/JPG/BMP/GIF/TIFF/WEBP）、Word（.docx/.doc）、文本文件、RTF、HTML
- **打印队列管理** — FIFO 顺序打印，暂停/恢复/取消/删除任务
- **打印机状态监控** — 每次打印前自动检查打印机状态（在线、缺纸、卡纸、错误等）
- **故障自动暂停** — 打印失败后自动暂停队列，防止级联失败
- **本地恢复机制** — 管理操作（暂停/恢复/删除）仅允许本机执行，公网无法操作
- **安全防护** — 登录认证、IP 白名单、路径穿越防护、文件名净化、操作日志
- **公网访问预留** — 默认关闭，启用后可配置 IP 白名单

## 系统架构

```
浏览器 (LAN) ──→ Flask Web Server ──→ Print Queue Manager ──→ Windows GDI ──→ Lenovo LJ2205
                    │                       │
                    ├─ 文件验证/净化         ├─ win32print 状态检查
                    ├─ 用户认证              ├─ 后台工作线程
                    ├─ IP 白名单             └─ JSON 状态持久化
                    └─ 操作日志
```

**技术栈：** Python 3.10+ / Flask / pywin32 / PyMuPDF / Pillow / python-docx / Bootstrap 5

## 快速开始

### 1. 环境要求

- Windows 10 / 11
- Python 3.10 或以上
- Lenovo LJ2205 打印机驱动已安装
- 打印机通过 USB 连接并正常工作

### 2. 安装

```bash
# 克隆仓库
git clone https://github.com/Regenbogen710/Print_Severs_DS.git
cd Print_Severs_DS

# 安装依赖
pip install -r requirements.txt
```

或双击 `start.bat`，自动创建虚拟环境并安装依赖。

### 3. 配置

编辑 `config.yaml`，修改以下关键配置：

```yaml
printer:
  name: "Lenovo LJ2205"    # 必须与 Windows 中打印机名称完全一致

auth:
  admin_user: "admin"
  admin_password: "print123"  # ⚠️ 请务必修改默认密码！

server:
  port: 8080               # 如需更换端口
```

**查看打印机名称：** Windows 设置 → 蓝牙和设备 → 打印机和扫描仪 → 找到 Lenovo LJ2205 → 复制完整名称。

### 4. 启动

```bash
python app.py
```

启动后访问：**http://localhost:8080**

默认账号：`admin` / `print123`

### 5. 命令行参数

```bash
python app.py --host 127.0.0.1    # 仅本机访问
python app.py --port 9090         # 自定义端口
python app.py --config prod.yaml  # 指定配置文件
python app.py --debug             # 调试模式（开发用）
```

## 使用说明

### 上传打印

1. 浏览器打开 `http://<服务器IP>:8080`
2. 输入用户名和密码登录
3. 点击"选择文件"，选择要打印的文件
4. 可选设置打印份数
5. 点击"上传"，文件自动加入打印队列

### 队列管理

主页会实时显示打印队列状态：
- 🟢 **等待中** — 排队等待打印
- 🔵 **打印中** — 正在发送到打印机
- ✅ **已完成** — 打印成功
- 🔴 **失败** — 打印出错（查看错误信息）
- ⚠️ **已取消** — 被管理员取消

### 管理面板

访问 `/admin`（需要登录），可以进行：
- **暂停打印** — 暂停队列，不处理后续任务
- **恢复打印** — 检查打印机状态后恢复
- **取消任务** — 取消等待中的任务
- **删除任务** — 删除任意任务记录
- **清除已完成** — 批量清除历史记录
- **查看日志** — 最近的操作日志

> ⚠️ 暂停/恢复/删除等管理操作**仅允许从服务器本机**执行（localhost），局域网其他设备无法操作。

## 故障处理

### 打印机离线 / 缺纸 / 卡纸

1. 队列会自动暂停，当前任务标记为失败
2. 检查并解决打印机硬件问题
3. 在服务器本机打开 `http://localhost:8080/admin`
4. 确认打印机状态变为"就绪"后，点击"恢复打印"

### 打印失败

1. 查看失败任务的错误信息
2. 检查 `logs/` 目录下的日志文件
3. 常见原因：
   - 打印机未连接或离线
   - 文件损坏无法解析
   - 打印机缺纸/卡纸
   - 驱动程序问题

### 队列状态恢复

服务器重启后会自动从 `queue_state.json` 恢复队列状态（如果启用持久化）。

## 公网访问配置

> ⚠️ 公网访问默认关闭。启用前请确保了解安全风险。

编辑 `config.yaml`：

```yaml
public_access:
  enabled: true
  whitelist_ips:
    - "203.0.113.1"       # 单个 IP
    - "198.51.100.0/24"   # CIDR 网段
    - "2001:db8::1"       # IPv6 地址
```

- 局域网 IP（192.168.x.x / 10.x.x.x / 172.16-31.x.x）始终允许
- 非局域网且不在白名单中的 IP → 403 Forbidden
- 管理操作始终限制为 localhost

## 目录结构

```
Print_Severs_DS/
├── app.py                     # 入口点
├── config.yaml                # 配置文件
├── requirements.txt           # Python 依赖
├── start.bat                  # Windows 启动脚本
├── .gitignore
├── README.md
│
├── server/
│   ├── app.py                 # Flask 应用工厂
│   ├── config.py              # 配置加载器
│   ├── auth.py                # 用户认证
│   ├── middleware.py           # 安全中间件
│   ├── routes/
│   │   ├── web.py             # 页面路由
│   │   ├── api.py             # API 路由（上传、队列）
│   │   └── admin.py           # 管理路由（暂停、恢复）
│   ├── services/
│   │   ├── printer.py         # 打印机状态 + GDI 打印
│   │   ├── queue.py           # 队列管理器
│   │   ├── file_handler.py    # 文件验证与处理
│   │   └── logger.py          # 日志服务
│   └── models/
│       └── print_task.py      # 打印任务数据模型
│
├── templates/                 # Jinja2 HTML 模板
│   ├── base.html
│   ├── login.html
│   ├── index.html
│   └── admin.html
│
├── static/                    # 静态资源
│   ├── css/style.css
│   └── js/main.js
│
├── uploads/                   # 上传文件暂存（自动创建）
└── logs/                      # 日志文件（自动创建）
```

## 支持的打印格式

| 类别 | 扩展名 | 最大大小 | 处理方式 |
|------|--------|---------|---------|
| PDF | .pdf | 50 MB | PyMuPDF 渲染 → GDI 逐页打印 |
| 图片 | .png .jpg .jpeg .bmp .gif .tiff .webp | 50 MB | Pillow → GDI 直接打印 |
| Word | .docx .doc | 50 MB | python-docx 提取文本 → GDI 打印 |
| 文本 | .txt .csv .log .md | 10 MB | 直接文本 GDI 输出 |
| 其他 | .rtf .html .htm | 10 MB | 文本提取打印 |

> **.docx 高保真打印：** 如果安装了 Microsoft Word，可在 config.yaml 中设置 `office.use_com_print: true`，使用 COM 自动化实现原样打印。

## 打印机连接说明

**Lenovo LJ2205** 是 GDI（主机型）单色激光打印机，通过 USB 连接。

工作原理：
1. 服务器调用 `win32print.OpenPrinter("Lenovo LJ2205")` 获取打印机句柄
2. `win32print.GetPrinter(handle, 2)` 读取打印机状态位掩码
3. `win32ui.CreateDC() + CreatePrinterDC()` 创建 GDI 设备上下文
4. 内容绘制到 DC → Windows GDI 渲染引擎处理 → 通过 USB 发送到打印机

## 扩展开发

### 支持更多打印机型号

修改 `config.yaml` 中的 `printer.name` 为 Windows 中显示的打印机名称即可。系统通过 Windows 打印池抽象，兼容所有已安装的打印机。

### 添加新文件格式

1. 在 `server/services/printer.py` 中添加 `_print_xxx()` 处理函数
2. 在 `server/services/file_handler.py` 中注册扩展名和 MIME 类型
3. 在 `config.yaml` 的 `allowed_extensions` 中添加扩展名

### 多用户支持

当前为单用户模式。扩展方向：
- 修改 `auth.py`，接入数据库用户表
- 为每个用户关联打印配额
- 添加用户角色（管理员 / 普通用户）

## License

MIT License
