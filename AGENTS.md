# Claude Session Keeper - AI Agents 协作指引

## 1. 工作流程

1. 先读 §2 硬红线、§7 踩坑；README 了解挂载与运行方式。
2. 只读相关文件；跨 3 个以上文件改动先列简要计划。
3. 改完至少运行 `pytest` 与 `python main.py --version`；UI 改动运行 `tests/test_ui_smoke.py`（离屏）。
4. 不主动 `git commit`。

收尾同步：依赖改 `requirements.txt` / `pyproject.toml`；运行与配置改 README 和 §5；新模块改 §4；新坑写 §7；重要取舍写 §8。

## 2. 硬红线

1. 禁 `print()`，用 `logging.getLogger(__name__)`；异常日志带 `exc_info=True`，禁裸 `except`。
2. `core/` 禁依赖 Qt；UI 禁阻塞 IO，统一后台 Worker + 信号回调。
3. 地址、凭据、路径禁硬编码；本应用不保存凭据。
4. 外部 IO 要有超时或后台隔离与取消；文件读取失败重试 2 次，禁止无界等待 UI。
5. 对话框必传 `parent`；破坏性确认默认“取消”，按钮显式二元化。
6. 中文一律简体；不增删无关注释。
7. 版本号只在 `src/cc_session_keeper/version.py` 定义。
8. 调试与数据产物放 `tests/tmp/` 等 `.gitignore` 已覆盖目录。
9. 禁止对真实 `.claude` 做删除、移动或 history 改写；测试只用临时目录。
10. `cwd` 仅作展示/恢复命令，禁止拼接本地路径；回收站必须位于当前数据目录内。

## 3. 项目概述

PySide6 跨平台桌面应用，用文件系统路径（含映射盘、UNC、WSL）安全浏览、导出、清理和恢复 Claude Code 会话。

## 4. 结构地图

```
├── main.py                     # 未安装包时的兼容入口
├── pyproject.toml              # cc-keeper 入口与依赖
├── src/cc_session_keeper/
│   ├── app.py                  # QApplication、参数、主题、日志
│   ├── version.py              # 版本号唯一来源
│   ├── core/                   # 纯 Python：路径/解析/扫描/回收站/清理/导出
│   └── ui/                     # PySide6：主窗口、向导、表格、预览、后台任务
│       ├── theme.py            # 双主题语义令牌、QPalette、QSS 与按钮角色
│       └── icons.py            # 内嵌 SVG 线性图标
├── tests/                      # pytest；fixtures/临时数据；离屏 UI 冒烟
├── assets/                     # 原创 SVG/PNG/ICO 应用图标
├── scripts/                    # 假数据生成、图标再生成
├── build_windows.bat
└── cc-session-keeper.spec
```

依赖方向：`app/main_window → ui → core`；`core` 不反向依赖 UI。

## 5. 运行 / 测试 / 打包

```powershell
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
cc-keeper --root "tests\tmp\fake-claude"
python -m cc_session_keeper --version
python main.py --version
pytest
$env:QT_QPA_PLATFORM = "offscreen"; pytest tests/test_ui_smoke.py
$env:QT_QPA_PLATFORM = "windows"; $env:CC_KEEPER_UI_SHOTS = "1"; pytest tests/test_ui_smoke.py
build_windows.bat
```

## 6. 编辑铁律

1. 追加文件前用 `Grep` / `Read` 确认真实 EOF；`old_string` 必须唯一。
2. 编辑后复核相邻结构；PowerShell 不用 heredoc，多行内容写临时文件。
3. 会话 jsonl 只读或整体移动；只有 `history.py` 可改写 history，且必须备份、保留换行、原子替换。

## 7. 踩坑备忘

- 长路径安全校验误判越界 → `\\?\` 子路径不能直接与普通根路径比较 → resolve 后先去除长路径前缀再比较，底层 IO 再加前缀。
- 网络盘会话列表卡顿 → 全量统计阻塞 → 默认头尾浅读，深度统计后台补全。
- 远程时间导致活跃误判 → 本机时间不可直接用 → 加时钟偏差；只读时用最新 mtime 并放宽 2 分钟。
- `QDialogButtonBox` 主/危险按钮背景可能被容器样式忽略 → 统一由 `theme.style_dialog_button` 设置局部语义 QSS，不在各对话框硬编码。
- QSS 给 `QCheckBox` 覆盖背景可能导致指示符消失 → 仅控制间距与尺寸；离屏平台可能没有字体，功能测试用 offscreen，字体与视觉截图用原生平台。

## 8. 关键决策

- 2026-12-04 | 回收站放数据目录内部 | 保证同文件系统重命名与完整恢复，避免跨盘复制。
- 2026-12-04 | QSettings 通过适配对象注入 ProfileStore | 满足持久化要求且核心不依赖 Qt。
- 2026-12-04 | 清理计划与执行分离 | 冻结预览路径清单，确保执行与确认一致。
- 2026-12-04 | 不反解项目目录编码 | 编码不可逆，优先使用 jsonl 的 cwd。
