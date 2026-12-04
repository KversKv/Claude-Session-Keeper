# Claude Session Keeper（Claude 会话管家）

Claude Session Keeper 是一个基于 **Python 3.10+ / PySide6** 的桌面工具，用于浏览、搜索、导出、删除、恢复和清理 Claude Code（CLI 与 VS Code 插件共用）的本地会话文件。官方插件目前缺少会话删除入口，本工具填补这一空白。

支持 Windows 10/11、Linux 和 macOS。运行时只依赖 PySide6 与 Python 标准库；不直接连接 SSH/SFTP，远程数据通过映射盘、UNC、SSHFS 或 WSL 文件系统访问。

## 主要功能

- 多数据目录档案、自动探测、首次启动向导、UNC 路径粘贴与拖放打开。
- 项目树、可排序会话表格、标题/ID/cwd 搜索、可选全文搜索、时间与大小筛选。
- 流式对话预览，每页 200 条；工具调用和 thinking 折叠展示。
- 删除会话及其同名目录、todos、file-history，移入数据目录内回收站并可恢复。
- 两步批量清理向导、孤立文件清理、按项目清理 `history.jsonl`。
- Markdown / JSON 导出、`projects/` ZIP 整库备份。
- 网络盘时钟偏差补偿、活跃会话保护、增量缓存、后台深度扫描与变化提示。
- 无写权限时自动进入只读模式，浏览和导出保持可用。

## 安装与运行

```powershell
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip
pip install -e .
cc-keeper
```

也可使用：

```powershell
python -m cc_session_keeper
python main.py
```

指定数据目录：

```powershell
cc-keeper --root "Z:\.claude"
cc-keeper --root "\\fileserver\user\.claude"
$env:CLAUDE_CONFIG_DIR = "\\wsl$\Ubuntu\home\user\.claude"
cc-keeper
```

目录来源优先级为：**`--root` > `CLAUDE_CONFIG_DIR` > 上次使用的档案 > 首次启动向导**。

Linux / macOS 示例：

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -e .
cc-keeper --root "$HOME/.claude"
```

## Windows 访问远程 Linux 主目录

Claude Code 在远程服务器运行、本工具在 Windows 企业 VDI 运行时，先把服务器主目录挂载为 Windows 文件系统。只需要挂载，不要在 Windows 上安装 Claude Code。

### 方式一：SSHFS-Win

1. 安装 WinFsp：https://winfsp.dev/rel/ 。
2. 安装 SSHFS-Win：https://github.com/winfsp/sshfs-win/releases 。
3. 在资源管理器选择“映射网络驱动器”，或使用以下命令：

```powershell
net use Z: \\sshfs\user@host
```

映射后通常使用 `Z:\.claude`。不映射盘符时也可直接输入 `\\sshfs\user@host\.claude`。SSH 端口、密钥与账号由 SSHFS-Win/系统 SSH 配置管理，不要把密码写入档案或命令行。

### 方式二：Samba / SMB

```powershell
net use Z: \\fileserver\user /persistent:yes
```

典型数据目录为 `Z:\.claude` 或 `\\fileserver\user\.claude`。共享权限和服务器文件权限都必须允许写入，否则应用会进入只读模式。

### 方式三：WSL

直接输入：

```text
\\wsl$\Ubuntu\home\<用户名>\.claude
```

某些 Windows 版本使用 `\\wsl.localhost\Ubuntu\home\<用户名>\.claude`。WSL 发行版必须正在运行且允许当前 Windows 用户访问。

### 选择器看不到隐藏的 `.claude`

Samba 可能把以点开头的目录标记为隐藏。本应用的“浏览”使用可显示隐藏目录的 Qt 选择器。如果远程文件管理器仍不显示它，**直接在路径输入框或选择器地址栏粘贴完整路径**，例如 `Z:\.claude` 或 `\\server\share\.claude`，不需要先看到该文件夹。

选择用户主目录时，如果其下存在 `.claude`，应用会自动纠正；误选 `.claude\projects` 时也会自动回到 `.claude`。路径首尾的空格和匹配引号会自动去除。

## 只读模式

应用会在 `<数据目录>\.cc-keeper-trash` 中创建并删除一个小探测文件。失败时显示黄色提示条，并禁用删除、批量清理、历史清理、恢复和永久删除；扫描、预览与导出仍可使用。

获得写权限的方法取决于挂载方式：

- SMB：同时检查共享级“更改/写入”权限和 Linux 文件 ACL，重新连接映射盘。
- SSHFS：确认 SSH 用户拥有主目录写权限，不要使用只有只读权限的挂载账号。
- WSL：确认 Windows 当前用户可访问该发行版，并检查 Linux 文件属主。
- 服务器上可检查 `ls -ld ~/.claude` 和 `touch ~/.claude/.write-test`，随后删除该测试文件。

不要在团队共享目录上盲目执行递归 `chmod`/`chown`；由管理员确认权限边界。

## 网络盘注意事项

### 时钟偏差与活跃保护

文件 mtime 来自 Claude Code 所在服务器。默认最后修改时间在 5 分钟内的会话视为活跃。应用通过探测文件估算“远程时间减本机时间”的偏差，再用校正后的时间判断活跃。

只读或探测失败时，以全部会话中最新的 mtime 为参考，并额外放宽 2 分钟。活跃会话有醒目标记，删除时默认“取消”，批量清理始终排除。

### 性能与变化通知

- 浅扫描只读文件头部最多 256 KB 和尾部最多 64 KB。
- 缓存键为相对路径、mtime 和大小；不同档案使用不同的路径 SHA1 缓存文件。
- 消息总数等完整统计由可选深度扫描在后台补全。
- 本地路径使用 `QFileSystemWatcher`；映射盘、UNC、WSL 默认每 60 秒轮询项目目录 mtime，可在设置中调整或关闭。
- 检测到变化只提示刷新，不会自动覆盖正在浏览的列表。

首次扫描时间取决于网络延迟、服务器和杀毒软件。大目录建议先关闭全文搜索与深度扫描。

### Linux 权限无法经网络盘可靠保留

改写 `history.jsonl` 时应用尽可能保留模式位，但 SMB/SSHFS 不一定能保留 Linux `600` 权限。必要时在服务器执行：

```bash
chmod 600 ~/.claude/history.jsonl
```

## 安全设计

- 所有普通删除都是**同文件系统内移入回收站**：`<数据目录>/.cc-keeper-trash/<时间戳>-<session-id>/`。
- 回收站绝不放到本机磁盘，避免跨盘“复制 + 删除”造成慢速或中途不完整。
- 重命名失败时才回退为“复制 → 校验大小 → 删除源”，失败会回滚并报告。
- manifest 保存相对数据目录的原始路径，因此挂载盘符变化后仍可恢复。
- 所有目标路径在 resolve 后必须仍位于当前数据目录；拒绝 `..` 穿越，不跟随符号链接递归删除。
- 会话 jsonl 只读取或整体移动，**从不改写内容**。
- 唯一会改写的现有文件是 `history.jsonl`：先备份为 `history.jsonl.bak-<时间戳>`，再以原始换行字节、UTF-8 无 BOM、同目录临时文件和 `os.replace` 原子替换。
- 破坏性操作均显示确认框；永久删除与清空回收站不可撤销。
- 对 VS Code globalStorage 只检测和提示，绝不修改。
- 操作日志：Windows `%LOCALAPPDATA%\cc-session-keeper\actions.log`；其他系统 `~/.cache/cc-session-keeper/actions.log`。

删除会话后，在 VS Code 中执行 **Developer: Reload Window**，让官方插件重新加载会话列表。

## 导出与恢复命令

导出可将选中会话存档为本机 Markdown 或 JSON，再按需清理远端数据。“复制恢复命令”会生成：

```bash
cd '/home/user/work/project' && claude --resume <session-id>
```

Windows 格式的 cwd 会生成 PowerShell 的 `Set-Location -LiteralPath ...` 写法。该命令应在 **Claude Code 所在机器**执行；jsonl 中的 cwd 仅用于展示和生成命令，绝不用于拼接本机文件路径。

## 假数据演示

```powershell
python scripts\make_fake_data.py tests\tmp\fake-claude --count 50 --active 2 --corrupt 2 --cwd-style linux
cc-keeper --root "tests\tmp\fake-claude"
```

生成 2,000 个会话：

```powershell
python scripts\make_fake_data.py tests\tmp\fake-claude-many --count 2000
```

可指定 `--cwd-style windows`。脚本包含 summary、命令包装消息、工具调用、thinking、子代理、空会话、孤立文件、活跃会话和损坏行，不删除或覆盖已有会话文件。

## 测试

```powershell
pip install -e ".[dev]"
pytest
$env:QT_QPA_PLATFORM = "offscreen"; pytest tests/test_ui_smoke.py
```

Windows 下需要检查真实字体渲染与界面截图时，可运行：

```powershell
$env:QT_QPA_PLATFORM = "windows"; $env:CC_KEEPER_UI_SHOTS = "1"; pytest tests/test_ui_smoke.py
```

截图写入 `tests/tmp/`，默认测试不生成截图。

测试使用 pytest 临时目录，不访问或修改真实 `.claude`。覆盖路径智能纠正、跨系统 cwd、容错解析、只读探测、时钟偏差活跃保护、增量扫描、回收站回退/回滚、恢复冲突、history LF 保留、清理计划与导出。

## Windows 打包

安装 Python 3.10+ 后，在项目目录执行：

```powershell
build_windows.bat
```

或手动执行：

```powershell
pip install -e ".[dev]"
python -m PyInstaller --noconfirm --clean cc-session-keeper.spec
```

产物为 `dist\cc-session-keeper\cc-session-keeper.exe`，整个 `dist\cc-session-keeper` 目录需要一起分发。目录模式无需目标机器安装 Python。窗口、任务栏和 exe 使用同一套原创多尺寸图标；源文件位于 `assets/`，可执行 `python scripts\generate_icon.py` 重新生成。

## Linux 缺少 Qt 系统库

PySide6 是 Python 依赖，但 Linux 还需要桌面系统库。Ubuntu/Debian 可安装：

```bash
sudo apt install libxcb-cursor0 libxkbcommon-x11-0 libxkbcommon0 libegl1
```

无桌面环境的最小服务器不适合直接运行本 GUI；请在有桌面环境的机器上运行，再挂载服务器数据目录。

## 配置与缓存

- 档案、最近使用列表和设置通过 `QSettings` 保存。
- 扫描缓存：Windows `%LOCALAPPDATA%\cc-session-keeper\cache`；其他系统 `~/.cache/cc-session-keeper/cache`。
- 回收站保留默认 30 天；活跃保护、轮询、深度扫描和全文搜索可按档案覆盖全局设置。

## FAQ

**为什么项目真实路径不是从目录名反解？**  
项目目录编码会把 `/`、`.`、`_` 等替换为 `-`，不可逆。应用优先读取 jsonl 的 `cwd`，读取不到时才显示编码目录名。

**能直接通过 SSH 删除服务器会话吗？**  
本版本不支持 SSH/SFTP 直连。请先挂载文件系统，这样删除才能使用同文件系统回收站与恢复机制。

**回收站会占双份空间吗？**  
正常情况下重命名只改变目录项，不复制数据，因此不会立即产生双份数据；只有文件系统不支持重命名时才使用复制回退。

**能否直接永久删除会话？**  
普通会话删除不可绕过回收站。只有回收站页面的“永久删除/清空”会永久移除，并再次确认。

**损坏的 jsonl 会怎样？**  
损坏行会计入解析错误，不中断扫描；无法读取的文件标记为“读取失败”，批量清理不会仅凭解析失败将其删除。
