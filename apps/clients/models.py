from django.db import models


class Client(models.Model):
    name = models.CharField(max_length=200, unique=True, db_index=True)
    client_code = models.CharField(max_length=64, blank=True, db_index=True)
    contact_person = models.CharField(max_length=150, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    internal_notes = models.TextField(blank=True, help_text='Internal CRM notes; excluded from client-facing statements.')
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['name']

    def __str__(self) -> str:
        if self.client_code:
            return f'{self.name} ({self.client_code})'
        return self.name
