from django.shortcuts import render
from django.conf import settings
import yt_dlp
import os


def dashboard(request):
    return render(request, "downloader/dashboard.html")


def youtube_download(request):
    message = ""
    error = ""

    if request.method == "POST":
        url = request.POST.get("url")
        quality = request.POST.get("quality")
        choice = request.POST.get("choice")

        try:
            if choice == "video":
                save_path = os.path.join(settings.MEDIA_ROOT, "youtube_videos", "%(title)s.%(ext)s")

                if quality == "360":
                    video_format = "bestvideo[height<=360]+bestaudio/best[height<=360]"
                elif quality == "720":
                    video_format = "bestvideo[height<=720]+bestaudio/best[height<=720]"
                elif quality == "1080":
                    video_format = "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
                else:
                    video_format = "bestvideo+bestaudio/best"

                options = {
                    "format": video_format,
                    "outtmpl": save_path,
                    "merge_output_format": "mp4",
                }

            else:
                save_path = os.path.join(settings.MEDIA_ROOT, "audio", "%(title)s.%(ext)s")

                options = {
                    "format": "bestaudio/best",
                    "outtmpl": save_path,
                    "postprocessors": [{
                        "key": "FFmpegExtractAudio",
                        "preferredcodec": "mp3",
                        "preferredquality": "192",
                    }],
                }

            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])

            message = "YouTube download completed successfully!"

        except:
            error = "YouTube download failed. Check the URL."

    return render(request, "downloader/youtube.html", {
        "message": message,
        "error": error
    })


def instagram_download(request):
    message = ""
    error = ""

    if request.method == "POST":
        url = request.POST.get("url")

        try:
            save_path = os.path.join(settings.MEDIA_ROOT, "instagram_videos", "%(title)s.%(ext)s")

            options = {
                "format": "best",
                "outtmpl": save_path,
            }

            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])

            message = "Instagram download completed successfully!"

        except:
            error = "Instagram download failed. Use public reel/video URL."

    return render(request, "downloader/instagram.html", {
        "message": message,
        "error": error
    })

def audio_download(request):

    message = ""
    error = ""

    if request.method == "POST":

        url = request.POST.get("url")
        audio_quality = request.POST.get("audio_quality")

        try:

            save_path = os.path.join(
                settings.MEDIA_ROOT,
                "audio",
                "%(title)s.%(ext)s"
            )

            options = {
                "format": "bestaudio/best",

                "outtmpl": save_path,

                "postprocessors": [{
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                    "preferredquality": audio_quality,
                }],
            }

            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.download([url])

            message = "Audio converted successfully!"

        except:
            error = "Audio conversion failed."

    return render(
        request,
        "downloader/audio.html",
        {
            "message": message,
            "error": error
        }
    )