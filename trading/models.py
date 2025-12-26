# ...existing code...
from django.db import models
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _
from django.db.models import Sum


class User(AbstractUser):
    ROLE_CHOICES = (
        ('buyer', '买家'),
        ('seller', '卖家'),
        ('both', '买家/卖家'),
    )
    school = models.CharField(max_length=100, verbose_name='学校')
    student_id = models.CharField(max_length=20, verbose_name='学号')
    phone = models.CharField(max_length=15, verbose_name='手机号')
    role = models.CharField(max_length=10, choices=ROLE_CHOICES, default='both', verbose_name='身份')

    def is_seller(self):
        return self.role in ['seller', 'both']

    def is_buyer(self):
        return self.role in ['buyer', 'both']

    class Meta:
        verbose_name = '用户'
        verbose_name_plural = verbose_name
        indexes = [
            models.Index(fields=['school'], name='idx_user_school'),
            models.Index(fields=['role'], name='idx_user_role'),
        ]
        constraints = [
            models.UniqueConstraint(fields=['school', 'student_id'], name='uniq_user_school_student'),
            models.UniqueConstraint(fields=['phone'], name='uniq_user_phone'),
        ]


class Item(models.Model):
    TRANS_TYPE_CHOICES = (
        ('sell', '仅售卖'),
        ('exchange', '仅交换'),
        ('both', '售卖或交换'),
    )
    STATUS_CHOICES = (
        ('on_shelf', '上架中'),
        ('sold', '已售出'),
        ('exchanged', '已交换'),
        ('delisted', '已下架'),
        ('deleted', '已删除'),
    )
    ORIGIN_CHOICES = (
        ('original', '自主发布'),
        ('acquired', '交易所得'),
    )

    seller = models.ForeignKey(User, on_delete=models.CASCADE, related_name='items', verbose_name='卖家')
    name = models.CharField(max_length=200, verbose_name='商品名称')
    description = models.TextField(verbose_name='商品描述')
    price = models.DecimalField(max_digits=10, decimal_places=2, verbose_name='价格', default=0.00)
    quantity = models.PositiveIntegerField(default=1, verbose_name='数量')
    locked_quantity = models.PositiveIntegerField(default=0, verbose_name='锁定数量')
    image = models.ImageField(upload_to='items/', verbose_name='商品图片', blank=True, null=True)
    transaction_type = models.CharField(max_length=10, choices=TRANS_TYPE_CHOICES, default='sell', verbose_name='交易方式')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='on_shelf', verbose_name='状态')
    origin = models.CharField(max_length=20, choices=ORIGIN_CHOICES, default='original', verbose_name='来源')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='发布时间')

    def __str__(self):
        return self.name

    @property
    def available_quantity(self):
        return max(0, self.quantity - self.locked_quantity)

    @property
    def is_available(self):
        return self.status == 'on_shelf' and self.available_quantity > 0

    @property
    def is_trading(self):
        """判断商品是否正处于交易流程中（作为交换物品被锁定）"""
        return self.locked_quantity > 0

    def lock_stock(self, amount):
        if amount <= 0:
            raise ValidationError('锁定数量必须大于0')
        if amount > self.available_quantity:
            raise ValidationError('可用库存不足')
        self.locked_quantity += amount
        self.save(update_fields=['locked_quantity'])

    def unlock_stock(self, amount):
        if amount <= 0:
            raise ValidationError('解锁数量必须大于0')
        if amount > self.locked_quantity:
            # 容错处理，避免负数
            self.locked_quantity = 0
        else:
            self.locked_quantity -= amount
        self.save(update_fields=['locked_quantity'])

    def reconcile_locked_quantity(self):
        """对账 locked_quantity，避免历史异常/中断导致的“误判交易中”。

        locked_quantity 的真实来源应等于：所有 pending/confirmed 交易中，
        作为交换物品被锁定的数量之和。
        """
        active_locked = (
            TransactionExchangeItem.objects.filter(
                item=self,
                transaction__status__in=['pending', 'confirmed'],
            ).aggregate(total=Sum('quantity'))['total']
            or 0
        )
        normalized = min(active_locked, self.quantity)
        if self.locked_quantity != normalized:
            self.locked_quantity = normalized
            self.save(update_fields=['locked_quantity'])

    def decrease_stock(self, amount, trans_type='buy'):
        # 此方法主要用于直接购买扣减，或者交易完成时的最终扣减
        # 如果是交易完成，通常是先解锁再扣减，或者直接扣减总库存和锁定库存
        # 这里我们保持原逻辑用于直接购买，但增加对 locked_quantity 的检查
        if amount <= 0:
            raise ValidationError('扣减数量必须大于0')
        if amount > self.available_quantity:
            raise ValidationError('库存不足')
        self.quantity -= amount
        if self.quantity == 0:
            self.status = 'sold' if trans_type == 'buy' else 'exchanged'
        self.save(update_fields=['quantity', 'status'])

    def increase_stock(self, amount):
        if amount <= 0:
            raise ValidationError('补货数量必须大于0')
        self.quantity += amount
        if self.status in ['sold', 'exchanged', 'delisted'] and self.quantity > 0:
            self.status = 'on_shelf'
        self.save(update_fields=['quantity', 'status'])

    class Meta:
        verbose_name = '商品'
        verbose_name_plural = verbose_name
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['status', 'quantity', 'created_at'], name='idx_item_status_qty_ct'),
            models.Index(fields=['transaction_type', 'status'], name='idx_item_tran_status'),
            models.Index(fields=['seller', 'origin', 'created_at'], name='idx_item_seller_org_ct'),
            models.Index(fields=['price'], name='idx_item_price'),
            models.Index(fields=['created_at'], name='idx_item_created_at'),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(price__gte=0), name='chk_item_price_gte_0'),
            models.CheckConstraint(condition=models.Q(quantity__gte=0), name='chk_item_qty_gte_0'),
            models.CheckConstraint(condition=models.Q(locked_quantity__gte=0), name='chk_item_locked_qty_gte_0'),
            models.CheckConstraint(condition=models.Q(locked_quantity__lte=models.F('quantity')), name='chk_item_locked_lte_qty'),
        ]


class CartItem(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='cart_items', verbose_name='用户')
    item = models.ForeignKey(Item, on_delete=models.CASCADE, verbose_name='商品')
    quantity = models.PositiveIntegerField(default=1, verbose_name='数量')
    added_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = '购物车项'
        verbose_name_plural = verbose_name
        unique_together = ('user', 'item')
        indexes = [
            models.Index(fields=['user', 'added_at'], name='idx_cart_user_added'),
            models.Index(fields=['item'], name='idx_cart_item'),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='chk_cart_qty_gt_0'),
        ]


class Transaction(models.Model):
    TYPE_CHOICES = (
        ('buy', '购买'),
        ('exchange', '交换'),
    )
    STATUS_CHOICES = (
        ('pending', '待确认'),
        ('confirmed', '已确认'),
        ('completed', '已完成'),
        ('cancelled', '已取消'),
    )

    buyer = models.ForeignKey(User, on_delete=models.CASCADE, related_name='buy_transactions', verbose_name='买家')
    seller = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sell_transactions', verbose_name='卖家')
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='transactions', verbose_name='交易商品')
    quantity = models.PositiveIntegerField(default=1, verbose_name='交易数量')
    transaction_type = models.CharField(max_length=10, choices=TYPE_CHOICES, verbose_name='交易类型')
    status = models.CharField(max_length=10, choices=STATUS_CHOICES, default='pending', verbose_name='状态')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='更新时间')

    def __str__(self):
        return f"{self.buyer} - {self.item} ({self.get_status_display()})"

    class Meta:
        verbose_name = '交易'
        verbose_name_plural = verbose_name
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['seller', 'status', 'created_at'], name='idx_trans_seller_st_ct'),
            models.Index(fields=['buyer', 'status', 'created_at'], name='idx_trans_buyer_st_ct'),
            models.Index(fields=['transaction_type', 'status'], name='idx_trans_type_status'),
            models.Index(fields=['item', 'created_at'], name='idx_trans_item_ct'),
        ]
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='chk_trans_qty_gt_0'),
            models.CheckConstraint(condition=~models.Q(buyer=models.F('seller')), name='chk_trans_buyer_neq_seller'),
        ]


class TransactionExchangeItem(models.Model):
    transaction = models.ForeignKey(Transaction, on_delete=models.CASCADE, related_name='exchange_items_details', verbose_name='交易')
    item = models.ForeignKey(Item, on_delete=models.CASCADE, related_name='exchange_transactions', verbose_name='交换物品')
    quantity = models.PositiveIntegerField(default=1, verbose_name='交换数量')

    class Meta:
        verbose_name = '交易交换物品详情'
        verbose_name_plural = verbose_name
        unique_together = ('transaction', 'item')
        constraints = [
            models.CheckConstraint(condition=models.Q(quantity__gt=0), name='chk_trans_ex_qty_gt_0'),
        ]


class Conversation(models.Model):
    # 仅按用户维度唯一，一个对话对应一对用户
    # 允许 null 以便迁移旧表数据；新创建时会自动规范并校验不为空
    user_a = models.ForeignKey(User, on_delete=models.CASCADE, related_name='conversations_as_a', verbose_name='用户A', null=True, blank=True)
    user_b = models.ForeignKey(User, on_delete=models.CASCADE, related_name='conversations_as_b', verbose_name='用户B', null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='创建时间')

    class Meta:
        verbose_name = '对话'
        verbose_name_plural = verbose_name
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['user_a', 'user_b'], name='uniq_conversation_pair'),
            models.CheckConstraint(
                condition=(
                    models.Q(user_a__isnull=True)
                    | models.Q(user_b__isnull=True)
                    | models.Q(user_a__lt=models.F('user_b'))
                ),
                name='chk_conversation_ordered',
            ),
            models.CheckConstraint(
                condition=(
                    models.Q(user_a__isnull=True)
                    | models.Q(user_b__isnull=True)
                    | ~models.Q(user_a=models.F('user_b'))
                ),
                name='chk_conversation_not_self',
            ),
        ]
        indexes = [
            models.Index(fields=['created_at'], name='idx_convo_created_at'),
        ]

    def clean(self):
        if self.user_a_id and self.user_b_id and self.user_a_id == self.user_b_id:
            raise ValidationError('不能与自己创建对话')

    def save(self, *args, **kwargs):
        # 固定顺序，保证 (user_a, user_b) 唯一约束对调时也生效
        if self.user_a_id and self.user_b_id and self.user_a_id > self.user_b_id:
            self.user_a, self.user_b = self.user_b, self.user_a
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.user_a.username} ↔ {self.user_b.username}"


class Message(models.Model):
    MESSAGE_TYPES = (
        ('text', '文本'),
        ('item', '商品卡片'),
    )

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages', verbose_name='对话')
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='sent_messages', verbose_name='发送者')
    message_type = models.CharField(max_length=10, choices=MESSAGE_TYPES, default='text', verbose_name='消息类型')
    content = models.TextField(max_length=1000, blank=True, verbose_name='内容')
    item = models.ForeignKey(Item, on_delete=models.SET_NULL, null=True, blank=True, related_name='messages_as_card', verbose_name='关联商品')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='发送时间')
    is_read = models.BooleanField(default=False, verbose_name='是否已读')

    class Meta:
        verbose_name = '消息'
        verbose_name_plural = verbose_name
        ordering = ['created_at']
        indexes = [
            models.Index(fields=['conversation', 'created_at'], name='idx_msg_convo_ct'),
            models.Index(fields=['conversation', 'is_read', 'created_at'], name='idx_msg_convo_read_ct'),
            models.Index(fields=['sender', 'created_at'], name='idx_msg_sender_ct'),
        ]

    def __str__(self):
        if self.message_type == 'item' and self.item:
            return f"{self.sender.username}: [商品卡片] {self.item.name}"
        return f"{self.sender.username}: {self.content[:20]}..."
