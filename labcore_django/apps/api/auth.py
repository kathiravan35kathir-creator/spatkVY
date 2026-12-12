"""Desktop sign-in: password, then authenticator code, then JWT access + rotating refresh tokens.

Access tokens live 15 minutes and carry an `otp` claim; refresh tokens rotate on every use and the old
one is blacklisted, so a stolen refresh token stops working the moment either side uses it again.
"""
from django.conf import settings
from django.contrib.auth import authenticate, get_user_model
from django.core import signing
from django_otp import match_token, user_has_device
from drf_spectacular.utils import extend_schema, inline_serializer
from rest_framework import exceptions, serializers, status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken

from apps.core import audit
from apps.core.models import AuditLog

User = get_user_model()
CHALLENGE_SALT = "svy-api-otp-challenge"


def issue_tokens(user, *, otp: bool) -> dict:
    refresh = RefreshToken.for_user(user)
    refresh["otp"] = otp
    access = refresh.access_token
    access["otp"] = otp
    return {"access": str(access), "refresh": str(refresh), "expires_in": int(access.lifetime.total_seconds())}


TokenPair = inline_serializer("TokenPair", {"access": serializers.CharField(), "refresh": serializers.CharField(),
                                            "expires_in": serializers.IntegerField()})
LoginResult = inline_serializer("LoginResult", {"otp_required": serializers.BooleanField(), "challenge": serializers.CharField(required=False),
                                                "access": serializers.CharField(required=False), "refresh": serializers.CharField(required=False),
                                                "expires_in": serializers.IntegerField(required=False)})


class LoginSerializer(serializers.Serializer):
    username = serializers.CharField(max_length=150)
    password = serializers.CharField(max_length=256, trim_whitespace=False)


class OTPSerializer(serializers.Serializer):
    challenge = serializers.CharField(max_length=500)
    code = serializers.CharField(max_length=16)


class RefreshSerializer(serializers.Serializer):
    refresh = serializers.CharField()


class AuthView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]
    throttle_scope = "auth"

    def get_authenticate_header(self, request):
        return 'Bearer realm="api"'  # so failed sign-ins are 401, not 403


class LoginView(AuthView):
    @extend_schema(request=LoginSerializer, responses={200: LoginResult}, tags=["auth"], operation_id="auth_login")
    def post(self, request):
        s = LoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        # Passing the request lets django-axes count failures and lock out by username + IP.
        user = authenticate(request._request, username=s.validated_data["username"], password=s.validated_data["password"])
        if user is None or not user.is_active:
            raise exceptions.AuthenticationFailed("Wrong username or password. After 5 wrong attempts sign-in is locked for 15 minutes.")
        from apps.accounts.models import must_change_password
        if must_change_password(user):
            raise exceptions.PermissionDenied("Sign in on the web once and choose your own password, then use the desktop app.")
        if not settings.OTP_REQUIRED:
            audit.record(AuditLog.Action.LOGIN_OK, user, changes={"via": "desktop"})
            return Response({"otp_required": False, **issue_tokens(user, otp=False)})
        if not user_has_device(user):
            raise exceptions.PermissionDenied("Set up your authenticator app by signing in once on the web admin, then use the desktop app.")
        challenge = signing.dumps({"u": user.pk}, salt=CHALLENGE_SALT)
        return Response({"otp_required": True, "challenge": challenge})


class OTPView(AuthView):
    @extend_schema(request=OTPSerializer, responses={200: TokenPair}, tags=["auth"], operation_id="auth_otp")
    def post(self, request):
        s = OTPSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            data = signing.loads(s.validated_data["challenge"], salt=CHALLENGE_SALT, max_age=settings.API_OTP_CHALLENGE_SECONDS)
        except signing.BadSignature:
            raise exceptions.AuthenticationFailed("The sign-in has expired. Enter your password again.")
        user = User.objects.filter(pk=data.get("u"), is_active=True).first()
        if user is None:
            raise exceptions.AuthenticationFailed("Sign-in failed.")
        device = match_token(user, s.validated_data["code"].replace(" ", ""))
        if device is None:
            audit.record(AuditLog.Action.OTP_FAIL, user, changes={"via": "desktop"})
            raise exceptions.AuthenticationFailed("That code is not right. Codes change every 30 seconds.")
        audit.record(AuditLog.Action.LOGIN_OK, user, changes={"via": "desktop"})
        return Response(issue_tokens(user, otp=True))


class RefreshView(AuthView):
    @extend_schema(request=RefreshSerializer, responses={200: TokenPair}, tags=["auth"], operation_id="auth_refresh")
    def post(self, request):
        s = RefreshSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            old = RefreshToken(s.validated_data["refresh"])
            user = User.objects.filter(pk=old["user_id"], is_active=True).first()
            if user is None:
                raise TokenError("inactive")
            otp = bool(old.get("otp"))
            old.blacklist()
        except TokenError:
            raise exceptions.AuthenticationFailed("Your session has ended. Please sign in again.", code="token_not_valid")
        return Response(issue_tokens(user, otp=otp))


class LogoutView(AuthView):
    @extend_schema(request=RefreshSerializer, responses={204: None}, tags=["auth"], operation_id="auth_logout")
    def post(self, request):
        s = RefreshSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            RefreshToken(s.validated_data["refresh"]).blacklist()
        except TokenError:
            pass
        return Response(status=status.HTTP_204_NO_CONTENT)


# ---- sign-in PIN (see apps/accounts/pin.py) ------------------------------------------------------------------
class PinSetupSerializer(serializers.Serializer):
    pin = serializers.CharField(max_length=6, min_length=4)
    label = serializers.CharField(max_length=120, required=False, allow_blank=True, help_text="Computer name, shown in the device list")


class PinLoginSerializer(serializers.Serializer):
    device = serializers.CharField(max_length=200, help_text="The device credential returned by pin/setup")
    pin = serializers.CharField(max_length=6)


class PinForgetSerializer(serializers.Serializer):
    device = serializers.CharField(max_length=200)


PinDevice = inline_serializer("PinDevice", {"device": serializers.CharField(), "expires_at": serializers.DateTimeField()})


class PinSetupView(APIView):
    """After a full sign-in: give this computer a PIN. The returned credential must be stored protected on the computer."""
    throttle_scope = "auth"

    @extend_schema(request=PinSetupSerializer, responses={201: PinDevice}, tags=["auth"], operation_id="auth_pin_setup")
    def post(self, request):
        from django.core.exceptions import ValidationError as DjangoValidationError
        from apps.accounts import pin
        s = PinSetupSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        try:
            device, credential = pin.create(request.user, pin.TrustedDevice.Kind.DESKTOP, s.validated_data["pin"],
                                            s.validated_data.get("label", "") or "Desktop app")
        except DjangoValidationError as error:
            raise exceptions.ValidationError({"pin": error.messages})
        audit.record(AuditLog.Action.CREATE, device, changes={"event": "PIN set", "kind": "desktop"})
        return Response({"device": credential, "expires_at": device.expires_at}, status=status.HTTP_201_CREATED)


class PinLoginView(AuthView):
    """Open the desktop app with the PIN on a computer that was set up after a full sign-in."""
    @extend_schema(request=PinLoginSerializer, responses={200: TokenPair}, tags=["auth"], operation_id="auth_pin_login")
    def post(self, request):
        from apps.accounts import pin
        from apps.accounts.models import must_change_password
        s = PinLoginSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        device = pin.find(s.validated_data["device"], pin.TrustedDevice.Kind.DESKTOP)
        if device is None:
            raise exceptions.AuthenticationFailed("PIN sign-in has ended on this computer. Sign in with your password and authenticator.",
                                                  code="pin_device_invalid")
        ok, left = pin.check(device, s.validated_data["pin"])
        if not ok:
            audit.record(AuditLog.Action.LOGIN_FAIL, device.user, changes={"via": "desktop PIN"})
            if left == 0:
                raise exceptions.AuthenticationFailed("Too many wrong PINs. Sign in with your password and authenticator, then set a new PIN.",
                                                      code="pin_device_invalid")
            raise exceptions.AuthenticationFailed(f"Wrong PIN. {left} {'try' if left == 1 else 'tries'} left.", code="pin_wrong")
        if must_change_password(device.user):
            raise exceptions.PermissionDenied("Sign in on the web once and choose your own password, then use the desktop app.")
        audit.record(AuditLog.Action.LOGIN_OK, device.user, changes={"via": "desktop PIN"})
        return Response(issue_tokens(device.user, otp=True))


class PinForgetView(AuthView):
    """Stop PIN sign-in on this computer (sign in as someone else, or "forget this computer")."""
    @extend_schema(request=PinForgetSerializer, responses={204: None}, tags=["auth"], operation_id="auth_pin_forget")
    def post(self, request):
        from apps.accounts import pin
        s = PinForgetSerializer(data=request.data)
        s.is_valid(raise_exception=True)
        device = pin.find(s.validated_data["device"])
        if device is not None:
            pin.revoke(device, "Removed on the desktop app")
        return Response(status=status.HTTP_204_NO_CONTENT)
