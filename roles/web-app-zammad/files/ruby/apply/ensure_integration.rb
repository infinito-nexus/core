require "json"

order = JSON.parse(ENV.fetch("ZAMMAD_INTEGRATION"))
changed = false
UserInfo.current_user_id = 1

wanted = order.fetch("groups")
groups = Group.where(active: true).to_a
unknown = wanted - groups.map(&:name)
abort "Zammad has no active group #{unknown.join(', ')}" unless unknown.empty?
groups = groups.select { |group| wanted.include?(group.name) } unless order.fetch("every_group")

account = order.fetch("account")
user = User.find_or_initialize_by(login: account.fetch("login"))
opened = false
unless user.new_record?
  held = Token.find_by(action: "api", token: order.fetch("token").fetch("value"))
  stored = user.password.to_s
  opened = held&.user_id == user.id || (!stored.empty? && PasswordHash.verified?(stored, account.fetch("password")))
  made_here = user.roles.map(&:name) == [order.fetch("role").fetch("name")]
  abort "the account #{user.login} belongs to a person: neither the token nor the password of the sync opens it, and it holds not only the role of the sync" unless opened || made_here
end

unless Setting.get("api_token_access")
  Setting.set("api_token_access", true)
  changed = true
end

permissions = order.fetch("role").fetch("permissions").map { |name| Permission.find_by!(name: name) }
role = Role.find_or_initialize_by(name: order.fetch("role").fetch("name"))
if role.new_record? || role.permissions.map(&:name).sort != permissions.map(&:name).sort
  role.permissions = permissions
  role.save!
  changed = true
end

silent = { "matrix" => {} }
user.password = account.fetch("password") unless opened
user.assign_attributes(
  firstname: account.fetch("firstname"),
  lastname: account.fetch("lastname"),
  email: account.fetch("email"),
  active: true
)
user.preferences[:notification_config] = silent if user.preferences[:notification_config] != silent
stray = user.roles.to_a != [role]
user.roles = [role] if stray
if stray || user.new_record? || user.changed?
  user.save!
  changed = true
end

access = groups.to_h { |group| [group.name, order.fetch("access").sort] }
if user.group_names_access_map.transform_values(&:sort) != access
  user.group_names_access_map = access
  user.save!
  changed = true
end

label = order.fetch("token").fetch("name")
scope = { "permission" => permissions.map(&:name) }
token = Token.find_by(action: "api", user_id: user.id, name: label) ||
        Token.create!(action: "api", persistent: true, user: user, name: label, preferences: scope)
token.preferences = scope if token.preferences != scope
token.token = order.fetch("token").fetch("value")
if token.changed?
  token.save!
  changed = true
end

puts JSON.generate(
  "changed" => changed,
  "groups" => groups.to_h { |group| [group.name, group.id] },
  "states" => Ticket::State.by_category(:open).pluck(:id).sort
)
