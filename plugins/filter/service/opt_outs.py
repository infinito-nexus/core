from utils.roles.applications.services.opt_out import service_opt_outs


class FilterModule:
    def filters(self):
        return {"service_opt_outs": service_opt_outs}
