# 数据库设计与运维文档：索引 / 事务 / 备份与恢复 / 复制与高可用 / 高效处理

适用范围
- 数据库：MySQL 8（InnoDB，utf8mb4）
- 框架：Django（requirements.txt：>=4.2）
- 项目：校园二手交易系统（商品/订单/聊天）

---

## 1. 索引与完整性设置 

### 1.1 索引设计原则

1. 按“过滤条件 + 排序字段”优先设计组合索引
2. 高频接口（商品列表、订单列表、聊天轮询）优先命中索引过滤
3. 避免无意义的单列索引堆叠，必要时用组合索引替代

### 1.2 本项目索引清单

商品表 `trading_item`
- `idx_item_status_qty_ct`：(`status`, `quantity`, `created_at`) 上架/库存过滤 + 最新排序（首页实际过滤为 `quantity > locked_quantity`）
- `idx_item_tran_status`：(`transaction_type`, `status`) 交易方式筛选
- `idx_item_seller_org_ct`：(`seller_id`, `origin`, `created_at`) 我的发布/我的资产
- `idx_item_price`：(`price`) 价格排序
- `idx_item_created_at`：(`created_at`) 时间排序

交易交换物品明细表 `trading_transactionexchangeitem`
- 索引：
  - `transaction_id`（外键索引，Django 自动创建；用于按交易取明细）
  - `item_id`（外键索引，Django 自动创建；用于按物品追溯被哪些交易锁定）
- 约束：
  - `unique_together(transaction_id, item_id)`（无显式名称，数据库约束名由 Django 生成；防止同一交易重复关联同一物品）
  - `chk_trans_ex_qty_gt_0`：`quantity > 0`

交易表 `trading_transaction`
- `idx_trans_seller_st_ct`：(`seller_id`, `status`, `created_at`) 卖家订单列表
- `idx_trans_buyer_st_ct`：(`buyer_id`, `status`, `created_at`) 买家订单列表
- `idx_trans_type_status`：(`transaction_type`, `status`) 类型/状态统计
- `idx_trans_item_ct`：(`item_id`, `created_at`) 按商品追溯

消息表 `trading_message`
- `idx_msg_convo_ct`：(`conversation_id`, `created_at`) 消息流（轮询/分页）
- `idx_msg_convo_read_ct`：(`conversation_id`, `is_read`, `created_at`) 未读红点
- `idx_msg_sender_ct`：(`sender_id`, `created_at`) 按发送者回溯

购物车表 `trading_cartitem`
- `idx_cart_user_added`：(`user_id`, `added_at`) 购物车列表
- `idx_cart_item`：(`item_id`) 按商品回溯

用户表 `trading_user`
- `idx_user_school`：(`school`) 学校维度统计/筛选
- `idx_user_role`：(`role`) 角色维度统计

对话表 `trading_conversation`
- `idx_convo_created_at`：(`created_at`) 对话列表

### 1.3 完整性约束

唯一约束
- `uniq_user_phone`：`phone` 唯一
- `uniq_user_school_student`：(`school`, `student_id`) 唯一
- `uniq_conversation_pair`：(`user_a_id`, `user_b_id`) 唯一
- CartItem：`unique_together(user_id, item_id)`（无显式名称，数据库约束名由 Django 生成）
- TransactionExchangeItem：`unique_together(transaction_id, item_id)`（无显式名称，数据库约束名由 Django 生成）

检查约束（业务规则）
- `chk_item_price_gte_0`：`price >= 0`
- `chk_item_qty_gte_0`：`quantity >= 0`
- `chk_item_locked_qty_gte_0`：`locked_quantity >= 0`
- `chk_item_locked_lte_qty`：`locked_quantity <= quantity`
- `chk_cart_qty_gt_0`：购物车数量 `quantity > 0`
- `chk_trans_qty_gt_0`：交易数量 `quantity > 0`
- `chk_trans_buyer_neq_seller`：买家 != 卖家
- `chk_trans_ex_qty_gt_0`：交换明细数量 `quantity > 0`
- `chk_conversation_ordered`：`user_a < user_b`（允许旧数据 NULL）
- `chk_conversation_not_self`：不能与自己创建对话（允许旧数据 NULL）

---

## 2. 事务、存储过程应用

### 2.1 事务设计原则

1. “扣减库存 + 写交易记录”必须在同一事务内完成
2. 并发写必须锁行：对同一 `Item` 使用 `SELECT ... FOR UPDATE`
3. 用约束兜底：数量必须 > 0，买卖双方不能相同

### 2.2 Django 侧事务（本项目已落地）

已在视图层实现
- 下单/批量结算：`transaction.atomic()` + 对 `Item` 行加锁，避免超卖
- 取消/确认/完成：在事务中锁交易行/商品行，保证状态与库存一致

隔离级别建议
- MySQL 默认 `REPEATABLE READ` 通常可用
- 若希望降低间隙锁带来的阻塞，可评估 `READ COMMITTED`（需结合全局业务测试）

查看当前隔离级别
```sql
SELECT @@transaction_isolation;
```

### 2.3 存储过程（可选）

用途
- 将“锁库存 + 扣减 + 写交易记录”封装为数据库端原子操作，增强一致性。

安装（项目已提供）
```powershell
python manage.py install_mysql_procedures
# 若使用本地 venv（可选）：
# .\.venv\Scripts\python.exe manage.py install_mysql_procedures
```

调用示例
```sql
SET @tid = 0;
CALL sp_buy_item(1, 10, 2, @tid);
SELECT @tid;
```

说明
- 交换交易涉及明细表写入（`trading_transactionexchangeitem`），完全存储过程化更复杂；建议保持 Django 事务实现。

---

## 3. 备份与恢复方案

### 3.1 备份策略建议

- 每日全量备份 1 次（低峰）
- 开启 binlog 做时间点恢复（PITR）
- 备份对象：数据库 + `media/`（用户上传图片）+ 关键配置
- 保留：全量 7 天 + binlog 30 天（按容量调整）

### 3.2 全量逻辑备份（mysqldump）

PowerShell（含存储过程/触发器/事件）
```powershell
$ts = Get-Date -Format "yyyy-MM-dd";
mysqldump -h localhost -P 3306 -u root -p --single-transaction --routines --triggers --events --databases campus_trading_db | Out-File -Encoding utf8 "campus_trading_db_$ts.sql"
```

恢复
```powershell
Get-Content .\campus_trading_db_YYYY-MM-DD.sql | mysql -h localhost -P 3306 -u root -p campus_trading_db
```

### 3.3 binlog 时间点恢复（PITR）

开启（my.cnf）
- `server_id=1`
- `log_bin=mysql-bin`
- `binlog_format=ROW`

示例：恢复到某一时间段
```bash
mysqlbinlog --start-datetime="2025-12-22 00:00:00" --stop-datetime="2025-12-22 10:00:00" mysql-bin.000123 | mysql -u root -p
```

### 3.4 媒体文件备份（`media/`）

```powershell
robocopy ".\media" "D:\backup\media" /MIR
```

---

## 4. 复制与高可用方案

### 4.1 主从复制（GTID，读写分离）

适用
- 读多写少，希望扩展读取能力
- 可接受手动/半自动切换

主库配置（my.cnf）
- `server_id=1`
- `log_bin=mysql-bin`
- `gtid_mode=ON`
- `enforce_gtid_consistency=ON`

主库创建复制账号
```sql
CREATE USER 'repl'@'%' IDENTIFIED BY 'StrongPassword!';
GRANT REPLICATION SLAVE, REPLICATION CLIENT ON *.* TO 'repl'@'%';
FLUSH PRIVILEGES;
```

从库配置（my.cnf）
- `server_id=2`
- `relay_log=relay-bin`

从库启动复制（MySQL 8）
```sql
CHANGE REPLICATION SOURCE TO
  SOURCE_HOST='主库IP',
  SOURCE_USER='repl',
  SOURCE_PASSWORD='StrongPassword!',
  SOURCE_AUTO_POSITION=1;
START REPLICA;
SHOW REPLICA STATUS\G
```

Django 侧读写分离（设计建议）
- 增加 `DATABASES['replica']`，配合 Router 路由只读查询
- 交易类页面（下单后立刻看订单/库存）必须读主库，避免复制延迟造成“读不到刚写的数据”

### 4.2 InnoDB Cluster / Group Replication（高可用）

适用
- 需要自动故障切换与更高可用

典型架构
- 3 节点 Group Replication + MySQL Router（或 ProxySQL）

---

## 5. 高效数据处理方案

### 5.1 查询与接口优化

- 为商品列表、订单列表、聊天轮询补齐索引
- 聊天轮询侧边栏统计已去掉 N+1（子查询一次取每个会话最后消息）
- 交换候选物品查询改为单条 SQL（避免 Python 拉取 id 再拼接）

### 5.2 批量写入与统计

- 批量写入：使用 `bulk_create/bulk_update`
- 统计：增加“按天汇总表”，定时任务增量刷新，避免后台页面实时全表聚合

### 5.3 归档/分区（数据量大时）

- 消息与交易表到百万级后可做按月归档或分区（需结合运维能力与 ORM 兼容性评估）

### 5.4 运维侧性能手段

执行计划
```sql
EXPLAIN SELECT ...;
```

表统计信息更新
```sql
ANALYZE TABLE trading_item;
ANALYZE TABLE trading_message;
```

