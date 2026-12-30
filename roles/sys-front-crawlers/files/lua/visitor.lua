local cjson = require("cjson.safe")
local cookies = require("crawlers.cookies")
local limiter = require("crawlers.limiter")
local sha256 = require("resty.sha256")
local to_hex = require("resty.string").to_hex

local M = { SIGNED = "signed", VISITOR = "visitor", UNKNOWN = "unknown" }

local loaded = {}

function M.rules()
  local path = ngx.var.crawlers_rules
  if not loaded[path] then
    local file = assert(io.open(path, "r"))
    loaded[path] = assert(cjson.decode(file:read("*a")))
    file:close()
  end
  return loaded[path]
end

local function split(uri)
  local path = uri:match("^[^?]*")
  return path, uri:sub(#path + 2)
end

function M.matches(patterns)
  local path, raw = ngx.var.crawlers_path, split(ngx.var.request_uri)
  for _, pattern in ipairs(patterns) do
    if ngx.re.find(path, pattern, "joD") and ngx.re.find(raw, pattern, "joD") then
      return true
    end
  end
  return false
end

local function sends_password()
  local scheme = (ngx.var.http_authorization or ""):match("^%a+")
  return scheme ~= nil and scheme:lower() == "basic"
end

function M.way(rules)
  if rules.check.enabled and ngx.var.crawlers_path:sub(1, #rules.check.page) == rules.check.page then
    return "check"
  end
  for _, name in ipairs({ "open", "sign_in", "machines" }) do
    if M.matches(rules.ways[name]) then
      return name == "open" and sends_password() and "machines" or name
    end
  end
  local _, query = split(ngx.var.request_uri)
  for _, free in ipairs(rules.ways.queries) do
    if query == free.query and ngx.req.get_method() == "GET" and M.matches({ free.path }) then
      return "machines"
    end
  end
  return "pages"
end

local function declared_cookies(names)
  return cookies.select(function(cookie)
    for _, declared in ipairs(names) do
      if cookies.name_of(cookie) == declared then
        return true
      end
    end
    return false
  end)
end

local function digest(...)
  local sum = sha256:new()
  for _, part in ipairs({ ... }) do
    sum:update(#part .. ":" .. part)
  end
  return to_hex(sum:final())
end

function M.credential(rules)
  local kind, value = "authorization", ngx.var.http_authorization or ""
  if value == "" then
    kind, value = "cookie", declared_cookies(rules.session.cookies)
  end
  if value == "" then
    return nil
  end
  return { kind = kind, value = value, key = digest(rules.app, kind, value) }
end

function M.verdict(rules, credential)
  local memory = ngx.shared.crawlers
  local verdict = memory:get("verdict:" .. credential.key)
  if verdict then
    return verdict
  end
  if not memory:get("known:" .. credential.key) then
    return nil
  end
  if memory:add("asking:" .. credential.key, true, rules.memory.asking) then
    return nil
  end
  return M.SIGNED
end

function M.may_ask(rules, credential)
  if ngx.shared.crawlers:get("known:" .. credential.key) then
    return true
  end
  local wait = limiter.wait("questions:" .. credential.kind .. ":" .. rules.app, rules.questions[credential.kind])
  if not wait then
    return false
  end
  if wait > 0 then
    ngx.sleep(wait)
  end
  return true
end

function M.learn(rules, credential, status)
  local memory = ngx.shared.crawlers
  if status >= 500 then
    return memory:get("known:" .. credential.key) and M.SIGNED or M.UNKNOWN
  end
  for _, signed_in in ipairs(rules.session.questions[credential.kind].signed_in) do
    if status == signed_in then
      memory:set("verdict:" .. credential.key, M.SIGNED, rules.memory.signed)
      memory:set("known:" .. credential.key, true, rules.memory.known)
      return M.SIGNED
    end
  end
  memory:delete("known:" .. credential.key)
  memory:set("verdict:" .. credential.key, M.VISITOR, rules.memory.visitor)
  return M.VISITOR
end

local function wanted(rules)
  local path, query = split(ngx.var.request_uri)
  if path:sub(1, #rules.check.page) ~= rules.check.page then
    return ngx.var.request_uri
  end
  local redir = ngx.decode_args(query).redir
  return type(redir) == "string" and redir:match("^https?://[^/]+(/.*)$") or ""
end

function M.sign_in(rules)
  local target, back = rules.session.sign_in, wanted(rules)
  if not back:match("^/[^/\\]") then
    return target.path
  end
  return target.path .. "?" .. ngx.encode_args({ [target.argument] = back })
end

function M.remembered(rules)
  return ngx.var.crawlers_visitor == M.VISITOR
    and ngx.req.get_method() == "GET"
    and declared_cookies(rules.session.remember) ~= ""
end

return M
