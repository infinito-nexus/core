require "json"

def rbac_member_matcher(members)
  usernames = SiteSetting.openid_connect_enabled ? [] : members.map { |member| User.normalize_username(member.fetch("username")) }.compact
  emails = members.map { |member| member.fetch("email").to_s.strip.downcase }.reject(&:empty?)
  lambda do |user|
    next false if user.staged || !user.active

    usernames.include?(user.username_lower) || emails.include?(user.email.to_s.strip.downcase)
  end
end

administrators = rbac_member_matcher(JSON.parse(ENV.fetch("DISCOURSE_RBAC_ADMINISTRATORS")))
moderators = rbac_member_matcher(JSON.parse(ENV.fetch("DISCOURSE_RBAC_MODERATORS")))
kept = JSON.parse(ENV.fetch("DISCOURSE_RBAC_KEPT_ADMINISTRATORS")).map { |name| User.normalize_username(name) }

changed = false

User.real.find_each do |user|
  administrator = kept.include?(user.username_lower) ? user.admin : administrators.call(user)

  if administrator
    unless user.admin
      user.grant_admin!
      changed = true
      puts "CHANGED granted_admin=#{user.username}"
    end
  elsif user.admin
    user.revoke_admin!
    changed = true
    puts "CHANGED revoked_admin=#{user.username}"
  end

  if moderators.call(user)
    unless user.moderator
      user.grant_moderation!
      changed = true
      puts "CHANGED granted_moderator=#{user.username}"
    end
  elsif user.moderator
    user.revoke_moderation!
    changed = true
    puts "CHANGED revoked_moderator=#{user.username}"
  end
end

puts "UNCHANGED" unless changed
