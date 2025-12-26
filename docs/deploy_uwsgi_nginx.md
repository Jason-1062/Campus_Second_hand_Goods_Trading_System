# 生产环境部署（uWSGI + Nginx）

本文以 Debian/Ubuntu 系 Linux 为例（CentOS/RHEL 思路相同）。

目标架构：
- Nginx 监听 80/443
- 通过 Unix Socket 转发到 uWSGI
- Nginx 直接提供 `/static/` 与 `/media/`

> 你当前用 `uv run python manage.py runserver 0.0.0.0:8000` 已经能公网访问。
> 生产环境不要用 `runserver`，而是用 uWSGI + Nginx + systemd。

---

## 0. 准备：域名与目录

假设：
- 项目目录：`/opt/Campus_Second_hand_Goods_Trading_System`
- 域名：`example.com`（没有域名也可以先用 IP）

如果你不想把服务跑在 `/root` 下（不推荐），可以把项目移动到 `/srv/campus_trading` 或 `/opt/campus_trading`。
（如果你改了目录，记得同步修改 `deploy/` 下模板里的路径。）

root 用户运行 uWSGI 没问题，但更推荐创建一个专用用户（如 `campus_user`）来运行服务，提升安全性。使用非root用户运行时，注意目录权限设置。

---

## 1) 安装系统依赖

```bash
sudo apt update
sudo apt install -y nginx python3 python3-venv build-essential pkg-config \
  default-libmysqlclient-dev
```

> `mysqlclient` 需要 MySQL client 的头文件；Ubuntu 上通常是 `default-libmysqlclient-dev`。

---

## 2) 安装项目依赖（用 uv）

在项目根目录执行：

```bash
cd /root/Campus_Second_hand_Goods_Trading_System

# 安装 uv（如已安装可跳过）
python3 -m pip install -U uv

# 安装依赖到 .venv
uv sync
```

### 安装 uWSGI
uWSGI 通常需要编译（Linux 上一般没问题）：

```bash
cd /root/Campus_Second_hand_Goods_Trading_System
uv run pip install -U uwsgi
```

如果你更想走系统包（不同发行版包名可能不一致），也可以 `apt install uwsgi`，但这会影响 `systemd` 里 ExecStart 路径。

---

## 3) 配置生产环境变量（非常关键）

本项目已新增生产 settings：`campus_trading/settings_prod.py`。
生产启动必须设置至少：
- `DJANGO_SECRET_KEY`
- `DJANGO_ALLOWED_HOSTS`

推荐用 systemd 的 override 来注入环境变量（避免写进仓库）。

1）先复制 systemd 服务文件：

```bash
sudo cp /root/Campus_Second_hand_Goods_Trading_System/deploy/campus_trading-uwsgi.service \
  /etc/systemd/system/campus_trading-uwsgi.service
```

2）创建 override：

```bash
sudo systemctl edit campus_trading-uwsgi
```

填入（把域名/IP 改成你的）：

```ini
[Service]
Environment=DJANGO_SECRET_KEY=请生成一个长随机串
Environment=DJANGO_ALLOWED_HOSTS=example.com,你的公网IP
Environment=DJANGO_CSRF_TRUSTED_ORIGINS=https://example.com
Environment=DJANGO_USE_HTTPS=1
```

生成 secret key 的一个方式：

```bash
uv run python -c "import secrets; print(secrets.token_urlsafe(48))"
```

> 如果你暂时只上 HTTP（没配证书），先把 `DJANGO_USE_HTTPS=0`，并且 `DJANGO_CSRF_TRUSTED_ORIGINS` 里用 `http://...`。

---

## 4) 数据库与迁移

确保 MySQL 已准备好（数据库名、账号密码与 `campus_trading/settings.py` 一致，或你自己改过）。

```bash
cd /opt/Campus_Second_hand_Goods_Trading_System
uv run python manage.py migrate
```

如果使用非root用户运行，你还需要创建个数据库用户并修改对应文件。非root用户z再生产环境无法使用数据库root用户运行
```
CREATE USER IF NOT EXISTS 'campus_trading'@'localhost' IDENTIFIED BY 'PASSWARD'; 
GRANT ALL PRIVILEGES ON campus_trading_db.* TO 'campus_trading'@'localhost';
FLUSH PRIVILEGES;
```

---

## 5) 收集静态文件（collectstatic）

生产 settings 中已设置 `STATIC_ROOT=/opt/Campus_Second_hand_Goods_Trading_System/staticfiles`。

```bash
cd /opt/Campus_Second_hand_Goods_Trading_System
DJANGO_SETTINGS_MODULE=campus_trading.settings_prod \
  uv run python manage.py collectstatic --noinput
```

---

## 6) 配置 uWSGI

仓库已提供 uWSGI 配置模板：`deploy/uwsgi.ini`。
一般不需要改，除非你修改了项目路径或虚拟环境路径。

> 默认使用 socket：`/run/campus_trading/uwsgi.sock`

---

## 7) 启动 uWSGI（systemd）

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now campus_trading-uwsgi
sudo systemctl status campus_trading-uwsgi --no-pager
```

看日志：

```bash
sudo journalctl -u campus_trading-uwsgi -e --no-pager
sudo tail -n 200 /var/log/campus_trading/uwsgi.log
```

如果日志显示使用非root用户没有权限创建`/var/log/campus_trading`
，可以手动创建：

```bash
sudo mkdir -p /var/log/campus_trading
sudo chown -R www-data:www-data /var/log/campus_trading  # 如果使用的是www-data用户
sudo chmod 755 /var/log/campus_trading
```

启动成功显示
```
root@iZbp1bza3c0dqmcs74v9kaZ:/opt/Campus_Second_hand_Goods_Trading_System# sudo systemctl daemon-reload
sudo systemctl enable --now campus_trading-uwsgi
sudo systemctl status campus_trading-uwsgi --no-pager
● campus_trading-uwsgi.service - Campus Trading uWSGI service
     Loaded: loaded (/etc/systemd/system/campus_trading-uwsgi.service; enabled; preset: enabled)
     Active: active (running) since Fri 2025-12-26 17:03:27 CST; 117ms ago
    Process: 15597 ExecStartPre=/usr/bin/mkdir -p /var/log/campus_trading (code=exited, status=0/SUCCESS)
    Process: 15599 ExecStartPre=/usr/bin/chown -R www-data:www-data /var/log/campus_trading (code=exited, status=0/SUCCESS)
   Main PID: 15601 (uwsgi)
     Status: "uWSGI is ready"
      Tasks: 5 (limit: 1861)
     Memory: 61.2M (peak: 63.8M)
        CPU: 540ms
     CGroup: /system.slice/campus_trading-uwsgi.service
             ├─15601 /opt/Campus_Second_hand_Goods_Trading_System/.venv/bin/uwsgi --ini /opt/Campus_Second_hand_Goods_Trading_System/deploy/uwsgi.ini
             ├─15603 /opt/Campus_Second_hand_Goods_Trading_System/.venv/bin/uwsgi --ini /opt/Campus_Second_hand_Goods_Trading_System/deploy/uwsgi.ini
             └─15604 /opt/Campus_Second_hand_Goods_Trading_System/.venv/bin/uwsgi --ini /opt/Campus_Second_hand_Goods_Trading_System/deploy/uwsgi.ini

Dec 26 17:03:25 iZbp1bza3c0dqmcs74v9kaZ systemd[1]: campus_trading-uwsgi.service: Scheduled restart job, restart counter is at 1036.
Dec 26 17:03:25 iZbp1bza3c0dqmcs74v9kaZ systemd[1]: Starting campus_trading-uwsgi.service - Campus Trading uWSGI service...
Dec 26 17:03:25 iZbp1bza3c0dqmcs74v9kaZ uwsgi[15601]: [uWSGI] getting INI configuration from /opt/Campus_Second_hand_Goods_Trading_System/deploy/uwsgi.ini
Dec 26 17:03:27 iZbp1bza3c0dqmcs74v9kaZ systemd[1]: Started campus_trading-uwsgi.service - Campus Trading uWSGI service.
```

---

## 8) 配置 Nginx

1）复制站点配置：

```bash
sudo cp /opt/Campus_Second_hand_Goods_Trading_System/deploy/nginx_campus_trading.conf \
  /etc/nginx/sites-available/campus_trading.conf
```

2）编辑 `/etc/nginx/sites-available/campus_trading.conf`：
- 把 `server_name _;` 改为你的域名（或 IP）
- 如果你把项目不放在 `/root/...`，也要同步修改 `alias` 路径

3）启用站点：

```bash
sudo ln -sf /etc/nginx/sites-available/campus_trading.conf /etc/nginx/sites-enabled/campus_trading.conf
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t
sudo systemctl reload nginx
```

现在访问：`http://example.com/` 应该能打开。

---

## 9) （强烈建议）上 HTTPS

如果你有域名，推荐用 Let's Encrypt：

```bash
sudo apt install -y certbot python3-certbot-nginx
sudo certbot --nginx -d example.com
```

然后把 systemd override 里的：
- `DJANGO_USE_HTTPS=1`
- `DJANGO_CSRF_TRUSTED_ORIGINS=https://example.com`

生效：

```bash
sudo systemctl restart campus_trading-uwsgi
```

---

## 10) 常见问题排查

### 1）502 Bad Gateway
- `sudo systemctl status campus_trading-uwsgi` 看 uWSGI 是否启动
- `ls -l /run/campus_trading/uwsgi.sock` 看 socket 是否存在
- 检查 Nginx conf 里 `uwsgi_pass` 的 socket 路径是否一致

### 2）静态文件 404
- 是否执行过 `collectstatic`
- Nginx 的 `location /static/` alias 是否指向 `staticfiles/`

### 3）`RuntimeError: DJANGO_SECRET_KEY is required when DEBUG=0`
- systemd override 没设置或没重启服务
- `sudo systemctl cat campus_trading-uwsgi` 检查最终环境配置

### 4）图片上传后访问不到（/media/ 404）
- Nginx `location /media/` alias 是否正确
- 确认 `MEDIA_ROOT` 目录存在并有权限

---

## 一键核对清单

```bash
# 1) uWSGI 是否健康
sudo systemctl status campus_trading-uwsgi --no-pager

# 2) socket 是否存在
sudo ls -l /run/campus_trading/uwsgi.sock

# 3) Nginx 配置是否通过
sudo nginx -t

# 4) Nginx 是否 reload 成功
sudo systemctl status nginx --no-pager
```
