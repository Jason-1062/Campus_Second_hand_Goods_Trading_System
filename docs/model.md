下面是本项目的“模型结构”（Django Models），来源于当前 models.py（并且在 settings.py 配置了 AUTH_USER_MODEL = 'trading.User'）。

**模型一览（关系速览）**

- User 1—N Item（Item.seller）
- User 1—N CartItem（CartItem.user），Item 1—N CartItem（CartItem.item），且 (user, item) 唯一
- User 1—N Transaction（分别作为 buyer/seller），Item 1—N Transaction（Transaction.item）
- Transaction 1—N TransactionExchangeItem（交易交换物品明细）
- TransactionExchangeItem N—1 Item（作为交换物品被锁定/扣减的物品）
- Conversation 1—N Message；User 1—N Message（Message.sender）；Message 可选关联 Item（商品卡片）

------

**User（继承 AbstractUser，自定义用户模型）**

| **字段**   | **类型**          | **约束/默认**        | **说明/关联**                       |
| ---------- | ----------------- | -------------------- | ----------------------------------- |
| (继承字段) | AbstractUser 内置 |                      | 包含 username/password/email/... 等 |
| school     | CharField(100)    | 必填                 | 学校                                |
| student_id | CharField(20)     | 必填                 | 学号                                |
| phone      | CharField(15)     | 必填；唯一（约束）   | 手机号                              |
| role       | CharField(10)     | choices；默认 `both` | 身份                                |

| **Meta/约束/索引** | **内容**                              |
| ------------------ | ------------------------------------- |
| UniqueConstraint   | `uniq_user_school_student`：(school, student_id) 唯一；`uniq_user_phone`：phone 唯一 |
| Index              | `idx_user_school`：school；`idx_user_role`：role |

------

**Item（商品）**

| **字段**         | **类型**             | **约束/默认**            | **说明/关联**              |
| ---------------- | -------------------- | ------------------------ | -------------------------- |
| seller           | ForeignKey(User)     | on_delete=CASCADE        | 卖家；related_name='items' |
| name             | CharField(200)       | 必填                     | 商品名称                   |
| description      | TextField            | 必填                     | 商品描述                   |
| price            | DecimalField(10,2)   | 默认 `0.00`；检查 `>=0`  | 价格                       |
| quantity         | PositiveIntegerField | 默认 `1`；检查 `>=0`     | 总数量（包含锁定部分）     |
| locked_quantity  | PositiveIntegerField | 默认 `0`；检查 `>=0`     | 锁定数量（交易中占用）     |
| image            | ImageField           | 可空可不填               | 图片（upload_to='items/'） |
| transaction_type | CharField(10)        | choices；默认 `sell`     | 仅售卖/仅交换/都可         |
| status           | CharField(10)        | choices；默认 `on_shelf` | 上架/售出/已交换/下架/已删除 |
| origin           | CharField(20)        | choices；默认 `original` | 来源：自主发布/交易所得    |
| created_at       | DateTimeField        | auto_now_add=True        | 发布时间                   |

**派生属性（不落库）**

- available_quantity：`max(0, quantity - locked_quantity)`，用于展示“可交易库存”。
- is_trading：`locked_quantity > 0`，表示该物品作为交换物品正被交易锁定。

| **Meta/约束/索引** | **内容**                                                     |
| ------------------ | ------------------------------------------------------------ |
| ordering           | -created_at                                                  |
| CheckConstraint    | `chk_item_price_gte_0`：price >= 0；`chk_item_qty_gte_0`：`quantity >= 0`；`chk_item_locked_qty_gte_0`：`locked_quantity >= 0`；`chk_item_locked_lte_qty`：`locked_quantity <= quantity` |
| Index              | `idx_item_status_qty_ct`：(status, quantity, created_at)；`idx_item_tran_status`：(transaction_type, status)；`idx_item_seller_org_ct`：(seller, origin, created_at)；`idx_item_price`：price；`idx_item_created_at`：created_at |

------

**CartItem（购物车项）**

| **字段** | **类型**             | **约束/默认**       | **说明/关联**                   |
| -------- | -------------------- | ------------------- | ------------------------------- |
| user     | ForeignKey(User)     | on_delete=CASCADE   | 用户；related_name='cart_items' |
| item     | ForeignKey(Item)     | on_delete=CASCADE   | 商品                            |
| quantity | PositiveIntegerField | 默认 `1`；检查 `>0` | 数量                            |
| added_at | DateTimeField        | auto_now_add=True   | 加入时间                        |

| **Meta/约束/索引** | **内容**               |
| ------------------ | ---------------------- |
| unique_together    | (user, item)（无显式名称，数据库约束名由 Django 生成） |
| CheckConstraint    | `chk_cart_qty_gt_0`：quantity > 0 |
| Index              | `idx_cart_user_added`：(user, added_at)；`idx_cart_item`：item |

------

**Transaction（交易）**

| **字段**         | **类型**              | **约束/默认**           | **说明/关联**                                  |
| ---------------- | --------------------- | ----------------------- | ---------------------------------------------- |
| buyer            | ForeignKey(User)      | on_delete=CASCADE       | 买家；related_name='buy_transactions'          |
| seller           | ForeignKey(User)      | on_delete=CASCADE       | 卖家；related_name='sell_transactions'         |
| item             | ForeignKey(Item)      | on_delete=CASCADE       | 交易商品；related_name='transactions'          |
| quantity         | PositiveIntegerField  | 默认 `1`；检查 `>0`     | 交易数量                                       |
| transaction_type | CharField(10)         | choices；必填           | 购买/交换                                      |
| status           | CharField(10)         | choices；默认 `pending` | 状态流转                                       |
| created_at       | DateTimeField         | auto_now_add=True       | 创建时间                                       |
| updated_at       | DateTimeField         | auto_now=True           | 更新时间                                       |

| **Meta/约束/索引** | **内容**                                                     |
| ------------------ | ------------------------------------------------------------ |
| ordering           | -created_at                                                  |
| CheckConstraint    | `chk_trans_qty_gt_0`：quantity > 0；`chk_trans_buyer_neq_seller`：`buyer != seller` |
| Index              | `idx_trans_seller_st_ct`：(seller, status, created_at)；`idx_trans_buyer_st_ct`：(buyer, status, created_at)；`idx_trans_type_status`：(transaction_type, status)；`idx_trans_item_ct`：(item, created_at) |

------

**TransactionExchangeItem（交易交换物品明细 / 中间表）**

| **字段**     | **类型**               | **约束/默认**       | **说明/关联** |
| ------------ | ---------------------- | ------------------- | ------------- |
| transaction  | ForeignKey(Transaction) | on_delete=CASCADE   | 所属交易；related_name='exchange_items_details' |
| item         | ForeignKey(Item)       | on_delete=CASCADE   | 交换物品；related_name='exchange_transactions' |
| quantity     | PositiveIntegerField   | 默认 `1`；检查 `>0` | 数量 |

| **Meta/约束** | **内容** |
| --- | --- |
| unique_together | (transaction, item) 唯一（无显式名称，数据库约束名由 Django 生成） |
| CheckConstraint | `chk_trans_ex_qty_gt_0`：quantity > 0 |

------

**Conversation（对话）**

| **字段**   | **类型**         | **约束/默认**                 | **说明/关联**                            |
| ---------- | ---------------- | ----------------------------- | ---------------------------------------- |
| user_a     | ForeignKey(User) | 可空可不填；on_delete=CASCADE | 用户A；related_name='conversations_as_a' |
| user_b     | ForeignKey(User) | 可空可不填；on_delete=CASCADE | 用户B；related_name='conversations_as_b' |
| created_at | DateTimeField    | auto_now_add=True             | 创建时间                                 |

| **Meta/约束/索引** | **内容**                                                |
| ------------------ | ------------------------------------------------------- |
| ordering           | -created_at                                             |
| UniqueConstraint   | `uniq_conversation_pair`：(user_a, user_b) 唯一（配合 save() 里排序保证对称唯一） |
| CheckConstraint    | `chk_conversation_ordered`：允许空；若不空则要求 user_a < user_b（保证顺序） |
| CheckConstraint    | `chk_conversation_not_self`：允许空；若不空则 user_a != user_b |
| Index              | `idx_convo_created_at`：created_at |

------

**Message（消息）**

| **字段**     | **类型**                   | **约束/默认**                  | **说明/关联**                                     |
| ------------ | -------------------------- | ------------------------------ | ------------------------------------------------- |
| conversation | ForeignKey(Conversation)   | on_delete=CASCADE              | 所属对话；related_name='messages'                 |
| sender       | ForeignKey(User)           | on_delete=CASCADE              | 发送者；related_name='sent_messages'              |
| message_type | CharField(10)              | choices；默认 `text`           | 文本/商品卡片                                     |
| content      | TextField(max_length=1000) | 可空字符串（blank=True）       | 内容                                              |
| item         | ForeignKey(Item)           | 可空可不填；on_delete=SET_NULL | 关联商品（卡片）；related_name='messages_as_card' |
| created_at   | DateTimeField              | auto_now_add=True              | 发送时间                                          |
| is_read      | BooleanField               | 默认 `False`                   | 是否已读                                          |

| **Meta/约束/索引** | **内容**                                                     |
| ------------------ | ------------------------------------------------------------ |
| ordering           | created_at                                                   |
| Index              | `idx_msg_convo_ct`：(conversation, created_at)；`idx_msg_convo_read_ct`：(conversation, is_read, created_at)；`idx_msg_sender_ct`：(sender, created_at) |