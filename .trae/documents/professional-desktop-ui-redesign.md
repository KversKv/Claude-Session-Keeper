# Claude Session Keeper 专业桌面 UI 重设计

## Context

当前应用功能完整，但界面主要依赖 Qt 默认外观：所有操作集中在一条工具栏，主次不分、信息密度失衡；主工作区缺少面板层级，预览使用硬编码浅色，深色主题不完整。本次依据 `ui-ux-pro-max` 的设计系统，重做整套桌面 UI，同时保留现有扫描、筛选、预览、导出、清理、恢复及设置行为，不改业务算法和数据契约。

## 设计方向

- 定位：专业、克制、高密度的开发者会话管理工作台。
- 风格：Flat Design；无渐变、无重阴影，依靠留白、细分隔线、排版和状态色建立层级。
- 浅色令牌：背景 `#F8FAFC`、卡片 `#FFFFFF`、正文 `#0F172A`、次要文字 `#475569`、边框 `#E4ECFC`、主色 `#2563EB`、提示色 `#D97706`、危险色 `#DC2626`。
- 深色使用独立语义色表，保证正文对比度与边框/焦点可见性，不做简单反色。
- 字体优先使用本机 Inter，回退 Segoe UI / Microsoft YaHei UI；不下载字体、不增加运行时依赖。
- 动效仅保留即时 hover/pressed/focus 状态反馈，不引入动画框架。

## 实施步骤

### 1. 建立统一主题与图标

- 新建 `src/cc_session_keeper/ui/theme.py`：集中维护浅色/深色语义色、字体、间距、圆角、`QPalette` 和 QSS，提供主题应用与颜色查询接口。
- QSS 统一按钮、输入框、下拉框、树、表格、菜单、滚动条、进度条、工具提示和对话框的 normal/hover/pressed/disabled/focus 状态；用稳定的 `objectName` 与动态属性限定特殊样式，避免污染业务控件。
- 新建 `src/cc_session_keeper/ui/icons.py`：内嵌统一线性 SVG 图标并生成 `QIcon`，覆盖扫描、目录、档案、导出、删除、清理、历史、回收站、备份、设置、复制和打开等操作；不引入第三方库或新增资源打包负担。
- 修改 `src/cc_session_keeper/app.py`：保留 `_apply_theme` 兼容入口，委托新主题模块；保持 `system/light/dark` 设置及重启生效逻辑。

### 2. 重构主窗口视觉层级

修改 `src/cc_session_keeper/ui/main_window.py`，保留现有 `QAction`、信号槽、公开控件和处理函数：

- 顶部应用栏：品牌图标、应用名称与简短说明；右侧为现有档案下拉框、管理档案和选择目录。
- 主命令栏：扫描、导出、删除、批量清理作为主要任务；历史、回收站、备份、设置作为次级任务；删除明确使用危险样式。
- 筛选栏：保留搜索、全文、时间、大小、隐藏空会话，扩大搜索输入并增加清晰的区域标签/占位提示。
- 只读提示改为统一 `noticeBar`，移除局部硬编码颜色。
- 三栏工作区继续复用 `ProjectTree`、`SessionTableView`、详情与 `PreviewView`，分别添加紧凑面板标题；右侧详情和五个操作按钮改为适合窄栏的分组布局，预览占据主要空间。
- 状态栏保留刷新、进度和汇总，只统一排版、间距和长文本省略。

### 3. 统一工作区组件

- `project_tree.py`：统一行高、选中态、项目计数可读性和面板命名，不改变项目过滤信号。
- `session_table.py`：统一表头、行高、交替行、选择态、数字对齐与状态文本；移除结构性 emoji，保留模型、代理、多选、排序、右键和 Delete 快捷键。
- `preview_view.py`：优化空状态、查找栏、加载更多和消息层级；用户/助手/工具/思考颜色全部从主题令牌或调色板获取，去掉工具 emoji，保留 Worker 分页和查找逻辑。

### 4. 统一对话框与向导

对 `root_picker.py`、`setup_wizard.py`、`profile_dialog.py`、`settings_dialog.py`、`cleanup_wizard.py`、`trash_dialog.py` 应用相同的设计令牌、表单间距、按钮层级、列表/表格样式和步骤标题。仅调整展示与布局；所有对话框继续传 `parent`，破坏性确认继续默认“取消”，执行流程不变。

### 5. 测试与项目同步

- 扩展 `tests/test_ui_smoke.py`：保留现有异步扫描/预览断言，覆盖浅色与深色主题应用及关键控件存在性；通过可选环境变量将离屏截图写入 `tests/tmp/`，用于人工检查，不建立脆弱的像素基线。
- 按项目约定在 `AGENTS.md` §4 补充主题/图标模块职责；运行和配置未变化，不修改 README 或依赖文件。

## 兼容性红线

- 保留 `window.sessions`、`session_table.selectRow()/selected_sessions()`、`preview.tree`、`details.toPlainText()` 等现有测试与交互接口。
- 不修改 core，不新增 Qt 到 core，不引入阻塞 IO，不触碰真实 `.claude` 数据；界面验证只使用 pytest 临时目录或 `tests/tmp/fake-claude`。
- 不增删无关注释，不主动 `git commit`。

## 验证

1. `python main.py --version`
2. `pytest`
3. `$env:QT_QPA_PLATFORM="offscreen"; pytest tests/test_ui_smoke.py`
4. 启用截图开关运行同一离屏测试，检查浅色/深色下 1480×860 与最小 1050×650 的排版、对比度、焦点、长文本和空/加载/错误状态。
5. 使用假数据启动应用，人工走查档案切换、搜索筛选、表格多选、预览查找、导出、清理向导、回收站与设置，确认动作启用状态和原有一致。
