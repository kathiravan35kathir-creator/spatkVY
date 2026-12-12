from django.contrib import admin
from .models import Contact, Party, PartyCodeSequence
@admin.register(Party)
class PartyAdmin(admin.ModelAdmin):
    list_display=("party_code","party_name","party_type","phone_number","company_name","opening_balance","balance_type","gst_registered","is_active")
    list_filter=("party_type","balance_type","gst_registered","is_active")
    search_fields=("party_name","party_code","phone_number","company_name","gst_number")
    readonly_fields=("created_at","updated_at","created_by","updated_by")
@admin.register(PartyCodeSequence)
class PartyCodeSequenceAdmin(admin.ModelAdmin):
    list_display=("prefix","next_number")
@admin.register(Contact)
class ContactAdmin(admin.ModelAdmin):
    list_display=("name","mobile","email","customer","is_primary","can_login_portal")
    search_fields=("name","mobile","email","customer__party_name")
