local cookies = require("crawlers.cookies")

local M = {}

function M.agent(check)
  return (ngx.var.http_user_agent or ""):sub(1, check.agent_length)
end

local function status_of(check)
  local socket = ngx.socket.tcp()
  socket:settimeouts(check.timeout, check.timeout, check.timeout)
  local ok, err = socket:connect("unix:" .. check.socket)
  if not ok then
    return nil, err
  end
  local own = cookies.select(function(cookie)
    return cookie:sub(1, #check.cookie) == check.cookie
  end)
  local sent
  sent, err = socket:send(table.concat({
    "GET " .. check.question .. " HTTP/1.0",
    "Host: " .. ngx.var.host,
    "User-Agent: " .. M.agent(check),
    "X-Real-IP: " .. ngx.var.remote_addr,
    "Cookie: " .. own,
    "",
    "",
  }, "\r\n"))
  if not sent then
    return nil, err
  end
  local line
  line, err = socket:receive("*l")
  socket:close()
  if not line then
    return nil, err
  end
  return tonumber(line:match("^HTTP/%d%.%d (%d%d%d)")), line
end

function M.passed(check)
  local status, detail = status_of(check)
  if status and status < 500 then
    return status == ngx.HTTP_OK
  end
  ngx.log(ngx.ERR, "crawlers: the check page gives no verdict: ", detail)
  return true
end

function M.address(check)
  local host = ngx.var.http_host or ngx.var.host
  local back = ngx.var.scheme .. "://" .. host .. ngx.var.request_uri
  return check.page .. "?" .. ngx.encode_args({ redir = back })
end

return M
