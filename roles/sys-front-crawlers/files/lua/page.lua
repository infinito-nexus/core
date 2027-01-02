local cjson = require("cjson.safe")

local M = {}

local ENTITIES = { ["&"] = "&amp;", ["<"] = "&lt;", [">"] = "&gt;", ['"'] = "&quot;", ["'"] = "&#39;" }

local loaded = {}

local function read(name)
  local path = ngx.var.crawlers_pages .. name
  if not loaded[path] then
    local file = assert(io.open(path, "r"))
    loaded[path] = file:read("*a")
    file:close()
  end
  return loaded[path]
end

local function catalogue()
  if not loaded.catalogue then
    loaded.catalogue = assert(cjson.decode(read("texts.json")))
  end
  return loaded.catalogue
end

local function language(texts)
  for tag in (ngx.var.http_accept_language or ""):gmatch("[^,]+") do
    local code = (tag:match("^%s*(%a+)") or ""):lower()
    if texts[code] then
      return code
    end
  end
  return "en"
end

function M.fill(name, sign_in)
  local texts = catalogue()
  local code = language(texts)
  local values = { lang = code, sign_in_address = sign_in }
  for key, text in pairs(texts[code]) do
    values[key] = text
  end
  return (read(name):gsub("%[%[([%w_]+)%]%]", function(key)
    return (assert(values[key], key):gsub("[&<>\"']", ENTITIES))
  end))
end

return M
