from django.contrib import admin
from django.contrib.auth import views as auth
from django.urls import include, path
from clock.forms import StyledPasswordChangeForm

urlpatterns = [
    path('admin/', admin.site.urls),
    path('entrar/', auth.LoginView.as_view(template_name='registration/login.html'), name='login'),
    path('sair/', auth.LogoutView.as_view(), name='logout'),
    path('senha/', auth.PasswordChangeView.as_view(
        template_name='registration/password_change.html',
        form_class=StyledPasswordChangeForm, success_url='/'), name='password'),
    path('', include('clock.urls')),
]
