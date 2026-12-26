# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

from django.urls import path
from plane.app.views.delivery import DeliveryView
from plane.api.views.wiki import WikiFiles, WikiPages
from plane.api.views.wiki_apps import WikiApps, WikiAsk, WikiContent, WikiHome, WikiImport, WikiPublish
from plane.api.views.wiki_comments import WikiComments
from plane.api.views.wiki_reviews import WikiReviewAction, WikiReviews, WikiReviewScan
from .asset import urlpatterns as asset_patterns
from .cycle import urlpatterns as cycle_patterns
from .intake import urlpatterns as intake_patterns
from .label import urlpatterns as label_patterns
from .member import urlpatterns as member_patterns
from .module import urlpatterns as module_patterns
from .project import urlpatterns as project_patterns
from .state import urlpatterns as state_patterns
from .user import urlpatterns as user_patterns
from .work_item import urlpatterns as work_item_patterns
from .invite import urlpatterns as invite_patterns
from .sticky import urlpatterns as sticky_patterns

urlpatterns = [
    path("workspaces/<str:slug>/delivery/", DeliveryView.as_view()),
    *asset_patterns,
    *cycle_patterns,
    *intake_patterns,
    *label_patterns,
    *member_patterns,
    *module_patterns,
    *project_patterns,
    *state_patterns,
    *user_patterns,
    *work_item_patterns,
    *invite_patterns,
    *sticky_patterns,
]


for prefix in ("workspaces/<str:slug>/", "workspaces/<str:slug>/projects/<uuid:project_id>/"):
    urlpatterns += [
        path(prefix + "pages/", WikiPages.as_view(http_method_names=["get", "post"])),
        path(prefix + "pages/<uuid:page_id>/", WikiPages.as_view(http_method_names=["get", "put", "patch"])),
    ]

files = "workspaces/<str:slug>/projects/<uuid:project_id>/pages/<uuid:page_id>/wiki-files/"
urlpatterns += [
    path(files, WikiFiles.as_view(), name="wiki-files"),
    path(files + "<uuid:file_id>/", WikiFiles.as_view(http_method_names=["get", "head"])),
]

apps = "workspaces/<str:slug>/wiki-apps/"
urlpatterns += [
    path(apps, WikiApps.as_view()),
    path(apps + "home/", WikiHome.as_view()),
    path(apps + "preview/", WikiImport.as_view(), name="wiki-app-preview"),
    path(apps + "publish/", WikiPublish.as_view()),
    path(apps + "drafts/<uuid:version>/", WikiContent.as_view()),
    path(apps + "<uuid:app_id>/", WikiContent.as_view()),
    path(apps + "pages/<uuid:page_id>/comments/", WikiComments.as_view()),
    path(apps + "ask/", WikiAsk.as_view()),
    path(apps + "reviews/", WikiReviews.as_view()),
    path(apps + "reviews/scan/", WikiReviewScan.as_view()),
    path(apps + "reviews/<uuid:pk>/", WikiReviewAction.as_view()),
]
