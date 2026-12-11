from datetime import datetime, time, timedelta
from time import monotonic

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.http import JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET
from django.views.decorators.http import require_POST

from SGIERP.decorators import sgi_login_required, get_sgi_user
from SGIERP.models import ItemProcess, ProcessAgeAlert, ProcessAgeAlertCheck


def _run_daily_process_age_check(user):
    now = timezone.now()
    today = timezone.localdate(now)
    interval_days = user.erp_profile.process_alert_interval_days

    # Keep the daily claim short. The stock scan can take much longer, and
    # holding a transaction open for the full iteration would increase lock
    # duration and affect unrelated requests using the same database.
    try:
        with transaction.atomic():
            _, created = ProcessAgeAlertCheck.objects.get_or_create(user=user, checked_date=today)
            if not created:
                return
    except IntegrityError:
        # A concurrent request may have completed today's scan first.
        return

    started = monotonic()
    print(f"[process alerts] Started daily scan for {user.username} ({today}; interval={interval_days or 'Off'})", flush=True)
    try:
        ProcessAgeAlertCheck.objects.filter(user=user).exclude(checked_date=today).delete()
        today_start = timezone.make_aware(datetime.combine(today, time.min))
        ProcessAgeAlert.objects.filter(user=user, created_at__lt=today_start).delete()
        created_count = 0
        if interval_days:
            entries = ItemProcess.objects.filter(
                quantity__gt=0,
                process__is_active=True,
                process__is_completed_process=False,
                process__is_rejected_process=False,
            ).select_related('item', 'process', 'assigned_to')

            alerts = []
            for entry in entries.iterator(chunk_size=1000):
                started_at = entry.assigned_at or entry.updated_at
                if not started_at:
                    continue
                started_date = timezone.localtime(started_at).date()
                age_days = (today - started_date).days
                if age_days < interval_days or age_days % interval_days:
                    continue
                alerts.append(ProcessAgeAlert(
                    user=user,
                    item_process=entry,
                    item=entry.item,
                    process=entry.process,
                    assignee=entry.assigned_to,
                    item_code=entry.item.code,
                    item_name=entry.item.name,
                    process_name=entry.process.name,
                    assignee_name=entry.assigned_to.name if entry.assigned_to else 'Unassigned',
                    started_at=started_at,
                    age_days=age_days,
                ))
            if alerts:
                created_count = len(ProcessAgeAlert.objects.bulk_create(alerts, ignore_conflicts=True))
        elapsed = monotonic() - started
        print(f"[process alerts] Ended daily scan for {user.username} ({today}; created={created_count}; elapsed={elapsed:.2f}s)", flush=True)
    except Exception as exc:
        # Allow a later page request to retry if this scan failed.
        ProcessAgeAlertCheck.objects.filter(user=user, checked_date=today).delete()
        elapsed = monotonic() - started
        print(f"[process alerts] Ended daily scan for {user.username} ({today}; failed after {elapsed:.2f}s: {exc})", flush=True)


def _alert_data(alert):
    item = alert.item
    return {
        'id': alert.id,
        'item_code': alert.item_code,
        'item_name': alert.item_name,
        'process_name': alert.process_name,
        'assignee_name': alert.assignee_name or 'Unassigned',
        'age_days': alert.age_days,
        'created_at': timezone.localtime(alert.created_at).strftime('%d %b %Y'),
        'image_url': item.image.url if item and item.image else None,
        'item_url': reverse('sgierp:item_detail', args=[alert.item_id]) if alert.item_id else None,
        'process_url': f"{reverse('sgierp:process_wise_stock')}?process={alert.process_id}" if alert.process_id else None,
        'assignee_url': f"{reverse('sgierp:assignee_wise_stock')}?assignee={alert.assignee_id}" if alert.assignee_id else None,
    }


@sgi_login_required
@require_GET
def process_age_alert_check(request):
    user = get_sgi_user(request)
    if user is None:
        return JsonResponse({'alerts': [], 'unread_count': 0})
    try:
        is_dashboard = request.GET.get('dashboard') == '1'
        today = timezone.localdate()
        today_start = timezone.make_aware(datetime.combine(today, time.min))
        tomorrow_start = today_start + timedelta(days=1)
        # Any page may start the scan once; all later pages only read stored
        # alerts and never enter the scan/claim path again that day.
        if not ProcessAgeAlertCheck.objects.filter(user=user, checked_date=today).exists():
            _run_daily_process_age_check(user)
        today_alerts_qs = ProcessAgeAlert.objects.filter(
            user=user,
            created_at__gte=today_start,
            created_at__lt=tomorrow_start,
        ).order_by('-age_days', '-created_at')
        if user.erp_profile.process_alert_interval_days == 0:
            today_alerts_qs = today_alerts_qs.none()
        if request.GET.get('alert_page') == '1':
            today_alerts_qs.filter(seen_at__isnull=True).update(seen_at=timezone.now())
            is_alert_page = True
        else:
            is_alert_page = False
        unread_alerts_qs = today_alerts_qs.filter(seen_at__isnull=True)
        today_alerts = list(today_alerts_qs[:100])
        unread_alerts = list(unread_alerts_qs[:100])
        return JsonResponse({
            'alerts': [_alert_data(alert) for alert in today_alerts if is_dashboard],
            'today_alerts': [_alert_data(alert) for alert in today_alerts],
            'unread_alerts': [_alert_data(alert) for alert in unread_alerts],
            'unread_count': 0 if is_alert_page else ProcessAgeAlert.objects.filter(user=user, seen_at__isnull=True).count(),
            'today': today.isoformat(),
        })
    except Exception:
        # The alerts feature is best-effort and must never disrupt normal site use.
        return JsonResponse({'alerts': [], 'unread_count': 0})


@sgi_login_required
def process_age_alerts(request):
    user = get_sgi_user(request)
    if user is None:
        return render(request, 'sgierp/alerts/list.html', {'alerts': [], 'page_title': 'Alerts'})
    today = timezone.localdate()
    today_start = timezone.make_aware(datetime.combine(today, time.min))
    tomorrow_start = today_start + timedelta(days=1)
    ProcessAgeAlert.objects.filter(user=user, created_at__lt=today_start).delete()
    ProcessAgeAlert.objects.filter(user=user, seen_at__isnull=True).update(seen_at=timezone.now())
    alerts = ProcessAgeAlert.objects.filter(
        user=user,
        created_at__gte=today_start,
        created_at__lt=tomorrow_start,
    ).select_related('item', 'process', 'assignee').order_by('-age_days', '-created_at')
    return render(request, 'sgierp/alerts/list.html', {
        'alerts': [_alert_data(alert) for alert in alerts],
        'page_title': 'Alerts',
    })


@sgi_login_required
@require_POST
def process_age_alert_delete(request, alert_id):
    user = get_sgi_user(request)
    if user is not None:
        deleted, _ = ProcessAgeAlert.objects.filter(id=alert_id, user=user).delete()
        if deleted:
            messages.success(request, 'Alert deleted.')
    return redirect('sgierp:alerts')


@sgi_login_required
@require_POST
def process_age_alert_delete_all(request):
    user = get_sgi_user(request)
    if user is not None:
        ProcessAgeAlert.objects.filter(user=user).delete()
        messages.success(request, 'All alerts deleted.')
    return redirect('sgierp:alerts')
