from django.db import connection, transaction

from apps.core import context

from . import rls

SESSION_CUSTOMER_KEY = "portal_customer_id"


class PortalSecurityContextMiddleware:
    """Runs each portal request in one transaction as the RLS-restricted role.

    The customer is taken ONLY from the server-side session, never from the URL or body.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        customer_id = request.session.get(SESSION_CUSTOMER_KEY)
        request.customer_id = customer_id
        ctx = context.current()
        if customer_id:
            ctx.actor_type, ctx.actor_id, ctx.actor_label = "customer", str(customer_id), f"customer:{customer_id}"
        with transaction.atomic():
            rls.enter_portal_role()
            rls.set_customer(customer_id)
            try:
                response = self.get_response(request)
                if response.status_code >= 500:
                    transaction.set_rollback(True)
            finally:
                if not connection.needs_rollback:
                    rls.reset()
        return response
