from django.contrib.auth import views as auth_views
from django.urls import path

from . import first_run, views

app_name = "accounts"
urlpatterns = [
    path("setup/", first_run.setup, name="setup"),
    path("login/", views.StaffLoginView.as_view(), name="login"),
    path("login/otp/", views.OTPVerifyView.as_view(), name="otp_verify"),
    path("login/pin/", views.PinLoginView.as_view(), name="pin_login"),
    path("login/pin/forget/", views.PinForgetView.as_view(), name="pin_forget"),
    path("pin/", views.PinSetupView.as_view(), name="pin_setup"),
    path("devices/", views.MyDevicesView.as_view(), name="devices"),
    path("display/", views.display_settings, name="display"),
    path("theme/", views.set_theme, name="theme"),
    path("users/<int:pk>/devices/<uuid:device_id>/remove/", views.UserDeviceRevokeView.as_view(), name="user_device_remove"),
    path("login/otp/setup/", views.OTPSetupView.as_view(), name="otp_setup"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("password/", views.PasswordChangeView.as_view(), name="password_change"),
    path("users/", views.UserListView.as_view(), name="users"),
    path("users/new/", views.UserCreateView.as_view(), name="user_add"),
    path("users/<int:pk>/edit/", views.UserUpdateView.as_view(), name="user_edit"),
    path("users/<int:pk>/reset-otp/", views.UserResetOTPView.as_view(), name="user_reset_otp"),
    path("roles/", views.RoleListView.as_view(), name="roles"),
    path("roles/new/", views.RoleEditView.as_view(), name="role_add"),
    path("roles/<int:pk>/edit/", views.RoleEditView.as_view(), name="role_edit"),
]
