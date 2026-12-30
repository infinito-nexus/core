local credential = ngx.ctx.credential
if credential then
  local visitor = require("crawlers.visitor")
  ngx.var.crawlers_visitor = visitor.learn(visitor.rules(), credential, ngx.status)
  ngx.status = ngx.HTTP_NO_CONTENT
end
