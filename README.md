# 校园二手物品交易登记系统

## 项目简介
这是一个基于 Django 的校园二手交易平台，围绕"发布商品 → 浏览/搜索 → 加入购物车/下单 → 卖家确认 → 完成/取消"提供完整的交易闭环，并支持"仅售卖 / 仅交换 / 售卖或交换"的多种交易方式。站内集成私信聊天（支持发送商品卡片），方便买卖双方沟通。界面采用 Glassmorphism 风格。

## 功能特性
- **用户系统**：注册/登录，用户身份支持"买家/卖家/买家&卖家"（可在个人面板升级为可发布商品）。
- **商品管理**：发布、编辑、上下架/下架；支持图片上传、库存数量、状态管理。
- **浏览与搜索**：首页支持关键词搜索，并提供排序/筛选（如按价格、热度、交易方式等）。
- **购物车**：商品加入/移除购物车，支持购物车批量结算下单。
- **交易流程**：创建订单（购买/交换）→ 卖家确认/取消 → 交易完成（含库存扣减与状态更新）。
- **交换功能**：支持选择交换物品进行交换（包含候选物品选择与交换订单）。
- **站内私信**：与对方发起会话、轮询更新未读消息；支持发送文本与"商品卡片"。
- **管理员统计页**：提供交易与用户活跃度统计，并支持管理员执行下架商品/强制取消交易等操作。

## 快速开始

### 1. 环境准备
确保已安装 Python 3.8+。

```bash
# 1) 安装 uv
python -m pip install uv

# 2) 安装项目依赖（uv 会根据 pyproject.toml/uv.lock 创建并同步虚拟环境到 .venv/）
uv sync
```

重要：后续所有 `manage.py` 命令请使用 **同一个环境** 运行。
- 推荐：统一用 `uv run python manage.py ...`
- 若你不想用/无法使用 `uv`，请改用项目虚拟环境里的 Python：`\.venv\Scripts\python.exe manage.py ...`

不要混用系统 Python（例如 Anaconda/全局 Python）去 `runserver`，否则会出现“迁移执行了但表不存在/依赖缺失”等问题。

依赖现在由 `pyproject.toml` + `uv.lock` 管理；`requirements.txt` 仅作为历史参考。

### 2. 数据库配置
项目默认配置为 **MySQL**（在 `campus_trading/settings.py` 中）。
如果你想快速测试，可以注释掉 MySQL 配置，取消注释 SQLite 配置。

**如果使用 MySQL:**
1. 在 MySQL 中创建一个名为 `campus_trading_db` 的数据库。
2. 修改 `campus_trading/settings.py` 中的 `USER` 和 `PASSWORD`。

### 3. 初始化数据库
```bash
# 创建迁移文件（仓库若未提交 migrations，这一步会生成 trading/migrations/）
uv run python manage.py makemigrations trading

# 执行迁移（推荐直接 migrate，让 Django 按依赖顺序自动执行）
uv run python manage.py migrate
```


### 4. 创建管理员账号
```bash
uv run python manage.py createsuperuser
```

### 5. 启动服务器
```bash
# DEBUG 模式启动
uv run python manage.py runserver

# 公网访问
uv run python manage.py runserver 0.0.0.0:8000
```

或不激活环境，直接使用：

```bash
\.venv\Scripts\python.exe manage.py runserver
```

如果需要新增依赖：

```bash
uv add <package>
```

访问 http://127.0.0.1:8000/ 即可开始使用。

## 目录结构
- `manage.py`: Django 管理入口
- `campus_trading/`: 项目配置（settings/urls/wsgi、中间件等）
- `trading/`: 核心业务应用（models/views/urls/forms/utils、migrations、management commands）
- `templates/`: 页面模板（含 `registration/` 登录注册页、`admin/` 自定义统计页等）
- `static/`: 静态资源（CSS 等）
- `media/`: 上传文件目录（商品图片默认在 `media/items/`）
- `docs/`: 设计/数据库相关文档
- `scripts/`: 辅助脚本（如检查/初始化数据库约束等）

## 文档

- [数据库设计与运维文档](docs/db_ops.md)：详细介绍数据库索引设计、完整性约束、事务处理、备份恢复、高可用等运维相关内容。
- [模型结构文档](docs/model.md)：Django Models 的详细结构和关系说明。
- [生产部署（uWSGI + Nginx）](docs/deploy_uwsgi_nginx.md)：按步骤部署到生产环境（systemd 托管、Nginx 反代、static/media 配置）。