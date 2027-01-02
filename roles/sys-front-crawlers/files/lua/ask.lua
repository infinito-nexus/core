local visitor = require("crawlers.visitor")

local function answer(verdict)
  ngx.var.crawlers_visitor = verdict
  return ngx.exit(ngx.HTTP_NO_CONTENT)
end

local rules = visitor.rules()
if visitor.way(rules) == "open" then
  return answer(visitor.VISITOR)
end

local credential = visitor.credential(rules)
if not credential then
  return answer(visitor.VISITOR)
end

local verdict = visitor.verdict(rules, credential)
if verdict then
  return answer(verdict)
end
if not visitor.may_ask(rules, credential) then
  return answer(visitor.UNKNOWN)
end

ngx.ctx.credential = credential
ngx.var["crawlers_" .. credential.kind] = credential.value
ngx.req.set_uri(rules.session.questions[credential.kind].path)
