from django.contrib import admin
from .models import DownloadHistory, AppSettings


@admin.register(DownloadHistory)
class DownloadHistoryAdmin(admin.ModelAdmin):
    list_display = ("file_name", "platform", "file_size", "created_at")
    list_filter = ("platform", "created_at")
    search_fields = ("file_name",)
    ordering = ("-id",)


@admin.register(AppSettings)
class AppSettingsAdmin(admin.ModelAdmin):
    list_display = ("default_quality", "theme")
