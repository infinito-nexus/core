local status = "passed"
ngx = {
  HTTP_UNAUTHORIZED = 401,
  var = {http_authorization = arg[2] ~= "" and arg[2] or nil, metricz_bearer_sha256 = arg[3]},
  exit = function(code) error({status = code}) end,
}
package.preload["resty.sha256"] = function()
  return {new = function()
    local seen = ""
    return {update = function(_, text) seen = seen .. text end, final = function() return seen end}
  end}
end
package.preload["resty.string"] = function()
  return {to_hex = function(text) return text end}
end
local ok, err = pcall(dofile, arg[1])
if not ok then status = type(err) == "table" and tostring(err.status) or ("error " .. tostring(err)) end
print(status)
