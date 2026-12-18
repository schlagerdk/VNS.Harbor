-- Written by VNS Harbor (harbor servers mail-visitor-ip): the X-Visitor-IP header a website adds to the mail its forms
-- send, kept as the option of a symbol that weighs nothing, so Rspamd's history shows who filled in the form; the mail
-- of a visitor in Harbor's block list refused; and Harbor's rules (Mail, Rspamd: Rules) counted in Redis: the same
-- visitor, or the same message to the same recipients, so many times within so many minutes, watched or blocked.
-- Each message a rule counts says so (how many it has counted), so the list shows what a rule would do before it does.
-- The same message is counted also where it names no visitor, from the networks mailcow relays for (the sites'
-- servers), not the mail of its own mailbox users. A newsletter (List-Unsubscribe, as every list mail has it) is
-- neither counted nor refused for its visitor: sent by an editor, it names the editor in every one of its messages.
-- Harbor writes this file again as it is: changes made here are lost.
-- VNS Harbor module version @@VERSION@@
local rspamd_ip = require "rspamd_ip"
local rspamd_logger = require "rspamd_logger"
local hash = require "rspamd_cryptobox_hash"
local lua_redis = require "lua_redis"
local lua_maps = require "lua_maps"
local ucl = require "ucl"

local N = "vns_visitor_ip"

-- The visitors blocked from Mail's Rspamd list, an address a line; Rspamd reads it again within its map_watch_interval
local blocked = rspamd_config:add_map({
	type = "radix",
	url = "@@BLOCKED_MAP@@",
	description = "Visitors whose form mail is refused (VNS Harbor)",
})

-- The networks mailcow relays for without a login (its local_addrs): the sites' servers
local options = rspamd_config:get_all_opt("options") or {}
local relayed = options.local_addrs and lua_maps.map_add_from_ucl(options.local_addrs, "radix", "Networks mailcow relays for (VNS Harbor)")

-- Harbor's rules, read again as the file changes: only the ones on, and only as Harbor writes them
local rules = {}
local function clean_rules(found)
	local kept = {}
	if type(found) ~= "table" or type(found.rules) ~= "table" then
		return kept
	end
	for _, rule in ipairs(found.rules) do
		local count, minutes, hours = tonumber(rule.count), tonumber(rule.minutes), tonumber(rule.hours or 24)
		if type(rule.id) == "string" and rule.id:match("^[a-z0-9-]+$") and #rule.id <= 32 and rule.on ~= false
				and (rule.kind == "visitor" or rule.kind == "message") and (rule.action == "watch" or rule.action == "block")
				and count and count >= 2 and count <= 1000 and minutes and minutes >= 1 and minutes <= 1440
				and hours and hours >= 1 and hours <= 8760 then
			table.insert(kept, { id = rule.id, kind = rule.kind, action = rule.action, count = math.floor(count),
				seconds = math.floor(minutes * 60), hold = math.floor(hours * 3600) })
		end
	end
	return kept
end
rspamd_config:add_map({
	type = "callback",
	url = "@@RULES_MAP@@",
	description = "Harbor's rules for form mail (VNS Harbor)",
	callback = function(data)
		local parser = ucl.parser()
		local ok, err = parser:parse_string(tostring(data or ""))
		if not ok then
			rspamd_logger.errx(rspamd_config, "%s: the rules cannot be read: %s", N, err)
			return
		end
		rules = clean_rules(parser:get_object())
	end,
})

-- One call to Redis a message: whether the visitor was blocked by a rule, then each rule counted (the visitor's
-- address, or the message's own fingerprint: none for a visitor's rule where the message names no visitor), and a
-- rule that blocks blocking the visitor for its hours. Each rule counted as id=action=n, n the times so far
local SCRIPT = [[
local ip, fingerprint = KEYS[1], KEYS[2]
local was = ip ~= '' and redis.call('GET', 'vns:blocked:' .. ip) or false
local counted = {}
local i = 3
while KEYS[i] do
	local id, kind, count, seconds, action, hold = KEYS[i], KEYS[i + 1], tonumber(KEYS[i + 2]), tonumber(KEYS[i + 3]), KEYS[i + 4], tonumber(KEYS[i + 5])
	local who = kind == 'message' and fingerprint or ip
	if who ~= '' then
		local key = 'vns:rule:' .. id .. ':' .. who
		local n = redis.call('INCR', key)
		if n == 1 then
			redis.call('EXPIRE', key, seconds)
		end
		table.insert(counted, id .. '=' .. action .. '=' .. n)
		if n >= count and action == 'block' and ip ~= '' and not was then
			redis.call('SET', 'vns:blocked:' .. ip, id, 'EX', hold)
		end
	end
	i = i + 6
end
return {was or '', unpack(counted)}
]]
local redis_params = lua_redis.parse_redis_server(N) or lua_redis.parse_redis_server("redis")
local script_id = redis_params and lua_redis.add_redis_script(SCRIPT, redis_params)

-- The same message: from the same sender to the same recipients, with the same subject and the same text. The same
-- text to someone else is not the same message
local function fingerprint(task)
	local from = task:get_from("mime") or task:get_from("smtp") or {}
	local to = {}
	for _, rcpt in ipairs(task:get_recipients("any") or {}) do
		table.insert(to, string.lower(rcpt.addr or ""))
	end
	table.sort(to)
	local parts = { string.lower((from[1] or {}).addr or ""), table.concat(to, ","), task:get_subject() or "", task:get_digest() or "" }
	return hash.create(table.concat(parts, "\n")):hex():sub(1, 32)
end

local id = rspamd_config:register_symbol({
	name = "@@SYMBOL@@",
	type = "normal",
	score = 0.0,
	group = "vns",
	description = "The visitor's address from the X-Visitor-IP header (shown only, weighs nothing)",
	callback = function(task)
		-- The first address only (a list such as X-Forwarded-For's), and only one that is an address
		local value = task:get_header("X-Visitor-IP")
		local first = value and value:match("^%s*([^%s,;]+)")
		local ip = first and #first <= 45 and rspamd_ip.from_string(first)
		if ip and not ip:is_valid() then
			ip = nil
		end
		local address, visitor = "", ""
		if ip then
			address = ip:to_string()
			task:insert_result("@@SYMBOL@@", 1.0, address)
			-- The visitor as Harbor blocks and counts it: an IPv6 address by its /64, the line whose own addresses
			-- change by themselves within it (the block list holds such a /64 as a network)
			visitor = address
			if ip:get_version() == 6 then
				visitor = ip:apply_mask(64):to_string() .. "/64"
			end
		end
		-- No visitor: the same message is counted only where it comes from the sites' servers, not a mailbox user
		if not ip then
			local from = task:get_from_ip()
			if task:get_user() or not (relayed and from and from:is_valid() and relayed:get_key(from)) then
				return
			end
		end
		-- A newsletter: its visitor shown, never blocked or counted
		if task:get_header("List-Unsubscribe") then
			task:insert_result("@@NEWSLETTER@@", 1.0)
			return
		end
		if ip and blocked and blocked:get_key(ip) then
			task:insert_result("@@BLOCKED_SYMBOL@@", 1.0, visitor)
			return
		end
		if not script_id or #rules == 0 then
			return
		end
		local wanted = {}
		for _, rule in ipairs(rules) do
			wanted[rule.id] = rule
		end
		local keys = { visitor, fingerprint(task) }
		-- The series a message is counted in, told apart in the list: the same message, or the same visitor's, again
		local series = { message = keys[2]:sub(1, 8), visitor = visitor ~= "" and hash.create(visitor):hex():sub(1, 8) or "" }
		for _, rule in ipairs(rules) do
			for _, each in ipairs({ rule.id, rule.kind, tostring(rule.count), tostring(rule.seconds), rule.action, tostring(rule.hold) }) do
				table.insert(keys, each)
			end
		end
		lua_redis.exec_redis_script(script_id, { task = task, is_write = true, key = keys[2] }, function(err, data)
			if err or type(data) ~= "table" then
				if err then
					rspamd_logger.errx(task, "%s: Redis did not answer: %s", N, err)
				end
				return
			end
			if data[1] and tostring(data[1]) ~= "" then
				task:insert_result("@@BLOCKED_SYMBOL@@", 1.0, visitor, "rule " .. tostring(data[1]))
				return
			end
			-- Every rule that counted it, as id:n/count:series; the ones it came to their count met it, blocked or watched
			local counts = {}
			for i = 2, #data do
				local rule, action, n = tostring(data[i]):match("^(.-)=(%a+)=(%d+)$")
				n = tonumber(n)
				local each = rule and wanted[rule]
				if each and n then
					table.insert(counts, rule .. ":" .. n .. "/" .. each.count .. ":" .. series[each.kind])
					if n >= each.count then
						task:insert_result(action == "block" and "@@RULE_BLOCKED@@" or "@@RULE_WATCH@@", 1.0, rule)
					end
				end
			end
			if #counts > 0 then
				task:insert_result("@@RULE_COUNT@@", 1.0, counts)
			end
		end, keys)
	end,
})

rspamd_config:register_symbol({
	name = "@@BLOCKED_SYMBOL@@",
	type = "virtual",
	parent = id,
	score = @@SCORE@@,
	group = "vns",
	description = "The visitor in X-Visitor-IP is blocked (Harbor's block list, or one of its rules)",
})
rspamd_config:register_symbol({
	name = "@@RULE_BLOCKED@@",
	type = "virtual",
	parent = id,
	score = @@SCORE@@,
	group = "vns",
	description = "One of Harbor's rules blocked the visitor: this message, and theirs for the rule's hours",
})
rspamd_config:register_symbol({
	name = "@@NEWSLETTER@@",
	type = "virtual",
	parent = id,
	score = 0.0,
	group = "vns",
	description = "A newsletter (List-Unsubscribe): Harbor's block list and rules leave it alone (shown only, weighs nothing)",
})
rspamd_config:register_symbol({
	name = "@@RULE_COUNT@@",
	type = "virtual",
	parent = id,
	score = 0.0,
	group = "vns",
	description = "Harbor's rules that counted the message, and how many times so far (shown only, weighs nothing)",
})
rspamd_config:register_symbol({
	name = "@@RULE_WATCH@@",
	type = "virtual",
	parent = id,
	score = 0.0,
	group = "vns",
	description = "One of Harbor's rules, watching only, would have blocked the visitor",
})
