from django.contrib import admin

from .models import Invitation, Membership, Organization, Team

admin.site.register(Organization)
admin.site.register(Team)
admin.site.register(Membership)
admin.site.register(Invitation)
