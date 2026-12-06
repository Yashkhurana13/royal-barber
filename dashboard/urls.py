from . import views
from django.urls import path


urlpatterns = [
    path("demo/login/<str:role>/", views.demo_login, name="demo_login"),
    path("", views.home,name='home'), 
]
