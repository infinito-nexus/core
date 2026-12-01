from odoo import http
from odoo.addons.web.controllers import home as web_home
from odoo.http import request


class Home(web_home.Home):
    @http.route()
    def web_login(self, redirect=None, **kw):
        response = super().web_login(redirect=redirect, **kw)
        if request.params.get("login_success"):
            request.session.should_rotate = True
        return response
