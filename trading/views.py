from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction as db_transaction
from django.db.models import Q, Count, Sum, Max, F, DecimalField, ExpressionWrapper, OuterRef, Subquery, Exists
from django.forms import modelformset_factory
from django.http import JsonResponse, HttpResponseForbidden
from django.shortcuts import render, redirect, get_object_or_404
from django.urls import reverse_lazy
from django.views.generic import ListView, DetailView, CreateView, UpdateView
from django.core.paginator import Paginator, EmptyPage, PageNotAnInteger
from functools import wraps

from .forms import UserRegisterForm, ItemForm, ItemUpdateForm, ExchangeUploadItemForm
from .models import Item, CartItem, Transaction, User, Conversation, Message, TransactionExchangeItem
from .utils import (
    get_user_exchange_candidates,
    get_user_listing_exchange_items,
    get_user_purchased_items,
    clone_item_for_user,
)


def get_or_create_conversation_pair(user1, user2):
    """保证会话按用户对唯一。"""
    if user1.id > user2.id:
        user1, user2 = user2, user1
    convo, created = Conversation.objects.get_or_create(user_a=user1, user_b=user2)
    return convo, created


def staff_required(view_func):
    """仅允许已登录且 is_staff 的用户访问（不依赖 Django Admin 的 /admin/login）。"""
    @wraps(view_func)
    @login_required
    def _wrapped(request, *args, **kwargs):
        if not request.user.is_staff:
            return HttpResponseForbidden('Forbidden')
        return view_func(request, *args, **kwargs)
    return _wrapped

ExchangeUploadFormSet = modelformset_factory(
    Item,
    form=ExchangeUploadItemForm,
    extra=1,
    can_delete=False
)

def register(request):
    if request.method == 'POST':
        form = UserRegisterForm(request.POST)
        if form.is_valid():
            form.save()
            messages.success(request, '注册成功，请登录')
            return redirect('login')
    else:
        form = UserRegisterForm()
    return render(request, 'registration/register.html', {'form': form})

class IndexView(ListView):
    model = Item
    template_name = 'index.html'
    context_object_name = 'items'
    paginate_by = 12

    def get_queryset(self):
        queryset = Item.objects.filter(status='on_shelf', quantity__gt=F('locked_quantity'))
        query = self.request.GET.get('q')
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(description__icontains=query))

        trade_filter = self.request.GET.get('trans_type')
        if trade_filter == 'sell':
            queryset = queryset.filter(transaction_type__in=['sell', 'both'])
        elif trade_filter == 'exchange':
            queryset = queryset.exclude(transaction_type='sell')

        sort = self.request.GET.get('sort')
        if sort == 'price_asc':
            queryset = queryset.order_by('price')
        elif sort == 'price_desc':
            queryset = queryset.order_by('-price')
        elif sort == 'sales':
            queryset = queryset.annotate(
                sales_count=Count('transactions', filter=Q(transactions__status__in=['confirmed', 'completed']))
            ).order_by('-sales_count', '-created_at')
        else:
            queryset = queryset.order_by('-created_at')

        return queryset.select_related('seller')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['hot_items'] = Item.objects.filter(status='on_shelf', quantity__gt=F('locked_quantity')).order_by('?')[:4]
        context['filters'] = {
            'q': self.request.GET.get('q', ''),
            'sort': self.request.GET.get('sort', ''),
            'trans_type': self.request.GET.get('trans_type', ''),
        }
        return context

class ItemDetailView(DetailView):
    model = Item
    template_name = 'item_detail.html'

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        user = self.request.user
        if user.is_authenticated:
            context['listing_exchange_items'] = get_user_listing_exchange_items(user)
            context['purchased_exchange_items'] = get_user_purchased_items(user)
            context['exchange_candidates'] = get_user_exchange_candidates(user)
        else:
            empty_qs = Item.objects.none()
            context['listing_exchange_items'] = empty_qs
            context['purchased_exchange_items'] = empty_qs
            context['exchange_candidates'] = empty_qs
        context['upload_formset'] = ExchangeUploadFormSet(prefix='upload', queryset=Item.objects.none())
        return context

class PublishItemView(LoginRequiredMixin, UserPassesTestMixin, CreateView):
    model = Item
    form_class = ItemForm
    template_name = 'publish_item.html'
    success_url = reverse_lazy('dashboard')

    def test_func(self):
        return self.request.user.is_seller()

    def handle_no_permission(self):
        messages.error(self.request, '您当前是买家身份，请先升级为卖家才能发布商品')
        return redirect('dashboard')

    def form_valid(self, form):
        form.instance.seller = self.request.user
        return super().form_valid(form)

class EditItemView(LoginRequiredMixin, UpdateView):
    model = Item
    form_class = ItemUpdateForm
    template_name = 'edit_item.html'
    success_url = reverse_lazy('dashboard')

    def dispatch(self, request, *args, **kwargs):
        # 在进入视图前检查商品状态
        pk = kwargs.get('pk')
        if pk:
            item = get_object_or_404(Item, pk=pk, seller=request.user)

            # 容错：对账 locked_quantity，避免交易结束后仍残留锁定数量
            item.reconcile_locked_quantity()
            
            active_transactions = Transaction.objects.filter(
                item=item,
                status__in=['pending', 'confirmed']
            ).exists()
            
            active_exchange = TransactionExchangeItem.objects.filter(
                item=item,
                transaction__status__in=['pending', 'confirmed']
            ).exists()
            
            if active_transactions or active_exchange or item.locked_quantity > 0:
                messages.error(request, '该商品有正在进行的交易或已被锁定，无法编辑')
                return redirect('dashboard')
                
        return super().dispatch(request, *args, **kwargs)

    def get_queryset(self):
        return super().get_queryset().filter(seller=self.request.user)

    def form_valid(self, form):
        response = super().form_valid(form)
        item = self.object
        
        # 如果商品被删除，保持删除状态
        if item.status == 'deleted':
            pass
        # 如果库存大于0，且状态不是上架中，则自动上架（包括从 sold/exchanged/delisted 恢复）
        elif item.quantity > 0 and item.status != 'on_shelf':
            item.status = 'on_shelf'
            item.save(update_fields=['status'])
        # 如果库存为0，且状态是上架中，则自动下架
        elif item.quantity == 0 and item.status == 'on_shelf':
            item.status = 'delisted'
            item.save(update_fields=['status'])
            
        messages.success(self.request, '商品信息已更新')
        return response

@login_required
def upgrade_profile(request):
    if request.method == 'POST':
        user = request.user
        if user.role == 'buyer':
            user.role = 'both'
            user.save()
            messages.success(request, '恭喜！您已成功升级为卖家身份')
        return redirect('dashboard')
    return redirect('dashboard')

@staff_required
def admin_stats(request):
    # 交易统计（按类型/状态）
    type_stats = Transaction.objects.values('transaction_type').annotate(count=Count('id')).order_by('transaction_type')
    status_stats = Transaction.objects.values('status').annotate(count=Count('id')).order_by('status')

    # 交易量、金额（仅购买类型有金额意义）
    buy_amount_expr = ExpressionWrapper(
        F('quantity') * F('item__price'),
        output_field=DecimalField(max_digits=18, decimal_places=2),
    )
    totals = {
        'transaction_count': Transaction.objects.count(),
        'buy_count': Transaction.objects.filter(transaction_type='buy').count(),
        'exchange_count': Transaction.objects.filter(transaction_type='exchange').count(),
        'total_quantity': Transaction.objects.aggregate(total=Sum('quantity'))['total'] or 0,
        'buy_amount_sum': Transaction.objects.filter(transaction_type='buy').aggregate(total=Sum(buy_amount_expr))['total'] or 0,
    }

    # 最近交易记录（用于管理员强制取消）
    recent_transactions = (
        Transaction.objects.select_related('buyer', 'seller', 'item')
        .order_by('-created_at')[:50]
    )

    # 最近商品（用于管理员下架）
    recent_items = Item.objects.select_related('seller').order_by('-created_at')[:50]

    # 用户活跃度统计
    user_stats = User.objects.annotate(
        item_count=Count('items', distinct=True),
        buy_count=Count('buy_transactions', distinct=True),
        sell_count=Count('sell_transactions', distinct=True)
    ).order_by('-date_joined')

    return render(request, 'admin/statistics.html', {
        'totals': totals,
        'type_stats': type_stats,
        'status_stats': status_stats,
        'recent_transactions': recent_transactions,
        'recent_items': recent_items,
        'user_stats': user_stats,
    })


@staff_required
def admin_delist_item(request, pk):
    if request.method != 'POST':
        return redirect('admin_stats')

    item = get_object_or_404(Item, pk=pk)
    if item.status == 'on_shelf':
        item.status = 'delisted'
        item.save(update_fields=['status'])
        messages.success(request, f'已下架商品：{item.name}')
    else:
        messages.info(request, f'商品当前不在上架状态：{item.name}')
    return redirect('admin_stats')


@staff_required
def admin_force_cancel_transaction(request, pk):
    """管理员强制取消交易：仅修改交易状态/回滚库存，不改变任何商品权属。"""
    if request.method != 'POST':
        return redirect('admin_stats')

    with db_transaction.atomic():
        trans = get_object_or_404(
            Transaction.objects.select_for_update().select_related('item'),
            pk=pk,
        )

        if trans.status == 'cancelled':
            messages.info(request, '该交易已是取消状态')
            return redirect('admin_stats')

        if trans.status == 'completed':
            messages.error(request, '该交易已完成，禁止强制取消（避免造成已完成交易的库存回滚错误）')
            return redirect('admin_stats')

        trans.status = 'cancelled'
        trans.save(update_fields=['status'])

        # 回滚库存（不改变 seller/buyer 归属）
        try:
            trans.item.increase_stock(trans.quantity)
        except ValidationError:
            pass

        # 回滚交换物品库存
        exchange_details = TransactionExchangeItem.objects.filter(transaction=trans).select_related('item')
        for detail in exchange_details:
            item = detail.item
            locked_exchange_item = Item.objects.select_for_update().get(pk=item.pk)
            locked_exchange_item.unlock_stock(detail.quantity)

    messages.success(request, '已强制取消交易并回滚库存')
    return redirect('admin_stats')

@login_required
def delist_item(request, pk):
    item = get_object_or_404(Item, pk=pk, seller=request.user)

    # 容错：对账 locked_quantity，避免历史异常导致误判交易中
    item.reconcile_locked_quantity()
    
    # 检查是否有进行中的交易
    active_transactions = Transaction.objects.filter(
        item=item,
        status__in=['pending', 'confirmed']
    ).exists()
    
    active_exchange = TransactionExchangeItem.objects.filter(
        item=item,
        transaction__status__in=['pending', 'confirmed']
    ).exists()
    
    if active_transactions or active_exchange or item.locked_quantity > 0:
        messages.error(request, '该商品有正在进行的交易或已被锁定，无法下架')
        return redirect('dashboard')

    if item.status == 'on_shelf':
        item.status = 'delisted'
        item.save()
        messages.success(request, '商品已下架')
    return redirect('dashboard')


@login_required
def toggle_item_status(request, pk):
    item = get_object_or_404(Item, pk=pk, seller=request.user)

    # 容错：对账 locked_quantity，避免历史异常导致误判交易中
    item.reconcile_locked_quantity()
    
    # 检查是否有进行中的交易
    active_transactions = Transaction.objects.filter(
        item=item,
        status__in=['pending', 'confirmed']
    ).exists()
    
    active_exchange = TransactionExchangeItem.objects.filter(
        item=item,
        transaction__status__in=['pending', 'confirmed']
    ).exists()
    
    if active_transactions or active_exchange or item.locked_quantity > 0:
        messages.error(request, '该商品有正在进行的交易或已被锁定，无法更改状态')
        return redirect('dashboard')
    
    # 禁止已售出/已交换/已删除的商品重新上架
    if item.status in ['sold', 'exchanged', 'deleted']:
        messages.error(request, '该商品已售出或已交换，无法重新上架')
        return redirect('dashboard')

    if item.status == 'on_shelf':
        item.status = 'delisted'
        item.save(update_fields=['status'])
        messages.success(request, '商品已下架')
    else:
        if item.quantity <= 0:
            messages.error(request, '库存为0，无法上架，请先补货或编辑商品数量')
        else:
            item.status = 'on_shelf'
            item.save(update_fields=['status'])
            messages.success(request, '商品已重新上架')
    return redirect('dashboard')


@login_required
def delete_item(request, pk):
    if request.method != 'POST':
        return redirect('dashboard')
        
    item = get_object_or_404(Item, pk=pk, seller=request.user)

    # 容错：对账 locked_quantity，避免历史异常导致误判交易中
    item.reconcile_locked_quantity()
    
    # 检查是否有进行中的交易（作为主商品）
    active_transactions = Transaction.objects.filter(
        item=item,
        status__in=['pending', 'confirmed']
    ).exists()
    
    # 检查是否有进行中的交易（作为交换物品）
    active_exchange = TransactionExchangeItem.objects.filter(
        item=item,
        transaction__status__in=['pending', 'confirmed']
    ).exists()
    
    # 双重检查：如果商品被锁定（locked_quantity > 0），也禁止删除
    if active_transactions or active_exchange or item.locked_quantity > 0:
        messages.error(request, '该商品有正在进行的交易或已被锁定，无法删除')
        return redirect('dashboard')
        
    item.status = 'deleted'
    item.save(update_fields=['status'])
    messages.success(request, '商品已删除')
    return redirect('dashboard')


@login_required
def add_to_cart(request, pk):
    item = get_object_or_404(Item, pk=pk)
    if item.quantity <= 0 or item.status != 'on_shelf':
        messages.error(request, '该商品暂不可加入购物车')
        return redirect('item_detail', pk=pk)

    quantity = request.POST.get('quantity') or request.GET.get('quantity') or '1'
    try:
        quantity = max(1, int(quantity))
    except ValueError:
        quantity = 1

    quantity = min(quantity, item.quantity)

    cart_item, created = CartItem.objects.get_or_create(user=request.user, item=item)
    if created:
        cart_item.quantity = quantity
    else:
        cart_item.quantity = min(item.quantity, cart_item.quantity + quantity)
    cart_item.save(update_fields=['quantity'])
    messages.success(request, '已加入购物车')
    return redirect('cart')


@login_required
def view_cart(request):
    cart_items = CartItem.objects.filter(user=request.user).select_related('item', 'item__seller')
    sell_items = []
    exchange_items = []

    for cart_item in cart_items:
        item = cart_item.item
        if item.transaction_type in ['sell', 'both']:
            sell_items.append(cart_item)
        if item.transaction_type in ['exchange', 'both']:
            exchange_items.append(cart_item)

        if item.quantity > 0 and cart_item.quantity > item.quantity:
            cart_item.quantity = item.quantity
            cart_item.save(update_fields=['quantity'])

    sell_available = any(ci.item.is_available and ci.item.quantity >= ci.quantity for ci in sell_items)

    return render(request, 'cart.html', {
        'sell_items': sell_items,
        'exchange_items': exchange_items,
        'sell_available': sell_available,
    })

@login_required
def remove_from_cart(request, pk):
    CartItem.objects.filter(pk=pk, user=request.user).delete()
    return redirect('cart')


@login_required
def bulk_checkout(request):
    if request.method != 'POST':
        return redirect('cart')

    selected_ids = [pk for pk in request.POST.getlist('cart_item_ids') if pk]
    if not selected_ids:
        messages.error(request, '请选择至少一个可以结算的商品')
        return redirect('cart')

    quantity_map = {}
    for key, value in request.POST.items():
        if key.startswith('quantity_'):
            try:
                cart_id = int(key.split('_')[1])
                quantity_map[cart_id] = max(1, int(value))
            except (ValueError, IndexError):
                continue

    skipped_items = []
    success_items = []

    with db_transaction.atomic():
        cart_items = CartItem.objects.select_for_update().filter(
            user=request.user,
            pk__in=selected_ids,
            item__transaction_type__in=['sell', 'both']
        ).select_related('item', 'item__seller')

        # 关键：锁定商品行，避免并发结算造成超卖/丢失更新
        item_ids = list(cart_items.values_list('item_id', flat=True))
        locked_items = {
            it.pk: it
            for it in Item.objects.select_for_update().filter(pk__in=item_ids).select_related('seller')
        }

        for cart_item in cart_items:
            item = locked_items.get(cart_item.item_id) or cart_item.item
            desired_qty = quantity_map.get(cart_item.pk, cart_item.quantity)
            try:
                desired_qty = max(1, int(desired_qty))
            except (TypeError, ValueError):
                desired_qty = 1

            if item.seller == request.user or item.quantity <= 0 or item.status != 'on_shelf':
                skipped_items.append(item.name)
                continue

            desired_qty = min(desired_qty, item.quantity)
            if desired_qty <= 0:
                skipped_items.append(item.name)
                continue

            try:
                item.decrease_stock(desired_qty, 'buy')
            except ValidationError:
                skipped_items.append(item.name)
                continue

            cart_item.quantity = desired_qty
            cart_item.save(update_fields=['quantity'])

            Transaction.objects.create(
                buyer=request.user,
                seller=item.seller,
                item=item,
                quantity=desired_qty,
                transaction_type='buy'
            )
            success_items.append(cart_item.pk)

    if success_items:
        CartItem.objects.filter(pk__in=success_items).delete()

    success_count = len(success_items)
    if success_count == 0:
        messages.error(request, '所选商品目前无法结算，请刷新后再试')
        return redirect('cart')

    if skipped_items:
        messages.warning(
            request,
            f'成功提交{success_count}件商品，以下商品已下架或不可结算：{"、".join(skipped_items)}'
        )
    else:
        messages.success(request, f'成功提交{success_count}件商品订单，等待卖家确认')

    return redirect('dashboard')

@login_required
def create_order(request, pk):
    if request.method != 'POST':
        return redirect('item_detail', pk=pk)

    quantity_raw = request.POST.get('quantity', '1')
    try:
        requested_quantity = max(1, int(quantity_raw))
    except ValueError:
        requested_quantity = 1

    item = get_object_or_404(Item, pk=pk)
    if item.seller == request.user:
        messages.error(request, '不能购买自己的商品')
        return redirect('item_detail', pk=pk)

    trans_type = request.POST.get('trans_type')
    if trans_type not in ['buy', 'exchange']:
        messages.error(request, '无效的交易类型')
        return redirect('item_detail', pk=pk)

    upload_formset = ExchangeUploadFormSet(
        request.POST,
        request.FILES,
        prefix='upload',
        queryset=Item.objects.none()
    )
    candidate_items = get_user_exchange_candidates(request.user)
    selected_ids = [item_id for item_id in request.POST.getlist('exchange_items') if item_id]
    exchange_items = []

    if trans_type == 'exchange':
        has_uploads = any(form.has_changed() for form in upload_formset.forms)
        if not selected_ids and not has_uploads:
            messages.error(request, '请选择或上传至少一个交换物品')
            return redirect('item_detail', pk=pk)

        if not upload_formset.is_valid():
            messages.error(request, '上传的交换物品信息有误，请检查后再提交')
            return redirect('item_detail', pk=pk)

        valid_items = candidate_items.filter(pk__in=selected_ids)
        if valid_items.count() != len(selected_ids):
            messages.error(request, '包含无效的交换物品，请重新选择')
            return redirect('item_detail', pk=pk)

        exchange_items.extend(list(valid_items))

        for form in upload_formset:
            if not form.has_changed():
                continue
            new_item = form.save(commit=False)
            new_item.seller = request.user
            new_item.transaction_type = 'exchange'
            new_item.status = 'delisted'
            new_item.origin = 'original'
            new_item.save()
            exchange_items.append(new_item)

        if not exchange_items:
            messages.error(request, '请选择或上传至少一个交换物品')
            return redirect('item_detail', pk=pk)
    else:
        upload_formset = ExchangeUploadFormSet(prefix='upload', queryset=Item.objects.none())

    try:
        with db_transaction.atomic():
            locked_item = Item.objects.select_for_update().get(pk=item.pk)
            if locked_item.status != 'on_shelf' or locked_item.quantity <= 0:
                messages.error(request, '商品暂不可交易')
                return redirect('item_detail', pk=pk)

            if requested_quantity > locked_item.quantity:
                messages.error(request, '库存不足，当前最多可购买 %d 件' % locked_item.quantity)
                return redirect('item_detail', pk=pk)

            locked_item.decrease_stock(requested_quantity, trans_type)

            transaction = Transaction.objects.create(
                buyer=request.user,
                seller=locked_item.seller,
                item=locked_item,
                quantity=requested_quantity,
                transaction_type=trans_type
            )

            if trans_type == 'exchange':
                # selected_ids 里的 ID 都是字符串，用于判断是否为已有商品
                selected_id_set = set(selected_ids)

                for exchange_item in exchange_items:
                    # 判断是否为已有商品（通过 ID 是否在提交的列表中）
                    # 新上传的商品虽然也在 exchange_items 里，但其 ID 是刚生成的，肯定不在 request.POST 的 selected_ids 里
                    is_existing = str(exchange_item.pk) in selected_id_set

                    if is_existing:
                        # 重新锁定以防并发
                        locked_exchange_item = Item.objects.select_for_update().get(pk=exchange_item.pk)
                        
                        locked_exchange_item.lock_stock(1)
                        
                        TransactionExchangeItem.objects.create(
                            transaction=transaction,
                            item=locked_exchange_item,
                            quantity=1
                        )
                    else:
                        # 新上传的商品，直接使用（因为是新创建的，默认 quantity=1, locked=0）
                        exchange_item.lock_stock(1)
                        TransactionExchangeItem.objects.create(
                            transaction=transaction,
                            item=exchange_item,
                            quantity=1
                        )

    except ValidationError as exc:
        messages.error(request, str(exc))
        return redirect('item_detail', pk=pk)

    messages.success(request, '订单已提交，等待卖家确认')
    return redirect('dashboard')

@login_required
def dashboard(request):
    # 容错：清理“没有任何进行中锁定来源”的残留 locked_quantity，避免误显示“交易中”
    active_lock_qs = TransactionExchangeItem.objects.filter(
        item=OuterRef('pk'),
        transaction__status__in=['pending', 'confirmed'],
    )
    (
        Item.objects.filter(seller=request.user, locked_quantity__gt=0)
        .annotate(has_active_lock=Exists(active_lock_qs))
        .filter(has_active_lock=False)
        .update(locked_quantity=0)
    )

    # 排除已删除的商品，保留已交换、已售出的商品以便查看历史状态
    my_listings = Item.objects.filter(seller=request.user, origin='original') \
        .exclude(status='deleted') \
        .order_by('-created_at')
    
    my_assets = Item.objects.filter(seller=request.user, origin='acquired') \
        .exclude(status='deleted') \
        .order_by('-created_at')
        
    incoming_orders = Transaction.objects.select_related('item', 'buyer').prefetch_related('exchange_items_details__item').filter(seller=request.user).order_by('-created_at')
    my_orders = Transaction.objects.select_related('item', 'seller').prefetch_related('exchange_items_details__item').filter(buyer=request.user).order_by('-created_at')

    active_orders = (
        Transaction.objects.select_related('item', 'buyer', 'seller')
        .prefetch_related('exchange_items_details__item')
        .filter(Q(buyer=request.user) | Q(seller=request.user), status__in=['pending', 'confirmed'])
        .order_by('-created_at')
    )

    stats = {
        'active_listings': my_listings.filter(status='on_shelf', quantity__gt=0).count(),
        'delisted_listings': my_listings.filter(status='delisted').count(),
        'asset_count': my_assets.count(),
        'pending_orders': incoming_orders.filter(status='pending').count(),
        'completed_orders': Transaction.objects.filter(buyer=request.user, status='completed').count(),
        'trade_volume': Transaction.objects.filter(
            Q(buyer=request.user) | Q(seller=request.user),
            status__in=['confirmed', 'completed']
        ).aggregate(total=Sum('quantity'))['total'] or 0,
    }

    def _paginate(queryset, per_page, param_name):
        paginator = Paginator(queryset, per_page)
        page_number = request.GET.get(param_name, 1)
        try:
            page_obj = paginator.page(page_number)
        except PageNotAnInteger:
            page_obj = paginator.page(1)
        except EmptyPage:
            page_obj = paginator.page(paginator.num_pages)

        def _page_url(target_page):
            params = request.GET.copy()
            params[param_name] = str(target_page)
            return '?' + params.urlencode()

        return page_obj, _page_url

    my_listings_page, listings_url = _paginate(my_listings, 9, 'page_listings')
    my_assets_page, assets_url = _paginate(my_assets, 9, 'page_assets')
    incoming_orders_page, incoming_url = _paginate(incoming_orders, 6, 'page_incoming')
    my_orders_page, myorders_url = _paginate(my_orders, 6, 'page_myorders')
    active_orders_page, active_url = _paginate(active_orders, 6, 'page_active')

    page_links = {
        'listings_prev': listings_url(my_listings_page.previous_page_number()) if my_listings_page.has_previous() else '',
        'listings_next': listings_url(my_listings_page.next_page_number()) if my_listings_page.has_next() else '',
        'assets_prev': assets_url(my_assets_page.previous_page_number()) if my_assets_page.has_previous() else '',
        'assets_next': assets_url(my_assets_page.next_page_number()) if my_assets_page.has_next() else '',
        'incoming_prev': incoming_url(incoming_orders_page.previous_page_number()) if incoming_orders_page.has_previous() else '',
        'incoming_next': incoming_url(incoming_orders_page.next_page_number()) if incoming_orders_page.has_next() else '',
        'myorders_prev': myorders_url(my_orders_page.previous_page_number()) if my_orders_page.has_previous() else '',
        'myorders_next': myorders_url(my_orders_page.next_page_number()) if my_orders_page.has_next() else '',
        'active_prev': active_url(active_orders_page.previous_page_number()) if active_orders_page.has_previous() else '',
        'active_next': active_url(active_orders_page.next_page_number()) if active_orders_page.has_next() else '',
    }

    return render(request, 'dashboard.html', {
        'my_listings': my_listings_page,
        'my_assets': my_assets_page,
        'incoming_orders': incoming_orders_page,
        'my_orders': my_orders_page,
        'active_orders': active_orders_page,
        'stats': stats,
        'page_links': page_links,
    })

@login_required
def confirm_transaction(request, pk):
    with db_transaction.atomic():
        trans = get_object_or_404(
            Transaction.objects.select_for_update().select_related('item'),
            pk=pk,
            seller=request.user,
        )

        if trans.status == 'pending':
            trans.status = 'confirmed'
            trans.save(update_fields=['status'])

            messages.success(request, '交易已确认')

    return redirect('dashboard')

@login_required
def cancel_transaction(request, pk):
    with db_transaction.atomic():
        trans = get_object_or_404(
            Transaction.objects.select_for_update().select_related('item', 'buyer', 'seller'),
            pk=pk,
        )

        # Allow buyer to cancel if pending, seller to cancel anytime
        if request.user == trans.buyer and trans.status == 'pending':
            trans.status = 'cancelled'
            trans.save(update_fields=['status'])
        elif request.user == trans.seller:
            trans.status = 'cancelled'
            trans.save(update_fields=['status'])
        else:
            messages.error(request, '无法取消该交易')
            return redirect('dashboard')

        # 锁定商品行回滚库存
        locked_item = Item.objects.select_for_update().get(pk=trans.item_id)
        try:
            locked_item.increase_stock(trans.quantity)
        except ValidationError:
            pass

        # 交换物品回滚
        exchange_details = TransactionExchangeItem.objects.filter(transaction=trans).select_related('item')
        for detail in exchange_details:
            item = detail.item
            # 重新锁定 Item 行以防并发
            locked_exchange_item = Item.objects.select_for_update().get(pk=item.pk)
            locked_exchange_item.unlock_stock(detail.quantity)

    messages.success(request, '交易已取消')
    return redirect('dashboard')

@login_required
def complete_transaction(request, pk):
    # Usually buyer confirms receipt, or seller confirms delivery. 
    # Let's say buyer confirms completion.
    with db_transaction.atomic():
        trans = get_object_or_404(
            Transaction.objects.select_for_update().select_related('item', 'buyer', 'seller'),
            pk=pk,
            buyer=request.user,
        )

        if trans.status == 'confirmed':
            trans.status = 'completed'
            trans.save(update_fields=['status'])
            
            # 主商品：所有权转移
            clone_item_for_user(trans.item, trans.buyer, trans.quantity)
            
            # 交换物品：扣减库存并转移所有权
            exchange_details = TransactionExchangeItem.objects.filter(transaction=trans).select_related('item')
            for detail in exchange_details:
                item = detail.item
                locked_exchange_item = Item.objects.select_for_update().get(pk=item.pk)
                
                # 1. 解锁库存
                locked_exchange_item.unlock_stock(detail.quantity)
                # 2. 永久扣减库存
                locked_exchange_item.decrease_stock(detail.quantity, 'exchange')
                
                # 3. 给卖家创建新物品
                clone_item_for_user(locked_exchange_item, trans.seller, detail.quantity)
                
            messages.success(request, '交易已完成')

    return redirect('dashboard')


@login_required
def start_chat(request, item_id):
    item = get_object_or_404(Item, pk=item_id)
    if item.seller == request.user:
        messages.info(request, '这是你发布的商品，买家会从对话栏联系你')
        return redirect('chat_inbox')

    conversation, created = get_or_create_conversation_pair(request.user, item.seller)

    # 新建会话时自动附带商品卡片，便于卖家查看来源商品
    if created:
        Message.objects.create(
            conversation=conversation,
            sender=request.user,
            message_type='item',
            item=item,
            content=item.name,
        )

    return redirect('chat_thread', pk=conversation.pk)


@login_required
def chat_inbox(request):
    conversations = Conversation.objects.filter(
        Q(user_a=request.user) | Q(user_b=request.user)
    ).annotate(
        last_message_at=Max('messages__created_at'),
        unread_count=Count('messages', filter=Q(messages__is_read=False) & ~Q(messages__sender=request.user))
    ).order_by('-last_message_at', '-created_at').prefetch_related('messages__sender', 'messages__item')

    active_conversation = conversations.first()
    messages_qs = active_conversation.messages.select_related('sender', 'item') if active_conversation else []

    if active_conversation:
        active_conversation.messages.filter(is_read=False).exclude(sender=request.user).update(is_read=True)

    # 获取对方用户的在售商品（用于发送商品卡片）
    other_user = None
    if active_conversation:
        other_user = active_conversation.user_b if active_conversation.user_a == request.user else active_conversation.user_a
    other_items = Item.objects.filter(
        seller=other_user,
        status='on_shelf',
        quantity__gt=0,
    ).order_by('-created_at') if other_user else Item.objects.none()

    return render(request, 'chat.html', {
        'conversations': conversations,
        'active_conversation': active_conversation,
        'chat_messages': messages_qs,
        'other_items': other_items,
    })


@login_required
def chat_thread(request, pk):
    conversation = get_object_or_404(
        Conversation.objects.select_related('user_a', 'user_b'),
        pk=pk
    )

    if request.user not in [conversation.user_a, conversation.user_b]:
        messages.error(request, '无权访问该对话')
        return redirect('chat_inbox')

    if request.method == 'POST':
        item_card_id = request.POST.get('item_card_id')
        content = (request.POST.get('content') or '').strip()

        if not item_card_id and not content:
            messages.error(request, '消息内容不能为空')
            return redirect('chat_thread', pk=conversation.pk)

        # 支持同一次提交同时发送：商品卡片 + 文本
        with db_transaction.atomic():
            if item_card_id:
                other_user = conversation.user_b if conversation.user_a == request.user else conversation.user_a
                item_obj = get_object_or_404(
                    Item,
                    pk=item_card_id,
                    seller=other_user,  # 校验必须是对方拥有的商品
                    status='on_shelf',
                    quantity__gt=0,
                )
                Message.objects.create(
                    conversation=conversation,
                    sender=request.user,
                    message_type='item',
                    item=item_obj,
                    content=item_obj.name,
                )

            if content:
                Message.objects.create(
                    conversation=conversation,
                    sender=request.user,
                    message_type='text',
                    content=content,
                )

        return redirect('chat_thread', pk=conversation.pk)

    conversations = Conversation.objects.filter(
        Q(user_a=request.user) | Q(user_b=request.user)
    ).annotate(
        last_message_at=Max('messages__created_at'),
        unread_count=Count('messages', filter=Q(messages__is_read=False) & ~Q(messages__sender=request.user))
    ).order_by('-last_message_at', '-created_at').prefetch_related('messages__sender', 'messages__item')

    messages_qs = conversation.messages.select_related('sender', 'item')

    conversation.messages.filter(is_read=False).exclude(sender=request.user).update(is_read=True)

    # 获取对方用户的在售商品（用于发送商品卡片）
    other_user = conversation.user_b if conversation.user_a == request.user else conversation.user_a
    other_items = Item.objects.filter(
        seller=other_user,
        status='on_shelf',
        quantity__gt=0,
    ).order_by('-created_at')

    return render(request, 'chat.html', {
        'conversations': conversations,
        'active_conversation': conversation,
        'chat_messages': messages_qs,
        'other_items': other_items,
    })


@login_required
def chat_poll(request, pk):
    """
    轮询接口：
    1. 获取当前对话的新消息。
    2. 获取用户所有对话列表的未读红点状态。
    """
    # 1. 获取当前对话对象
    current_conversation = get_object_or_404(
        Conversation.objects.select_related('user_a', 'user_b'),
        pk=pk
    )

    if request.user not in [current_conversation.user_a, current_conversation.user_b]:
        return JsonResponse({'error': 'forbidden'}, status=403)

    # 2. 处理当前对话的新消息
    try:
        last_id = int(request.GET.get('last_id', 0))
    except (TypeError, ValueError):
        last_id = 0

    new_messages = list(
        current_conversation.messages.filter(pk__gt=last_id)
        .select_related('sender', 'item')
        .values(
            'id', 'sender__username', 'sender_id', 'content', 'created_at', 'is_read',
            'message_type', 'item_id', 'item__name', 'item__price', 'item__image'
        ).order_by('created_at')
    )

    # 标记当前对话已读（仅标记对方发的）
    current_conversation.messages.filter(pk__gt=last_id, is_read=False).exclude(sender=request.user).update(is_read=True)

    # 格式化消息
    for msg in new_messages:
        msg['is_me'] = msg['sender_id'] == request.user.id
        msg['created_at_fmt'] = msg['created_at'].strftime('%m-%d %H:%M')
        msg['item_name'] = msg.get('item__name')
        msg['item_price'] = msg.get('item__price')
        image_path = msg.get('item__image')
        msg['item_image_url'] = f"{settings.MEDIA_URL}{image_path}" if image_path else ''

    # 3. 获取侧边栏所有对话的未读计数、最新消息内容和时间（用于红点和摘要实时更新）
    sidebar_stats = []
    last_msg_qs = Message.objects.filter(conversation=OuterRef('pk')).order_by('-created_at')
    sidebar_convos = (
        Conversation.objects.filter(Q(user_a=request.user) | Q(user_b=request.user))
        .annotate(
            unread_count=Count('messages', filter=Q(messages__is_read=False) & ~Q(messages__sender=request.user)),
            last_msg_type=Subquery(last_msg_qs.values('message_type')[:1]),
            last_msg_content=Subquery(last_msg_qs.values('content')[:1]),
            last_msg_item_name=Subquery(last_msg_qs.values('item__name')[:1]),
            last_msg_created_at=Subquery(last_msg_qs.values('created_at')[:1]),
        )
    )

    for convo in sidebar_convos:
        if convo.last_msg_created_at:
            if convo.last_msg_type == 'item' and convo.last_msg_item_name:
                last_msg_content = f"[商品卡片] {convo.last_msg_item_name}"
            else:
                last_msg_content = (convo.last_msg_content or '')[:28]
            last_msg_time = convo.last_msg_created_at.strftime('%m-%d %H:%M')
        else:
            last_msg_content = ''
            last_msg_time = convo.created_at.strftime('%m-%d %H:%M')

        sidebar_stats.append({
            'id': convo.id,
            'unread_count': convo.unread_count,
            'last_msg_content': last_msg_content,
            'last_msg_time': last_msg_time,
        })

    return JsonResponse({
        'messages': new_messages,
        'sidebar': sidebar_stats,
    })


@login_required
def chat_other_items(request, pk):
    """返回当前对话另一方用户的在售商品列表（用于前端选择/展示）。"""
    conversation = get_object_or_404(
        Conversation.objects.select_related('user_a', 'user_b'),
        pk=pk
    )

    if request.user not in [conversation.user_a, conversation.user_b]:
        return JsonResponse({'error': 'forbidden'}, status=403)

    other_user = conversation.user_b if conversation.user_a == request.user else conversation.user_a

    queryset = Item.objects.filter(
        seller=other_user,
        status='on_shelf',
        quantity__gt=0,
    ).order_by('-created_at')

    trade_filter = request.GET.get('trans_type')
    if trade_filter == 'sell':
        queryset = queryset.filter(transaction_type__in=['sell', 'both'])
    elif trade_filter == 'exchange':
        queryset = queryset.exclude(transaction_type='sell')

    items = list(
        queryset.values(
            'id',
            'name',
            'price',
            'transaction_type',
            'quantity',
            'created_at',
        )
    )
    for item in items:
        created_at = item.get('created_at')
        item['created_at_fmt'] = created_at.strftime('%m-%d %H:%M') if created_at else ''

    return JsonResponse({
        'user': {
            'id': other_user.id,
            'username': other_user.username,
        },
        'items': items,
    })

from django.views.generic import ListView
from .models import Item
from django.db.models import Q, Count

class SearchView(ListView):
    model = Item
    template_name = 'search.html'
    context_object_name = 'items'
    paginate_by = 12

    def get_queryset(self):
        queryset = Item.objects.filter(status='on_shelf', quantity__gt=0)
        query = self.request.GET.get('q')
        if query:
            queryset = queryset.filter(Q(name__icontains=query) | Q(description__icontains=query))
        trade_filter = self.request.GET.get('trans_type')
        if trade_filter == 'sell':
            queryset = queryset.filter(transaction_type__in=['sell', 'both'])
        elif trade_filter == 'exchange':
            queryset = queryset.exclude(transaction_type='sell')
        sort = self.request.GET.get('sort')
        if sort == 'price_asc':
            queryset = queryset.order_by('price')
        elif sort == 'price_desc':
            queryset = queryset.order_by('-price')
        elif sort == 'sales':
            queryset = queryset.annotate(
                sales_count=Count('transactions', filter=Q(transactions__status__in=['confirmed', 'completed']))
            ).order_by('-sales_count', '-created_at')
        else:
            queryset = queryset.order_by('-created_at')
        return queryset.select_related('seller')

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context['filters'] = {
            'q': self.request.GET.get('q', ''),
            'sort': self.request.GET.get('sort', ''),
            'trans_type': self.request.GET.get('trans_type', ''),
        }
        return context