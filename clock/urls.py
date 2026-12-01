from django.urls import path
from . import views

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('bater-ponto/', views.punch, name='punch'),
    path('registros/<int:pk>/validar/', views.validate_punch, name='validate_punch'),
    path('minha-folha/', views.report, name='my_report'),
    path('folhas/<int:pk>/', views.report, name='report'),
    path('folhas/<int:pk>/ajustar/', views.correction, name='correction'),
    path('folhas/<int:pk>/baixar/<str:fmt>/', views.export, name='export'),
    path('assinadas/<int:pk>/', views.signed_download, name='signed_download'),
    path('documentos/<int:pk>/baixar/', views.sheet_document_download, name='sheet_document_download'),
    path('documentos/<int:pk>/avaliar/', views.validate_sheet, name='validate_sheet'),
    path('cadastros/<str:section>/', views.catalog, name='catalog'),
    path('cadastros/<str:section>/novo/', views.edit, name='create'),
    path('cadastros/<str:section>/<int:pk>/', views.edit, name='edit'),
    path('feriados/<int:pk>/excluir/', views.delete_holiday, name='delete_holiday'),
]
