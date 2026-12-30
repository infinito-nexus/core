local files, rules_path, pages_path = arg[1], arg[2], arg[3]

local clock = 0
local kept = {}
local request

local function hex(text)
  return (text:gsub(".", function(char)
    return ("%02x"):format(char:byte())
  end))
end

local function unhex(text)
  return (text:gsub("%x%x", function(pair)
    return string.char(tonumber(pair, 16))
  end))
end

local function say(...)
  local parts = { ... }
  for index = 2, #parts do
    parts[index] = "x" .. hex(parts[index])
  end
  io.write(table.concat(parts, " "), "\n")
  io.flush()
end

local function ask(...)
  say(...)
  return assert(io.read("*l"))
end

local memory = {}
function memory:get(key)
  local entry = kept[key]
  if entry and (not entry.till or entry.till > clock) then
    return entry.value
  end
end
function memory:set(key, value, seconds)
  kept[key] = { value = value, till = seconds and clock + seconds }
end
function memory:add(key, value, seconds)
  if self:get(key) ~= nil then
    return nil, "exists"
  end
  self:set(key, value, seconds)
  return true
end
function memory:delete(key)
  kept[key] = nil
end
function memory:expire(key, seconds)
  assert(self:get(key), key)
  kept[key].till = clock + seconds
  return true
end

local limit = {}
limit.__index = limit
function limit.new(_, rate, burst)
  return setmetatable({ rate = rate, burst = burst }, limit)
end
function limit:incoming(key)
  local last = memory:get(key)
  local excess = 0
  if last then
    excess = math.max(last.excess - self.rate * (clock - last.at) + 1, 0)
    if excess > self.burst then
      return nil, "rejected"
    end
  end
  memory:set(key, { excess = excess, at = clock })
  return excess / self.rate, excess
end

package.preload["resty.limit.req"] = function()
  return limit
end
package.preload["resty.sha256"] = function()
  return {
    new = function()
      local seen = {}
      return {
        update = function(_, part)
          seen[#seen + 1] = part
        end,
        final = function()
          return table.concat(seen)
        end,
      }
    end,
  }
end
package.preload["resty.string"] = function()
  return { to_hex = hex }
end
package.preload["cjson.safe"] = function()
  return {
    decode = function(text)
      return assert(loadstring(text))()
    end,
  }
end
table.insert(package.loaders, 2, function(name)
  local file = name:match("^crawlers%.(.+)$")
  return file and assert(loadfile(files .. "/" .. file .. ".lua"))
end)

local function escape(text)
  return (text:gsub("[^%w%-_.~]", function(char)
    return ("%%%02X"):format(char:byte())
  end))
end

local function leave(kind, detail)
  error({ kind = kind, detail = detail })
end

ngx = {
  HTTP_OK = 200,
  HTTP_NO_CONTENT = 204,
  HTTP_UNAUTHORIZED = 401,
  HTTP_TOO_MANY_REQUESTS = 429,
  ERR = "error",
  shared = { crawlers = memory },
  re = {
    find = function(subject, pattern, options)
      assert(options == "joD", options)
      return ask("find", pattern, subject) == "true" or nil
    end,
  },
  req = {
    get_method = function()
      return request.method
    end,
    set_uri = function(uri)
      request.question = uri
    end,
    clear_header = function() end,
  },
  socket = {
    tcp = function()
      return {
        settimeouts = function() end,
        connect = function()
          if request.check == "down" then
            return nil, "connection refused"
          end
          return true
        end,
        send = function(_, text)
          request.asked = text
          return #text
        end,
        receive = function()
          return "HTTP/1.0 " .. request.check .. " Some Words"
        end,
        close = function() end,
      }
    end,
  },
  encode_args = function(arguments)
    local name, value = next(arguments)
    return name .. "=" .. escape(value)
  end,
  decode_args = function(query)
    local found = {}
    for name, value in query:gmatch("([^&=]+)=([^&]*)") do
      found[name] = value:gsub("%%(%x%x)", unhex)
    end
    return found
  end,
  exit = function(status)
    leave("exit", tostring(status))
  end,
  exec = function(address)
    leave("exec", address)
  end,
  redirect = function(address)
    leave("redirect", address)
  end,
  sleep = function(seconds)
    request.waited = seconds
  end,
  log = function(_, ...)
    say("log", table.concat({ ... }))
  end,
  print = function(text)
    request.page = text
  end,
}

local function run(name)
  local done, left = pcall(assert(loadfile(files .. "/" .. name .. ".lua")))
  if not done and type(left) ~= "table" then
    error(left, 0)
  end
  return not done and left or nil
end

local function octets(address)
  if address:find(":", 1, true) then
    return unhex(address:gsub(":", ""))
  end
  return (address:gsub("(%d+)%.?", function(octet)
    return string.char(octet)
  end))
end

local function visit()
  if not run("ask") then
    ngx.status = tonumber(
      ask("app", request.question, ngx.var.crawlers_cookie or "", ngx.var.crawlers_authorization or "")
    )
    assert(not run("answer"))
    assert(ngx.status == 204, ngx.status)
  end
  ngx.ctx = {}
  return run("gate")
end

local function serve()
  ngx.ctx = {}
  ngx.header = {}
  ngx.status = 0
  ngx.var = {
    crawlers_rules = rules_path,
    crawlers_pages = pages_path,
    crawlers_path = request.path,
    crawlers_visitor = "",
    request_uri = request.uri,
    args = request.uri:match("%?(.*)$"),
    scheme = "https",
    host = "app.example",
    http_host = request.host,
    http_user_agent = request.agent,
    remote_addr = request.address,
    binary_remote_addr = octets(request.address),
    http_accept_language = request.language,
    http_cookie = request.cookie,
    http_authorization = request.authorization,
    http_x_forwarded_user = request.identity,
    http_remote_user = request.identity,
  }
  local visitor = require("crawlers.visitor")
  local way = visitor.way(visitor.rules())
  local left
  if way == "check" then
    left = run("notice")
  else
    left = visit()
  end
  local outcome, detail = "app", ngx.var.crawlers_notice or ""
  if left and left.kind == "exec" then
    assert(not run("busy"))
    outcome, detail = "busy", request.page or ngx.header["WWW-Authenticate"]
  elseif left then
    outcome, detail = left.kind, left.detail
  end
  local wait = tostring(ngx.header["Retry-After"])
  return outcome, detail, way, tostring(ngx.status), wait, request.asked or ngx.var.crawlers_agent or ""
end

local function names()
  local found = {}
  for name in pairs(kept) do
    if memory:get(name) ~= nil then
      found[#found + 1] = name
    end
  end
  return unpack(found)
end

for line in io.lines() do
  request = {}
  for name, value in line:gmatch("(%w+)=(%x*)") do
    request[name] = unhex(value)
  end
  clock = tonumber(request.at)
  if request.uri then
    say("done", serve())
  else
    say("done", names())
  end
end
