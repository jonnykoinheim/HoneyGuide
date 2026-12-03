from .roles import CAN_ADD_CONSULT_NOTES, CAN_UPLOAD_LEADS, can, user_tabs

ACTIVE_TAB = {
    "lead_detail": "working",
    "appointment_detail": "calendar",
    "client_detail": "clients",
}


def crm_nav(request):
    user = request.user
    if not user.is_authenticated:
        return {}
    from .models import Collection, Lead

    counts = {
        "leads": Lead.objects.filter(stage=Lead.STAGE_NEW).count(),
        "working": Lead.objects.filter(stage=Lead.STAGE_WORKING).count(),
        "collections": Collection.objects.filter(status=Collection.STATUS_PENDING).count(),
    }
    tabs = [(k, label, url, icon, counts.get(k)) for k, label, url, icon, _roles in user_tabs(user)]
    match = getattr(request, "resolver_match", None)
    return {
        "nav_tabs": tabs,
        "nav_active": ACTIVE_TAB.get(getattr(match, "url_name", ""), getattr(match, "url_name", "")),
        "can_upload": can(user, CAN_UPLOAD_LEADS),
        "can_consult": can(user, CAN_ADD_CONSULT_NOTES),
    }
