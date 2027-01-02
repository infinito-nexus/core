local visitor = require("crawlers.visitor")

if ngx.var.crawlers_visitor == visitor.SIGNED then
  return
end

local rules = visitor.rules()
local way = visitor.way(rules)
if way == "open" then
  return
end

if way == "pages" then
  if visitor.remembered(rules) then
    return ngx.redirect(visitor.sign_in(rules))
  end
  if rules.check.enabled then
    local check = require("crawlers.check")
    if not check.passed(rules.check) then
      ngx.header["Cache-Control"] = "no-store"
      return ngx.redirect(check.address(rules.check))
    end
  end
end

if rules.limit.enabled then
  local limiter = require("crawlers.limiter")
  if not limiter.wait(way .. ":" .. rules.app, rules.limit[way]) then
    return ngx.exec(rules.addresses.busy)
  end
end
