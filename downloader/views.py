import os
import io
import csv
import json
import time
import glob
import shutil
import threading
from datetime import timedelta

from django.shortcuts import render, redirect
from django.contrib.auth.decorators import login_required
from django.http import FileResponse, JsonResponse, StreamingHttpResponse, HttpResponse, Http404
from django.conf import settings
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from django.contrib.auth.decorators import login_required
from django.db.models.functions import TruncWeek, TruncMonth, TruncDay
from django.db.models import Count, Sum
from django.utils import timezone

from .models import DownloadHistory, AppSettings
import yt_dlp

# COOKIES (needed because Instagram / YouTube now block many anonymous requests)
# Export cookies from your logged-in browser (e.g. using the "Get cookies.txt LOCALLY"
# extension) and save the file as cookies.txt in the project root (same folder as manage.py).
COOKIES_FILE = os.path.join(settings.BASE_DIR, "cookies.txt")

# Where downloaded files actually live on disk, per platform.
MEDIA_DIRS = {
    "YouTube":   os.path.join(settings.MEDIA_ROOT, "youtube_videos"),
    "Instagram": os.path.join(settings.MEDIA_ROOT, "instagram_videos"),
    "Audio":     os.path.join(settings.MEDIA_ROOT, "audio"),
}


def get_cookies_option():
    """Return yt-dlp options dict with cookiefile set, only if the file exists."""
    if os.path.exists(COOKIES_FILE):
        return {"cookiefile": COOKIES_FILE}
    return {}


# ─── HELPERS ──────────────────────────────────────────────────────────────

def convert_size(size_bytes):
    if not size_bytes:
        return "Unknown"
    size_bytes = int(size_bytes)
    if size_bytes < 1024:
        return f"{size_bytes} B"
    elif size_bytes < 1024 * 1024:
        return f"{size_bytes / 1024:.2f} KB"
    elif size_bytes < 1024 * 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.2f} MB"
    else:
        return f"{size_bytes / (1024 * 1024 * 1024):.2f} GB"


def format_duration(seconds):
    if not seconds:
        return "Unknown"
    seconds = int(seconds)
    h = seconds // 3600
    m = (seconds % 3600) // 60
    s = seconds % 60
    if h:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m}:{s:02d}"


def safe_filename(title):
    return "".join(c for c in title if c.isalnum() or c in " _-").strip()


def get_storage_usage():
    """Total bytes used by downloaded files, broken down per platform."""
    breakdown = {}
    total = 0
    for platform, folder in MEDIA_DIRS.items():
        size = 0
        if os.path.isdir(folder):
            for f in glob.glob(os.path.join(folder, "*")):
                if os.path.isfile(f):
                    size += os.path.getsize(f)
        breakdown[platform] = {"bytes": size, "readable": convert_size(size)}
        total += size

    disk = shutil.disk_usage(settings.MEDIA_ROOT if os.path.isdir(settings.MEDIA_ROOT) else settings.BASE_DIR)
    return {
        "total_bytes": total,
        "total_readable": convert_size(total),
        "breakdown": breakdown,
        "disk_total": convert_size(disk.total),
        "disk_free": convert_size(disk.free),
    }


def save_download_record(title, ext, platform, tmp_file):
    """Move a downloaded temp file into permanent media storage and log it."""
    folder = MEDIA_DIRS[platform]
    os.makedirs(folder, exist_ok=True)

    filename = f"{safe_filename(title)}.{ext}"
    dest = os.path.join(folder, filename)

    # avoid clobbering an existing file with the same name
    base, extension = os.path.splitext(dest)
    counter = 1
    while os.path.exists(dest):
        dest = f"{base}_{counter}{extension}"
        counter += 1

    shutil.move(tmp_file, dest)
    filesize = os.path.getsize(dest)

    DownloadHistory.objects.create(
        file_name=os.path.basename(dest),
        file_size=convert_size(filesize),
        file_size_bytes=filesize,
        platform=platform,
        file_path=dest,
    )
    return dest, filesize, os.path.basename(dest)


# ─── DASHBOARD ──────────────────────────────────────────────────────────

@login_required
@login_required
def dashboard(request):
    youtube_count   = DownloadHistory.objects.filter(platform="YouTube").count()
    instagram_count = DownloadHistory.objects.filter(platform="Instagram").count()
    audio_count     = DownloadHistory.objects.filter(platform="Audio").count()
    history         = DownloadHistory.objects.all().order_by("-id")[:5]

    week_ago = timezone.now() - timedelta(days=7)
    recent_qs = DownloadHistory.objects.filter(created_at__gte=week_ago)

    return render(request, "downloader/dashboard.html", {
        "active_page":     "dashboard",
        "youtube_count":   youtube_count,
        "instagram_count": instagram_count,
        "audio_count":     audio_count,
        "history":         history,
        "storage":         get_storage_usage(),
        "downloads_this_week": recent_qs.count(),
    })


# ─── VIDEO INFO (AJAX) ────────────────────────────────────────────────────

@login_required
@login_required
def video_info(request):
    url = request.GET.get("url", "").strip()
    if not url:
        return JsonResponse({"error": "No URL provided"}, status=400)

    try:
        options = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
        }
        options.update(get_cookies_option())
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(url, download=False)

        filesize = None
        formats = info.get("formats", [])
        if formats:
            best = formats[-1]
            filesize = best.get("filesize") or best.get("filesize_approx")
        if not filesize:
            filesize = info.get("filesize") or info.get("filesize_approx")

        thumbnail = info.get("thumbnail", "")
        thumbs = info.get("thumbnails", [])
        if thumbs:
            for t in reversed(thumbs):
                if t.get("url"):
                    thumbnail = t["url"]
                    break

        return JsonResponse({
            "title":         info.get("title", "Unknown title"),
            "thumbnail":     thumbnail,
            "duration":      format_duration(info.get("duration")),
            "duration_secs": info.get("duration", 0),
            "uploader":      info.get("uploader") or info.get("channel", "Unknown"),
            "filesize":      convert_size(filesize) if filesize else "Estimating…",
            "filesize_bytes": filesize or 0,
            "view_count":    info.get("view_count", 0),
            "upload_date":   info.get("upload_date", ""),
            "description":   (info.get("description") or "")[:120],
        })

    except Exception as e:
        return JsonResponse({"error": str(e)}, status=400)


# ─── PROGRESS STORE ─────────────────────────────────────────────────────

_progress_store = {}
_progress_lock  = threading.Lock()


def _make_progress_hook(token):
    def hook(d):
        with _progress_lock:
            if d["status"] == "downloading":
                raw = d.get("_percent_str", "0%").strip()
                try:
                    pct = float(raw.replace("%", ""))
                except ValueError:
                    pct = 0
                _progress_store[token] = {
                    "percent": round(pct, 1),
                    "speed":   d.get("_speed_str", "").strip(),
                    "eta":     d.get("_eta_str", "").strip(),
                    "downloaded": d.get("downloaded_bytes", 0),
                    "total":      d.get("total_bytes") or d.get("total_bytes_estimate", 0),
                    "done":    False,
                    "error":   "",
                }
            elif d["status"] == "finished":
                _progress_store[token] = {
                    "percent": 100,
                    "speed":   "",
                    "eta":     "0s",
                    "downloaded": d.get("downloaded_bytes", 0),
                    "total":      d.get("downloaded_bytes", 0),
                    "done":    True,
                    "error":   "",
                }
            elif d["status"] == "error":
                _progress_store[token] = {
                    "percent": 0, "speed": "", "eta": "",
                    "downloaded": 0, "total": 0,
                    "done": True, "error": "Download error",
                }
    return hook


@login_required
@login_required
def progress_stream(request, token):
    def event_stream():
        last_pct = -1
        timeout  = 300
        start    = time.time()
        while time.time() - start < timeout:
            with _progress_lock:
                state = dict(_progress_store.get(token, {}))
            pct  = state.get("percent", 0)
            done = state.get("done", False)
            err  = state.get("error", "")
            if pct != last_pct or done or err:
                last_pct = pct
                yield f"data: {json.dumps(state)}\n\n"
            if done or err:
                break
            time.sleep(0.4)
        with _progress_lock:
            _progress_store.pop(token, None)

    response = StreamingHttpResponse(event_stream(), content_type="text/event-stream")
    response["Cache-Control"] = "no-cache"
    response["X-Accel-Buffering"] = "no"
    return response


# ─── DOWNLOAD (shared runner) ───────────────────────────────────────────

def _run_download(request, template, platform, ydl_options_builder, out_prefix, ext_for_filename=None):
    """
    Shared flow for youtube/instagram/audio downloads:
    run yt-dlp into a temp dir, then move the result into permanent media
    storage (so it shows up in storage usage / analytics and can later be
    deleted for real), log a DownloadHistory row, and stream it back.
    """
    import tempfile

    error = ""
    if request.method == "POST":
        url   = request.POST.get("url")
        token = request.POST.get("progress_token", "")

        try:
            tmp_dir  = tempfile.mkdtemp()
            out_tmpl = os.path.join(tmp_dir, f"{out_prefix}.%(ext)s")

            if token:
                with _progress_lock:
                    _progress_store[token] = {"percent": 0, "speed": "", "eta": "", "downloaded": 0, "total": 0, "done": False, "error": ""}

            options = ydl_options_builder(out_tmpl, request)
            options.update(get_cookies_option())
            if token:
                options["progress_hooks"] = [_make_progress_hook(token)]

            with yt_dlp.YoutubeDL(options) as ydl:
                info  = ydl.extract_info(url, download=True)
                title = info.get("title", out_prefix)

            matches = glob.glob(os.path.join(tmp_dir, f"{out_prefix}.*"))
            if ext_for_filename:
                # prefer the expected final extension (e.g. mp3 after ffmpeg postprocessing)
                preferred = [m for m in matches if m.endswith(f".{ext_for_filename}")]
                if preferred:
                    matches = preferred
            if not matches:
                raise FileNotFoundError("yt-dlp produced no output file")

            tmp_file = matches[0]
            ext = ext_for_filename or tmp_file.rsplit(".", 1)[-1]

            dest, filesize, filename = save_download_record(title, ext, platform, tmp_file)
            shutil.rmtree(tmp_dir, ignore_errors=True)

            content_type = "audio/mpeg" if platform == "Audio" else "video/mp4"
            response = FileResponse(
                open(dest, "rb"),
                content_type=content_type,
                as_attachment=True,
                filename=filename,
            )
            response["Content-Length"] = filesize
            response.set_cookie("download_ready", "1", max_age=60)
            return response

        except yt_dlp.utils.DownloadError as e:
            error = f"Download failed: {str(e)}"
            if token:
                with _progress_lock:
                    _progress_store[token] = {"percent": 0, "speed": "", "eta": "", "downloaded": 0, "total": 0, "done": True, "error": str(e)}
        except FileNotFoundError as e:
            error = str(e)
        except Exception as e:
            error = f"Unexpected error: {str(e)}"

    app_settings = AppSettings.load()
    return render(request, template, {"error": error, "default_quality": app_settings.default_quality})


# ─── YOUTUBE ────────────────────────────────────────────────────────────

@login_required
@login_required
def youtube_download(request):
    def build_options(out_tmpl, req):
        quality = req.POST.get("quality", "best")
        if quality == "360":
            video_format = "bestvideo[height<=360]+bestaudio/best[height<=360]"
        elif quality == "720":
            video_format = "bestvideo[height<=720]+bestaudio/best[height<=720]"
        elif quality == "1080":
            video_format = "bestvideo[height<=1080]+bestaudio/best[height<=1080]"
        else:
            video_format = "bestvideo+bestaudio/best"
        return {
            "format":              video_format,
            "outtmpl":             out_tmpl,
            "merge_output_format": "mp4",
            "quiet":               True,
            "no_warnings":         True,
        }

    return _run_download(request, "downloader/youtube.html", "YouTube", build_options, "video", ext_for_filename="mp4")


# ─── INSTAGRAM ──────────────────────────────────────────────────────────

@login_required
@login_required
def instagram_download(request):
    def build_options(out_tmpl, req):
        return {
            "format":      "best",
            "outtmpl":     out_tmpl,
            "quiet":       True,
            "no_warnings": True,
        }

    return _run_download(request, "downloader/instagram.html", "Instagram", build_options, "video", ext_for_filename="mp4")


# ─── AUDIO ──────────────────────────────────────────────────────────────

@login_required
@login_required
def audio_download(request):
    def build_options(out_tmpl, req):
        audio_quality = req.POST.get("audio_quality", "192")
        return {
            "format":      "bestaudio/best",
            "outtmpl":     out_tmpl,
            "quiet":       True,
            "no_warnings": True,
            "postprocessors": [{
                "key":              "FFmpegExtractAudio",
                "preferredcodec":   "mp3",
                "preferredquality": audio_quality,
            }],
        }

    return _run_download(request, "downloader/audio.html", "Audio", build_options, "audio", ext_for_filename="mp3")


# ─── HISTORY ────────────────────────────────────────────────────────────

@login_required
def download_history(request):
    search  = request.GET.get("search", "")
    history = DownloadHistory.objects.all().order_by("-id")
    if search:
        history = history.filter(file_name__icontains=search)

    return render(request, "downloader/history.html", {
        "active_page":     "history",
        "history":         history,
        "youtube_count":   DownloadHistory.objects.filter(platform="YouTube").count(),
        "instagram_count": DownloadHistory.objects.filter(platform="Instagram").count(),
        "audio_count":     DownloadHistory.objects.filter(platform="Audio").count(),
    })


@login_required
def download_file(request, id):
    """Streams a saved file from history to the browser."""
    entry = DownloadHistory.objects.filter(id=id).first()
    if not entry or not entry.file_path or not os.path.exists(entry.file_path):
        raise Http404("File not found — it may have already been deleted from the server.")

    content_type = "audio/mpeg" if entry.platform == "Audio" else "video/mp4"
    return FileResponse(
        open(entry.file_path, "rb"),
        content_type=content_type,
        as_attachment=True,
        filename=entry.file_name,
    )


def _delete_file_for(entry):
    if entry.file_path and os.path.exists(entry.file_path):
        try:
            os.remove(entry.file_path)
        except OSError:
            pass


@login_required
@login_required
def clear_history(request):
    for entry in DownloadHistory.objects.all():
        _delete_file_for(entry)
    DownloadHistory.objects.all().delete()
    return redirect("history")


@login_required
def delete_history(request, id):
    entry = DownloadHistory.objects.filter(id=id).first()
    if entry:
        _delete_file_for(entry)
        entry.delete()
    return redirect("history")


@require_POST
@login_required
def delete_file_only(request, id):
    """Delete the actual file from disk but keep the history record (marks it as removed)."""
    entry = DownloadHistory.objects.filter(id=id).first()
    if entry:
        _delete_file_for(entry)
        entry.file_path = ""
        entry.save(update_fields=["file_path"])
    return redirect("history")


# ─── ANALYTICS ──────────────────────────────────────────────────────────

@login_required
@login_required
def analytics(request):
    weekly = (
        DownloadHistory.objects
        .annotate(period=TruncWeek("created_at"))
        .values("period")
        .annotate(count=Count("id"), total_bytes=Sum("file_size_bytes"))
        .order_by("-period")[:8]
    )
    monthly = (
        DownloadHistory.objects
        .annotate(period=TruncMonth("created_at"))
        .values("period")
        .annotate(count=Count("id"), total_bytes=Sum("file_size_bytes"))
        .order_by("-period")[:6]
    )

    weekly_data  = list(reversed(weekly))
    monthly_data = list(reversed(monthly))

    platform_totals = (
        DownloadHistory.objects.values("platform")
        .annotate(count=Count("id"), total_bytes=Sum("file_size_bytes"))
        .order_by("-count")
    )

    return render(request, "downloader/analytics.html", {
        "active_page": "analytics",
        "weekly_labels":  json.dumps([w["period"].strftime("%b %d") for w in weekly_data]),
        "weekly_counts":  json.dumps([w["count"] for w in weekly_data]),
        "monthly_labels": json.dumps([m["period"].strftime("%b %Y") for m in monthly_data]),
        "monthly_counts": json.dumps([m["count"] for m in monthly_data]),
        "platform_totals": platform_totals,
        "storage": get_storage_usage(),
    })


# ─── EXPORT HISTORY ─────────────────────────────────────────────────────

def _history_rows():
    return DownloadHistory.objects.all().order_by("-id").values_list(
        "file_name", "platform", "file_size", "created_at"
    )


@login_required
@login_required
def export_csv(request):
    response = HttpResponse(content_type="text/csv")
    response["Content-Disposition"] = 'attachment; filename="download_history.csv"'
    writer = csv.writer(response)
    writer.writerow(["File Name", "Platform", "Size", "Downloaded At"])
    for row in _history_rows():
        writer.writerow([row[0], row[1], row[2], row[3].strftime("%Y-%m-%d %H:%M")])
    return response


@login_required
@login_required
def export_excel(request):
    from openpyxl import Workbook
    from openpyxl.styles import Font

    wb = Workbook()
    ws = wb.active
    ws.title = "Download History"
    headers = ["File Name", "Platform", "Size", "Downloaded At"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)

    for row in _history_rows():
        ws.append([row[0], row[1], row[2], row[3].strftime("%Y-%m-%d %H:%M")])

    for i, width in enumerate([45, 14, 12, 20], start=1):
        ws.column_dimensions[chr(64 + i)].width = width

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    response = HttpResponse(
        buf.read(),
        content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    response["Content-Disposition"] = 'attachment; filename="download_history.xlsx"'
    return response


@login_required
@login_required
def export_pdf(request):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate, Table, TableStyle, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.units import cm

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=1.5 * cm, bottomMargin=1.5 * cm)
    styles = getSampleStyleSheet()

    elements = [Paragraph("VideoSaver — Download History", styles["Title"]), Spacer(1, 12)]

    data = [["File Name", "Platform", "Size", "Downloaded At"]]
    for row in _history_rows():
        data.append([row[0][:45], row[1], row[2], row[3].strftime("%Y-%m-%d %H:%M")])

    table = Table(data, repeatRows=1, colWidths=[8 * cm, 3 * cm, 2.5 * cm, 4 * cm])
    table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#111827")),
        ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
        ("FONTSIZE", (0, 0), (-1, -1), 8),
        ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
        ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#f4f6fb")]),
        ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
    ]))
    elements.append(table)
    doc.build(elements)

    buf.seek(0)
    response = HttpResponse(buf.read(), content_type="application/pdf")
    response["Content-Disposition"] = 'attachment; filename="download_history.pdf"'
    return response


# ─── SETTINGS ───────────────────────────────────────────────────────────

@login_required
@login_required
def app_settings_view(request):
    app_settings = AppSettings.load()
    saved = False

    if request.method == "POST":
        app_settings.default_quality = request.POST.get("default_quality", app_settings.default_quality)
        app_settings.theme = request.POST.get("theme", app_settings.theme)
        app_settings.save()
        saved = True

    return render(request, "downloader/settings.html", {
        "active_page": "settings",
        "app_settings": app_settings,
        "storage": get_storage_usage(),
        "saved": saved,
    })


@csrf_exempt
@require_POST
@login_required
def set_theme(request):
    """AJAX endpoint used by the sidebar dark-mode switch on every page."""
    try:
        payload = json.loads(request.body or "{}")
    except json.JSONDecodeError:
        payload = {}
    theme_value = payload.get("theme")
    if theme_value not in ("dark", "light"):
        return JsonResponse({"error": "invalid theme"}, status=400)

    app_settings = AppSettings.load()
    app_settings.theme = theme_value
    app_settings.save(update_fields=["theme"])
    return JsonResponse({"ok": True, "theme": theme_value})

