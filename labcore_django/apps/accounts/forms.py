from django import forms
from django.contrib.auth import get_user_model, password_validation
from django.contrib.auth.models import Group

from .models import role_groups
from .modules import ACTION_LABELS, ACTIONS, MODULES, grid_for_permissions, permissions_for_grid

User = get_user_model()


class OTPTokenForm(forms.Form):
    token = forms.CharField(label="6-digit code or backup code", max_length=16, min_length=6,
                            widget=forms.TextInput(attrs={"autocomplete": "one-time-code", "inputmode": "numeric", "autofocus": True}))

    def clean_token(self):
        return self.cleaned_data["token"].replace(" ", "").strip()


class StaffUserForm(forms.ModelForm):
    role = forms.ChoiceField(choices=[])
    password1 = forms.CharField(label="Password", required=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                help_text="At least 12 characters. Leave blank when editing to keep the current password.")
    password2 = forms.CharField(label="Confirm password", required=False, widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    class Meta:
        model = User
        fields = ["username", "first_name", "last_name", "email", "is_active"]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["email"].required = True
        self.fields["role"].choices = [(g.name, g.name) for g in role_groups()]
        if self.instance.pk:
            group = self.instance.groups.filter(role_profile__isnull=False).order_by("-role_profile__is_system").first()
            self.fields["role"].initial = group.name if group else None
        else:
            self.fields["password1"].required = True
            self.fields["password2"].required = True

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("password1"), cleaned.get("password2")
        if p1 or p2:
            if p1 != p2:
                self.add_error("password2", "The two passwords do not match.")
            else:
                try:
                    password_validation.validate_password(p1, self.instance)
                except forms.ValidationError as error:
                    self.add_error("password1", error)
        return cleaned

    def save(self, commit=True):
        from .models import set_must_change_password
        user = super().save(commit=False)
        password_set = bool(self.cleaned_data.get("password1"))
        if password_set:
            user.set_password(self.cleaned_data["password1"])
        if commit:
            user.save()
            user.groups.remove(*role_groups())
            user.groups.add(Group.objects.get(name=self.cleaned_data["role"]))
            if password_set:
                set_must_change_password(user, True)  # someone else chose it: the user replaces it at first sign-in
                from . import pin
                pin.revoke_all(user, "Password reset by the Owner")
        return user


class PinForm(forms.Form):
    pin = forms.CharField(label="PIN", min_length=4, max_length=6, widget=forms.PasswordInput(attrs={
        "autocomplete": "off", "inputmode": "numeric", "pattern": "[0-9]*", "autofocus": True, "maxlength": 6}))


class PinSetupForm(forms.Form):
    pin1 = forms.CharField(label="New PIN (4–6 digits)", min_length=4, max_length=6, widget=forms.PasswordInput(attrs={
        "autocomplete": "off", "inputmode": "numeric", "pattern": "[0-9]*", "autofocus": True, "maxlength": 6}))
    pin2 = forms.CharField(label="Type it again", min_length=4, max_length=6, widget=forms.PasswordInput(attrs={
        "autocomplete": "off", "inputmode": "numeric", "pattern": "[0-9]*", "maxlength": 6}))

    def clean(self):
        cleaned = super().clean()
        from . import pin
        p1, p2 = cleaned.get("pin1"), cleaned.get("pin2")
        if p1:
            try:
                pin.validate_pin(p1)
            except forms.ValidationError as error:
                self.add_error("pin1", error)
                return cleaned
        if p1 and p2 and p1 != p2:
            self.add_error("pin2", "The two PINs do not match.")
        return cleaned


class OwnPasswordChangeForm(forms.Form):
    """The signed-in user changes their own password (current password required)."""
    old_password = forms.CharField(label="Current password", widget=forms.PasswordInput(attrs={"autocomplete": "current-password", "autofocus": True}))
    new_password1 = forms.CharField(label="New password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}),
                                    help_text="At least 12 characters; not too common and not like your username.")
    new_password2 = forms.CharField(label="Confirm new password", widget=forms.PasswordInput(attrs={"autocomplete": "new-password"}))

    def __init__(self, user, *args, **kwargs):
        self.user = user
        super().__init__(*args, **kwargs)

    def clean_old_password(self):
        value = self.cleaned_data["old_password"]
        if not self.user.check_password(value):
            raise forms.ValidationError("Your current password is not right.")
        return value

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get("new_password1"), cleaned.get("new_password2")
        if p1 and p2:
            if p1 != p2:
                self.add_error("new_password2", "The two passwords do not match.")
            elif p1 == cleaned.get("old_password"):
                self.add_error("new_password1", "Choose a password different from the current one.")
            else:
                try:
                    password_validation.validate_password(p1, self.user)
                except forms.ValidationError as error:
                    self.add_error("new_password1", error)
        return cleaned

    def save(self):
        self.user.set_password(self.cleaned_data["new_password1"])
        self.user.save(update_fields=["password"])
        return self.user


class RoleForm(forms.Form):
    """A custom role: a name, a description and a grid of module x action checkboxes."""
    name = forms.CharField(max_length=80)
    description = forms.CharField(max_length=200, required=False)

    def __init__(self, *args, group=None, **kwargs):
        self.group = group
        super().__init__(*args, **kwargs)
        current = {}
        if group is not None:
            codes = {f"{p.content_type.app_label}.{p.codename}" for p in group.permissions.select_related("content_type")}
            current = grid_for_permissions(codes)
            self.fields["name"].initial = group.name
            self.fields["description"].initial = getattr(getattr(group, "role_profile", None), "description", "")
        for module, (label, cells) in MODULES.items():
            for action in cells:
                self.fields[f"perm__{module}__{action}"] = forms.BooleanField(
                    required=False, label=f"{label}: {ACTION_LABELS[action]}", initial=action in current.get(module, []))

    def grid_rows(self):
        """[(module label, [bound field or None per action])] for the template table."""
        rows = []
        for module, (label, cells) in MODULES.items():
            rows.append((label, [self[f"perm__{module}__{a}"] if a in cells else None for a in ACTIONS]))
        return rows

    def clean_name(self):
        name = self.cleaned_data["name"].strip()
        clash = Group.objects.filter(name__iexact=name)
        if self.group is not None:
            clash = clash.exclude(pk=self.group.pk)
        if clash.exists():
            raise forms.ValidationError("A role with this name already exists.")
        return name

    def grid(self):
        grid = {}
        for key, value in self.cleaned_data.items():
            if key.startswith("perm__") and value:
                _, module, action = key.split("__")
                grid.setdefault(module, []).append(action)
        return grid

    def save(self):
        from django.contrib.auth.models import Permission
        from .models import RoleProfile
        group = self.group or Group()
        group.name = self.cleaned_data["name"]
        group.save()
        perms = []
        for code in permissions_for_grid(self.grid()):
            app_label, codename = code.split(".")
            perm = Permission.objects.filter(content_type__app_label=app_label, codename=codename).first()
            if perm:
                perms.append(perm)
        group.permissions.set(perms)
        RoleProfile.objects.update_or_create(group=group, defaults={"description": self.cleaned_data["description"], "is_system": False})
        return group
