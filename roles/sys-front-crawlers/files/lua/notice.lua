local check = require("crawlers.check")
local limiter = require("crawlers.limiter")
local page = require("crawlers.page")
local visitor = require("crawlers.visitor")

local rules = visitor.rules()
if not visitor.matches(rules.check.assets) and not limiter.wait("check:" .. rules.app, rules.limit.check) then
  return ngx.exec(rules.addresses.busy)
end

ngx.req.clear_header("Accept-Encoding")
ngx.var.crawlers_agent = check.agent(rules.check)
ngx.var.crawlers_notice = page.fill("notice.html", visitor.sign_in(rules))
