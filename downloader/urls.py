from django.urls import path
from .views import *

urlpatterns = [
    path('', dashboard, name='dashboard'),
    path('youtube/', youtube_download, name='youtube'),
    path('instagram/', instagram_download, name='instagram'),
    path('audio/', audio_download, name='audio'),
]