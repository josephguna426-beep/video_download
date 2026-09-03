from django.urls import path
from .views import *

urlpatterns = [
    path('', dashboard, name='dashboard'),
    path('youtube/', youtube_download, name='youtube'),
    path('instagram/', instagram_download, name='instagram'),
    path('audio/', audio_download, name='audio'),
    path('history/', download_history, name='history'),
    path('download/<int:id>/', download_file, name='download_file'),
    path('clear-history/', clear_history, name='clear_history'),
    path('delete-history/<int:id>/', delete_history, name='delete_history'),
    path('delete-file/<int:id>/', delete_file_only, name='delete_file_only'),
    path('video-info/', video_info, name='video_info'),
    path('progress/<str:token>/', progress_stream, name='progress_stream'),

    path('analytics/', analytics, name='analytics'),
    path('settings/', app_settings_view, name='app_settings'),
    path('set-theme/', set_theme, name='set_theme'),


    path('export/csv/', export_csv, name='export_csv'),
    path('export/excel/', export_excel, name='export_excel'),
    path('export/pdf/', export_pdf, name='export_pdf'),
]
