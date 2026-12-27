from django.contrib import admin
from django.urls import path
from django.views.generic import RedirectView
from portal import views
from portal import report_views

urlpatterns = [
    path("portal/marks/<int:pk>/", report_views.marks, name="marks"),
    path("portal/marks/<int:pk>/edit/<int:student_pk>/", report_views.edit_mark, name="edit-mark"),
    path("portal/marks/<int:pk>/upload/", report_views.imports, name="import-marks"),
    path("portal/review/<int:section_pk>/<int:term_pk>/", report_views.review, name="review"),
    path("portal/review/<int:section_pk>/<int:term_pk>/publish/", report_views.approve, name="approve"),
    path("portal/reports/<int:pk>/", report_views.report, name="report"),
    path("", views.public, name="home"),
    *[path(f"{page}/", views.public, {"page": page}, name=page) for page in ("about","admissions","contact")],
    path("sign-in/", views.signin, name="signin"), path("sign-out/", views.signout, name="signout"),
    path("activate/", views.redeem, name="redeem"), path("portal/", views.dashboard, name="dashboard"),
    path("portal/rosters/<int:pk>/", views.roster, name="roster"),
    path("portal/recovery/", views.recovery, name="recovery"), path("portal/roles/", views.roles, name="roles"),
    path("admin/login/", RedirectView.as_view(pattern_name="signin")), path("admin/", admin.site.urls),
]
