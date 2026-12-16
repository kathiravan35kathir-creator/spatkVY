"""Custom roles: a module x action grid that expands to the permissions existing views already check."""
from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse

from apps.accounts.models import RoleProfile
from apps.accounts.modules import MODULES, allowed, grid_for
from apps.accounts.roles import ACCOUNTS, LAB_STAFF, OWNER, RECEPTION
from apps.core.testing import login_verified, make_staff


class RoleTests(TestCase):
    def setUp(self):
        self.owner = make_staff(OWNER, "owner")
        login_verified(self.client, self.owner)

    def test_system_roles_marked_and_locked(self):
        self.assertEqual(set(RoleProfile.objects.filter(is_system=True).values_list("group__name", flat=True)), {OWNER, ACCOUNTS, LAB_STAFF, RECEPTION})
        lab = Group.objects.get(name=LAB_STAFF)
        self.assertEqual(self.client.get(reverse("accounts:role_edit", args=[lab.pk])).status_code, 403)
        self.assertContains(self.client.get(reverse("accounts:roles")), "System")

    def test_create_custom_role_and_assign_it(self):
        response = self.client.post(reverse("accounts:role_add"), {
            "name": "Receptionist", "description": "Front desk",
            "perm__samples__view": "on", "perm__samples__create": "on", "perm__clients__view": "on"})
        self.assertRedirects(response, reverse("accounts:roles"))
        group = Group.objects.get(name="Receptionist")
        self.assertFalse(group.role_profile.is_system)
        user = make_staff(LAB_STAFF, "frontdesk")
        user.groups.clear()
        user.groups.add(group)
        self.assertTrue(allowed(user, "samples", "create"))
        self.assertFalse(allowed(user, "tests", "edit"))
        self.assertFalse(allowed(user, "sales", "view"))
        self.assertEqual(grid_for(user)["samples"], ["view", "create"])
        login_verified(self.client, user)
        self.assertEqual(self.client.get(reverse("intake:links")).status_code, 200)
        self.assertEqual(self.client.get(reverse("billing:dashboard")).status_code, 403)
        self.assertEqual(self.client.get(reverse("lab:board")).status_code, 403)

    def test_user_form_offers_custom_roles(self):
        self.client.post(reverse("accounts:role_add"), {"name": "Auditor", "perm__gst_reports__view": "on"})
        page = self.client.get(reverse("accounts:user_add"))
        self.assertContains(page, "Auditor")

    def test_duplicate_name_and_lab_staff_cannot_manage_roles(self):
        self.assertContains(self.client.post(reverse("accounts:role_add"), {"name": "owner"}), "already exists")
        login_verified(self.client, make_staff(LAB_STAFF, "tech"))
        self.assertEqual(self.client.get(reverse("accounts:roles")).status_code, 403)
        self.assertEqual(self.client.post(reverse("accounts:role_add"), {"name": "Hack"}).status_code, 403)

    def test_every_module_permission_exists(self):
        from django.contrib.auth.models import Permission
        for module, (_, cells) in MODULES.items():
            for action, perms in cells.items():
                for code in perms:
                    app_label, codename = code.split(".")
                    with self.subTest(perm=code):
                        self.assertTrue(Permission.objects.filter(content_type__app_label=app_label, codename=codename).exists())


class RoleSyncSignalTests(TestCase):
    def test_roles_sync_on_the_last_post_migrate_signal(self):
        from django.apps import apps
        from django.contrib.auth.models import Permission
        from apps.accounts.roles import sync_roles_after_migrate
        Group.objects.get(name=OWNER).permissions.remove(Permission.objects.get(codename="reject_testjob"))
        with_models = [a for a in apps.get_app_configs() if a.models_module is not None]
        sync_roles_after_migrate(with_models[0])  # an early app: nothing yet
        self.assertFalse(Group.objects.get(name=OWNER).permissions.filter(codename="reject_testjob").exists())
        sync_roles_after_migrate(with_models[-1])
        self.assertTrue(Group.objects.get(name=OWNER).permissions.filter(codename="reject_testjob").exists())
