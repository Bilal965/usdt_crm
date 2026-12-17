from pathlib import Path
from django import forms
from django.conf import settings
from .models import ImportBatch


class ExcelUploadForm(forms.ModelForm):
    class Meta:
        model = ImportBatch
        fields = ['file_type', 'original_file']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['file_type'].widget.attrs.setdefault('class', 'form-select')
        self.fields['original_file'].widget.attrs.setdefault('class', 'form-control')
        self.fields['original_file'].widget.attrs['accept'] = '.xlsx,.xlsm,.xls'

    def clean_original_file(self):
        uploaded = self.cleaned_data['original_file']
        ext = Path(uploaded.name).suffix.lower()
        if ext not in settings.ALLOWED_EXCEL_EXTENSIONS:
            raise forms.ValidationError('Only Excel files (.xlsx, .xlsm, .xls) are allowed.')
        max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
        if uploaded.size > max_bytes:
            raise forms.ValidationError(f'File size exceeds {settings.MAX_UPLOAD_SIZE_MB} MB limit.')
        return uploaded
