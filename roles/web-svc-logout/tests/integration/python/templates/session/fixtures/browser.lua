local now, visits, uses = 0, 0, 0
local browser, jars = "first", {}
local memory, held, ending, refused, declared = {}, {}, nil, nil, true
local forwarded, answer = "", {}
local logged, out = {}, {}

local function report(value)
  out[#out + 1] = tostring(value)
end

local function entry_of(key)
  assert(type(key) == "string" and key ~= "", "the memory of nginx knows no empty key")
  local entry = memory[key]
  return entry and entry.ends > now and entry or nil
end

local function oldest()
  local found
  for key, entry in pairs(memory) do
    if not found or entry.used < memory[found].used then found = key end
  end
  return found
end

local function entries_held()
  local count = 0
  for _ in pairs(memory) do count = count + 1 end
  return count
end

local dict = {}

function dict:get(key)
  local entry = held[key] or entry_of(key)
  if not entry then return nil end
  uses = uses + 1
  entry.used = uses
  local value = entry.value
  if ending and key:sub(1, #ending) == ending then
    entry.value, ending = false, nil
  end
  return value
end

function dict:set(key, value, life)
  local forced = false
  if not memory[key] then
    if refused and key:sub(1, #refused) == refused then return false, "no memory", false end
    local last = oldest()
    if last and not entry_of(last) then memory[last] = nil end
    while entries_held() >= node.entries do
      memory[oldest()] = nil
      forced = true
    end
  end
  uses = uses + 1
  memory[key] = { value = value, ends = now + life, used = uses }
  return true, nil, forced
end

function dict:add(key, value, life)
  if entry_of(key) then return false, "exists", false end
  return self:set(key, value, life)
end

function dict:replace(key, value, life)
  if not entry_of(key) then return false, "not found", false end
  return self:set(key, value, life)
end

function dict:incr(key, value, init, init_life)
  local entry = entry_of(key)
  if entry then
    entry.value = entry.value + value
    return entry.value
  end
  local kept, problem, forced = self:set(key, init + value, init_life)
  return kept and init + value or nil, problem, forced
end

function dict:delete(key)
  memory[key] = nil
end

function dict:expire(key, life)
  local entry = entry_of(key)
  if not entry then return nil, "not found" end
  entry.ends = now + life
  return true
end

function dict:ttl(key)
  local entry = entry_of(key)
  if not entry then return nil, "not found" end
  return entry.ends - now
end

local function belongs_to(host, domain)
  return host == domain or host:sub(-#domain - 1) == "." .. domain
end

local function lies_below(path, folder)
  if path == folder then return true end
  return path:sub(1, #folder) == folder and (folder:sub(-1) == "/" or path:sub(#folder + 1, #folder + 1) == "/")
end

local function jar()
  jars[browser] = jars[browser] or {}
  return jars[browser]
end

local function sent_to(host, path)
  local sent = {}
  for position, cookie in ipairs(jar()) do
    local reaches = cookie.host_only and host == cookie.domain or not cookie.host_only and belongs_to(host, cookie.domain)
    if reaches and cookie.ends > now and lies_below(path, cookie.path) then
      sent[#sent + 1] = { cookie = cookie, position = position }
    end
  end
  table.sort(sent, function(one, other)
    if #one.cookie.path ~= #other.cookie.path then return #one.cookie.path > #other.cookie.path end
    return one.position < other.position
  end)
  return sent
end

local function terms_of_line(line)
  local terms = {}
  for term in line:gmatch(";%s*([^;]*)") do
    local key, content = term:match("^([^=]*)=?(.*)$")
    terms[key:lower()] = content
  end
  terms.domain = terms.domain and terms.domain:gsub("^%.", "")
  return terms
end

local function accepts(place, name, terms)
  if terms.secure and place.scheme ~= "https" then return false end
  if name:find("^__Host%-") and (not terms.secure or terms.path ~= "/" or terms.domain) then return false end
  return not terms.domain or terms.domain:find(".", 1, true) and belongs_to(place.host, terms.domain)
end

local function forget(cookie)
  for position, known in ipairs(jar()) do
    if
      known.name == cookie.name
      and known.domain == cookie.domain
      and known.host_only == cookie.host_only
      and known.path == cookie.path
    then
      table.remove(jar(), position)
      return
    end
  end
end

local function store(place, line)
  local name, value = line:match("^([^=;]*)=([^;]*)")
  local terms = terms_of_line(line)
  if name .. value == "" or not accepts(place, name, terms) then return end
  local cookie = {
    name = name,
    value = value,
    domain = terms.domain or place.host,
    host_only = not terms.domain,
    path = terms.path or "/",
    ends = now + tonumber(terms["max-age"] or math.huge),
    terms = line:match("; (.*)$") or "",
  }
  forget(cookie)
  if cookie.ends > now then table.insert(jar(), cookie) end
end

local function cookie_of(host, name)
  for _, sent in ipairs(sent_to(host, "/")) do
    if sent.cookie.name == name then return sent.cookie end
  end
  return nil
end

local function lines_of(headers)
  local lines = headers["Set-Cookie"] or {}
  return type(lines) == "string" and { lines } or lines
end

local function clear_cookies(host)
  local site = host:match("([^.]+%.[^.]+)$")
  for position = #jar(), 1, -1 do
    if belongs_to(jar()[position].domain, site) then table.remove(jar(), position) end
  end
end

local function variables(scheme, host, target, sent, headers)
  local uri, query = target:match("^([^?]*)%??(.*)$")
  local var = {
    uri = uri,
    request_uri = target,
    args = query,
    host = host,
    server_name = host,
    scheme = scheme,
    csp = "",
    request_id = string.format("%032x", visits),
  }
  for key, value in query:gmatch("([^&=]+)=([^&]*)") do
    var["arg_" .. key] = var["arg_" .. key] or value
  end
  local pairs_sent = {}
  for _, entry in ipairs(sent) do
    local name = entry.cookie.name
    pairs_sent[#pairs_sent + 1] = (name == "" and "" or name .. "=") .. entry.cookie.value
  end
  if #pairs_sent > 0 then var.http_cookie = table.concat(pairs_sent, "; ") end
  for name, value in pairs(headers) do var["http_" .. name] = value end
  return var
end

local function digest(text)
  local parts = {}
  for part = 1, 4 do
    local sum = part
    for position = 1, #text do sum = (sum * 33 + text:byte(position)) % 2 ^ 32 end
    parts[part] = string.format("%08x", sum)
  end
  return table.concat(parts)
end

local function log_without_request(_, action)
  local request = ngx.var
  ngx.var = nil
  ngx.log = function(level, ...) logged[#logged + 1] = level .. " " .. table.concat({ ... }) end
  action(false)
  ngx.var = request
  ngx.log = function() error("a line of the request log carries the address with its code", 0) end
  return true
end

function visit(place, method, target, upstream, answered, headers)
  visits = visits + 1
  local path = target:match("^[^?]*")
  local sent = sent_to(place.host, path)
  local var = variables(place.scheme, place.host, target, sent, headers)
  var.upstream_http_location = upstream.Location
  forwarded = var.http_cookie
  ngx = {
    var = var,
    ctx = {},
    shared = { sso_sessions = declared and dict or nil },
    header = upstream,
    status = answered,
    ERR = "error",
    WARN = "warn",
    HTTP_OK = 200,
    HTTP_MOVED_TEMPORARILY = 302,
    HTTP_SEE_OTHER = 303,
    HTTP_UNAUTHORIZED = 401,
    log = function() error("a line of the request log carries the address with its code", 0) end,
    timer = { at = log_without_request },
    md5 = digest,
    req = {
      get_method = function() return method end,
      set_header = function(name, value)
        assert(name == "Cookie")
        forwarded = value
      end,
    },
    exit = function(status) error({ status = status }) end,
    redirect = function(location, status)
      upstream.Location = location
      error({ status = status or 302 })
    end,
  }
  local status = answered
  if place.block ~= "" then
    local passed, stop = pcall(assert(loadfile(place.block)))
    if not passed then
      if type(stop) ~= "table" then error(stop, 0) end
      status = stop.status
      forwarded = "nothing"
    end
  end
  answer = upstream
  for _, line in ipairs(lines_of(upstream)) do store(place, line) end
  local cleared = upstream["Clear-Site-Data"] or ""
  if cleared:find('"cookies"', 1, true) then clear_cookies(place.host) end
  local app = cookie_of(place.host, "app")
  report(table.concat({
    status,
    upstream.Location or "-",
    app and app.value or "-",
    cleared:find('"storage"', 1, true) and "wiped" or "kept",
  }, " "))
end

function open_app(place)
  store(place, "app=alive; Path=/")
end

function plant(place, line)
  store(place, line)
end

function use_browser(name)
  browser = name
end

function wait(seconds)
  now = now + seconds
end

function restart_proxy()
  memory = {}
end

function undeclare_memory()
  declared = false
end

function refuse(prefix)
  refused = prefix
end

function two_workers_read(prefix)
  for key, entry in pairs(memory) do
    if key:sub(1, #prefix) == prefix then held[key] = entry end
  end
end

function another_worker_ends_after_the_next_read(prefix)
  ending = prefix
end

function both_have_answered()
  held = {}
end

function lose(place, name)
  for position = #jar(), 1, -1 do
    local cookie = jar()[position]
    if cookie.name == name and cookie.domain == place.host then table.remove(jar(), position) end
  end
end

function value_of(place, name)
  local cookie = cookie_of(place.host, name)
  report(cookie and cookie.value or "-")
end

function terms_of(place, name)
  report(cookie_of(place.host, name).terms)
end

function names_sent_to(place, path)
  local names = {}
  for _, entry in ipairs(sent_to(place.host, path)) do names[#names + 1] = entry.cookie.name end
  report(#names > 0 and table.concat(names, " ") or "-")
end

function the_app_receives()
  report(forwarded or "-")
end

function answers_with(name)
  report(answer[name] or "-")
end

function size_of_answer()
  local size = 0
  for _, line in ipairs(lines_of(answer)) do size = size + #"Set-Cookie: \r\n" + #line end
  report(size)
end

function size_of_memory()
  local alive = 0
  for key in pairs(memory) do
    if entry_of(key) then alive = alive + 1 end
  end
  report(alive)
end

function log_lines()
  report(#logged > 0 and table.concat(logged, " | ") or "-")
end

dofile(arg[1])
io.write(table.concat(out, "\n"))
