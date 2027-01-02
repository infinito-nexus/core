local M = {}

function M.name_of(cookie)
  return cookie:sub(1, (cookie:find("=", 1, true) or 1) - 1)
end

function M.select(wanted)
  local found = {}
  for pair in (ngx.var.http_cookie or ""):gmatch("[^;]+") do
    local first = pair:find("%S")
    local cookie = first and pair:match("^.*%S", first)
    if cookie and wanted(cookie) then
      found[#found + 1] = cookie
    end
  end
  return table.concat(found, "; ")
end

return M
