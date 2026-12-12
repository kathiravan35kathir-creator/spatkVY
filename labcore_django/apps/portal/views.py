from django.http import HttpResponse
from django.shortcuts import render


def home(request):
    return render(request, "portal/home.html", {"page_title": "Customer portal"})


def healthz(request):
    return HttpResponse("ok", content_type="text/plain")
