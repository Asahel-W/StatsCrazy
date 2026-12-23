"""
URL configuration for footballtracker project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/6.1/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.conf import settings
from django.contrib import admin
from django.urls import path
from League import community
from League.views import graphql_view
from .views import frontend, live, ready

urlpatterns = [
    path('graphql/', graphql_view, name='graphql'),
    path('graphql', graphql_view),
    path("api/account/", community.account),
    path("api/account/create/", community.create_account),
    path("api/account/sign-in/", community.sign_in),
    path("api/account/sign-out/", community.sign_out),
    path("api/stats/<str:stat_id>/comments/", community.comments),
    path("api/tracking/", community.tracking),
    path("api/tracking/set/", community.set_tracking),
    path("api/tracking/read/", community.read_updates),
    path('healthz', live),
    path('readyz', ready),
]

if settings.PRODUCTION:
    urlpatterns.append(path("", frontend, name="frontend"))
else:
    urlpatterns.append(path("admin/", admin.site.urls))
