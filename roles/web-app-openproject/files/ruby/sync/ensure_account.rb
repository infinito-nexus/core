require "json"

order = JSON.parse(ENV.fetch("OPENPROJECT_SYNC"))
changed = false

projects = Project.where(identifier: order.fetch("projects").keys).to_a
missing = order.fetch("projects").except(*projects.map(&:identifier))
unnamed = missing.reject { |_, project| project["name"] }
abort "OpenProject has no project #{unnamed.keys.join(', ')}" unless unnamed.empty?

of_the_realm = ->(user) { user.ldap_auth_source_id || user.uses_external_authentication? }
account = order.fetch("account")
token = order.fetch("token")
user = User.find_by(login: account.fetch("login"))
held = Token::API.find_by_plaintext_value(token.fetch("value"))
opened = false
if user
  local = !of_the_realm.call(user)
  opened = local && (held&.user_id == user.id || user.check_password?(account.fetch("password")))
  roles = Member.where(user_id: user.id).to_a.flat_map { |member| member.roles.to_a }.map(&:name).uniq
  own = opened || (local && roles == [order.fetch("role").fetch("name")])
  abort "the account #{user.login} belongs to a person: neither the token nor the password of the sync opens it, and it holds not only the role of the sync" unless own
end

missing.each do |identifier, project|
  projects << Project.create!(
    name: project.fetch("name"),
    identifier: identifier,
    public: project.fetch("public", false),
    workspace_type: "project",
    enabled_module_names: %w[work_package_tracking],
    project_types: Type.all.map { |type| ProjectType.new(type: type) }
  )
  changed = true
end

user ||= User.new(login: account.fetch("login"))
user.assign_attributes(
  firstname: account.fetch("firstname"),
  lastname: account.fetch("lastname"),
  mail: account.fetch("mail"),
  admin: false,
  language: "en"
)
unless opened
  user.password = account.fetch("password")
  user.password_confirmation = account.fetch("password")
end
user.activate if user.new_record?
if user.changed? || !opened
  user.save!
  changed = true
end

if held.nil? || held.user_id != user.id
  Token::API.where(user_id: user.id).destroy_all
  Token::API.create!(
    user: user,
    token_name: token.fetch("name"),
    value: Token::API.hash_function(token.fetch("value"))
  )
  changed = true
end

role_name = order.fetch("role").fetch("name")
permissions = order.fetch("role").fetch("permissions").map(&:to_sym)
role = ProjectRole.find_by(name: role_name) || ProjectRole.new(name: role_name)
if role.new_record? || role.permissions.sort != permissions.sort
  role.permissions = permissions
  role.save!
  changed = true
end

moved = permissions.include?(:change_work_package_status) ? Workflow.all : []
moved.each do |workflow|
  transitions = workflow.status_transitions
  held_pairs = transitions.where(role_id: role.id).pluck(:old_status_id, :new_status_id)
  missing_pairs = workflow.statuses.pluck(:id).permutation(2).to_a - held_pairs
  missing_pairs.each do |old_status, new_status|
    transitions.create!(role: role, old_status_id: old_status, new_status_id: new_status)
    changed = true
  end
end

wanted = projects.map(&:id)
kept, surplus = Member.where(user_id: user.id).to_a.partition do |member|
  wanted.include?(member.project_id) && member.entity_id.nil? && member.roles.to_a == [role]
end
surplus.each(&:destroy!)
joined = projects.reject { |project| kept.map(&:project_id).include?(project.id) }
joined.each { |project| Member.create!(project: project, principal: user, roles: [role]) }
changed ||= surplus.any? || joined.any?

webhook = order["webhook"]
if webhook
  hook = Webhooks::Webhook.find_by(name: webhook.fetch("name")) || Webhooks::Webhook.new(name: webhook.fetch("name"))
  hook.assign_attributes(
    url: webhook.fetch("url"),
    description: "",
    secret: webhook.fetch("secret"),
    enabled: true,
    all_projects: false
  )
  if hook.new_record? || hook.changed?
    hook.save!
    changed = true
  end
  if hook.event_names.sort != webhook.fetch("events").sort
    hook.event_names = webhook.fetch("events")
    hook.save!
    changed = true
  end
  if hook.project_ids.sort != wanted.sort
    hook.project_ids = wanted
    changed = true
  end
end

realm = order.fetch("people").map { |person| person.fetch("username") }
bound = User.active.where(login: realm).select(&of_the_realm)

puts JSON.generate("changed" => changed, "people" => bound.to_h { |person| [person.login, person.id] })
