from django.db import models


class DownloadHistory(models.Model):

    file_name = models.CharField(max_length=300)

    file_size = models.CharField(max_length=50)

    # size in raw bytes too, so storage-usage / analytics don't have to re-parse strings
    file_size_bytes = models.BigIntegerField(default=0)

    platform = models.CharField(max_length=50)

    # absolute path of the saved file on disk (blank if it no longer exists / was deleted)
    file_path = models.CharField(max_length=500, blank=True, default="")

    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return self.file_name


class AppSettings(models.Model):
    """
    Single-row table holding app-wide preferences (default quality, theme).
    Use AppSettings.load() to always get/create that one row.
    """

    THEME_CHOICES = [
        ("dark", "Dark"),
        ("light", "Light"),
    ]

    QUALITY_CHOICES = [
        ("best", "Best"),
        ("1080", "1080p"),
        ("720", "720p"),
        ("360", "360p"),
    ]

    default_quality = models.CharField(max_length=10, choices=QUALITY_CHOICES, default="best")
    theme = models.CharField(max_length=10, choices=THEME_CHOICES, default="dark")

    class Meta:
        verbose_name = "App Settings"
        verbose_name_plural = "App Settings"

    def __str__(self):
        return "App Settings"

    @classmethod
    def load(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj
