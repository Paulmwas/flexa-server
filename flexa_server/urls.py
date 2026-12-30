from django.urls import include, path

from sync.api import api
from sync import views

urlpatterns = [
    path("_allauth/", include("allauth.headless.urls")),
    path("api/", api.urls),
    path("delete-account/", views.delete_account, name="delete_account"),
]
