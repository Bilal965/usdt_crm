from decimal import Decimal
from django import forms
from apps.clients.models import Client
from .models import UsdtSale


class UsdtSaleForm(forms.ModelForm):
    class Meta:
        model = UsdtSale
        fields = [
            'client',
            'client_name_raw',
            'client_identifier',
            'transaction_date',
            'usdt_quantity',
            'selling_rate',
            'total_amount',
            'reference_number',
            'fintech_company',
            'payment_status',
            'remarks',
        ]
        widgets = {
            'transaction_date': forms.DateInput(attrs={'type': 'date'}),
            'remarks': forms.Textarea(attrs={'rows': 2}),
        }
        labels = {
            'usdt_quantity': 'CRYPPY Quantity',
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['client'].queryset = Client.objects.filter(is_active=True).order_by('name')
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')

    def clean(self):
        cleaned = super().clean()
        qty = cleaned.get('usdt_quantity')
        rate = cleaned.get('selling_rate')
        total = cleaned.get('total_amount')
        if total is None and qty is not None and rate is not None:
            cleaned['total_amount'] = (qty * rate).quantize(Decimal('0.01'))
        if cleaned.get('client') and not cleaned.get('client_name_raw'):
            cleaned['client_name_raw'] = cleaned['client'].name
        return cleaned
