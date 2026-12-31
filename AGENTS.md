# Git Auto Updater 协作

- 单仓和多仓入口分别是 `src/git_auto_updater.py` 与 `src/git_multi_updater.py`。两者共享的 Git 操作放在 `git_updater_core.py`，保持 Python 3.8 兼容。
- 修改入口或抽出模块时同步更新 `setup.py` 的 `py_modules` 和 `console_scripts`。运行 `python lint_packaging.py` 核对打包声明。源码目录里可以运行的脚本仍可能缺少安装后的模块。
- 验证用 `python test_basic.py`。涉及提交、身份或多仓更新，用临时仓库和本地临时远端复现，保留用户已有身份配置。不要拿实际仓库列表运行定时更新。
- 改 CLI 参数时同步核对两个入口的帮助、示例配置及使用文档。
