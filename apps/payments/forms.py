from django import forms
from apps.clients.models import Client
from .models import PaymentRecord


class PaymentRecordForm(forms.ModelForm):
    class Meta:
        model = PaymentRecord
        fields = [
            'client',
            'client_name_raw',
            'payment_datetime',
            'fintech_company',
            'reference_number',
            'payment_amount',
            'payment_status',
            'bank_details',
            'remarks',
        ]
        widgets = {
            'payment_datetime': forms.DateTimeInput(attrs={'type': 'datetime-local'}, format='%Y-%m-%dT%H:%M'),
            'bank_details': forms.Textarea(attrs={'rows': 2}),
            'remarks': forms.Textarea(attrs={'rows': 2}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['client'].queryset = Client.objects.filter(is_active=True).order_by('name')
        self.fields['payment_datetime'].input_formats = ['%Y-%m-%dT%H:%M', '%Y-%m-%d %H:%M:%S', '%Y-%m-%d %H:%M']
        for field in self.fields.values():
            field.widget.attrs.setdefault('class', 'form-control')

    def clean(self):
        cleaned = super().clean()
        if cleaned.get('client') and not cleaned.get('client_name_raw'):
            cleaned['client_name_raw'] = cleaned['client'].name
        return cleaned
