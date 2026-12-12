# nocheck: mirrored-unit-test - runs in the OpenProject console against Doorkeeper::Application
# and the OAuth application services; the models only exist once OpenProject has booted
require "json"

loopback_owner = User.find_by!(login: ENV.fetch("OPENPROJECT_ADMIN_LOGIN"))
loopback_clients = JSON.parse(ENV.fetch("OPENPROJECT_OAUTH_LOOPBACK_CLIENTS"))

loopback_clients.each do |client|
  attributes = {
    name: client.fetch("name"),
    redirect_uri: client.fetch("redirect_uri"),
    scopes: client.fetch("scopes"),
    confidential: false,
    enabled: true
  }
  application = Doorkeeper::Application.find_by(uid: client.fetch("uid"))
  result =
    if application
      OAuth::Applications::UpdateService.new(user: loopback_owner, model: application).call(attributes)
    else
      OAuth::Applications::CreateService.new(user: loopback_owner).call(attributes.merge(uid: client.fetch("uid"), builtin: false))
    end
  raise "OAuth client #{client.fetch('uid')}: #{result.errors.full_messages.join(', ')}" unless result.success?
end
puts "Ensured #{loopback_clients.size} loopback OAuth client(s)."
