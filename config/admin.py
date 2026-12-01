from django.contrib.admin.apps import AdminConfig


class SenacAdminConfig(AdminConfig):
    default_site = 'clock.admin_site.SenacAdminSite'
