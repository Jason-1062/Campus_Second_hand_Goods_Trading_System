from django.db.models import Q

from .models import Item, Transaction


def get_user_listing_exchange_items(user):
    """Items the user is currently listing that can be offered for exchange."""
    if not user.is_authenticated:
        return Item.objects.none()
    return Item.objects.filter(
        seller=user,
        status__in=['on_shelf', 'delisted'],
        quantity__gt=0,
        transaction_type__in=['sell', 'exchange', 'both'],
        origin='original'  # 只包括用户自己发布的商品，不包括购买来的商品
    ).exclude(exchange_transactions__transaction__status__in=['pending', 'confirmed'])


def get_user_purchased_items(user):
    """Items the user previously bought that can be reused for exchange."""
    if not user.is_authenticated:
        return Item.objects.none()
    # 交易完成后会将商品克隆到买家名下（origin='acquired'）。
    # 交换候选应来自用户“拥有的物品”，而不是交易记录里的原始上架商品。
    return Item.objects.filter(
        seller=user,
        origin='acquired',
        quantity__gt=0,
    ).exclude(status__in=['sold', 'exchanged', 'deleted']) \
     .exclude(exchange_transactions__transaction__status__in=['pending', 'confirmed'])


def get_user_exchange_candidates(user):
    """Union of listings and purchased items available for exchange."""
    if not user.is_authenticated:
        return Item.objects.none()

    listing_filter = Q(
        status__in=['on_shelf', 'delisted'],
        transaction_type__in=['sell', 'exchange', 'both'],
    )
    purchased_filter = Q(origin='acquired') & ~Q(status__in=['sold', 'exchanged', 'deleted'])

    return (
        Item.objects.filter(seller=user, quantity__gt=0)
        .filter(listing_filter | purchased_filter)
        .exclude(exchange_transactions__transaction__status__in=['pending', 'confirmed'])
        .distinct()
    )


def clone_item_for_user(source_item, new_owner, quantity=1, status='delisted'):
    """Duplicate an item to a new owner after transaction completion."""
    if quantity <= 0:
        quantity = 1
    clone = Item.objects.create(
        seller=new_owner,
        name=source_item.name,
        description=source_item.description,
        price=source_item.price,
        quantity=quantity,
        transaction_type=source_item.transaction_type,
        status=status,
        origin='acquired'
    )
    if source_item.image:
        clone.image = source_item.image
        clone.save(update_fields=['image'])
    return clone
