local capabilities = require "st.capabilities"
local Driver = require "st.driver"
local cosock = require "cosock"
local socket = require "cosock.socket"
local http = require "cosock.socket.http"
local ltn12 = require "ltn12"
local json = require "st.json"
local log = require "log"

local PARENT_DNI = "wajo357-lutron-bridge"
local PARENT_PROFILE = "lutron-bridge-v1"
local UDP_PORT = 5065
local HTTP_TIMEOUT = 4
local CMD_HOLD_SEC = 6

local discovered_ip = nil
local sync_loop_started = false

local function emit_delta(device, key, cap_event)
  local val_str = tostring(cap_event.value.value)
  local field = "ev_" .. key
  if device:get_field(field) ~= val_str then
    device:set_field(field, val_str, { persist = false })
    device:emit_event(cap_event)
  end
end

local function clear_ev_fields(device)
  device:set_field("ev_switch", nil, { persist = false })
  device:set_field("ev_level", nil, { persist = false })
end

local function set_cmd_hold(device, key)
  device:set_field("cmd_ts_" .. key, os.time(), { persist = false })
end

local function is_cmd_held(device, key)
  local ts = device:get_field("cmd_ts_" .. key)
  return ts ~= nil and (os.time() - ts) < CMD_HOLD_SEC
end

local function get_parent(driver)
  for _, dev in ipairs(driver:get_devices()) do
    if dev.device_network_id == PARENT_DNI then
      return dev
    end
  end
  return nil
end

local function get_bridge_url(parent)
  local prefs = (parent and parent.preferences) or {}
  local ip = prefs.bridgeIpOverride
  if not ip or ip == "" then
    ip = discovered_ip or (parent and parent:get_field("discovered_ip"))
  end
  if not ip or ip == "" then
    return nil
  end
  local port = tonumber(prefs.bridgePort) or 5064
  return string.format("http://%s:%d", ip, port)
end

local function discover_bridge_udp()
  local udp = socket.udp()
  udp:setoption("broadcast", true)
  udp:settimeout(2)
  udp:sendto("DISCOVER_LUTRON_BRIDGE", "255.255.255.255", UDP_PORT)
  local data, ip = udp:receivefrom()
  pcall(function() udp:close() end)
  if data and ip then
    local ok, parsed = pcall(json.decode, data)
    if ok and parsed and parsed.service == "lutron-bridge" then
      discovered_ip = ip
      log.info("Discovered Lutron Pi Bridge at " .. ip)
      return ip
    end
  end
  return nil
end

local function http_get_json(url)
  local resp_chunks = {}
  local _, code = http.request({
    url = url,
    method = "GET",
    sink = ltn12.sink.table(resp_chunks),
    timeout = HTTP_TIMEOUT,
  })
  if code == 200 then
    local ok, parsed = pcall(json.decode, table.concat(resp_chunks))
    if ok then return parsed end
  end
  return nil
end

local function http_post_json(url, body_tbl)
  local body_str = json.encode(body_tbl)
  local resp_chunks = {}
  local _, code = http.request({
    url = url,
    method = "POST",
    headers = {
      ["Content-Type"] = "application/json",
      ["Content-Length"] = tostring(#body_str),
    },
    source = ltn12.source.string(body_str),
    sink = ltn12.sink.table(resp_chunks),
    timeout = HTTP_TIMEOUT,
  })
  return code == 200
end

local function find_child(driver, lutron_id)
  local dni = "lutron-leap-" .. tostring(lutron_id)
  for _, dev in ipairs(driver:get_devices()) do
    if dev.device_network_id == dni then
      return dev
    end
  end
  return nil
end

local function profile_for_category(category)
  if category == "switch" then
    return "lutron-switch-v1"
  end
  return "lutron-dimmer-v1"
end

local function sync_devices(driver, parent)
  local base_url = get_bridge_url(parent)
  if not base_url then
    discover_bridge_udp()
    base_url = get_bridge_url(parent)
    if not base_url then return end
  end

  local payload = http_get_json(base_url .. "/api/devices")
  if not payload or not payload.devices then
    return
  end

  if payload.online then
    parent:online()
  else
    parent:offline()
  end

  for _, item in ipairs(payload.devices) do
    local child = find_child(driver, item.id)
    if not child then
      local dni = "lutron-leap-" .. tostring(item.id)
      local prof = profile_for_category(item.category)
      log.info(string.format("Creating Lutron child device: %s (%s)", item.name, dni))
      driver:try_create_device({
        type = "LAN",
        device_network_id = dni,
        label = item.name,
        profile = prof,
        manufacturer = "Lutron",
        model = item.model or "Caseta",
        parent_device_id = parent.id,
        vendor_provided_label = item.name,
      })
    else
      if item.online then
        child:online()
      else
        child:offline()
      end

      if not is_cmd_held(child, "switch") then
        if item.switch == "on" then
          emit_delta(child, "switch", capabilities.switch.switch.on())
        else
          emit_delta(child, "switch", capabilities.switch.switch.off())
        end
      end

      if item.category == "dimmer" and item.level and item.level > 0 and not is_cmd_held(child, "level") then
        emit_delta(child, "level", capabilities.switchLevel.level(tonumber(item.level)))
      end
    end
  end
end

local function start_sync_loop(driver, parent)
  if sync_loop_started then return end
  sync_loop_started = true

  cosock.spawn(function()
    while sync_loop_started do
      sync_devices(driver, parent)
      local interval = (parent.preferences and tonumber(parent.preferences.pollInterval)) or 5
      socket.sleep(math.max(2, interval))
    end
  end, "lutron_leap_sync_loop")
end

local function get_lutron_id(device)
  return device.device_network_id:match("^lutron%-leap%-(.+)$")
end

local function dispatch_command(driver, device, command_name, value)
  local lutron_id = get_lutron_id(device)
  if not lutron_id then return end
  local parent = get_parent(driver)
  if not parent then return end

  cosock.spawn(function()
    local base_url = get_bridge_url(parent)
    if base_url then
      http_post_json(base_url .. "/api/command", {
        device_id = lutron_id,
        command = command_name,
        value = value,
      })
    end
  end, "lutron_leap_cmd")
end

local function handle_on(driver, device)
  local last_lvl = device:get_field("last_nonzero_level") or 100
  set_cmd_hold(device, "switch")
  set_cmd_hold(device, "level")
  emit_delta(device, "switch", capabilities.switch.switch.on())
  if device:supports_capability(capabilities.switchLevel) then
    emit_delta(device, "level", capabilities.switchLevel.level(last_lvl))
  end
  dispatch_command(driver, device, "on", last_lvl)
end

local function handle_off(driver, device)
  set_cmd_hold(device, "switch")
  emit_delta(device, "switch", capabilities.switch.switch.off())
  dispatch_command(driver, device, "off", 0)
end

local function handle_set_level(driver, device, cmd)
  local lvl = math.max(0, math.min(100, math.floor(tonumber(cmd.args.level) or 0)))
  if lvl > 0 then
    device:set_field("last_nonzero_level", lvl, { persist = true })
  end
  set_cmd_hold(device, "switch")
  set_cmd_hold(device, "level")
  if lvl > 0 then
    emit_delta(device, "switch", capabilities.switch.switch.on())
    emit_delta(device, "level", capabilities.switchLevel.level(lvl))
  else
    emit_delta(device, "switch", capabilities.switch.switch.off())
  end
  dispatch_command(driver, device, "setLevel", lvl)
end

local function handle_refresh(driver, device)
  clear_ev_fields(device)
  local parent = get_parent(driver)
  if parent then
    cosock.spawn(function()
      sync_devices(driver, parent)
    end, "lutron_leap_refresh")
  end
end

local function discovery_handler(driver, _, should_continue)
  discover_bridge_udp()
  if not get_parent(driver) then
    driver:try_create_device({
      type = "LAN",
      device_network_id = PARENT_DNI,
      label = "Lutron Local Bridge",
      profile = PARENT_PROFILE,
      manufacturer = "Wajo357",
      model = "Lutron LEAP Bridge",
      vendor_provided_label = "Lutron Local Bridge",
    })
  end
end

local function device_init(driver, device)
  if device.device_network_id == PARENT_DNI then
    device:try_update_metadata({ profile = PARENT_PROFILE })
    if discovered_ip then
      device:set_field("discovered_ip", discovered_ip, { persist = true })
    end
    device:online()
    start_sync_loop(driver, device)
  else
    clear_ev_fields(device)
    device:online()
  end
end

local function info_changed(driver, device, event, args)
  if device.device_network_id == PARENT_DNI then
    cosock.spawn(function()
      sync_devices(driver, device)
    end, "lutron_leap_prefs_sync")
  end
end

local lutron_leap_driver = Driver("lutron-leap-driver", {
  discovery = discovery_handler,
  lifecycle_handlers = {
    init = device_init,
    infoChanged = info_changed,
  },
  capability_handlers = {
    [capabilities.switch.ID] = {
      [capabilities.switch.commands.on.NAME] = handle_on,
      [capabilities.switch.commands.off.NAME] = handle_off,
    },
    [capabilities.switchLevel.ID] = {
      [capabilities.switchLevel.commands.setLevel.NAME] = handle_set_level,
    },
    [capabilities.refresh.ID] = {
      [capabilities.refresh.commands.refresh.NAME] = handle_refresh,
    },
  },
})

lutron_leap_driver:run()
