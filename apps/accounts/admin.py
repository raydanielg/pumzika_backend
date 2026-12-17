from django import forms
from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as DjangoUserAdmin

from .models import HostProfile, RolePermission, RoutePermission, User, VerificationCode


@admin.register(User)
class UserAdmin(DjangoUserAdmin):
    list_display = ("email", "role", "is_active", "is_email_verified", "created_at")
    list_filter = ("role", "is_active", "is_email_verified")
    search_fields = ("email", "phone", "first_name", "last_name")
    ordering = ("-created_at",)
    fieldsets = (
        (None, {"fields": ("email", "password")}),
        ("Personal", {"fields": ("first_name", "last_name", "phone", "avatar",
                                 "date_of_birth", "country", "preferred_language",
                                 "preferred_currency")}),
        ("Status", {"fields": ("role", "is_active", "is_staff", "is_superuser",
                               "is_email_verified", "is_phone_verified", "deleted_at")}),
        ("Timestamps", {"fields": ("last_login", "created_at", "updated_at")}),
    )
    readonly_fields = ("created_at", "updated_at", "last_login", "deleted_at")
    add_fieldsets = (
        (None, {"classes": ("wide",),
                "fields": ("email", "password1", "password2", "first_name", "last_name")}),
    )


@admin.register(RoutePermission)
class RoutePermissionAdmin(admin.ModelAdmin):
    search_fields = ("path",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


class RolePermissionForm(forms.ModelForm):
    class Meta:
        model = RolePermission
        fields = ("role", "route", "code")

    def clean_code(self):
        code = self.cleaned_data.get("code")
        if code and RoutePermission.objects.filter(pk=code).exists():
            raise forms.ValidationError("Select this path in the route field.")
        return code or None


@admin.register(RolePermission)
class RolePermissionAdmin(admin.ModelAdmin):
    list_display = ("role", "route", "code")
    list_select_related = ("route",)
    list_filter = ("role",)
    search_fields = ("code", "route__path")

    form = RolePermissionForm


@admin.register(HostProfile)
class HostProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "hosting_status", "verification_status", "rating")
    list_filter = ("hosting_status", "verification_status")
    search_fields = ("user__email", "display_name")


@admin.register(VerificationCode)
class VerificationCodeAdmin(admin.ModelAdmin):
    list_display = ("user", "purpose", "target", "expires_at", "consumed_at")
    list_filter = ("purpose",)
    readonly_fields = ("code_hash",)
