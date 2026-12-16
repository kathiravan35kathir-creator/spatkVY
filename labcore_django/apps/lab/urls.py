from django.urls import path

from . import views

app_name = "lab"
urlpatterns = [
    path("", views.panel, name="panel"),
    path("board/", views.board, name="board"),
    path("s/<str:code>/", views.sample_detail, name="sample"),
    path("jobs/<uuid:pk>/", views.job_detail, name="job"),
    path("jobs/<uuid:pk>/status/", views.job_status, name="job_status"),
    path("jobs/<uuid:pk>/results/", views.job_results, name="job_results"),
    path("jobs/<uuid:pk>/report.pdf", views.job_report_pdf, name="job_report_pdf"),
    path("jobs/<uuid:pk>/attachments/", views.job_attachment, name="job_attachment"),
    path("jobs/<uuid:pk>/take/", views.job_take, name="job_take"),
    path("jobs/<uuid:pk>/assign/", views.job_assign, name="job_assign"),
    path("jobs/<uuid:pk>/details/", views.job_intake, name="job_intake"),
    path("my-work/", views.my_work, name="my_work"),
    path("my-work/live/", views.my_work_live, name="my_work_live"),
]
