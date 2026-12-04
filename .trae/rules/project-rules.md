# Claude Session Keeper — TRAE 规则
## 前置
通读 AGENTS.md；运行与挂载方式见 README.md。
## 栈
Python 3.10+；运行时仅 PySide6 + 标准库；`src/cc_session_keeper/core/` 与 `ui/` 分层；PyInstaller 仅构建依赖。
## 硬红线
- 禁 `print()`；日志用 `logging.getLogger(__name__)`，异常带 `exc_info=True`，禁裸 `except`。
- core 禁依赖 Qt；UI 禁阻塞 IO，走后台 Worker + 回调。
- 地址/凭据禁硬编码；不保存凭据；外部 IO 后台隔离、可取消，读取失败重试 2 次。
- 对话框必传 `parent`；破坏性确认默认取消。
- 版本号仅在 `src/cc_session_keeper/version.py`；不主动 `git commit`。
- 禁止对真实 `.claude` 删除、移动或改写 history；测试只用临时目录。
- cwd 只作展示，禁拼本地路径；回收站放当前数据目录内；目标 resolve 后必须仍在其中。
## 同步
依赖改 requirements/pyproject；运行配置改 README 与 AGENTS §5；新坑写 AGENTS §7。
