from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import User, Item, Transaction
from .utils import get_user_exchange_candidates

class UserRegisterForm(UserCreationForm):
    class Meta:
        model = User
        fields = ['username', 'school', 'student_id', 'phone', 'role']

class ItemForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = ['name', 'description', 'price', 'quantity', 'image', 'transaction_type']


class ItemUpdateForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = ['description', 'price', 'quantity']
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'price': forms.NumberInput(attrs={'min': '0', 'step': '0.01'}),
            'quantity': forms.NumberInput(attrs={'min': '0'}),
        }
        help_texts = {
            'description': '如需更改标题或图片，请复制发布新商品。',
            'price': '调整价格后立即生效。',
            'quantity': '数量大于0时会自动重新上架。',
        }

class TransactionForm(forms.ModelForm):
    class Meta:
        model = Transaction
        fields = ['exchange_items']

    def __init__(self, user=None, *args, **kwargs):
        super().__init__(*args, **kwargs)
        queryset = get_user_exchange_candidates(user) if user else Item.objects.none()
        self.fields['exchange_items'].queryset = queryset
        self.fields['exchange_items'].required = False
        self.fields['exchange_items'].help_text = '可多选多个交换物品'


class ExchangeUploadItemForm(forms.ModelForm):
    class Meta:
        model = Item
        fields = ['name', 'description', 'price', 'quantity', 'image']
        widgets = {
            'name': forms.TextInput(attrs={'class': 'form-control', 'placeholder': '商品名称'}),
            'description': forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': '商品描述'}),
            'price': forms.NumberInput(attrs={'class': 'form-control', 'min': '0', 'step': '0.01'}),
            'quantity': forms.NumberInput(attrs={'class': 'form-control', 'min': '1'}),
            'image': forms.ClearableFileInput(attrs={'class': 'form-control'}),
        }
