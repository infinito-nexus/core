# Env (from the container):
#   GITLAB_RBAC_ADMINISTRATORS  JSON list of {username, email, name} holding the administrator role
#   GITLAB_RBAC_EXTERNALS       JSON list of {username, email, name} holding the external role
#   GITLAB_RBAC_KEEP_ADMINS     JSON list of usernames that stay administrators outside the role group
#
# A member's account is the one its openid_connect identity belongs to. An account without such an identity is promoted
# only by GITLAB_RBAC_KEEP_ADMINS, and it is restricted when it carries the username or an e-mail of an external member.
#
# Exit: 0 with one "CHANGED <username> admin=<bool> external=<bool>" line per changed account,
# else "UNCHANGED", on stdout; 1 with the validation errors on stderr.
require 'json'
require 'set'

def resolve_ids(members)
  members.filter_map do |member|
    Identity.with_extern_uid('openid_connect', member.fetch('username')).take&.user_id
  end.to_set
end

def unlinked_ids(members)
  carriers = members.flat_map do |member|
    email = member.fetch('email')
    [User.find_by_username(member.fetch('username')), (User.find_by_any_email(email) unless email.empty?)]
  end
  carriers.compact.map(&:id).to_set - Identity.where(provider: 'openid_connect').pluck(:user_id)
end

administrators = resolve_ids(JSON.parse(ENV.fetch('GITLAB_RBAC_ADMINISTRATORS')))
external_members = JSON.parse(ENV.fetch('GITLAB_RBAC_EXTERNALS'))
externals = resolve_ids(external_members) | unlinked_ids(external_members)
keep = JSON.parse(ENV.fetch('GITLAB_RBAC_KEEP_ADMINS')).map(&:downcase).to_set
changed = false

User.where(user_type: :human).find_each do |user|
  admin = administrators.include?(user.id) || keep.include?(user.username.downcase)
  external = !admin && externals.include?(user.id)
  next if user.admin? == admin && user.external? == external

  user.admin = admin
  user.external = external
  abort("could not update '#{user.username}': #{user.errors.full_messages.join(', ')}") unless user.save

  puts "CHANGED #{user.username} admin=#{admin} external=#{external}"
  changed = true
end

puts 'UNCHANGED' unless changed
