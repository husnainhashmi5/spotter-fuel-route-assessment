from django.urls import path

from routing import views

urlpatterns = [
    path("", views.index, name="index"),
    path("api/routes/", views.routes, name="routes"),
    path("api/health/", views.health, name="health"),
    path("api/schema/", views.schema, name="schema"),
]
