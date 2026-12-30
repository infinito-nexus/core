local page = require("crawlers.page")
local visitor = require("crawlers.visitor")

local rules = visitor.rules()
local challenge = rules.session.challenge

ngx.header["Cache-Control"] = "no-store"
if (ngx.var.http_authorization or "") == "" and visitor.matches(challenge.paths) then
  ngx.status = ngx.HTTP_UNAUTHORIZED
  ngx.header["WWW-Authenticate"] = 'Basic realm="' .. challenge.realm .. '"'
  return
end

local limit = rules.limit[visitor.way(rules)]
ngx.status = ngx.HTTP_TOO_MANY_REQUESTS
ngx.header["Content-Type"] = "text/html; charset=utf-8"
ngx.header["Retry-After"] = math.ceil(limit.burst / limit.rate)
ngx.header["Vary"] = "Accept-Language"
ngx.print(page.fill("busy.html", visitor.sign_in(rules)))
