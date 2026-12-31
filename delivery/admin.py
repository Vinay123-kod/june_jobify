# pyrefly: ignore[missing-import]
from django.contrib import admin

# pyrefly: ignore[missing-import]
from .models import Customer, JobNotification, AppliedJob, SavedJob

# Register your models here.
admin.site.register(Customer)
admin.site.register(JobNotification)
admin.site.register(SavedJob)
admin.site.register(AppliedJob)