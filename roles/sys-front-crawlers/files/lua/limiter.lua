local limit_req = require("resty.limit.req")

local M = {}

local function network()
  local address = ngx.var.binary_remote_addr
  return #address == 16 and address:sub(1, 8) or address
end

local function take(key, limit)
  local shared = assert(limit_req.new("crawlers", limit.rate, limit.burst))
  local wait, err = shared:incoming(key, true)
  if wait then
    ngx.shared.crawlers:expire(key, limit.burst / limit.rate + 1)
    return wait
  end
  if err ~= "rejected" then
    error("crawlers: the common limit cannot count: " .. err)
  end
  return nil
end

function M.wait(key, limit)
  local own = take(key .. ":" .. network(), limit.each)
  local common = own and take(key, limit)
  return common and math.max(own, common)
end

return M
