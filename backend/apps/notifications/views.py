"""Notificações — interface web. Os pedidos HTMX recebem apenas o fragmento actualizado."""

from django.shortcuts import get_object_or_404, redirect, render
from django.views import View
from django.views.generic import ListView

from apps.organizations.mixins import MembershipRequiredMixin

from .models import Notification
from .services import mark_all_as_read, mark_as_read, unread_count

LIST_LIMIT = 100


class NotificationListView(MembershipRequiredMixin, ListView):
    template_name = "notifications/list.html"
    context_object_name = "notifications"

    def get_queryset(self):
        return Notification.objects.filter(user=self.request.user)[:LIST_LIMIT]

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["unread_count"] = unread_count(self.request.user)
        return context


class NotificationReadView(MembershipRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request, pk):
        # Filtrado pelo utilizador e pelo tenant activo: outra organização responde 404.
        notification = get_object_or_404(Notification.objects.filter(user=request.user), pk=pk)
        mark_as_read(notification)
        if request.headers.get("HX-Request"):
            return render(
                request,
                "notifications/partials/read_response.html",
                {"notification": notification, "unread_count": unread_count(request.user)},
            )
        return redirect("notifications:list")


class NotificationReadAllView(MembershipRequiredMixin, View):
    http_method_names = ["post"]

    def post(self, request):
        mark_all_as_read(request.user)
        return redirect("notifications:list")
