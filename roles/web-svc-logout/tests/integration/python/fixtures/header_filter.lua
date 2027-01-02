local vars = {}
for index = 3, #arg do
    local name, value = arg[index]:match("^([^=]+)=(.*)$")
    vars[name] = value
end
ngx = {status = tonumber(arg[2]), var = vars, header = {}, time = function() return tonumber(vars.now) end}
ngx.now = ngx.time
ngx.req = {start_time = function() return tonumber(vars.now) - tonumber(vars.took or 0) end}
dofile(arg[1])
io.write(ngx.status, "\n")
for name, value in pairs(ngx.header) do
    io.write(name, ": ", value, "\n")
end
