from .models import AppSettings


def theme(request):
    try:
        return {"app_theme": AppSettings.load().theme}
    except Exception:
        return {"app_theme": "dark"}
